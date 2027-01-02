"""Wave 4 T4.1 gate tests: remote item creation through ``--to`` (AC-15)."""

from __future__ import annotations

import errno
import json
import os
import runpy
import stat
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import functualize._cli.vault_cmd  # noqa: F401
from functualize._config.registry import ProviderRegistry
from functualize._config.vault import SecretsVault, VaultOrigin
from functualize._config.vault_paths import vault_path_for_project
from functualize.app import FunctualizeApp, JobSources
from functualize.app.presets import remote_first
from functualize.app.utils import vault_location
from functualize.app.vault import (
    PushOutcome,
    VaultIdentity,
    vault_push,
    vault_put,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_KEY_HEX = "ab" * 32
_KEY_BYTES = bytes.fromhex(_KEY_HEX)
_SECRET_MARKER = "CREATE-SECRET-MARKER-771199"  # gitleaks:allow
_ORG_ID = "11111111-1111-4111-8111-111111111111"
_COLL_ID = "22222222-2222-4222-8222-222222222222"
_ITEM_UUID = "33333333-3333-4333-8333-333333333333"

_JOB_SOURCE = """
from functualize.job import GroupOptions
from functualize.job.decorators import job
from functualize.types import Secret


class DeployOptions(GroupOptions, group="deploy"):
    token: Secret[str]
    note_val: Secret[str]
    custom_val: Secret[str]


@job(group="deploy")
def publish(options: DeployOptions) -> None:
    pass
"""


@pytest.fixture
def bw_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    plugin = (
        Path(__file__).resolve().parents[2]
        / "plugins/credentials/functualize-secrets-bitwarden"
    )
    monkeypatch.syspath_prepend(str(plugin / "src"))
    from functualize_secrets_bitwarden import PasswordManagerProvider

    harness = runpy.run_path(str(plugin / "tests/_harness/backends.py"))
    monkeypatch.setenv("FUNCTUALIZE_ENV", "dev")
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY_HEX)

    def _discover(registry: ProviderRegistry) -> None:
        registry.register_remote_provider(PasswordManagerProvider())

    monkeypatch.setattr(ProviderRegistry, "_discover_remote_entry_points", _discover)

    def _install(**options: Any) -> Any:
        shim = harness["install_bw_shim"](tmp_path / "fake-bw", **options)
        for name, value in shim.env().items():
            monkeypatch.setenv(name, value)
        return shim

    return _install


def _make_app(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    env: str = "dev",
) -> FunctualizeApp:
    monkeypatch.setenv("FUNCTUALIZE_ENV", env)
    monkeypatch.chdir(project)
    jobs_dir = next(project.rglob("deploy.py")).parent
    return FunctualizeApp(
        name="vault-push-create",
        job_sources=JobSources(directories=[str(jobs_dir)], lazy=False),
        config_sources=remote_first(),
    )


def _seed_project(
    project_tree: Callable[..., Path], *, extra_files: dict[str, str] | None = None
) -> Path:
    return project_tree(
        jobs={"deploy.py": _JOB_SOURCE},
        extra_files=extra_files or {},
    )


def _create_calls(shim: Any) -> list[dict[str, Any]]:
    return [
        c
        for c in shim.invocations
        if c["argv"][:3] == ["--nointeraction", "create", "item"]
    ]


def test_cli_help_has_no_in_flag(
    cli_run: Any, project_tree: Callable[..., Path]
) -> None:
    project = _seed_project(project_tree)
    result = cli_run(["builtin", "vault", "push", "--help"], cwd=project)
    assert result.exit_code == 0, result.stderr
    assert "--in" not in result.stdout
    assert "--to" in result.stdout


