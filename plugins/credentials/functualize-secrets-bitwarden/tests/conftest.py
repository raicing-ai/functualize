"""Fixtures for the Bitwarden provider tests.

Per the task: tested against a fake, not a live account. Bitwarden Secrets
Manager has no self-hostable open-source implementation to point at —
Vaultwarden implements the *password manager* API, a different product — so
there is no equivalent of the AWS suite's Floci container. The fakes here
model the SDK's response shapes exactly, including the part that matters most:
**the SDK signals failure in its return value rather than by raising.**
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from tests._harness.backends import (
    BwShim,
    VaultwardenBw,
    install_bw_shim,
    vaultwarden_or_skip,
)

ORG = "11111111-2222-3333-4444-555555555555"
# A real-looking uuid, not a secret: the grammar tells an id from a key name by
# parsing it, so this must stay a valid v4-shaped uuid. The repeated-digit
# style used for the others is deliberately unrealistic; this one is not, so
# that `test_a_near_uuid_is_treated_as_a_key` has something to mutate.
SECRET_ID = "8a9c2f0e-1b3d-4c5e-9f70-2a1b3c4d5e6f"  # gitleaks:allow
OTHER_ID = "99999999-8888-7777-6666-555555555555"
PROJECT_A = "aaaaaaaa-1111-2222-3333-444444444444"
PROJECT_B = "bbbbbbbb-1111-2222-3333-444444444444"


#: Everything that would point a test at a real Bitwarden account or session.
AMBIENT_BITWARDEN = (
    "BWS_ACCESS_TOKEN",
    "BWS_ORGANIZATION_ID",
    "BWS_API_URL",
    "BWS_IDENTITY_URL",
    "BW_SESSION",
)


def pytest_configure(config: Any) -> None:
    config.addinivalue_line(
        "markers",
        "real_backend: the module talks to a real Bitwarden backend through the "
        "operator's environment, so `no_ambient_bitwarden` leaves that environment "
        "alone for it",
    )


@pytest.fixture(autouse=True)
def no_ambient_bitwarden(request: Any, monkeypatch: Any) -> None:
    """No token, no organization, no server, no session — unless a module says so.

    Without this, a developer with `BWS_ACCESS_TOKEN` or `BW_SESSION` exported
    runs a different suite from CI — and a test that accidentally reached the
    real API would pass on their machine and nowhere else.

    The one way out is `@pytest.mark.real_backend`, for the opt-in modules
    whose whole point is the operator's real backend. There used to be two
    mechanisms here — strip in this file, put back in the module — and the
    Vaultwarden module only got the first, so its session was deleted before
    every test and it could never pass.
    """
    if request.node.get_closest_marker("real_backend"):
        return
    for var in AMBIENT_BITWARDEN:
        monkeypatch.delenv(var, raising=False)


@dataclass
class FakeResponse:
    """The SDK's `ResponseFor…` wrapper. It does not raise; it reports."""

    success: bool = True
    data: Any = None
    error_message: str | None = None


@dataclass
class FakeSecret:
    """`SecretResponse`: what `secrets().get(id)` returns inside the wrapper."""

    id: str = SECRET_ID
    key: str = "DB_PASSWORD"
    value: str = "unset"
    note: str | None = None
    organization_id: str = ORG
    project_id: str | None = None


@dataclass
class FakeIdentifier:
    """`SecretIdentifierResponse`: note `project_ids` is **plural**."""

    id: str
    key: str
    organization_id: str = ORG
    project_ids: list[str] = field(default_factory=list)


