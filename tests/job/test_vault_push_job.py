"""Wave 4 T4.2 gate tests: ``Vault.push`` and ``vault_publish_destinations``."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from functualize._app.vault_reader import LocalVaultReaderFactory
from functualize._config.registry import ProviderRegistry
from functualize._config.vault import (
    KEY_BYTES,
    SecretsVault,
    VaultDecryptionError,
    VaultOrigin,
    VaultOriginConflictError,
)
from functualize._config.vault_paths import vault_path_for_project
from functualize._types.protocols import Vault, VaultPushResult
from functualize.app import FunctualizeApp, JobSources
from functualize.app.core import request_for
from functualize.app.presets import remote_first
from functualize.app.utils import vault_sync
from functualize.app.vault import (
    PushOutcome,
    VaultIdentity,
    VaultPushError,
    vault_publish_destinations,
    vault_put,
)
from functualize.job import Vault as PublicVault  # noqa: TC001
from functualize.types import RunStatus

_KEY = b"\x44" * KEY_BYTES
_ALT_KEY = b"\x99" * KEY_BYTES
_MARKER = "JOB-PUSH-SECRET-MARKER-882244"  # gitleaks:allow

_JOBS = """
from pydantic import BaseModel

from functualize.job import GroupOptions, Vault, VaultPushError
from functualize.job.decorators import job
from functualize.types import Secret


class ServiceOptions(GroupOptions, group="service"):
    token: Secret[str] = ""


class JobConfig(BaseModel):
    token: Secret[str] = ""


class NestedOptions(GroupOptions, group="service.api"):
    token: Secret[str] = ""


class SiblingOptions(GroupOptions, group="service2"):
    token: Secret[str] = ""


@job(group="service")
def publish_secret(vault: Vault, options: ServiceOptions, config: JobConfig) -> str:
    res = vault.push("service", "token", Secret("placeholder"))
    return f"{res.outcome}:{res.destination}:{res.adopted}"


@job(group="service")
def publish_dynamic(
    vault: Vault,
    options: ServiceOptions,
    value: str,
    group: str = "service",
    field: str = "token",
    replace: bool = False,
) -> str:
    res = vault.push(group, field, value, replace=replace)
    return f"{res.outcome}:{res.destination}:{res.adopted}"


@job(group="service")
def publish_capability_only(
    vault: Vault,
    value: str,
    group: str = "service",
    field: str = "token",
    replace: bool = False,
) -> str:
    res = vault.push(group, field, value, replace=replace)
    return f"{res.outcome}:{res.destination}:{res.adopted}"


@job(group="service")
def publish_and_read(vault: Vault, options: ServiceOptions, value: str) -> str:
    res = vault.push("service", "token", Secret(value))
    got = vault.read("service", "token")
    return f"{res.outcome}:{got.get_secret_value()}"


@job(group="service")
def read_only_job(vault: Vault, options: ServiceOptions) -> str:
    return vault.read("service", "token").get_secret_value()


@job(group="service.api")
def bind_nested(options: NestedOptions) -> None:
    pass


@job(group="service2")
def bind_sibling(options: SiblingOptions) -> None:
    pass
