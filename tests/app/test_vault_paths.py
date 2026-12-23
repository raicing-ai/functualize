"""Scope-aware vault identities are checked against live declarations."""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

import pytest
from pydantic import BaseModel

from functualize.app import FunctualizeApp, JobSources
from functualize.app.vault import (
    Readability,
    VaultIdentity,
    VaultInitReport,
    VaultInspectionReport,
    VaultMutationReport,
    VaultPathError,
    resolve_vault_identity,
    vault_inspect,
    vault_put,
    vault_remove,
)
from functualize.app.vault_handoff import ImportReport
from functualize.app.vault_remote import ShareReport
from functualize.job import GroupOptions
from functualize.types import Secret  # noqa: TC001 - pydantic resolves it at run time

_JOB_SOURCE = """
from pydantic import BaseModel, Field
from functualize.job import GroupOptions, RunContext
from functualize.job.decorators import job
from functualize.types import Secret

class DeployOptions(GroupOptions, group="deploy"):
    token: Secret[str]
    region: str = "eu"

class DeployConfig(BaseModel):
    token: Secret[str]
    api_token: Secret[str]
    region: str = "eu"
    legacy_key: str = Field(default="", json_schema_extra={"secret": True})

@job
def deploy(config: DeployConfig, options: DeployOptions, rc: RunContext) -> str:
    return "deployed"

@job
def bare(token: Secret[str], rc: RunContext) -> str:
    return "done"
"""


@pytest.fixture
def app(tmp_path: Path) -> FunctualizeApp:
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "deploy.py").write_text(_JOB_SOURCE)
    return FunctualizeApp(
        "vaultlab", job_sources=JobSources(directories=[str(jobs)], lazy=False)
    )


def test_same_target_and_field_are_distinct_by_scope(app: FunctualizeApp) -> None:
    group = resolve_vault_identity(app, group="deploy", field="token")
    job = resolve_vault_identity(app, job="deploy", field="token")
    assert group == VaultIdentity("group", "deploy", "token")
    assert job == VaultIdentity("job", "deploy", "token")
    assert group.encode() != job.encode()


class TestTheIdentityThatMakesTheFeatureWork:
    def test_the_storage_key_is_what_the_chain_asks_for(
        self, app: FunctualizeApp
    ) -> None:
        """`put` and the run must agree on one string, exactly.

        A job's config section prefix is its full dotted canonical name, and
        `VaultSource._identity` encodes ``(scope, section, key)``. If this
        drifts, nothing raises — the entry is stored under a name nothing
        ever looks up, and the job silently falls through to a weaker source.
        """
        from functualize._config.vault_key_resolver import VaultKeyResolver
        from functualize._config.vault_source import VaultSource

        resolved = resolve_vault_identity(app, job="deploy", field="api_token")

        # Cross-checked against the function the chain actually calls, not
        # against a string rebuilt here. Asserting the encoding against a
        # literal would only restate how `encode` is written; it would stay
        # green if VaultSource started building identities some other way,
        # which is exactly the drift that would break the feature silently.
        source = VaultSource(
            Path("unused.db"), key=VaultKeyResolver.fixed(b"\x00" * 32, "test")
        )
        assert (
            resolved.encode()
            == source._identity(
                resolved.field, resolved.target, resolved.scope
            ).encode()
        )

    def test_the_identity_target_really_is_the_job_name(
        self, app: FunctualizeApp
    ) -> None:
        """The other half of the identity, and the half that lives elsewhere.

        The storage key is only correct because a job's config view is built
        with `default_section_prefix=rc.name`. That happens in the composition
        root, so this asserts the link rather than assuming it.
        """
        resolved = resolve_vault_identity(app, job="deploy", field="api_token")
        descriptor = app.get_job("deploy")

        assert descriptor is not None
        assert resolved.target == str(descriptor.name)


def test_nested_job_path_is_target_not_field(app: FunctualizeApp) -> None:
    app.register_dynamic_job("deploy.service", lambda: None, config_class=None)
    with pytest.raises(VaultPathError) as exc:
        resolve_vault_identity(app, job="deploy.service", field="token")
    assert exc.value.reason == "dotted_job"


class _NestedConfig(BaseModel):
    token: Secret[str]


