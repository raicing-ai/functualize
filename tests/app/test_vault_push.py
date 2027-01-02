"""Tests for core vault_push orchestration via functualize.app.vault."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from dataclasses import fields
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from functualize._config.registry import ProviderRegistry
from functualize._config.vault import (
    KEY_BYTES,
    SecretsVault,
    VaultOrigin,
    VaultOriginConflictError,
)
from functualize._config.vault_paths import vault_path_for_project
from functualize._primitives.vault_identity import VaultIdentity
from functualize.app import FunctualizeApp, JobSources
from functualize.app.presets import remote_first
from functualize.app.utils import vault_sync
from functualize.app.vault import (
    PushEntryResult,
    PushOutcome,
    PushPlan,
    PushPlanEntry,
    PushReport,
    PushState,
    vault_execute_push,
    vault_plan_push,
    vault_push,
    vault_put,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_KEY = b"\x33" * KEY_BYTES
_SECRET_MARKER = "SUPER-SECRET-MARKER-987654"  # gitleaks:allow
_EXC_MARKER = "PROVIDER-EXC-MARKER-654321"  # gitleaks:allow

_JOBS_SOURCE = """
from pydantic import BaseModel, Field

from functualize.job import GroupOptions, RunContext
from functualize.job.decorators import job
from functualize.types import Secret


class DeployOptions(GroupOptions, group="deploy"):
    api_token: Secret[str] = Field(default="", description="Primary token")
    secondary_token: Secret[str] = Field(default="", description="Secondary token")
    tertiary_token: Secret[str] = Field(default="", description="Tertiary token")
    local_only: Secret[str] = Field(default="", description="Unshared local token")


class DeployConfig(BaseModel):
    api_token: Secret[str] = Field(description="Job credential")


@job
def deploy(config: DeployConfig, options: DeployOptions, rc: RunContext) -> str:
    return "ok"