"""


class _RefusedError(RuntimeError):
    vault_write_outcome = "refused"


class _ConflictError(RuntimeError):
    vault_write_outcome = "conflict"


class _MissingError(RuntimeError):
    vault_write_outcome = "missing"


class _FakeWritableProvider:
    def __init__(
        self,
        initial: dict[str, str] | None = None,
        *,
        store_error: Exception | None = None,
        on_store: Callable[[str, str], None] | None = None,
    ) -> None:
        self.data: dict[str, str] = dict(initial or {})
        self.store_error = store_error
        self.on_store = on_store
        self.current_calls: list[str] = []
        self.store_calls: list[tuple[str, str]] = []
        self.create_calls: list[tuple[str, str]] = []

    def identifier(self) -> str:
        return "fake-w"

    def is_ready(self) -> bool:
        return True

    def fetch(self, reference: str) -> str:
        if reference not in self.data:
            raise _MissingError("missing")
        return self.data[reference]

    def current(self, reference: str) -> str | None:
        self.current_calls.append(reference)
        return self.data.get(reference)

    def store(self, reference: str, value: str) -> None:
        self.store_calls.append((reference, value))
        if self.on_store is not None:
            self.on_store(reference, value)
        if self.store_error is not None:
            raise self.store_error
        self.data[reference] = value

    def create(self, reference: str, value: str) -> str:
        self.create_calls.append((reference, value))
        raise AssertionError("Vault.push in a job must never call create()")


def _build_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    env: str = "dev",
    configs: dict[str, str],
    provider: _FakeWritableProvider,
) -> tuple[Path, FunctualizeApp]:
    project = tmp_path / "proj"
    (project / ".functualize").mkdir(parents=True)
    (project / "jobs").mkdir(parents=True)
    (project / "jobs" / "svc.py").write_text(_JOBS, encoding="utf-8")
    for slot, content in configs.items():
        (project / f"config.{slot}.toml").write_text(content, encoding="utf-8")

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY.hex())
    monkeypatch.setenv("FUNCTUALIZE_ENV", env)
    monkeypatch.chdir(project)

    def _discover(registry: ProviderRegistry) -> None:
        registry.register_remote_provider(provider)

    monkeypatch.setattr(ProviderRegistry, "_discover_remote_entry_points", _discover)

    app = FunctualizeApp(
        name="vault-push-job",
        job_sources=JobSources(directories=[str(project / "jobs")], lazy=False),
        config_sources=remote_first(),
    )
    return project, app


def test_vault_reader_does_not_import_public_app() -> None:
    path = Path(__file__).resolve().parents[2] / "src/functualize/_app/vault_reader.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            assert not node.module.startswith("functualize.app")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("functualize.app")


def test_reader_satisfies_vault_protocol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    _project, app = _build_app(tmp_path, monkeypatch, configs={}, provider=provider)
    reader = LocalVaultReaderFactory(app).open()
    assert isinstance(reader, Vault)


def test_job_push_refuses_without_declaration_and_never_creates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    _project, app = _build_app(tmp_path, monkeypatch, configs={}, provider=provider)
    result = app.execute(
        request_for("service.publish_dynamic", value=_MARKER, group="service")
    )
    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, VaultPushError)
    assert result.exception.outcome is PushOutcome.NO_DECLARATION
    assert _MARKER not in str(result.exception)
    assert provider.store_calls == []
    assert provider.create_calls == []


def test_job_push_refuses_other_environment_and_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    _project, app = _build_app(
        tmp_path,
        monkeypatch,
        env="dev",
        configs={
            "prod": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://prod/tok"\n'
            ),
            "dev": (
                '[[vault_secret]]\ngroup = "service.api"\nfield = "token"\n'
                'source = "fake-w://a | fake-w://b"\n'
            ),
        },
        provider=provider,
    )
    other = app.execute(
        request_for("service.publish_dynamic", value=_MARKER, group="service")
    )
    assert other.status is RunStatus.FAILURE
    assert isinstance(other.exception, VaultPushError)
    assert other.exception.outcome is PushOutcome.OTHER_ENVIRONMENT
    assert other.exception.declared_environments == ("prod",)

    chain = app.execute(
        request_for("service.publish_dynamic", value=_MARKER, group="service.api")
    )
    assert chain.status is RunStatus.FAILURE
    assert isinstance(chain.exception, VaultPushError)
    assert chain.exception.outcome is PushOutcome.CHAIN
    assert provider.store_calls == []
    assert provider.create_calls == []


def test_job_push_round_trip_adopt_sync_and_origin_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )
    ident = VaultIdentity("group", "service", "token")
    vault_put(app, ident, _MARKER, cwd=project)

    result = app.execute(request_for("service.publish_and_read", value=_MARKER))
    assert result.status is RunStatus.SUCCESS
    assert result.return_value == f"pushed:{_MARKER}"
    assert provider.store_calls == [("team/service-token", _MARKER)]

    store = SecretsVault(vault_path_for_project(project))
    [entry] = store.list_entries()
    assert entry.origin is VaultOrigin.PROVIDER
    assert entry.provider == "fake-w"
    assert entry.annotation == "fake-w://team/service-token"
    assert any(row[3] == "push" for row in store.audit_records())

    # Subsequent vault_sync works cleanly now that the entry is PROVIDER.
    sync_report = vault_sync(app)
    assert sync_report.ok is True

    # Ordinary put still refuses origin change.
    with pytest.raises(VaultOriginConflictError):
        vault_put(app, ident, "other", replace=True, cwd=project)


def test_job_push_differs_replace_unchanged_and_typed_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    provider = _FakeWritableProvider(initial={"team/service-token": "old-remote"})
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )

    # AC-5: differs without replace=True
    differs = app.execute(
        request_for("service.publish_dynamic", value=_MARKER, replace=False)
    )
    assert differs.status is RunStatus.FAILURE
    assert isinstance(differs.exception, VaultPushError)
    assert differs.exception.outcome is PushOutcome.DIFFERS
    assert provider.store_calls == []
    assert not vault_path_for_project(project).exists()

    # AC-6: replace=True overwrites
    replaced = app.execute(
        request_for("service.publish_dynamic", value=_MARKER, replace=True)
    )
    assert replaced.status is RunStatus.SUCCESS
    assert replaced.return_value == "replaced:fake-w://team/service-token:False"
    assert provider.data["team/service-token"] == _MARKER

    # AC-7: unchanged performs zero writes
    before_stores = len(provider.store_calls)
    unchanged = app.execute(request_for("service.publish_dynamic", value=_MARKER))
    assert unchanged.status is RunStatus.SUCCESS
    assert unchanged.return_value == "unchanged:fake-w://team/service-token:False"
    assert len(provider.store_calls) == before_stores

    # AC-8/9/10 + AC-14 redaction
    for err, expected in (
        (_RefusedError(_MARKER), PushOutcome.REFUSED),
        (_ConflictError(_MARKER), PushOutcome.CONFLICT),
        (_MissingError(_MARKER), PushOutcome.MISSING),
    ):
        provider.store_error = err
        failed = app.execute(
            request_for("service.publish_dynamic", value=f"new-{_MARKER}", replace=True)
        )
        assert failed.status is RunStatus.FAILURE
        assert isinstance(failed.exception, VaultPushError)
        assert failed.exception.outcome is expected
        assert _MARKER not in str(failed.exception)
    assert _MARKER not in caplog.text


def test_vault_publish_destinations_filters_to_active_env_group_subtree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    _project, app = _build_app(
        tmp_path,
        monkeypatch,
        env="dev",
        configs={
            "base": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://base/tok"\n'
            ),
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://dev/tok"\n'
                '[[vault_secret]]\ngroup = "service.api"\nfield = "token"\n'
                'source = "fake-w://dev/api"\n'
                '[[vault_secret]]\ngroup = "service2"\nfield = "token"\n'
                'source = "fake-w://dev/other"\n'
                '[[vault_secret]]\ngroup = "service"\njob = "publish_secret"\n'
                'field = "token"\nsource = "fake-w://dev/job"\n'
            ),
            "prod": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://prod/tok"\n'
            ),
        },
        provider=provider,
    )

    found = vault_publish_destinations(app, "service")
    assert [(d.group, d.field, d.source) for d in found] == [
        ("service", "token", "fake-w://dev/tok"),
        ("service.api", "token", "fake-w://dev/api"),
    ]
    assert isinstance(
        VaultPushResult("service", "token", "dev", "fake-w://x", "fake-w", "pushed"),
        VaultPushResult,
    )


def test_ac13_read_only_job_performs_zero_provider_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_app(tmp_path, monkeypatch, configs={}, provider=provider)
    vault_put(app, VaultIdentity("group", "service", "token"), _MARKER, cwd=project)

    result = app.execute(request_for("service.read_only_job"))
    assert result.status is RunStatus.SUCCESS
    assert result.return_value == _MARKER
    assert provider.current_calls == []
    assert provider.store_calls == []
    assert provider.create_calls == []


def test_job_push_static_boot_creates_absent_vault_and_reads_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from functualize.job.decorators import job
    from functualize.types import Secret as PublicSecret

    provider = _FakeWritableProvider()
    project = tmp_path / "proj"
    (project / ".functualize").mkdir(parents=True)
    (project / "config.dev.toml").write_text(
        '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
        'source = "fake-w://team/static-token"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY.hex())
    monkeypatch.setenv("FUNCTUALIZE_ENV", "dev")
    monkeypatch.chdir(project)

    def _discover(registry: ProviderRegistry) -> None:
        registry.register_remote_provider(provider)

    monkeypatch.setattr(ProviderRegistry, "_discover_remote_entry_points", _discover)

    @job(group="service")
    def static_publish(vault: PublicVault) -> str:
        res = vault.push("service", "token", PublicSecret(_MARKER))
        got = vault.read("service", "token")
        return f"{res.outcome}:{got.get_secret_value()}"

    app = FunctualizeApp(
        name="vault-push-static",
        job_sources=JobSources(functions=[static_publish]),
        config_sources=remote_first(),
    )
    assert not vault_path_for_project(project).exists()
    result = app.execute(request_for("static-publish"))
    assert result.status is RunStatus.SUCCESS
    assert result.return_value == f"pushed:{_MARKER}"
    assert vault_path_for_project(project).exists()
    assert provider.store_calls == [("team/static-token", _MARKER)]


def test_job_push_refuses_legacy_v1_vault_before_remote_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3
    from contextlib import closing

    from functualize._config.vault import VaultFormatError

    provider = _FakeWritableProvider()
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )
    vault_path = vault_path_for_project(project)
    vault_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(vault_path)) as conn:
        conn.execute("CREATE TABLE secrets (key TEXT PRIMARY KEY)")
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    before_bytes = vault_path.read_bytes()

    result = app.execute(request_for("service.publish_dynamic", value=_MARKER))
    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, VaultFormatError)
    assert provider.current_calls == []
    assert provider.store_calls == []
    assert vault_path.read_bytes() == before_bytes


def _checkpoint_and_snapshot(vault_path: Path) -> tuple[list[str], bytes]:
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(vault_path)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for suffix in ("-wal", "-shm"):
        sidecar = vault_path.with_name(vault_path.name + suffix)
        if sidecar.exists():
            sidecar.unlink()
    return sorted(p.name for p in vault_path.parent.iterdir()), vault_path.read_bytes()


def test_job_push_refuses_mismatched_vault_key_and_preserves_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _FakeWritableProvider()
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )
    ident = VaultIdentity("group", "service", "token")
    dev_key = VaultIdentity("group", "service", "token", "dev").encode()
    vault_put(app, ident, "original-direct", cwd=project)
    vault_path = vault_path_for_project(project)
    store = SecretsVault(vault_path)
    before_dir, before_bytes = _checkpoint_and_snapshot(vault_path)
    before_audit = list(store.audit_records())

    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _ALT_KEY.hex())
    result = app.execute(request_for("service.publish_capability_only", value=_MARKER))

    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, VaultDecryptionError)
    assert provider.current_calls == []
    assert provider.store_calls == []
    assert provider.create_calls == []
    assert sorted(p.name for p in vault_path.parent.iterdir()) == before_dir
    assert vault_path.read_bytes() == before_bytes
    assert list(store.audit_records()) == before_audit
    assert store.opens_with(_KEY) is True
    assert store.opens_with(_ALT_KEY) is False
    peeked = store.peek_for_push(dev_key, encryption_key=_KEY)
    assert peeked is not None and peeked[0] == "original-direct"
    assert store.list_entries()[0].origin is VaultOrigin.DIRECT


def test_job_push_refuses_mismatched_key_without_check_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3
    from contextlib import closing

    provider = _FakeWritableProvider()
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )
    ident = VaultIdentity("group", "service", "token")
    dev_key = VaultIdentity("group", "service", "token", "dev").encode()
    vault_put(app, ident, "original-direct", cwd=project)
    vault_path = vault_path_for_project(project)
    with closing(sqlite3.connect(vault_path)) as conn:
        conn.execute("DELETE FROM vault_meta")
        conn.commit()
    store = SecretsVault(vault_path)
    before_dir, before_bytes = _checkpoint_and_snapshot(vault_path)
    before_audit = list(store.audit_records())

    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _ALT_KEY.hex())
    result = app.execute(request_for("service.publish_capability_only", value=_MARKER))

    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, VaultDecryptionError)
    assert provider.current_calls == []
    assert provider.store_calls == []
    assert provider.create_calls == []
    assert sorted(p.name for p in vault_path.parent.iterdir()) == before_dir
    assert vault_path.read_bytes() == before_bytes
    assert list(store.audit_records()) == before_audit
    peeked = store.peek_for_push(dev_key, encryption_key=_KEY)
    assert peeked is not None and peeked[0] == "original-direct"


def test_store_pushed_value_refuses_mismatched_key_and_preserves_row(
    tmp_path: Path,
) -> None:
    vault_path = tmp_path / "vault.db"
    store = SecretsVault(vault_path)
    key = VaultIdentity("group", "service", "token", "dev").encode()
    store.put(key, "original-direct", encryption_key=_KEY, origin=VaultOrigin.DIRECT)
    before_audit = list(store.audit_records())

    with pytest.raises(VaultDecryptionError):
        store.store_pushed_value(
            key,
            _MARKER,
            encryption_key=_ALT_KEY,
            provider="fake-w",
            source="fake-w://team/service-token",
            synced_at="2027-01-02T00:00:00+00:00",
        )

    assert store.opens_with(_KEY) is True
    assert store.opens_with(_ALT_KEY) is False
    peeked = store.peek_for_push(key, encryption_key=_KEY)
    assert peeked is not None and peeked[0] == "original-direct"
    assert store.list_entries()[0].origin is VaultOrigin.DIRECT
    assert list(store.audit_records()) == before_audit


def test_job_confirmation_preserves_concurrent_local_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ident = VaultIdentity("group", "service", "token")
    dev_key = VaultIdentity("group", "service", "token", "dev").encode()
    holder: dict[str, tuple[Path, FunctualizeApp]] = {}

    def _interleave(_ref: str, _val: str) -> None:
        proj, app_ref = holder["ctx"]
        vault_put(app_ref, ident, "newer-local-edit", replace=True, cwd=proj)

    provider = _FakeWritableProvider(on_store=_interleave)
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )
    holder["ctx"] = (project, app)
    vault_put(app, ident, "initial-direct", cwd=project)

    result = app.execute(request_for("service.publish_dynamic", value=_MARKER))

    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, VaultPushError)
    assert result.exception.outcome is PushOutcome.CONFLICT
    assert result.exception.local_conflict is True
    assert result.exception.remote_outcome is PushOutcome.PUSHED
    assert result.exception.error_type == "VaultConcurrentModificationError"
    assert provider.store_calls == [("team/service-token", _MARKER)]

    store = SecretsVault(vault_path_for_project(project))
    assert store.list_entries()[0].origin is VaultOrigin.DIRECT
    peeked = store.peek_for_push(dev_key, encryption_key=_KEY)
    assert peeked is not None and peeked[0] == "newer-local-edit"
    assert "push" not in [row[3] for row in store.audit_records()]


def test_job_confirmation_preserves_concurrent_local_insert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ident = VaultIdentity("group", "service", "token")
    dev_key = VaultIdentity("group", "service", "token", "dev").encode()
    holder: dict[str, tuple[Path, FunctualizeApp]] = {}

    def _interleave(_ref: str, _val: str) -> None:
        proj, app_ref = holder["ctx"]
        vault_put(app_ref, ident, "concurrent-new-local", cwd=proj)

    provider = _FakeWritableProvider(on_store=_interleave)
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )
    holder["ctx"] = (project, app)

    result = app.execute(request_for("service.publish_dynamic", value=_MARKER))

    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, VaultPushError)
    assert result.exception.outcome is PushOutcome.CONFLICT
    assert result.exception.local_conflict is True
    assert result.exception.remote_outcome is PushOutcome.PUSHED
    assert result.exception.error_type == "VaultConcurrentModificationError"
    assert provider.store_calls == [("team/service-token", _MARKER)]

    store = SecretsVault(vault_path_for_project(project))
    assert store.list_entries()[0].origin is VaultOrigin.DIRECT
    peeked = store.peek_for_push(dev_key, encryption_key=_KEY)
    assert peeked is not None and peeked[0] == "concurrent-new-local"
    assert "push" not in [row[3] for row in store.audit_records()]


def test_job_confirmation_preserves_late_local_insert_after_absence_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import functualize._config.vault as vault_mod

    dev_key = VaultIdentity("group", "service", "token", "dev").encode()
    state: dict[str, Any] = {"armed": False, "vault_path": None}
    real_random_nonce = vault_mod._random_nonce

    def _on_store(_ref: str, _val: str) -> None:
        state["armed"] = True

    def _racing_nonce() -> bytes:
        if state["armed"]:
            state["armed"] = False
            SecretsVault(state["vault_path"]).put(
                dev_key,
                "late-concurrent-local",
                encryption_key=_KEY,
                origin=VaultOrigin.DIRECT,
            )
        return real_random_nonce()

    provider = _FakeWritableProvider(on_store=_on_store)
    project, app = _build_app(
        tmp_path,
        monkeypatch,
        configs={
            "dev": (
                '[[vault_secret]]\ngroup = "service"\nfield = "token"\n'
                'source = "fake-w://team/service-token"\n'
            )
        },
        provider=provider,
    )
    # Ensure vault.db exists with an unrelated entry so the target row starts absent.
    vault_put(
        app,
        VaultIdentity("group", "other", "seed"),
        "seed-value",
        undeclared=True,
        cwd=project,
    )
    vault_path = vault_path_for_project(project)
    state["vault_path"] = vault_path
    monkeypatch.setattr(vault_mod, "_random_nonce", _racing_nonce)

    result = app.execute(request_for("service.publish_dynamic", value=_MARKER))

    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, VaultPushError)
    assert result.exception.outcome is PushOutcome.CONFLICT
    assert result.exception.local_conflict is True
    assert result.exception.remote_outcome is PushOutcome.PUSHED
    assert result.exception.error_type == "VaultConcurrentModificationError"
    assert provider.store_calls == [("team/service-token", _MARKER)]

    store = SecretsVault(vault_path)
    entries = {e.key: e for e in store.list_entries()}
    assert entries[dev_key].origin is VaultOrigin.DIRECT
    peeked = store.peek_for_push(dev_key, encryption_key=_KEY)
    assert peeked is not None and peeked[0] == "late-concurrent-local"
    audit = list(store.audit_records())
    assert "push" not in [row[3] for row in audit]
    assert any(row[1] == dev_key and row[3] == "put" for row in audit)