def test_composed_group_and_leaf_job_validate_as_one_job(app: FunctualizeApp) -> None:
    app.register_dynamic_job(
        "deploy.web", lambda config: None, config_class=_NestedConfig
    )

    assert resolve_vault_identity(
        app, group="deploy", job="web", field="token"
    ) == VaultIdentity("job", "deploy.web", "token")


def test_composed_job_put_and_inspect_use_one_active_identity(
    app: FunctualizeApp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from functualize._config.vault_keys import ENV_VAR, generate_key

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(ENV_VAR, generate_key())
    app.register_dynamic_job(
        "deploy.web", lambda config: None, config_class=_NestedConfig
    )
    identity = resolve_vault_identity(app, group="deploy", job="web", field="token")

    mutation = vault_put(app, identity, "private", cwd=tmp_path)
    inspection = vault_inspect(app, identity, cwd=tmp_path)

    assert mutation.identity.target == "deploy.web"
    assert (
        mutation.identity.environment
        == app.configuration.active_environment().casefold()
    )
    assert inspection.identity == mutation.identity
    assert inspection.exists is True
    assert "private" not in str(inspection)


def test_dotted_job_shows_composed_spelling_before_lookup(app: FunctualizeApp) -> None:
    with pytest.raises(VaultPathError, match="--group deploy --job web") as exc:
        resolve_vault_identity(app, job="deploy.web", field="token")
    assert exc.value.reason == "dotted_job"


def test_canonical_spelling_and_secret_marker(app: FunctualizeApp) -> None:
    assert resolve_vault_identity(
        app, job="deploy", field="api-token"
    ) == VaultIdentity("job", "deploy", "api_token")
    assert resolve_vault_identity(
        app, job="deploy", field="legacy-key"
    ) == VaultIdentity("job", "deploy", "legacy_key")


@pytest.mark.parametrize(
    ("scope", "target", "field", "reason"),
    [
        ("job", "missing", "token", "unknown_job"),
        ("job", "deploy", "missing", "unknown_field"),
        ("job", "deploy", "region", "field_not_secret"),
        ("group", "missing", "token", "unknown_group"),
        ("group", "deploy", "missing", "unknown_field"),
        ("group", "deploy", "region", "field_not_secret"),
        ("job", "bare", "token", "field_not_config_model"),
    ],
)
def test_ineligible_target_or_field(
    app: FunctualizeApp, scope: str, target: str, field: str, reason: str
) -> None:
    with pytest.raises(VaultPathError) as exc:
        resolve_vault_identity(app, **{scope: target}, field=field)
    assert exc.value.reason == reason


def test_exactly_one_scope_is_required(app: FunctualizeApp) -> None:
    with pytest.raises(VaultPathError) as exc:
        resolve_vault_identity(app, field="token")
    assert exc.value.reason == "scope_required"


class _ReleaseOptions(GroupOptions, group="release"):
    api_token: Secret[str]


def _release_service(options: _ReleaseOptions) -> None:
    pass


def test_dynamic_group_declaration_is_visible() -> None:
    app = FunctualizeApp("dynamic", job_sources=JobSources(directories=[], lazy=False))
    app.register_dynamic_job("release.service", _release_service)
    assert resolve_vault_identity(app, group="release", field="api-token") == (
        VaultIdentity("group", "release", "api_token")
    )


@pytest.mark.parametrize(
    "report",
    [
        VaultInitReport,
        VaultMutationReport,
        VaultInspectionReport,
        # The remote-sharing seam's reports join the reflection: ShareReport
        # carries the link (the deliverable) and ImportReport names only.
        # RedeemedBundle is deliberately absent: it is the material.
        ShareReport,
        ImportReport,
    ],
)
def test_reports_have_no_plaintext_field(report: type) -> None:
    forbidden = {"value", "secret", "plaintext", "ciphertext", "nonce", "key"}
    assert not ({f.name for f in fields(report)} & forbidden)


def test_readability_never_claims_secret_decryption() -> None:
    assert "decryption_failed" not in {r.value for r in Readability}


def test_resolution_precedes_secret_input() -> None:
    import inspect

    assert list(inspect.signature(resolve_vault_identity).parameters) == [
        "app",
        "group",
        "job",
        "field",
        "undeclared",
    ]


class TestUndeclaredAddress:
    """The opt-in for an address a job decides while it runs."""

    def test_it_accepts_an_address_nothing_declares(self, app: FunctualizeApp) -> None:
        assert resolve_vault_identity(
            app, group="cloud_dev.d1.main", field="api-token", undeclared=True
        ) == VaultIdentity("group", "cloud-dev.d1.main", "api_token")

    def test_a_declared_secret_field_keeps_its_identity(
        self, app: FunctualizeApp
    ) -> None:
        assert resolve_vault_identity(
            app, group="deploy", field="token", undeclared=True
        ) == resolve_vault_identity(app, group="deploy", field="token")

    @pytest.mark.parametrize(
        ("kwargs", "reason"),
        [
            ({"group": "deploy", "field": "region"}, "field_not_secret"),
            ({"job": "missing", "field": "token"}, "undeclared_job"),
            ({"group": "a..b", "field": "token"}, "malformed_group"),
            ({"group": "a._", "field": "token"}, "malformed_group"),
            ({"group": "a\uff0e\uff0eb", "field": "token"}, "malformed_group"),
            ({"group": "a", "field": "  "}, "unknown_field"),
        ],
    )
    def test_what_it_still_refuses(
        self, app: FunctualizeApp, kwargs: dict[str, str], reason: str
    ) -> None:
        with pytest.raises(VaultPathError) as exc:
            resolve_vault_identity(app, **kwargs, undeclared=True)
        assert exc.value.reason == reason

    def test_a_plain_field_below_would_inherit_the_value(self) -> None:
        app = FunctualizeApp("below", job_sources=JobSources(directories=[]))
        app.register_dynamic_job("edge.web.run", _edge_run)

        with pytest.raises(VaultPathError, match=r"edge\.web") as exc:
            resolve_vault_identity(app, group="edge", field="region", undeclared=True)
        assert exc.value.reason == "field_not_secret"

    def test_a_plain_field_below_counts_when_the_job_is_in_another_group(self) -> None:
        """The options class decides who inherits, not where its job sits."""
        app = FunctualizeApp("elsewhere", job_sources=JobSources(directories=[]))
        app.register_dynamic_job("ops.run", _edge_run)

        with pytest.raises(VaultPathError, match=r"edge\.web") as exc:
            resolve_vault_identity(app, group="edge", field="region", undeclared=True)
        assert exc.value.reason == "field_not_secret"

    def test_a_plain_field_below_counts_when_no_job_takes_it_yet(
        self, tmp_path: Path
    ) -> None:
        jobs = tmp_path / "idle_jobs"
        jobs.mkdir()
        (jobs / "group.py").write_text(
            "from functualize.job import GroupOptions\n\n\n"
            'class IdleOptions(GroupOptions, group="idle.web"):\n'
            '    region: str = "eu"\n'
        )
        app = FunctualizeApp("idle", job_sources=JobSources(directories=[str(jobs)]))

        with pytest.raises(VaultPathError, match=r"idle\.web") as exc:
            resolve_vault_identity(app, group="idle", field="region", undeclared=True)
        assert exc.value.reason == "field_not_secret"

    def test_put_inspect_and_remove_agree_on_either_spelling(
        self, app: FunctualizeApp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize._config.vault_keys import ENV_VAR, generate_key

        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv(ENV_VAR, generate_key())
        typed = VaultIdentity("group", "cloud_dev.d1", "api_token")

        with pytest.raises(VaultPathError):
            vault_put(app, typed, "x", cwd=tmp_path)
        stored = vault_put(app, typed, "x", undeclared=True, cwd=tmp_path)

        flag_spelling = VaultIdentity("group", "cloud_dev.d1", "api-token")
        for asked in (typed, flag_spelling):
            report = vault_inspect(app, asked, cwd=tmp_path)
            assert (report.exists, report.eligible) == (True, False)
            assert report.identity == stored.identity
        assert vault_remove(app, typed, cwd=tmp_path).removed is True
        assert vault_inspect(app, typed, cwd=tmp_path).exists is False


class _EdgeOptions(GroupOptions, group="edge.web"):
    region: str = "eu"


def _edge_run(options: _EdgeOptions) -> None:
    pass