def test_no_declaration_and_no_to_refuses_without_calling_bw(
    cli_run: Any,
    project_tree: Callable[..., Path],
    bw_env: Callable[..., Any],
    tmp_path: Path,
) -> None:
    shim = bw_env()
    project = _seed_project(project_tree)
    secret_file = tmp_path / "secret"
    secret_file.write_text(_SECRET_MARKER)
    assert (
        cli_run(
            [
                "builtin",
                "vault",
                "put",
                "--group",
                "deploy",
                "--field",
                "token",
                "--file",
                str(secret_file),
            ],
            cwd=project,
        ).exit_code
        == 0
    )

    result = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--json",
        ],
        cwd=project,
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    entry = payload["results"][0]
    assert entry["outcome"] == PushOutcome.NO_DECLARATION.value
    assert "name the destination" in entry["detail"]
    assert shim.invocations == []
    assert not (project / "config.dev.toml").exists()
    assert _SECRET_MARKER not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "address",
    [
        "bwpm://deploy-token/password",
        "bwpm://deploy-token/password?organization=Acme",
        f"bwpm://{_ITEM_UUID}/password?collection=Ops",
    ],
)
def test_create_without_placement_or_with_uuid_query_refuses(
    cli_run: Any,
    project_tree: Callable[..., Path],
    bw_env: Callable[..., Any],
    tmp_path: Path,
    address: str,
) -> None:
    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    project = _seed_project(project_tree)
    secret_file = tmp_path / "secret"
    secret_file.write_text(_SECRET_MARKER)
    assert (
        cli_run(
            [
                "builtin",
                "vault",
                "put",
                "--group",
                "deploy",
                "--field",
                "token",
                "--file",
                str(secret_file),
            ],
            cwd=project,
        ).exit_code
        == 0
    )

    result = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--to",
            address,
            "--json",
        ],
        cwd=project,
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["results"][0]["outcome"] == PushOutcome.INVALID_DESTINATION.value
    assert _create_calls(shim) == []
    assert not (project / "config.dev.toml").exists()
    assert _SECRET_MARKER not in result.stdout + result.stderr


def test_create_login_in_collection_writes_canonical_id_and_adopts(
    cli_run: Any,
    project_tree: Callable[..., Path],
    bw_env: Callable[..., Any],
    tmp_path: Path,
) -> None:
    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    project = _seed_project(project_tree)
    secret_file = tmp_path / "secret"
    secret_file.write_text(_SECRET_MARKER)
    assert (
        cli_run(
            [
                "builtin",
                "vault",
                "put",
                "--group",
                "deploy",
                "--field",
                "token",
                "--file",
                str(secret_file),
            ],
            cwd=project,
        ).exit_code
        == 0
    )

    result = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--to",
            "bwpm://deploy-token/password?collection=Ops",
            "--json",
        ],
        cwd=project,
    )
    assert result.exit_code == 0, (result.stdout, result.stderr)
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    res = payload["results"][0]
    assert res["outcome"] == PushOutcome.PUSHED.value
    assert res["adopted"] is True
    assert res["declaration_written"] is True

    items = json.loads((shim.state_dir / "items.json").read_text("utf-8"))["list"]
    assert len(items) == 1
    created = items[0]
    assert created["type"] == 1
    assert created["name"] == "deploy-token"
    assert created["organizationId"] == _ORG_ID
    assert created["collectionIds"] == [_COLL_ID]
    assert created["login"]["password"] == _SECRET_MARKER
    expected_source = f"bwpm://{created['id'].lower()}/password"
    assert res["destination"] == expected_source

    cfg_path = project / "config.dev.toml"
    parsed = tomllib.loads(cfg_path.read_text("utf-8"))
    assert parsed["vault_secret"] == [
        {"group": "deploy", "field": "token", "source": expected_source}
    ]
    assert _SECRET_MARKER not in cfg_path.read_text("utf-8")
    assert _SECRET_MARKER not in result.stdout + result.stderr
    for inv in shim.invocations:
        assert _SECRET_MARKER not in " ".join(inv["argv"])

    vault = SecretsVault(vault_location(project))
    [entry] = vault.list_entries()
    assert entry.origin is VaultOrigin.PROVIDER
    assert entry.annotation == expected_source
    assert entry.provider == "bwpm"
    assert any(row[3] == "push" for row in vault.audit_records())