"""


class _RefusedWriteError(RuntimeError):
    vault_write_outcome = "refused"


class _ConflictWriteError(RuntimeError):
    vault_write_outcome = "conflict"


class _MissingWriteError(RuntimeError):
    vault_write_outcome = "missing"


class _InvalidDestWriteError(RuntimeError):
    vault_write_outcome = "invalid_destination"


class _FakeReadOnlyProvider:
    def __init__(self, provider_id: str = "fake-ro") -> None:
        self._id = provider_id
        self.fetched: list[str] = []

    def identifier(self) -> str:
        return self._id

    def is_ready(self) -> bool:
        return True

    def fetch(self, reference: str) -> str:
        self.fetched.append(reference)
        return f"ro:{reference}"


class _FakeWritableProvider:
    def __init__(
        self,
        provider_id: str = "fake-w",
        *,
        initial: dict[str, str] | None = None,
    ) -> None:
        self._id = provider_id
        self.store_data: dict[str, str] = dict(initial or {})
        self.current_calls: list[str] = []
        self.store_calls: list[tuple[str, str]] = []
        self.create_calls: list[tuple[str, str]] = []
        self.fetch_calls: list[str] = []
        self.current_errors: dict[str, Exception] = {}
        self.store_errors: dict[str, Exception] = {}
        self.ready_error: Exception | None = None
        self.on_ready: Callable[[], None] | None = None
        self.on_current: Callable[[str], None] | None = None
        self.on_store: Callable[[str, str], None] | None = None

    def identifier(self) -> str:
        return self._id

    def is_ready(self) -> bool:
        if self.on_ready is not None:
            self.on_ready()
        if self.ready_error is not None:
            raise self.ready_error
        return True

    def fetch(self, reference: str) -> str:
        self.fetch_calls.append(reference)
        return self.store_data[reference]

    def current(self, reference: str) -> str | None:
        self.current_calls.append(reference)
        if self.on_current is not None:
            self.on_current(reference)
        if reference in self.current_errors:
            raise self.current_errors[reference]
        return self.store_data.get(reference)

    def store(self, reference: str, value: str) -> None:
        self.store_calls.append((reference, value))
        if self.on_store is not None:
            self.on_store(reference, value)
        if reference in self.store_errors:
            raise self.store_errors[reference]
        self.store_data[reference] = value

    def create(self, reference: str, value: str) -> str:
        self.create_calls.append((reference, value))
        self.store_data[reference] = value
        return f"id:{reference}"


def _build_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    env: str = "dev",
    configs: dict[str, str] | None = None,
    providers: list[Any],
) -> tuple[Path, FunctualizeApp]:
    jobs = tmp_path / "jobs"
    jobs.mkdir(exist_ok=True)
    (jobs / "deploy.py").write_text(_JOBS_SOURCE)
    (tmp_path / ".functualize").mkdir(exist_ok=True)
    for slot, content in (configs or {}).items():
        (tmp_path / f"config.{slot}.toml").write_text(content)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FUNCTUALIZE_ENV", env)
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY.hex())
    monkeypatch.setattr(
        ProviderRegistry,
        "_discover_remote_entry_points",
        lambda self: [self.register_remote_provider(p) for p in providers],
    )
    app = FunctualizeApp(
        "pushlab",
        config_sources=remote_first(),
        job_sources=JobSources(directories=[str(jobs)], lazy=False),
    )
    return tmp_path, app


def _assert_no_marker(obj: object, *markers: str) -> None:
    text = f"{obj!r}\n{obj}"
    for marker in markers:
        assert marker not in text


def test_report_and_plan_dataclasses_expose_metadata_only() -> None:
    forbidden = {"value", "secret", "plaintext", "encryption_key", "local_value"}
    for cls in (PushPlanEntry, PushPlan, PushEntryResult, PushReport):
        names = {f.name for f in fields(cls)}
        assert names.isdisjoint(forbidden)


def test_ac5_single_differs_blocks_write_and_leaves_state_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": "remote-old"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    report = vault_push(app, ident, cwd=project)

    assert report.ok is False
    assert report.aborted is True
    assert [r.outcome for r in report.results] == [PushOutcome.DIFFERS]
    assert provider.store_calls == []
    assert provider.store_data["team/api"] == "remote-old"
    entry = SecretsVault(vault_path_for_project(project)).list_entries()[0]
    assert entry.origin is VaultOrigin.DIRECT
    _assert_no_marker(report, _SECRET_MARKER)


def test_ac5_batch_aborts_completely_when_any_entry_differs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(
        initial={"team/same": "same-val", "team/diff": "other-val"}
    )
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/new"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/same"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "tertiary_token"\n'
                'source = "fake-w://team/diff"\n'
            )
        },
        providers=[provider],
    )
    vault_put(
        app, VaultIdentity("group", "deploy", "api_token"), "new-val", cwd=project
    )
    vault_put(
        app,
        VaultIdentity("group", "deploy", "secondary_token"),
        "same-val",
        cwd=project,
    )
    vault_put(
        app,
        VaultIdentity("group", "deploy", "tertiary_token"),
        "local-val",
        cwd=project,
    )

    plan = vault_plan_push(app, group="deploy", all_entries=True, cwd=project)
    assert plan.has_differs is True
    report = vault_execute_push(app, plan, replace=False, cwd=project)

    assert report.ok is False
    assert report.aborted is True
    assert provider.store_calls == []
    outcomes = {r.identity.field: r.outcome for r in report.results}
    assert outcomes == {
        "api_token": PushOutcome.SKIPPED,
        "secondary_token": PushOutcome.SKIPPED,
        "tertiary_token": PushOutcome.DIFFERS,
    }
    entries = SecretsVault(vault_path_for_project(project)).list_entries()
    assert all(e.origin is VaultOrigin.DIRECT for e in entries)


def test_ac6_replace_overwrites_differing_value_and_adopts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": "remote-old"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    report = vault_push(app, ident, replace=True, cwd=project)

    assert report.ok is True
    assert [r.outcome for r in report.results] == [PushOutcome.REPLACED]
    assert report.results[0].adopted is True
    assert provider.store_calls == [("team/api", _SECRET_MARKER)]
    assert provider.store_data["team/api"] == _SECRET_MARKER
    entry = SecretsVault(vault_path_for_project(project)).list_entries()[0]
    assert entry.origin is VaultOrigin.PROVIDER
    _assert_no_marker(report, _SECRET_MARKER)


def test_ac7_unchanged_performs_zero_writes_and_still_adopts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": _SECRET_MARKER})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    report = vault_push(app, ident, cwd=project)

    assert report.ok is True
    assert [r.outcome for r in report.results] == [PushOutcome.UNCHANGED]
    assert report.results[0].adopted is True
    assert provider.store_calls == []
    vault = SecretsVault(vault_path_for_project(project))
    entry = vault.list_entries()[0]
    assert entry.origin is VaultOrigin.PROVIDER
    assert entry.annotation == "fake-w://team/api"
    assert entry.provider == "fake-w"
    assert entry.synced_at is not None
    assert "push" in [r[3] for r in vault.audit_records()]


@pytest.mark.parametrize(
    ("exc_cls", "expected_outcome", "phase"),
    [
        (_RefusedWriteError, PushOutcome.REFUSED, "store"),
        (_RefusedWriteError, PushOutcome.REFUSED, "current"),
        (_ConflictWriteError, PushOutcome.CONFLICT, "store"),
        (_ConflictWriteError, PushOutcome.CONFLICT, "current"),
        (_MissingWriteError, PushOutcome.MISSING, "store"),
        (_MissingWriteError, PushOutcome.MISSING, "current"),
        (_InvalidDestWriteError, PushOutcome.INVALID_DESTINATION, "store"),
        (RuntimeError, PushOutcome.FAILED, "store"),
    ],
)
def test_ac8_ac9_ac10_ac14_error_outcomes_are_distinct_and_disclose_no_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    exc_cls: type[Exception],
    expected_outcome: PushOutcome,
    phase: str,
) -> None:
    provider = _FakeWritableProvider()
    exc = exc_cls(f"{_EXC_MARKER} {_SECRET_MARKER}")
    if phase == "store":
        provider.store_errors["team/api"] = exc
    else:
        provider.current_errors["team/api"] = exc
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    plan = vault_plan_push(app, ident, cwd=project)
    report = vault_execute_push(app, plan, cwd=project)

    assert report.ok is False
    assert [r.outcome for r in report.results] == [expected_outcome]
    assert report.results[0].error_type == exc_cls.__name__
    assert provider.create_calls == []
    if phase == "store":
        assert len(provider.store_calls) == 1
    else:
        assert provider.store_calls == []
    assert "team/api" not in provider.store_data
    vault = SecretsVault(vault_path_for_project(project))
    entry = vault.list_entries()[0]
    assert entry.origin is VaultOrigin.DIRECT
    assert "push" not in [r[3] for r in vault.audit_records()]
    _assert_no_marker(plan, _SECRET_MARKER, _EXC_MARKER)
    _assert_no_marker(report, _SECRET_MARKER, _EXC_MARKER)
    assert _SECRET_MARKER not in caplog.text
    assert _EXC_MARKER not in caplog.text
    assert all(
        _SECRET_MARKER not in str(field) and _EXC_MARKER not in str(field)
        for row in vault.audit_records()
        for field in row
    )


def test_ac11_push_adopts_allows_next_sync_keeps_put_refusal_and_rotates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "initial-val", cwd=project)

    first = vault_push(app, ident, cwd=project)
    assert first.ok is True
    assert first.results[0].outcome is PushOutcome.PUSHED
    assert first.results[0].adopted is True
    first_synced_at = (
        SecretsVault(vault_path_for_project(project)).list_entries()[0].synced_at
    )
    assert isinstance(first_synced_at, datetime)

    sync_report = vault_sync(app, cwd=project)
    assert sync_report.ok is True
    assert sync_report.failed == ()

    with pytest.raises(VaultOriginConflictError):
        vault_put(app, ident, "typed-override", replace=True, cwd=project)

    # Simulate rotation on an already-adopted provider entry
    vault = SecretsVault(vault_path_for_project(project))
    vault.put(
        VaultIdentity("group", "deploy", "api_token", "dev").encode(),
        "rotated-val",
        encryption_key=_KEY,
        origin=VaultOrigin.PROVIDER,
        provider="fake-w",
        annotation="fake-w://team/api",
        replace=True,
    )
    rotated = vault_push(app, ident, replace=True, cwd=project)
    assert rotated.ok is True
    assert rotated.results[0].outcome is PushOutcome.REPLACED
    assert rotated.results[0].adopted is False
    assert provider.store_data["team/api"] == "rotated-val"
    assert len([r for r in vault.audit_records() if r[3] == "push"]) == 2


def test_ac13_put_and_sync_never_write_to_writable_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": "remote-val"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )

    vault_put(app, VaultIdentity("group", "deploy", "local_only"), "v1", cwd=project)
    sync_report = vault_sync(app, cwd=project)

    assert sync_report.ok is True
    assert provider.current_calls == []
    assert provider.store_calls == []
    assert provider.create_calls == []


def test_ac19_fallback_chain_stops_lists_and_honors_to_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://primary | fake-w://backup"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "chain-val", cwd=project)

    stopped = vault_push(app, ident, cwd=project)
    assert stopped.ok is False
    assert stopped.results[0].outcome is PushOutcome.CHAIN
    assert stopped.results[0].outcome.value == "chain: name one address with --to"
    assert stopped.results[0].chain_addresses == ("fake-w://primary", "fake-w://backup")
    assert provider.store_calls == []

    refused_to = vault_push(app, ident, to="fake-w://other", cwd=project)
    assert refused_to.ok is False
    assert refused_to.results[0].outcome is PushOutcome.INVALID_DESTINATION
    assert provider.store_calls == []

    selected = vault_push(app, ident, to="fake-w://backup", cwd=project)
    assert selected.ok is True
    assert selected.results[0].outcome is PushOutcome.PUSHED
    assert selected.results[0].destination == "fake-w://backup"
    assert "primary" not in provider.store_data
    assert provider.store_data["backup"] == "chain-val"
    entry = SecretsVault(vault_path_for_project(project)).list_entries()[0]
    assert entry.annotation == "fake-w://backup"


def test_ac20_undeclared_block_pushes_and_other_env_overlay_is_distinct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        env="dev",
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "custom.service"\nfield = "token"\n'
                'source = "fake-w://custom/token"\nundeclared = true\n'
            ),
            "prod": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://prod/api"\n'
            ),
        },
        providers=[provider],
    )
    undeclared_ident = VaultIdentity("group", "custom.service", "token")
    api_ident = VaultIdentity("group", "deploy", "api_token")

    vault = SecretsVault(vault_path_for_project(project))
    vault.put(
        VaultIdentity("group", "custom.service", "token", "dev").encode(),
        "undecl-val",
        encryption_key=_KEY,
        origin=VaultOrigin.DIRECT,
    )
    vault_put(app, api_ident, "dev-api-val", cwd=project)

    undeclared_report = vault_push(app, undeclared_ident, cwd=project)
    assert undeclared_report.ok is True
    assert undeclared_report.results[0].outcome is PushOutcome.PUSHED
    assert provider.store_data["custom/token"] == "undecl-val"

    other_env_report = vault_push(app, api_ident, cwd=project)
    assert other_env_report.ok is False
    assert other_env_report.results[0].outcome is PushOutcome.OTHER_ENVIRONMENT
    assert (
        other_env_report.results[0].outcome.value == "declared for another environment"
    )
    assert other_env_report.results[0].declared_environments == ("prod",)
    assert other_env_report.results[0].outcome not in (
        PushOutcome.MISSING,
        PushOutcome.CONFLICT,
        PushOutcome.NO_DECLARATION,
    )
    assert "prod/api" not in provider.store_data


def test_readonly_provider_and_all_mode_env_isolation_and_no_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ro = _FakeReadOnlyProvider()
    rw = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        env="dev",
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-ro://read/only"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/sec"\n'
            ),
            "prod": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "tertiary_token"\n'
                'source = "fake-w://prod/tert"\n'
            ),
        },
        providers=[ro, rw],
    )
    vault = SecretsVault(vault_path_for_project(project))
    vault_put(
        app, VaultIdentity("group", "deploy", "api_token"), "ro-local", cwd=project
    )
    vault_put(
        app,
        VaultIdentity("group", "deploy", "secondary_token"),
        "rw-local",
        cwd=project,
    )
    vault_put(
        app,
        VaultIdentity("group", "deploy", "local_only"),
        "private-local",
        cwd=project,
    )
    # Seed non-active entries directly in prod and base
    vault.put(
        VaultIdentity("group", "deploy", "tertiary_token", "prod").encode(),
        "prod-val",
        encryption_key=_KEY,
        origin=VaultOrigin.DIRECT,
    )
    vault.put(
        VaultIdentity("group", "deploy", "api_token", "base").encode(),
        "base-val",
        encryption_key=_KEY,
        origin=VaultOrigin.DIRECT,
    )

    plan = vault_plan_push(app, all_entries=True, cwd=project)
    assert all(e.identity.environment == "dev" for e in plan.entries)
    states = {e.identity.field: e.state for e in plan.entries}
    assert states == {
        "api_token": PushState.NOT_WRITABLE,
        "secondary_token": PushState.NEW,
        "local_only": PushState.NO_DESTINATION,
    }

    report = vault_execute_push(app, plan, cwd=project)
    outcomes = {r.identity.field: r.outcome for r in report.results}
    assert outcomes == {
        "api_token": PushOutcome.NOT_WRITABLE,
        "secondary_token": PushOutcome.PUSHED,
        "local_only": PushOutcome.NO_DESTINATION,
    }
    assert rw.store_data == {"team/sec": "rw-local"}
    assert "prod/tert" not in rw.store_data


def _snapshot_vault(
    project: Path,
) -> tuple[list[Any], list[tuple[Any, ...]]]:
    vault = SecretsVault(vault_path_for_project(project))
    return vault.list_entries(), list(vault.audit_records())


def test_finding1_stale_new_plan_refuses_overwrite_after_remote_populated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "local-val", cwd=project)

    plan = vault_plan_push(app, ident, cwd=project)
    assert plan.entries[0].state is PushState.NEW
    before_entries, before_audit = _snapshot_vault(project)

    # Destination becomes populated after planning and before execution.
    provider.store_data["team/api"] = "someone-elses-val"
    report = vault_execute_push(app, plan, replace=False, cwd=project)

    assert report.ok is False
    assert report.aborted is True
    assert [r.outcome for r in report.results] == [PushOutcome.DIFFERS]
    assert provider.store_calls == []
    assert provider.store_data["team/api"] == "someone-elses-val"
    assert len(provider.current_calls) == 2
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == before_entries
    assert after_audit == before_audit


def test_finding1_stale_same_plan_withholds_adoption_when_remote_differs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": "local-val"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "local-val", cwd=project)

    plan = vault_plan_push(app, ident, cwd=project)
    assert plan.entries[0].state is PushState.SAME
    before_entries, before_audit = _snapshot_vault(project)

    # Remote changes after planning and before execution.
    provider.store_data["team/api"] = "changed-remote-val"
    report = vault_execute_push(app, plan, replace=False, cwd=project)

    assert report.ok is False
    assert report.aborted is True
    assert [r.outcome for r in report.results] == [PushOutcome.DIFFERS]
    assert report.results[0].adopted is False
    assert provider.store_calls == []
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == before_entries
    assert after_entries[0].origin is VaultOrigin.DIRECT
    assert after_audit == before_audit


def test_finding1_stale_batch_aborts_before_first_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/sec": "same-val"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/sec"\n'
            )
        },
        providers=[provider],
    )
    vault_put(
        app, VaultIdentity("group", "deploy", "api_token"), "new-val", cwd=project
    )
    vault_put(
        app,
        VaultIdentity("group", "deploy", "secondary_token"),
        "same-val",
        cwd=project,
    )

    plan = vault_plan_push(app, group="deploy", all_entries=True, cwd=project)
    assert plan.has_differs is False
    before_entries, before_audit = _snapshot_vault(project)

    # Second entry becomes differing before execution starts.
    provider.store_data["team/sec"] = "remote-moved"
    report = vault_execute_push(app, plan, replace=False, cwd=project)

    assert report.ok is False
    assert report.aborted is True
    assert provider.store_calls == []
    outcomes = {r.identity.field: r.outcome for r in report.results}
    assert outcomes == {
        "api_token": PushOutcome.SKIPPED,
        "secondary_token": PushOutcome.DIFFERS,
    }
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == before_entries
    assert after_audit == before_audit


def test_finding2_concurrent_local_put_during_store_is_preserved_not_adopted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "older-pushed-val", cwd=project)

    def _mutate_local(_ref: str, _val: str) -> None:
        vault_put(app, ident, "newer-local-val", replace=True, cwd=project)

    provider.on_store = _mutate_local
    report = vault_push(app, ident, cwd=project)

    assert provider.store_data["team/api"] == "older-pushed-val"
    assert report.ok is False
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.remote_outcome is PushOutcome.PUSHED
    assert res.local_conflict is True
    assert res.adopted is False
    assert res.synced_at is None

    vault = SecretsVault(vault_path_for_project(project))
    entry = vault.list_entries()[0]
    assert entry.origin is VaultOrigin.DIRECT
    assert entry.annotation is None
    assert entry.provider is None
    assert entry.synced_at is None
    assert "push" not in [r[3] for r in vault.audit_records()]
    assert vault.get(entry.key, encryption_key=_KEY) == "newer-local-val"


def test_finding2_concurrent_local_put_during_same_check_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": "same-val"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "same-val", cwd=project)

    plan = vault_plan_push(app, ident, cwd=project)
    assert plan.entries[0].state is PushState.SAME

    def _mutate_during_current(_ref: str) -> None:
        vault_put(app, ident, "newer-local-val", replace=True, cwd=project)

    provider.on_current = _mutate_during_current
    report = vault_execute_push(app, plan, cwd=project)

    assert provider.store_calls == []
    assert report.ok is False
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.remote_outcome is PushOutcome.UNCHANGED
    assert res.local_conflict is True
    assert res.adopted is False
    assert res.synced_at is None

    vault = SecretsVault(vault_path_for_project(project))
    entry = vault.list_entries()[0]
    assert entry.origin is VaultOrigin.DIRECT
    assert "push" not in [r[3] for r in vault.audit_records()]
    assert vault.get(entry.key, encryption_key=_KEY) == "newer-local-val"


@pytest.mark.parametrize(
    ("exc_cls", "expected_state", "expected_outcome"),
    [
        (RuntimeError, PushState.FAILED, PushOutcome.FAILED),
        (_RefusedWriteError, PushState.REFUSED, PushOutcome.REFUSED),
    ],
)
def test_finding3_readiness_exceptions_are_redacted_in_plan_and_execute(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    exc_cls: type[Exception],
    expected_state: PushState,
    expected_outcome: PushOutcome,
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    # Planning probe: readiness raises directly.
    provider.ready_error = exc_cls(f"plan-boom {_EXC_MARKER} {_SECRET_MARKER}")
    plan_failed = vault_plan_push(app, ident, cwd=project)
    assert plan_failed.entries[0].state is expected_state
    assert plan_failed.entries[0].error_type == exc_cls.__name__
    _assert_no_marker(plan_failed, _EXC_MARKER, _SECRET_MARKER)
    assert _EXC_MARKER not in caplog.text
    assert _SECRET_MARKER not in caplog.text

    # Execution probe: ready during planning, raises during execution.
    provider.ready_error = None
    plan_ok = vault_plan_push(app, ident, cwd=project)
    assert plan_ok.entries[0].state is PushState.NEW
    provider.ready_error = exc_cls(f"exec-boom {_EXC_MARKER} {_SECRET_MARKER}")
    report = vault_execute_push(app, plan_ok, cwd=project)
    assert report.ok is False
    assert report.results[0].outcome is expected_outcome
    assert report.results[0].error_type == exc_cls.__name__
    assert provider.store_calls == []
    _assert_no_marker(report, _EXC_MARKER, _SECRET_MARKER)
    assert _EXC_MARKER not in caplog.text
    assert _SECRET_MARKER not in caplog.text


def test_finding4_plan_and_differs_refusal_leave_vault_and_audit_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": "remote-other"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "local-val", cwd=project)
    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    with closing(sqlite3.connect(vault_path)) as conn:
        result = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    assert result[0] == 0

    # Baseline before any vault read: no -shm / -wal sidecars exist.
    before_dir = sorted(p.name for p in vault_dir.iterdir())
    assert before_dir == [vault_path.name]
    before_bytes = vault_path.read_bytes()

    # Pre-confirmation planning path consumed by CLI leaves directory & bytes untouched.
    plan = vault_plan_push(app, ident, cwd=project)
    assert plan.entries[0].state is PushState.DIFFERS
    assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
    assert vault_path.read_bytes() == before_bytes

    # Refused execution leaves directory, SQLite bytes, and remote untouched.
    report = vault_execute_push(app, plan, replace=False, cwd=project)
    assert report.ok is False
    assert [r.outcome for r in report.results] == [PushOutcome.DIFFERS]
    assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
    assert vault_path.read_bytes() == before_bytes
    assert provider.store_calls == []

    # Same contract inside a read-only 0555 vault directory for both differs and same.
    vault_dir.chmod(0o555)
    try:
        plan_ro_differs = vault_plan_push(app, ident, cwd=project)
        assert plan_ro_differs.entries[0].state is PushState.DIFFERS
        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert vault_path.read_bytes() == before_bytes

        report_ro = vault_execute_push(app, plan_ro_differs, replace=False, cwd=project)
        assert report_ro.ok is False
        assert [r.outcome for r in report_ro.results] == [PushOutcome.DIFFERS]
        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert vault_path.read_bytes() == before_bytes
        assert provider.store_calls == []

        provider.store_data["team/api"] = "local-val"
        plan_ro_same = vault_plan_push(app, ident, cwd=project)
        assert plan_ro_same.entries[0].state is PushState.SAME
        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert vault_path.read_bytes() == before_bytes
    finally:
        vault_dir.chmod(0o755)

    # Logical entries & audit history contain only the initial put.
    entries, audit = _snapshot_vault(project)
    assert len(entries) == 1
    assert [row[3] for row in audit] == ["put"]

    # Ordinary SecretsVault.get remains audited on the writing session.
    store = SecretsVault(vault_path)
    assert store.get(entries[0].key, encryption_key=_KEY) == "local-val"
    assert [row[3] for row in store.audit_records()] == ["put", "read"]


def test_finding4_plan_push_reads_committed_uncheckpointed_wal_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/api": "wal-updated"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "initial", cwd=project)
    vault_path = vault_path_for_project(project)

    reader = sqlite3.connect(vault_path)
    try:
        reader.execute("BEGIN DEFERRED")
        reader.execute("SELECT count(*) FROM secrets").fetchone()

        vault_put(app, ident, "wal-updated", replace=True, cwd=project)
        wal_path = vault_path.with_name(vault_path.name + "-wal")
        assert wal_path.exists()
        assert wal_path.stat().st_size > 0

        plan_same = vault_plan_push(app, ident, cwd=project)
        assert plan_same.entries[0].state is PushState.SAME

        provider.store_data["team/api"] = "initial"
        plan_differs = vault_plan_push(app, ident, cwd=project)
        assert plan_differs.entries[0].state is PushState.DIFFERS
        assert provider.store_calls == []
    finally:
        reader.close()


def test_finding4_interleaved_checkpoint_between_snapshot_copies_never_stores_stale_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "stale-val", cwd=project)
    plan = vault_plan_push(app, ident, cwd=project)
    assert plan.entries[0].state is PushState.NEW

    vault_path = vault_path_for_project(project)
    storage_key = VaultIdentity("group", "deploy", "api_token", "dev").encode()
    reader = sqlite3.connect(vault_path)
    wal_path = vault_path.with_name(vault_path.name + "-wal")
    real_copyfile = shutil.copyfile
    injected = 0
    captured_tmp_dirs: list[Path] = []
    try:
        reader.execute("BEGIN DEFERRED")
        reader.execute("SELECT count(*) FROM secrets").fetchone()
        vault_put(app, ident, "fresh-val", replace=True, cwd=project)
        assert wal_path.exists()
        assert wal_path.stat().st_size > 0

        def _copy_with_checkpoint(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal injected
            if Path(src) == vault_path:
                captured_tmp_dirs.append(Path(dst).parent)
            result = real_copyfile(src, dst, *args, **kwargs)
            if Path(src) == vault_path and injected == 0:
                injected += 1
                reader.close()
                with closing(sqlite3.connect(vault_path)) as conn:
                    cp = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                assert cp[0] == 0
                assert (
                    SecretsVault(vault_path).get(storage_key, encryption_key=_KEY)
                    == "fresh-val"
                )
            return result

        monkeypatch.setattr(shutil, "copyfile", _copy_with_checkpoint)
        report = vault_execute_push(app, plan, cwd=project)
    finally:
        reader.close()

    assert injected == 1
    assert len(captured_tmp_dirs) == 1
    assert all(not d.exists() for d in captured_tmp_dirs)
    assert ("team/api", "stale-val") not in provider.store_calls
    assert provider.store_calls == [("team/api", "fresh-val")]
    assert provider.store_data == {"team/api": "fresh-val"}
    assert report.ok is True
    assert report.results[0].outcome is PushOutcome.PUSHED
    assert report.results[0].adopted is True
    entry = SecretsVault(vault_path).list_entries()[0]
    assert entry.origin is VaultOrigin.PROVIDER
    assert SecretsVault(vault_path).get(storage_key, encryption_key=_KEY) == "fresh-val"


def test_finding4_persistent_snapshot_inconsistency_refuses_before_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/api"\n'
            )
        },
        providers=[provider],
    )
    ident = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, ident, "stale-val", cwd=project)
    plan = vault_plan_push(app, ident, cwd=project)
    assert plan.entries[0].state is PushState.NEW

    vault_path = vault_path_for_project(project)
    storage_key = VaultIdentity("group", "deploy", "api_token", "dev").encode()
    holders: list[sqlite3.Connection] = [sqlite3.connect(vault_path)]
    wal_path = vault_path.with_name(vault_path.name + "-wal")
    real_copyfile = shutil.copyfile
    attempts = 0
    try:
        holders[0].execute("BEGIN DEFERRED")
        holders[0].execute("SELECT count(*) FROM secrets").fetchone()
        vault_put(app, ident, "fresh-val", replace=True, cwd=project)
        assert wal_path.exists()
        assert wal_path.stat().st_size > 0

        def _always_churn(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal attempts
            result = real_copyfile(src, dst, *args, **kwargs)
            if Path(src) == vault_path:
                attempts += 1
                for conn in holders:
                    conn.close()
                holders.clear()
                with closing(sqlite3.connect(vault_path)) as conn:
                    cp = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                assert cp[0] == 0
                new_holder = sqlite3.connect(vault_path)
                new_holder.execute("BEGIN DEFERRED")
                new_holder.execute("SELECT count(*) FROM secrets").fetchone()
                holders.append(new_holder)
                assert (
                    SecretsVault(vault_path).get(storage_key, encryption_key=_KEY)
                    == "fresh-val"
                )
                assert wal_path.exists()
                assert wal_path.stat().st_size > 0
            return result

        monkeypatch.setattr(shutil, "copyfile", _always_churn)
        report = vault_execute_push(app, plan, cwd=project)
    finally:
        for conn in holders:
            conn.close()

    assert attempts == 5
    assert report.ok is False
    assert report.aborted is True
    assert len(report.results) == 1
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.local_conflict is True
    assert res.remote_outcome is None
    assert res.error_type == "VaultConcurrentModificationError"
    assert provider.store_calls == []
    assert provider.store_data == {}

    store = SecretsVault(vault_path)
    entry = store.list_entries()[0]
    assert entry.origin is VaultOrigin.DIRECT
    assert "push" not in [row[3] for row in store.audit_records()]
    assert store.get(storage_key, encryption_key=_KEY) == "fresh-val"


@pytest.mark.parametrize("replace", [False, True])
def test_finding4_planning_time_snapshot_exhaustion_aborts_batch_without_sibling_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/a"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/b"\n'
            )
        },
        providers=[provider],
    )
    api_ident = VaultIdentity("group", "deploy", "api_token")
    sec_ident = VaultIdentity("group", "deploy", "secondary_token")
    vault_put(app, api_ident, "val-a-old", cwd=project)
    vault_put(app, sec_ident, "val-b", cwd=project)

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    api_key = VaultIdentity("group", "deploy", "api_token", "dev").encode()
    sec_key = VaultIdentity("group", "deploy", "secondary_token", "dev").encode()
    wal_path = vault_path.with_name(vault_path.name + "-wal")
    real_copyfile = shutil.copyfile
    holders: list[sqlite3.Connection] = [sqlite3.connect(vault_path)]
    captured_tmp_dirs: list[Path] = []
    churn_armed = False
    attempts = 0
    try:
        holders[0].execute("BEGIN DEFERRED")
        holders[0].execute("SELECT count(*) FROM secrets").fetchone()
        vault_put(app, api_ident, "val-a-fresh", replace=True, cwd=project)
        assert wal_path.exists()
        assert wal_path.stat().st_size > 0

        def _arm_once() -> None:
            nonlocal churn_armed
            if attempts == 0:
                churn_armed = True

        def _churn_first_entry(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal attempts, churn_armed
            if Path(src) == vault_path:
                captured_tmp_dirs.append(Path(dst).parent)
            result = real_copyfile(src, dst, *args, **kwargs)
            if churn_armed and Path(src) == vault_path and attempts < 5:
                attempts += 1
                for conn in holders:
                    conn.close()
                holders.clear()
                with closing(sqlite3.connect(vault_path)) as conn:
                    cp = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                assert cp[0] == 0
                new_holder = sqlite3.connect(vault_path)
                new_holder.execute("BEGIN DEFERRED")
                new_holder.execute("SELECT count(*) FROM secrets").fetchone()
                holders.append(new_holder)
                assert (
                    SecretsVault(vault_path).get(api_key, encryption_key=_KEY)
                    == "val-a-fresh"
                )
                assert wal_path.exists()
                assert wal_path.stat().st_size > 0
                if attempts == 5:
                    churn_armed = False
            return result

        provider.on_ready = _arm_once
        monkeypatch.setattr(shutil, "copyfile", _churn_first_entry)
        plan = vault_plan_push(app, all_entries=True, cwd=project)
        provider.on_ready = None
        churn_armed = False

        assert attempts == 5
        assert all(not d.exists() for d in captured_tmp_dirs)
        by_field = {entry.identity.field: entry for entry in plan.entries}
        assert by_field["api_token"].state is PushState.CONFLICT
        assert by_field["api_token"].local_conflict is True
        assert by_field["api_token"].error_type == "VaultConcurrentModificationError"
        assert by_field["secondary_token"].state is PushState.NEW

        before_dir = sorted(p.name for p in vault_dir.iterdir())
        before_files = {p.name: p.read_bytes() for p in vault_dir.iterdir()}
        before_entries, before_audit = _snapshot_vault(project)

        report = vault_execute_push(app, plan, replace=replace, cwd=project)

        assert report.ok is False
        assert report.aborted is True
        results = {res.identity.field: res for res in report.results}
        assert results["api_token"].outcome is PushOutcome.CONFLICT
        assert results["api_token"].local_conflict is True
        assert results["api_token"].remote_outcome is None
        assert results["api_token"].error_type == "VaultConcurrentModificationError"
        assert results["secondary_token"].outcome is PushOutcome.SKIPPED
        assert provider.store_calls == []
        assert provider.store_data == {}

        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert {p.name: p.read_bytes() for p in vault_dir.iterdir()} == before_files
        after_entries, after_audit = _snapshot_vault(project)
        assert after_entries == before_entries
        assert after_audit == before_audit
        assert "push" not in [row[3] for row in after_audit]
        assert all(entry.origin is VaultOrigin.DIRECT for entry in after_entries)
    finally:
        for conn in holders:
            conn.close()

    store = SecretsVault(vault_path)
    assert store.get(api_key, encryption_key=_KEY) == "val-a-fresh"
    assert store.get(sec_key, encryption_key=_KEY) == "val-b"


def test_finding4_planning_on_absent_database_creates_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        env="dev",
        configs={
            "prod": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://prod/api"\n'
            )
        },
        providers=[provider],
    )
    vault_path = vault_path_for_project(project)
    assert not vault_path.exists()

    all_plan = vault_plan_push(app, all_entries=True, cwd=project)
    assert all_plan.entries == ()
    assert not vault_path.exists()

    other_plan = vault_plan_push(
        app, VaultIdentity("group", "deploy", "api_token"), cwd=project
    )
    assert other_plan.entries[0].state is PushState.OTHER_ENVIRONMENT
    assert not vault_path.exists()
    assert provider.current_calls == []
    assert provider.store_calls == []


@pytest.mark.parametrize(
    ("target_ident", "prod_config"),
    [
        (
            VaultIdentity("group", "deploy", "api_token"),
            (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://prod/api"\n'
            ),
        ),
        (
            VaultIdentity("group", "custom.service", "token"),
            (
                '[[vault_secret]]\ngroup = "custom.service"\nfield = "token"\n'
                'source = "fake-w://prod/custom"\nundeclared = true\n'
            ),
        ),
    ],
    ids=["declared_prod_only", "undeclared_prod_only"],
)
def test_finding5_prod_only_target_reports_other_environment_without_dev_row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target_ident: VaultIdentity,
    prod_config: str,
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        env="dev",
        configs={"prod": prod_config},
        providers=[provider],
    )
    # Seed entry ONLY in prod — no active dev row exists.
    vault = SecretsVault(vault_path_for_project(project))
    prod_key = VaultIdentity(
        target_ident.scope, target_ident.target, target_ident.field, "prod"
    ).encode()
    vault.put(
        prod_key,
        "prod-secret",
        encryption_key=_KEY,
        origin=VaultOrigin.DIRECT,
    )
    before_entries, before_audit = _snapshot_vault(project)

    plan = vault_plan_push(app, target_ident, cwd=project)
    assert plan.entries[0].state is PushState.OTHER_ENVIRONMENT
    assert plan.entries[0].origin is None
    assert plan.entries[0].declared_environments == ("prod",)

    report = vault_execute_push(app, plan, cwd=project)
    assert report.ok is False
    assert report.results[0].outcome is PushOutcome.OTHER_ENVIRONMENT
    assert report.results[0].outcome.value == "declared for another environment"
    assert report.results[0].declared_environments == ("prod",)
    assert provider.current_calls == []
    assert provider.store_calls == []
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == before_entries
    assert after_audit == before_audit


@pytest.mark.parametrize("replace", [False, True])
def test_finding1_duplicate_destination_with_different_values_aborts_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/shared"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/shared"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "tertiary_token"\n'
                'source = "fake-w://team/other"\n'
            )
        },
        providers=[provider],
    )
    vault_put(
        app, VaultIdentity("group", "deploy", "api_token"), "val-one", cwd=project
    )
    vault_put(
        app, VaultIdentity("group", "deploy", "secondary_token"), "val-two", cwd=project
    )
    vault_put(
        app,
        VaultIdentity("group", "deploy", "tertiary_token"),
        "val-three",
        cwd=project,
    )
    vault_path = vault_path_for_project(project)
    before_bytes = vault_path.read_bytes()
    before_entries, before_audit = _snapshot_vault(project)

    plan = vault_plan_push(app, group="deploy", all_entries=True, cwd=project)
    states = {entry.identity.field: entry.state for entry in plan.entries}
    assert states == {
        "api_token": PushState.CONFLICT,
        "secondary_token": PushState.CONFLICT,
        "tertiary_token": PushState.NEW,
    }
    assert vault_path.read_bytes() == before_bytes

    report = vault_execute_push(app, plan, replace=replace, cwd=project)
    assert report.ok is False
    assert report.aborted is True
    outcomes = {result.identity.field: result.outcome for result in report.results}
    assert outcomes == {
        "api_token": PushOutcome.CONFLICT,
        "secondary_token": PushOutcome.CONFLICT,
        "tertiary_token": PushOutcome.SKIPPED,
    }
    assert provider.store_calls == []
    assert provider.store_data == {}
    assert vault_path.read_bytes() == before_bytes
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == before_entries
    assert after_audit == before_audit
    assert all(entry.origin is VaultOrigin.DIRECT for entry in after_entries)


def test_finding1_duplicate_destination_diverging_after_plan_aborts_before_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/shared"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/shared"\n'
            )
        },
        providers=[provider],
    )
    first_ident = VaultIdentity("group", "deploy", "api_token")
    second_ident = VaultIdentity("group", "deploy", "secondary_token")
    vault_put(app, first_ident, "same-val", cwd=project)
    vault_put(app, second_ident, "same-val", cwd=project)

    plan = vault_plan_push(app, group="deploy", all_entries=True, cwd=project)
    assert [entry.state for entry in plan.entries] == [PushState.NEW, PushState.NEW]

    # Diverge locally after planning and before execution.
    vault_put(app, second_ident, "diverged-val", replace=True, cwd=project)
    vault_path = vault_path_for_project(project)
    before_bytes = vault_path.read_bytes()
    before_entries, before_audit = _snapshot_vault(project)

    report = vault_execute_push(app, plan, replace=False, cwd=project)
    assert report.ok is False
    assert report.aborted is True
    assert [result.outcome for result in report.results] == [
        PushOutcome.CONFLICT,
        PushOutcome.CONFLICT,
    ]
    assert provider.store_calls == []
    assert provider.store_data == {}
    assert vault_path.read_bytes() == before_bytes
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == before_entries
    assert after_audit == before_audit
    assert all(entry.origin is VaultOrigin.DIRECT for entry in after_entries)


def test_finding1_duplicate_destination_with_identical_values_writes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/shared"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/shared"\n'
            )
        },
        providers=[provider],
    )
    vault_put(
        app, VaultIdentity("group", "deploy", "api_token"), "identical", cwd=project
    )
    vault_put(
        app,
        VaultIdentity("group", "deploy", "secondary_token"),
        "identical",
        cwd=project,
    )

    report = vault_push(
        app, group="deploy", all_entries=True, replace=False, cwd=project
    )
    assert report.ok is True
    assert report.aborted is False
    assert provider.store_calls == [("team/shared", "identical")]
    assert provider.store_data == {"team/shared": "identical"}
    outcomes = {result.identity.field: result.outcome for result in report.results}
    assert outcomes == {
        "api_token": PushOutcome.PUSHED,
        "secondary_token": PushOutcome.UNCHANGED,
    }
    entries = SecretsVault(vault_path_for_project(project)).list_entries()
    assert all(entry.origin is VaultOrigin.PROVIDER for entry in entries)


@pytest.mark.parametrize("replace", [False, True])
@pytest.mark.parametrize("read_only_dir", [False, True])
def test_cycle6_single_entry_stale_confirmation_preserves_file_bytes_and_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    replace: bool,
    read_only_dir: bool,
) -> None:
    provider = _FakeWritableProvider(initial={"team/a": "old-a", "team/b": "old-b"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/a"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/b"\n'
            )
        },
        providers=[provider],
    )
    alpha = VaultIdentity("group", "deploy", "api_token")
    beta = VaultIdentity("group", "deploy", "secondary_token")
    vault_put(app, alpha, "old-a", cwd=project)
    vault_put(app, beta, "old-b", cwd=project)

    plan = vault_plan_push(app, alpha, cwd=project)
    assert plan.entries[0].state is PushState.SAME

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    baseline: dict[str, Any] = {}

    def _mutate_and_snapshot(_ref: str) -> None:
        vault_put(app, alpha, "concurrent-alpha", replace=True, cwd=project)
        baseline["dir"] = sorted(p.name for p in vault_dir.iterdir())
        baseline["bytes"] = vault_path.read_bytes()
        baseline["entries"], baseline["audit"] = _snapshot_vault(project)
        if read_only_dir:
            vault_dir.chmod(0o555)

    provider.on_current = _mutate_and_snapshot
    try:
        report = vault_execute_push(app, plan, replace=replace, cwd=project)
        assert baseline["dir"] == ["vault.db"]
        assert sorted(p.name for p in vault_dir.iterdir()) == baseline["dir"]
        assert vault_path.read_bytes() == baseline["bytes"]
        after_entries, after_audit = _snapshot_vault(project)
        assert after_entries == baseline["entries"]
        assert after_audit == baseline["audit"]
    finally:
        if read_only_dir:
            vault_dir.chmod(0o755)

    assert provider.store_calls == []
    assert report.ok is False
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.local_conflict is True
    assert res.remote_outcome is PushOutcome.UNCHANGED
    assert res.adopted is False
    assert res.synced_at is None

    store = SecretsVault(vault_path)
    alpha_key = VaultIdentity("group", "deploy", "api_token", "dev").encode()
    beta_key = VaultIdentity("group", "deploy", "secondary_token", "dev").encode()
    by_key = {entry.key: entry for entry in store.list_entries()}
    assert by_key[alpha_key].origin is VaultOrigin.DIRECT
    assert store.get(alpha_key, encryption_key=_KEY) == "concurrent-alpha"
    assert store.get(beta_key, encryption_key=_KEY) == "old-b"


def test_cycle6_vault_push_seam_stale_confirmation_preserves_file_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider(initial={"team/a": "old-a"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/a"\n'
            )
        },
        providers=[provider],
    )
    alpha = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, alpha, "old-a", cwd=project)

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    baseline: dict[str, Any] = {}
    calls = 0

    def _mutate_and_snapshot(_ref: str) -> None:
        nonlocal calls
        calls += 1
        # vault_push calls current() once during planning and once during
        # execution; mutate during execution right before confirmation.
        if calls < 2:
            return
        vault_put(app, alpha, "concurrent-alpha", replace=True, cwd=project)
        baseline["dir"] = sorted(p.name for p in vault_dir.iterdir())
        baseline["bytes"] = vault_path.read_bytes()
        baseline["entries"], baseline["audit"] = _snapshot_vault(project)

    provider.on_current = _mutate_and_snapshot
    report = vault_push(app, alpha, cwd=project)

    assert baseline["dir"] == ["vault.db"]
    assert sorted(p.name for p in vault_dir.iterdir()) == baseline["dir"]
    assert vault_path.read_bytes() == baseline["bytes"]
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == baseline["entries"]
    assert after_audit == baseline["audit"]
    assert provider.store_calls == []
    assert report.ok is False
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.local_conflict is True
    assert res.remote_outcome is PushOutcome.UNCHANGED
    assert res.adopted is False


@pytest.mark.parametrize("replace", [False, True])
def test_cycle6_batch_stale_confirmation_preserves_file_bytes_and_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool
) -> None:
    provider = _FakeWritableProvider(initial={"team/a": "old-a", "team/b": "old-b"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/a"\n'
                '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
                'source = "fake-w://team/b"\n'
            )
        },
        providers=[provider],
    )
    alpha = VaultIdentity("group", "deploy", "api_token")
    beta = VaultIdentity("group", "deploy", "secondary_token")
    vault_put(app, alpha, "old-a", cwd=project)
    vault_put(app, beta, "old-b", cwd=project)

    plan = vault_plan_push(app, group="deploy", all_entries=True, cwd=project)
    assert [entry.state for entry in plan.entries] == [PushState.SAME, PushState.SAME]

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    baseline: dict[str, Any] = {}

    def _mutate_and_snapshot(ref: str) -> None:
        if ref == "team/a":
            vault_put(app, alpha, "concurrent-alpha", replace=True, cwd=project)
        elif ref == "team/b":
            vault_put(app, beta, "concurrent-beta", replace=True, cwd=project)
            baseline["dir"] = sorted(p.name for p in vault_dir.iterdir())
            baseline["bytes"] = vault_path.read_bytes()
            baseline["entries"], baseline["audit"] = _snapshot_vault(project)

    provider.on_current = _mutate_and_snapshot
    report = vault_execute_push(app, plan, replace=replace, cwd=project)

    assert baseline["dir"] == ["vault.db"]
    assert sorted(p.name for p in vault_dir.iterdir()) == baseline["dir"]
    assert vault_path.read_bytes() == baseline["bytes"]
    after_entries, after_audit = _snapshot_vault(project)
    assert after_entries == baseline["entries"]
    assert after_audit == baseline["audit"]
    assert provider.store_calls == []
    assert report.ok is False
    for res in report.results:
        assert res.outcome is PushOutcome.CONFLICT
        assert res.local_conflict is True
        assert res.remote_outcome is PushOutcome.UNCHANGED
        assert res.adopted is False
        assert res.synced_at is None

    store = SecretsVault(vault_path)
    alpha_key = VaultIdentity("group", "deploy", "api_token", "dev").encode()
    beta_key = VaultIdentity("group", "deploy", "secondary_token", "dev").encode()
    assert store.get(alpha_key, encryption_key=_KEY) == "concurrent-alpha"
    assert store.get(beta_key, encryption_key=_KEY) == "concurrent-beta"


@pytest.mark.parametrize("replace", [False, True])
def test_cycle6_db_cleared_during_confirmation_does_not_recreate_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool
) -> None:
    provider = _FakeWritableProvider(initial={"team/a": "old-a"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/a"\n'
            )
        },
        providers=[provider],
    )
    alpha = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, alpha, "old-a", cwd=project)

    plan = vault_plan_push(app, alpha, cwd=project)
    assert plan.entries[0].state is PushState.SAME

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent

    def _clear_db(_ref: str) -> None:
        for item in list(vault_dir.iterdir()):
            item.unlink()
        assert not vault_path.exists()

    provider.on_current = _clear_db
    report = vault_execute_push(app, plan, replace=replace, cwd=project)

    assert provider.store_calls == []
    assert not vault_path.exists()
    assert sorted(p.name for p in vault_dir.iterdir()) == []
    assert report.ok is False
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.local_conflict is True
    assert res.remote_outcome is PushOutcome.UNCHANGED
    assert res.adopted is False


@pytest.mark.parametrize("replace", [False, True])
def test_cycle7_db_removed_after_preflight_before_confirmation_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool
) -> None:
    provider = _FakeWritableProvider(initial={"team/a": "old-a"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/a"\n'
            )
        },
        providers=[provider],
    )
    alpha = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, alpha, "old-a", cwd=project)

    plan = vault_plan_push(app, alpha, cwd=project)
    assert plan.entries[0].state is PushState.SAME

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    real_connect = sqlite3.connect
    triggered = False

    def _remove_on_rw_open(target: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal triggered
        if not triggered and isinstance(target, str) and "?mode=rw" in target:
            triggered = True
            for item in list(vault_dir.iterdir()):
                item.unlink()
            assert not vault_path.exists()
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", _remove_on_rw_open)
    report = vault_execute_push(app, plan, replace=replace, cwd=project)

    assert triggered is True
    assert provider.store_calls == []
    assert not vault_path.exists()
    assert sorted(p.name for p in vault_dir.iterdir()) == []
    assert report.ok is False
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.local_conflict is True
    assert res.remote_outcome is PushOutcome.UNCHANGED
    assert res.adopted is False


@pytest.mark.parametrize("replace", [False, True])
def test_cycle7_empty_replacement_after_preflight_before_confirmation_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool
) -> None:
    provider = _FakeWritableProvider(initial={"team/a": "old-a"})
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
                'source = "fake-w://team/a"\n'
            )
        },
        providers=[provider],
    )
    alpha = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, alpha, "old-a", cwd=project)

    plan = vault_plan_push(app, alpha, cwd=project)
    assert plan.entries[0].state is PushState.SAME

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    real_connect = sqlite3.connect
    triggered = False

    def _replace_empty_on_rw_open(target: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal triggered
        if not triggered and isinstance(target, str) and "?mode=rw" in target:
            triggered = True
            for item in list(vault_dir.iterdir()):
                item.unlink()
            vault_path.write_bytes(b"")
            assert vault_path.stat().st_size == 0
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", _replace_empty_on_rw_open)
    report = vault_execute_push(app, plan, replace=replace, cwd=project)

    assert triggered is True
    assert provider.store_calls == []
    assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
    assert vault_path.read_bytes() == b""
    assert report.ok is False
    res = report.results[0]
    assert res.outcome is PushOutcome.CONFLICT
    assert res.local_conflict is True
    assert res.remote_outcome is PushOutcome.UNCHANGED
    assert res.adopted is False


@pytest.mark.parametrize("replace", [False, True])
@pytest.mark.parametrize("batch", [False, True])
def test_cycle8_legacy_v1_replacement_after_preflight_before_confirmation_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    replace: bool,
    batch: bool,
) -> None:
    initial = {"team/a": "old-a", "team/b": "old-b"} if batch else {"team/a": "old-a"}
    cfg = (
        '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
        'source = "fake-w://team/a"\n'
        '[[vault_secret]]\ngroup = "deploy"\nfield = "secondary_token"\n'
        'source = "fake-w://team/b"\n'
        if batch
        else '[[vault_secret]]\ngroup = "deploy"\nfield = "api_token"\n'
        'source = "fake-w://team/a"\n'
    )
    provider = _FakeWritableProvider(initial=initial)
    project, app = _build_project(
        tmp_path,
        monkeypatch,
        configs={"dev": cfg},
        providers=[provider],
    )
    alpha = VaultIdentity("group", "deploy", "api_token")
    vault_put(app, alpha, "old-a", cwd=project)
    if batch:
        beta = VaultIdentity("group", "deploy", "secondary_token")
        vault_put(app, beta, "old-b", cwd=project)
        plan = vault_plan_push(app, group="deploy", all_entries=True, cwd=project)
        assert [entry.state for entry in plan.entries] == [
            PushState.SAME,
            PushState.SAME,
        ]
    else:
        plan = vault_plan_push(app, alpha, cwd=project)
        assert plan.entries[0].state is PushState.SAME

    legacy_path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(legacy_path)) as legacy_conn:
        legacy_conn.execute("CREATE TABLE secrets (key TEXT PRIMARY KEY)")
        legacy_conn.execute("PRAGMA user_version = 1")
        legacy_conn.commit()
    legacy_bytes = legacy_path.read_bytes()

    vault_path = vault_path_for_project(project)
    vault_dir = vault_path.parent
    real_connect = sqlite3.connect
    triggered = False

    def _replace_legacy_on_rw_open(target: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal triggered
        if not triggered and isinstance(target, str) and "?mode=rw" in target:
            triggered = True
            for item in list(vault_dir.iterdir()):
                item.unlink()
            vault_path.write_bytes(legacy_bytes)
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", _replace_legacy_on_rw_open)
    report = vault_execute_push(app, plan, replace=replace, cwd=project)

    assert triggered is True
    assert provider.store_calls == []
    assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
    assert vault_path.read_bytes() == legacy_bytes
    assert report.ok is False
    assert len(report.results) == (2 if batch else 1)
    for res in report.results:
        assert (
            res.outcome,
            res.local_conflict,
            res.remote_outcome,
            res.adopted,
            res.error_type,
        ) == (PushOutcome.CONFLICT, True, PushOutcome.UNCHANGED, False, None)
