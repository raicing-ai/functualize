"""Against a real Bitwarden Secrets Manager account — the ``bws`` live smoke.

The fakes in ``conftest.py`` model the SDK's response shapes and prove this
plugin's own logic. They cannot prove that a machine-account token really
authenticates through ``bitwarden-sdk``, that ``secrets().get`` and
``secrets().list`` really return the shapes the provider reads, that a
``bws://`` annotation really reaches this provider through the
``functualize.remote_providers`` entry point, or how the SDK really reports a
secret that does not exist. Every one of those is an assertion about the SDK
and the service, and a fake restates the assumption instead of testing it.

Secrets Manager has no self-hostable implementation (Vaultwarden implements
the *Password Manager* API, which ``test_integration_vaultwarden.py`` covers),
so this module talks to a real organization. It runs at release time on the
operator host, never in pull-request CI and never with a repository secret,
and only when all three hold:

1. ``BWS_ACCESS_TOKEN`` — a machine-account access token;
2. ``BWS_ORGANIZATION_ID`` — the organization that account belongs to;
3. an explicit opt-in — ``FUNCTUALIZE_BWS_INTEGRATION=1`` — because the
   default must never be "write a test secret into whatever organization the
   shell's token reaches".

``conftest.py``'s autouse ``no_ambient_bitwarden`` fixture still strips the
``BWS_*`` variables from every test, this module's included. This module reads
them once at import, before any fixture runs, and its own autouse fixture puts
them back for its tests only. A test that says so is the guard's one stated
exception, and the opt-in is how this module says so.

Optional:

``FUNCTUALIZE_BWS_PROJECT_ID``
    A project the machine account can write to. When unset, the run creates a
    throwaway project for itself and deletes it afterwards. Set it when the
    machine account may write secrets but not create projects.
``BWS_API_URL`` / ``BWS_IDENTITY_URL``
    A self-hosted *Bitwarden* server, as for the provider itself.

Every run writes its own secret under a fresh uuid tag and deletes it, so a
re-run cannot pass on a previous run's leftovers and two runs cannot collide.
The token is never placed in an assertion, a failure message or a log line.
``--showlocals`` is refused, because it prints the SDK frame that holds it.

Run, from the repository root, with the token loaded into the shell::

    export BWS_ACCESS_TOKEN=...      # a machine-account token; never commit it
    export BWS_ORGANIZATION_ID=...
    FUNCTUALIZE_BWS_INTEGRATION=1 uv run pytest \\
        plugins/credentials/functualize-secrets-bitwarden/tests/test_live_bws.py -v -rA

Without all three the module skips. It does not fall back to a fake: a green
run that silently tested nothing is worse than a skip that says so.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from functualize_secrets_bitwarden import (
    BitwardenAuthError,
    BitwardenRequestError,
    SecretNotFoundError,
    SecretsManagerProvider,
    clear_client_cache,
)

pytestmark = pytest.mark.integration

# Read at import, before `no_ambient_bitwarden` strips them for each test.
_OPT_IN = os.environ.get("FUNCTUALIZE_BWS_INTEGRATION") == "1"
_TOKEN = os.environ.get("BWS_ACCESS_TOKEN") or ""
_ORG = os.environ.get("BWS_ORGANIZATION_ID") or ""
_PROJECT = os.environ.get("FUNCTUALIZE_BWS_PROJECT_ID") or ""
_SERVER = {
    var: os.environ[var]
    for var in ("BWS_API_URL", "BWS_IDENTITY_URL")
    if os.environ.get(var)
}

if not (_OPT_IN and _TOKEN and _ORG):
    pytest.skip(
        "No opted-in Secrets Manager account. Set FUNCTUALIZE_BWS_INTEGRATION=1 "
        "with BWS_ACCESS_TOKEN (a machine-account token) and BWS_ORGANIZATION_ID "
        "exported; a missing variable skips rather than reaching a real account.",
        allow_module_level=True,
    )

_TAG = uuid.uuid4().hex[:12]
_KEY = f"functualize-live-{_TAG}"
#: Distinctive and throwaway: created for this run, deleted after it.
_VALUE = f"bws-live-value-{uuid.uuid4().hex}"  # gitleaks:allow
#: A well-formed id that no run created; v4-shaped so the grammar reads it as
#: an id, not a key name.
_MISSING_ID = str(uuid.uuid4())


def _redact(text: object) -> str:
    """Render an SDK message with the token removed, should it ever echo it."""
    rendered = str(text)
    return rendered.replace(_TOKEN, "<redacted>") if _TOKEN else rendered


def _call(what: str, thunk: Any) -> Any:
    """Run one setup call and return its payload, failing loudly and safely.

    Version-agnostic on purpose: ``bitwarden-sdk`` 2.x raises on
    ``success=False``, while the provider's ``unwrap`` was written for a
    wrapper that reports. Either way the failure is re-raised here without the
    SDK frames, whose locals hold the token.
    """
    failure: str | None = None
    try:
        response = thunk()
    except Exception as exc:  # the SDK raises a bare `Exception`
        failure = _redact(exc)
    else:
        if getattr(response, "success", False):
            return getattr(response, "data", None)
        failure = _redact(getattr(response, "error_message", None) or "no reason")
    pytest.fail(f"Secrets Manager setup failed during {what}: {failure}")


def _client() -> Any:
    from bitwarden_sdk import BitwardenClient, DeviceType, client_settings_from_dict

    client = BitwardenClient(
        client_settings_from_dict(
            {
                "apiUrl": _SERVER.get("BWS_API_URL", "https://api.bitwarden.com"),
                "identityUrl": _SERVER.get(
                    "BWS_IDENTITY_URL", "https://identity.bitwarden.com"
                ),
                "deviceType": DeviceType.SDK,
                "userAgent": "functualize-live-smoke",
            }
        )
    )
    _call("login", lambda: client.auth().login_access_token(_TOKEN, None))
    return client


@pytest.fixture(scope="module")
def admin(request: Any) -> Any:
    """The setup client: authenticated once, separate from the provider's."""
    if request.config.getoption("showlocals", default=False):
        pytest.fail("Refusing --showlocals: it would print the access token.")
    return _client()