@pytest.mark.parametrize(
    ("field", "addr_slot"),
    [("note_val", "notes"), ("custom_val", "field:API_KEY")],
)
def test_create_secure_note_in_personal_vault_and_hidden_custom_field(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
    field: str,
    addr_slot: str,
) -> None:
    shim = bw_env()
    project = _seed_project(project_tree)
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "deploy", field)
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    report = vault_push(
        app,
        ident,
        to=f"bwpm://my-note/{addr_slot}?vault=personal",
        cwd=project,
    )
    assert report.ok is True
    [res] = report.results
    assert res.outcome is PushOutcome.PUSHED
    assert res.declaration_written is True

    items = json.loads((shim.state_dir / "items.json").read_text("utf-8"))["list"]
    assert len(items) == 1
    created = items[0]
    assert created["type"] == 2
    assert created["secureNote"] == {"type": 0}
    assert "organizationId" not in created
    assert "collectionIds" not in created
    if addr_slot == "notes":
        assert created["notes"] == _SECRET_MARKER
    else:
        assert created["fields"] == [
            {"name": "API_KEY", "value": _SECRET_MARKER, "type": 1}
        ]

    expected_source = f"bwpm://{created['id'].lower()}/{addr_slot}"
    parsed = tomllib.loads((project / "config.dev.toml").read_text("utf-8"))
    assert parsed["vault_secret"][0]["source"] == expected_source


def test_partial_success_on_yaml_config_and_idempotent_retry(
    cli_run: Any,
    project_tree: Callable[..., Path],
    bw_env: Callable[..., Any],
    tmp_path: Path,
) -> None:
    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    project = _seed_project(
        project_tree, extra_files={"config.dev.yaml": "other: value\n"}
    )
    secret_file = tmp_path / "secret"
    secret_file.write_text(_SECRET_MARKER)
    assert (
        cli_run(
            [
                "builtin",
                "vault",
                "put",
                "--group",
                "deploy",
                "--field",
                "token",
                "--file",
                str(secret_file),
            ],
            cwd=project,
        ).exit_code
        == 0
    )

    first = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--to",
            "bwpm://retry-token/password?collection=Ops",
        ],
        cwd=project,
    )
    assert first.exit_code == 1
    assert "Partial success" in first.stdout
    assert "[[vault_secret]]" in first.stdout
    assert (project / "config.dev.yaml").read_text("utf-8") == "other: value\n"
    assert len(_create_calls(shim)) == 1
    assert _SECRET_MARKER not in first.stdout + first.stderr

    # Remove the YAML file and retry: must find existing item by name in Ops
    # and NOT issue a second `bw create item`.
    (project / "config.dev.yaml").unlink()
    second = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--to",
            "bwpm://retry-token/password?collection=Ops",
            "--json",
        ],
        cwd=project,
    )
    assert second.exit_code == 0, (second.stdout, second.stderr)
    payload = json.loads(second.stdout)
    assert payload["ok"] is True
    [res] = payload["results"]
    assert res["outcome"] == "unchanged"
    assert res["remote_outcome"] == "unchanged"
    assert res["declaration_written"] is True
    assert len(_create_calls(shim)) == 1
    assert not [
        c for c in shim.invocations if c["argv"][:2] == ["--nointeraction", "edit"]
    ]
    parsed = tomllib.loads((project / "config.dev.toml").read_text("utf-8"))
    assert len(parsed["vault_secret"]) == 1


def test_partial_success_on_unwritable_toml_prints_block(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
) -> None:
    if os.geteuid() == 0:
        pytest.skip("chmod 0444 does not block root writes")
    bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    project = _seed_project(project_tree, extra_files={"config.dev.toml": ""})
    cfg = project / "config.dev.toml"
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "deploy", "token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    cfg.chmod(0o444)
    try:
        report = vault_push(
            app,
            ident,
            to="bwpm://ro-token/password?collection=Ops",
            cwd=project,
        )
    finally:
        cfg.chmod(0o644)

    assert report.ok is False
    [res] = report.results
    assert res.outcome is PushOutcome.PUSHED
    assert res.declaration_written is False
    assert res.declaration_error is not None
    assert "[[vault_secret]]" in (res.declaration_block or "")
    assert cfg.read_text("utf-8") == ""