class FakeSecretsClient:
    def __init__(
        self,
        *,
        secrets: dict[str, FakeSecret] | None = None,
        identifiers: list[FakeIdentifier] | None = None,
        get_failure: str | None = None,
        list_failure: str | None = None,
    ) -> None:
        self.secrets_by_id = secrets or {}
        self.identifiers = identifiers or []
        self.get_failure = get_failure
        self.list_failure = list_failure
        self.get_calls: list[str] = []
        self.list_calls: list[str] = []

    def get(self, secret_id: str) -> FakeResponse:
        self.get_calls.append(secret_id)
        if self.get_failure is not None:
            return FakeResponse(success=False, error_message=self.get_failure)
        secret = self.secrets_by_id.get(secret_id)
        if secret is None:
            return FakeResponse(
                success=False, error_message=f"404 Not Found: {secret_id}"
            )
        return FakeResponse(data=secret)

    def list(self, organization_id: str) -> FakeResponse:
        self.list_calls.append(organization_id)
        if self.list_failure is not None:
            return FakeResponse(success=False, error_message=self.list_failure)
        return FakeResponse(data=_Identifiers(self.identifiers))


@dataclass
class _Identifiers:
    """`SecretIdentifiersResponse`, whose only field is a nested `data`."""

    data: list[FakeIdentifier]


@dataclass
class FakeProject:
    id: str
    name: str
    organization_id: str = ORG


@dataclass
class _Projects:
    data: list[FakeProject]


class FakeProjectsClient:
    def __init__(
        self,
        *,
        projects: list[FakeProject] | None = None,
        list_failure: str | None = None,
    ) -> None:
        self.projects = projects or []
        self.list_failure = list_failure
        self.list_calls: list[str] = []

    def list(self, organization_id: str) -> FakeResponse:
        self.list_calls.append(organization_id)
        if self.list_failure is not None:
            return FakeResponse(success=False, error_message=self.list_failure)
        return FakeResponse(data=_Projects(self.projects))


class FakeAuthClient:
    def __init__(self, *, failure: str | None = None) -> None:
        self.failure = failure
        self.logins: list[tuple[str, Any]] = []

    def login_access_token(self, token: str, state_file: Any = None) -> FakeResponse:
        self.logins.append((token, state_file))
        if self.failure is not None:
            return FakeResponse(success=False, error_message=self.failure)
        return FakeResponse(data=object())


class FakeBitwardenClient:
    def __init__(
        self,
        settings: Any = None,
        *,
        secrets: FakeSecretsClient | None = None,
        auth: FakeAuthClient | None = None,
        projects: FakeProjectsClient | None = None,
    ) -> None:
        self.settings = settings
        self._secrets = secrets or FakeSecretsClient()
        self._auth = auth or FakeAuthClient()
        self._projects = projects or FakeProjectsClient()

    def secrets(self) -> FakeSecretsClient:
        return self._secrets

    def auth(self) -> FakeAuthClient:
        return self._auth

    def projects(self) -> FakeProjectsClient:
        return self._projects


@pytest.fixture
def bitwarden(monkeypatch: Any) -> Any:
    """Install a fake SDK client and export a token so login proceeds.

    Patches `BitwardenClient` where `_client` imports it — inside the
    function — so the real SDK is never constructed and no network call is
    possible from these tests.
    """

    def install(
        *,
        secrets: FakeSecretsClient | None = None,
        auth: FakeAuthClient | None = None,
        projects: FakeProjectsClient | None = None,
        token: str | None = "0.abc.def:ghi",
        organization: str | None = None,
    ) -> FakeBitwardenClient:
        if token is not None:
            monkeypatch.setenv("BWS_ACCESS_TOKEN", token)
        if organization is not None:
            monkeypatch.setenv("BWS_ORGANIZATION_ID", organization)
        client = FakeBitwardenClient(secrets=secrets, auth=auth, projects=projects)
        monkeypatch.setattr(
            "bitwarden_sdk.BitwardenClient", lambda settings: client, raising=True
        )
        return client

    return install


# --- The `bwpm` side: a fake `bw` executable on PATH ------------------------
#
# The Password Manager provider has no SDK to fake — its transport *is* a
# subprocess — so the fake is an executable. It models the shapes the real
# `bw` CLI is documented to emit, and it logs every invocation so tests can
# assert about the subprocess surface itself: that `status` is probed once,
# that a grammar typo spawns nothing, and that no `--session` argument ever
# appears on a command line.