@pytest.fixture(scope="module")
def seeded(admin: Any) -> Any:
    """Create this run's own secret, in a project, then remove both.

    Yields ``(secret_id, project_id)``.
    """
    created_project = None
    project_id = _PROJECT
    if not project_id:
        project = _call(
            "project create",
            lambda: admin.projects().create(_ORG, f"functualize-live-{_TAG}"),
        )
        created_project = project_id = str(project.id)

    leftovers: list[str] = []
    try:
        secret = _call(
            "secret create",
            lambda: admin.secrets().create(
                _ORG,
                _KEY,
                _VALUE,
                "created by the functualize live smoke; safe to delete",
                [project_id],
            ),
        )
        secret_id = str(secret.id)
        try:
            yield secret_id, project_id
        finally:
            try:
                admin.secrets().delete([secret_id])
            except Exception:
                leftovers.append(f"secret {secret_id}")
    finally:
        if created_project is not None:
            try:
                admin.projects().delete([created_project])
            except Exception:
                leftovers.append(f"project {created_project}")
        if leftovers:
            # Ids, not values: safe to print, and needed to clean up by hand.
            import warnings

            warnings.warn(
                "Live smoke could not delete: " + ", ".join(leftovers),
                stacklevel=1,
            )


@pytest.fixture(autouse=True)
def live_environment(monkeypatch: Any) -> None:
    """Restore the opted-in account for this module's tests only.

    Runs after ``conftest``'s ``no_ambient_bitwarden`` (outer autouse fixtures
    run first), so every other module keeps its stripped environment.
    """
    monkeypatch.setenv("BWS_ACCESS_TOKEN", _TOKEN)
    monkeypatch.setenv("BWS_ORGANIZATION_ID", _ORG)
    for var, value in _SERVER.items():
        monkeypatch.setenv(var, value)
    clear_client_cache()