def test_create_undeclared_writes_undeclared_flag(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
) -> None:
    bw_env()
    project = _seed_project(project_tree)
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "custom.service", "api_key")
    vault_put(app, ident, _SECRET_MARKER, undeclared=True, cwd=project)

    report = vault_push(
        app,
        ident,
        to="bwpm://undecl-item/notes?vault=personal",
        cwd=project,
    )
    assert report.ok is True
    parsed = tomllib.loads((project / "config.dev.toml").read_text("utf-8"))
    block = parsed["vault_secret"][0]
    assert block["group"] == "custom.service"
    assert block["field"] == "api_key"
    assert block["undeclared"] is True


def test_create_refusal_redacts_secret_and_stderr(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
        create_outcome="refused",
    )
    project = _seed_project(project_tree)
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "deploy", "token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    report = vault_push(
        app,
        ident,
        to="bwpm://denied-token/password?collection=Ops",
        cwd=project,
    )
    assert report.ok is False
    [res] = report.results
    assert res.outcome is PushOutcome.REFUSED
    assert res.adopted is False
    assert _SECRET_MARKER not in repr(report)
    assert _SECRET_MARKER not in caplog.text
    assert not (project / "config.dev.toml").exists()
    for inv in shim.invocations:
        assert _SECRET_MARKER not in " ".join(inv["argv"])

    store = SecretsVault(vault_path_for_project(project))
    assert store.list_entries()[0].origin is VaultOrigin.DIRECT
    assert "push" not in [row[3] for row in store.audit_records()]


def test_short_write_enospc_preserves_existing_toml_and_mode(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
) -> None:
    import functualize._config.vault_push as vault_push_mod

    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    original_content = '[project]\nname = "demo-service"\nregion = "eu-west-1"\n'
    assert len(original_content.encode("utf-8")) >= 51
    project = _seed_project(
        project_tree, extra_files={"config.dev.toml": original_content}
    )
    cfg = project / "config.dev.toml"
    cfg.chmod(0o640)
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "deploy", "token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    real_fdopen = os.fdopen

    class _ShortWriteHandle:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __enter__(self) -> _ShortWriteHandle:
            return self

        def __exit__(self, *args: object) -> None:
            self._inner.close()

        def write(self, data: bytes) -> int:
            self._inner.write(data[:9])
            self._inner.flush()
            raise OSError(errno.ENOSPC, "No space left on device")

        def flush(self) -> None:
            self._inner.flush()

        def fileno(self) -> int:
            return int(self._inner.fileno())

    def _fake_fdopen(fd: int, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        inner = real_fdopen(fd, mode, *args, **kwargs)
        if mode == "wb":
            return _ShortWriteHandle(inner)
        return inner

    monkeypatch.setattr(vault_push_mod.os, "fdopen", _fake_fdopen)

    report = vault_push(
        app,
        ident,
        to="bwpm://enospc-token/password?collection=Ops",
        cwd=project,
    )

    assert report.ok is False
    [res] = report.results
    assert res.outcome is PushOutcome.PUSHED
    assert res.declaration_written is False
    assert res.declaration_error is not None
    assert "[[vault_secret]]" in (res.declaration_block or "")
    assert cfg.read_text("utf-8") == original_content
    assert stat.S_IMODE(cfg.stat().st_mode) == 0o640
    assert list(project.glob(".*.tmp")) == []
    assert len(_create_calls(shim)) == 1


def test_atomic_write_preserves_existing_toml_permissions(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
) -> None:
    bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    original_content = '[project]\nname = "demo-service"\n'
    project = _seed_project(
        project_tree, extra_files={"config.dev.toml": original_content}
    )
    cfg = project / "config.dev.toml"
    cfg.chmod(0o640)
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "deploy", "token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    report = vault_push(
        app,
        ident,
        to="bwpm://mode-token/password?collection=Ops",
        cwd=project,
    )

    assert report.ok is True
    assert stat.S_IMODE(cfg.stat().st_mode) == 0o640
    assert list(project.glob(".*.tmp")) == []
    parsed = tomllib.loads(cfg.read_text("utf-8"))
    assert parsed["project"]["name"] == "demo-service"
    assert len(parsed["vault_secret"]) == 1