#: Distinctive and long: a short value could satisfy a leak assertion by
#: coincidence. If this string reaches an error message, a log or a command
#: line, something rendered the session key.
SESSION_KEY = "BWPM-FIXTURE-SESSION-9f2e41d7-must-never-be-rendered"  # gitleaks:allow

ITEM_ID = "3f2b9c81-5d4e-4a77-8b21-9c0d2e4f6a88"
OTHER_ITEM_ID = "7c1d3e95-2a48-4b66-9d03-8e1f4a5c7b90"

#: Long and distinctive: if it reaches an error message, something rendered
#: a value.
PASSWORD_VALUE = "PM-FIXTURE-6d02af31-password-not-real"  # gitleaks:allow


@pytest.fixture
def bw_shim(monkeypatch: Any, tmp_path: Any) -> Any:
    """Install a fake ``bw`` executable on PATH and return a handle to it.

    The fake itself lives in ``tests/_harness/backends.py``, so a journey test
    can put the same one on a ``func`` child's PATH. A ``session`` sets
    ``$BW_SESSION`` for the child to inherit — the one way this provider may
    ever receive one.
    """

    def install(**options: Any) -> BwShim:
        shim = install_bw_shim(tmp_path, **options)
        for name, value in shim.env().items():
            monkeypatch.setenv(name, value)
        return shim

    return install


@pytest.fixture(scope="session")
def vaultwarden(tmp_path_factory: Any) -> VaultwardenBw:
    """One throwaway account on the configured Vaultwarden, for the whole run.

    Skips without one — fails under ``FUNCTUALIZE_REQUIRE_EMULATOR=1``. Signing
    up and logging in costs seconds (a 600 000-round KDF, then ``bw``), so it
    happens once; each test that uses it cleans up the items it creates.
    """
    url, ca = vaultwarden_or_skip()
    account = VaultwardenBw(
        url=url, ca=ca, appdata=tmp_path_factory.mktemp("bw-appdata")
    )
    account.register()
    account.login()
    return account


@pytest.fixture(params=["fake", "vaultwarden"])
def bwpm_backend(request: Any, monkeypatch: Any, tmp_path: Any) -> Any:
    """Wherever ``bw`` answers: the fake, then a real Vaultwarden.

    Its environment is exported into this process (so an in-process provider
    sees it) and returned by ``.env()`` (so a ``func`` child can be given it).
    """
    if request.param == "fake":
        backend: Any = install_bw_shim(tmp_path / "fake-bw", session=SESSION_KEY)
        created: list[str] = []
    else:
        backend = request.getfixturevalue("vaultwarden")
        backend.unlock()  # a previous test may have locked it
        created = []
        add = backend.add_item

        def add_and_remember(item: dict[str, Any]) -> str:
            item_id = add(item)
            created.append(item_id)
            return item_id

        monkeypatch.setattr(backend, "add_item", add_and_remember)
    for name, value in backend.env().items():
        monkeypatch.setenv(name, value)
    yield backend
    if request.param == "vaultwarden":
        backend.unlock()
        for item_id in created:
            backend.delete_item(item_id)


def pm_item(**overrides: Any) -> dict[str, Any]:
    """One login item shaped the way the real CLI's JSON is read here."""
    item: dict[str, Any] = {
        "id": ITEM_ID,
        "name": "deploy-token",
        "notes": "fixture notes line",
        "login": {
            "username": "fixture-user",
            "password": PASSWORD_VALUE,
            "totp": "otpauth://totp/example:fixture?secret=JBSWY3DPEHPK3PXP",
            "uris": [{"uri": "https://fixture.example.com"}],
        },
        "fields": [
            {"name": "api-key", "value": "PM-FIXTURE-api-key-value", "type": 1},
            {"name": "region", "value": "eu-west-1", "type": 0},
        ],
    }
    item.update(overrides)
    return item