def _assert_token_absent(text: str) -> None:
    # Compare without rendering: a failing `assert _TOKEN not in text` would
    # print both operands.
    if _TOKEN in text:
        pytest.fail("An error message rendered the access token.")


class TestReadsThroughTheRealSdk:
    def test_a_secret_resolves_by_id(self, seeded: Any) -> None:
        secret_id, _ = seeded
        assert SecretsManagerProvider().fetch(secret_id) == _VALUE

    def test_a_secret_resolves_by_key_name(self, seeded: Any) -> None:
        assert SecretsManagerProvider().fetch(_KEY) == _VALUE

    def test_a_key_narrowed_to_its_project_resolves(self, seeded: Any) -> None:
        _, project_id = seeded
        assert SecretsManagerProvider().fetch(f"{_KEY}?project={project_id}") == _VALUE

    def test_a_bws_annotation_resolves_through_the_entry_point(
        self, seeded: Any
    ) -> None:
        from functualize._config.manifest import parse_annotation
        from functualize._config.registry import ProviderRegistry

        secret_id, _ = seeded
        chain = parse_annotation(f"bws://{secret_id}")
        assert chain is not None and len(chain) == 1
        registry = ProviderRegistry()
        registry.discover_entry_points()
        provider = registry.get_remote_provider(chain[0].provider)
        assert isinstance(provider, SecretsManagerProvider)
        assert provider.is_ready()
        assert provider.fetch(chain[0].reference) == _VALUE


class TestFailureShapes:
    def test_the_sdk_reports_a_missing_secret(self, admin: Any, seeded: Any) -> None:
        """Record how the SDK itself signals not-found, whichever way it does.

        The provider was written for a wrapper that reports
        (``success=False``); ``bitwarden-sdk`` 2.x raises a bare
        ``Exception`` instead. This pins that the call fails and yields no
        secret, and prints which shape this SDK used (shown with ``-rA``).
        """
        try:
            response = admin.secrets().get(_MISSING_ID)
        except Exception as exc:
            shape = f"raised {type(exc).__qualname__}: {_redact(exc)}"
        else:
            assert not getattr(response, "success", False)
            assert getattr(response, "data", None) is None
            shape = f"returned success=False: {_redact(response.error_message)}"
        _assert_token_absent(shape)
        print(f"SDK not-found shape: {shape}")

    def test_a_missing_id_is_a_typed_provider_error(self, seeded: Any) -> None:
        """The provider's contract: not-found surfaces as its own error.

        ``SecretsManagerProvider.fetch`` documents ``SecretNotFoundError`` and
        routes SDK failures through ``unwrap`` into ``BitwardenRequestError``;
        a bare SDK ``Exception`` escaping instead is a defect.
        """
        with pytest.raises((SecretNotFoundError, BitwardenRequestError)) as caught:
            SecretsManagerProvider().fetch(_MISSING_ID)
        _assert_token_absent(str(caught.value))
        assert _MISSING_ID in str(caught.value)

    def test_a_missing_key_name_is_secret_not_found(self, seeded: Any) -> None:
        missing_key = f"functualize-live-absent-{uuid.uuid4().hex[:12]}"
        with pytest.raises(SecretNotFoundError) as caught:
            SecretsManagerProvider().fetch(missing_key)
        _assert_token_absent(str(caught.value))
        assert missing_key in str(caught.value)

    def test_a_rejected_token_is_an_auth_error(self, monkeypatch: Any) -> None:
        """A token the service refuses surfaces as ``BitwardenAuthError``."""
        monkeypatch.setenv("BWS_ACCESS_TOKEN", f"0.{uuid.uuid4()}.not-a-key:AAAA")
        clear_client_cache()
        with pytest.raises(BitwardenAuthError):
            SecretsManagerProvider().fetch(_MISSING_ID)