def test_short_write_splitting_utf8_char_recovers_and_cleans_tmp(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
) -> None:
    import functualize._config.vault_push as vault_push_mod

    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    original_content = '[project]\nname = "café-service"\nregion = "eu-west-1"\n'
    project = _seed_project(
        project_tree, extra_files={"config.dev.toml": original_content}
    )
    cfg = project / "config.dev.toml"
    cfg.chmod(0o640)
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "deploy", "token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    real_fdopen = os.fdopen
    utf8_char = "é".encode()

    class _SilentUtf8ShortWriteHandle:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __enter__(self) -> _SilentUtf8ShortWriteHandle:
            return self

        def __exit__(self, *args: object) -> None:
            self._inner.close()

        def write(self, data: bytes) -> int:
            cut = data.index(utf8_char) + 1
            self._inner.write(data[:cut])
            self._inner.flush()
            return cut

        def flush(self) -> None:
            self._inner.flush()

        def fileno(self) -> int:
            return int(self._inner.fileno())

    def _fake_fdopen(fd: int, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        inner = real_fdopen(fd, mode, *args, **kwargs)
        if mode == "wb":
            return _SilentUtf8ShortWriteHandle(inner)
        return inner

    monkeypatch.setattr(vault_push_mod.os, "fdopen", _fake_fdopen)

    report = vault_push(
        app,
        ident,
        to="bwpm://utf8-token/password?collection=Ops",
        cwd=project,
    )

    assert report.ok is False
    [res] = report.results
    assert res.outcome is PushOutcome.PUSHED
    assert res.declaration_written is False
    assert res.declaration_error is not None
    assert "[[vault_secret]]" in (res.declaration_block or "")
    assert cfg.read_text("utf-8") == original_content
    assert stat.S_IMODE(cfg.stat().st_mode) == 0o640
    assert list(project.glob(".*.tmp")) == []
    assert len(_create_calls(shim)) == 1


def test_new_declaration_file_respects_umask(
    project_tree: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    bw_env: Callable[..., Any],
) -> None:
    bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
    )
    project = _seed_project(project_tree)
    app = _make_app(project, monkeypatch)
    ident = VaultIdentity("group", "deploy", "token")
    vault_put(app, ident, _SECRET_MARKER, cwd=project)

    old_umask = os.umask(0o077)
    try:
        report = vault_push(
            app,
            ident,
            to="bwpm://umask-token/password?collection=Ops",
            cwd=project,
        )
    finally:
        os.umask(old_umask)

    assert report.ok is True
    cfg = project / "config.dev.toml"
    assert stat.S_IMODE(cfg.stat().st_mode) == 0o600
    assert list(project.glob(".*.tmp")) == []


def test_explicit_collection_placement_equal_value_reports_unchanged_with_zero_writes(
    cli_run: Any,
    project_tree: Callable[..., Path],
    tmp_path: Path,
    bw_env: Callable[..., Any],
) -> None:
    other_coll_id = "44444444-4444-4444-8444-444444444444"
    other_item_id = "55555555-5555-4555-8555-555555555555"
    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[
            {"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"},
            {"id": other_coll_id, "organizationId": _ORG_ID, "name": "Other"},
        ],
        items=[
            {
                "id": _ITEM_UUID,
                "name": "shared-token",
                "type": 1,
                "organizationId": _ORG_ID,
                "collectionIds": [_COLL_ID],
                "login": {"password": _SECRET_MARKER},
            },
            {
                "id": other_item_id,
                "name": "shared-token",
                "type": 1,
                "organizationId": _ORG_ID,
                "collectionIds": [other_coll_id],
                "login": {"password": "other-collection-secret"},
            },
        ],
    )
    project = _seed_project(project_tree)
    secret_file = tmp_path / "secret"
    secret_file.write_text(_SECRET_MARKER, encoding="utf-8")
    assert (
        cli_run(
            [
                "builtin",
                "vault",
                "put",
                "--group",
                "deploy",
                "--field",
                "token",
                "--file",
                str(secret_file),
            ],
            cwd=project,
        ).exit_code
        == 0
    )

    first = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--to",
            "bwpm://shared-token/password?collection=Ops",
            "--json",
        ],
        cwd=project,
    )
    assert first.exit_code == 0, (first.stdout, first.stderr)
    first_payload = json.loads(first.stdout)
    assert first_payload["ok"] is True
    [first_res] = first_payload["results"]
    assert first_res["outcome"] == "unchanged"
    assert first_res["remote_outcome"] == "unchanged"
    assert first_res["adopted"] is True
    assert first_res["declaration_written"] is True
    assert first_res["destination"] == f"bwpm://{_ITEM_UUID}/password"
    assert not [
        c
        for c in shim.invocations
        if any(cmd in c["argv"] for cmd in ("create", "edit"))
    ]

    parsed = tomllib.loads((project / "config.dev.toml").read_text("utf-8"))
    assert parsed["vault_secret"][0]["source"] == f"bwpm://{_ITEM_UUID}/password"

    store = SecretsVault(vault_path_for_project(project))
    [entry] = store.list_entries()
    assert entry.origin is VaultOrigin.PROVIDER
    assert [row[3] for row in store.audit_records()].count("push") == 1

    # Confirm the sibling item in the other collection was untouched.
    items_state = json.loads((shim.state_dir / "items.json").read_text("utf-8"))
    assert (
        items_state["by_id"][other_item_id]["login"]["password"]
        == "other-collection-secret"
    )

    # Follow-up push through the canonical declaration also reports unchanged with zero writes.
    second = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--json",
        ],
        cwd=project,
    )
    assert second.exit_code == 0, (second.stdout, second.stderr)
    second_payload = json.loads(second.stdout)
    assert second_payload["ok"] is True
    [second_res] = second_payload["results"]
    assert second_res["outcome"] == "unchanged"
    assert second_res["remote_outcome"] == "unchanged"
    assert not [
        c
        for c in shim.invocations
        if any(cmd in c["argv"] for cmd in ("create", "edit"))
    ]


def test_explicit_placement_equal_value_partial_success_reports_matched(
    cli_run: Any,
    project_tree: Callable[..., Path],
    tmp_path: Path,
    bw_env: Callable[..., Any],
) -> None:
    shim = bw_env(
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
        items=[
            {
                "id": _ITEM_UUID,
                "name": "matched-token",
                "type": 1,
                "organizationId": _ORG_ID,
                "collectionIds": [_COLL_ID],
                "login": {"password": _SECRET_MARKER},
            }
        ],
    )
    project = _seed_project(
        project_tree, extra_files={"config.dev.yaml": "other: value\n"}
    )
    secret_file = tmp_path / "secret"
    secret_file.write_text(_SECRET_MARKER, encoding="utf-8")
    assert (
        cli_run(
            [
                "builtin",
                "vault",
                "put",
                "--group",
                "deploy",
                "--field",
                "token",
                "--file",
                str(secret_file),
            ],
            cwd=project,
        ).exit_code
        == 0
    )

    result = cli_run(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--to",
            "bwpm://matched-token/password?collection=Ops",
        ],
        cwd=project,
    )
    assert result.exit_code == 1
    assert "Partial success: remote item matched" in result.stdout
    assert ": unchanged (" in result.stdout
    assert "[[vault_secret]]" in result.stdout
    assert _SECRET_MARKER not in result.stdout + result.stderr
    assert not [
        c
        for c in shim.invocations
        if any(cmd in c["argv"] for cmd in ("create", "edit"))
    ]
