"""Vault push targeting and confirmation through the CLI entry points."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pexpect
import pytest

import functualize._cli.vault_cmd  # noqa: F401 - exercised through both CLI entry points
from functualize._config.registry import ProviderRegistry
from functualize._config.vault import SecretsVault
from functualize.app.utils import vault_location

if TYPE_CHECKING:
    from collections.abc import Callable

_PUSH = ("builtin", "vault", "push")
_VALUE = "fixture-vault-push-value-must-not-be-printed-1de3"
_KEY = "bc" * 32
_JOB = """
from functualize.job import GroupOptions
from functualize.job.decorators import job
from functualize.types import Secret

class DeployOptions(GroupOptions, group="deploy"):
    token: Secret[str]
    same: Secret[str]
    differs: Secret[str]
    direct: Secret[str]
    base_only: Secret[str]
    prod_only: Secret[str]

@job(group="deploy")
def publish(options: DeployOptions) -> None:
    pass
"""

_BW_JOB = """
from pydantic import BaseModel
from functualize.job.decorators import job
from functualize.types import Secret

class DeployConfig(BaseModel):
    by_name: Secret[str]
    by_id: Secret[str]

@job
def deploy(config: DeployConfig) -> None:
    pass
"""


class _Provider:
    def __init__(self) -> None:
        self.remote = {"same": _VALUE, "differs": "fixture-original"}
        self.reads: list[str] = []
        self.writes: list[str] = []

    def identifier(self) -> str:
        return "push-fixture"

    def is_ready(self) -> bool:
        return True

    def fetch(self, reference: str) -> str:
        return self.remote[reference]

    def current(self, reference: str) -> str | None:
        self.reads.append(reference)
        return self.remote.get(reference)

    def store(self, reference: str, value: str) -> None:
        self.writes.append(reference)
        self.remote[reference] = value

    def create(self, reference: str, value: str) -> str:
        raise AssertionError("an edit must never create a remote item")


@pytest.mark.parametrize(
    ("same_values", "replace_remote"),
    [(False, False), (False, True), (True, False), (True, True)],
)
def test_bitwarden_batch_uses_resolved_destination_identity(
    cli_run: Any,
    project_tree: Callable[..., Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    same_values: bool,
    replace_remote: bool,
) -> None:
    plugin = (
        Path(__file__).resolve().parents[2]
        / "plugins/credentials/functualize-secrets-bitwarden"
    )
    monkeypatch.syspath_prepend(str(plugin / "src"))
    from functualize_secrets_bitwarden import PasswordManagerProvider

    harness = runpy.run_path(str(plugin / "tests/_harness/backends.py"))
    item_id = "3f2b9c81-5d4e-4a77-8b21-9c0d2e4f6a88"
    item = {
        "id": item_id,
        "name": "deploy-token",
        "notes": "original note" if same_values and replace_remote else None,
    }
    shim = harness["install_bw_shim"](tmp_path / "fake-bw", items=[item])
    for name, value in shim.env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("FUNCTUALIZE_ENV", "dev")
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY)

    def discover(registry: ProviderRegistry) -> None:
        registry.register_remote_provider(PasswordManagerProvider())

    monkeypatch.setattr(ProviderRegistry, "_discover_remote_entry_points", discover)
    project = project_tree(
        jobs={"deploy.py": _BW_JOB},
        extra_files={
            "config.dev.toml": f"""
[[vault_secret]]
job = "deploy"
field = "by_name"
source = "bwpm://deploy-token/notes"

[[vault_secret]]
job = "deploy"
field = "by_id"
source = "bwpm://{item_id}/notes"
"""
        },
    )
    for field in ("by_name", "by_id"):
        input_file = tmp_path / field
        input_file.write_text(_VALUE if same_values else f"fixture-{field}")
        put = cli_run(
            [
                "builtin",
                "vault",
                "put",
                "--job",
                "deploy",
                "--field",
                field,
                "--file",
                str(input_file),
            ],
            cwd=project,
        )
        assert put.exit_code == 0, (put.stdout, put.stderr)

    vault_path = vault_location(project)
    vault = SecretsVault(vault_path)
    before_entries = list(vault.list_entries())
    before_audit = list(vault.audit_records())
    before_vault = vault_path.read_bytes()
    remote_path = shim.state_dir / "items.json"
    before_remote = remote_path.read_bytes()
    flags = ["--replace"] if replace_remote else []
    result = cli_run(
        [*_PUSH, "--job", "deploy", "--all", "--yes", "--json", *flags],
        cwd=project,
    )

    assert result.exit_code == (0 if same_values else 1), (result.stdout, result.stderr)
    report = json.loads(result.stdout)
    edits = [
        record["argv"] for record in shim.invocations if record["argv"][1] == "edit"
    ]
    outcomes = sorted(entry["outcome"] for entry in report["results"])
    if same_values:
        assert outcomes == ["replaced" if replace_remote else "pushed", "unchanged"]
        assert len(edits) == 1
        assert json.loads(remote_path.read_bytes())["by_id"][item_id]["notes"] == _VALUE
        assert len(list(vault.audit_records())) == len(before_audit) + 2
    else:
        assert report["aborted"]
        assert outcomes == ["conflict", "conflict"]
        assert edits == []
        assert remote_path.read_bytes() == before_remote
        assert vault_path.read_bytes() == before_vault
        assert list(vault.list_entries()) == before_entries
        assert list(vault.audit_records()) == before_audit


def _declarations(*fields: str) -> str:
    return "\n".join(
        f'[[vault_secret]]\ngroup = "deploy"\nfield = "{field}"\n'
        f'source = "push-fixture://{field}"\n'
        for field in fields
    )


@pytest.fixture
def push_project(
    project_tree: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, _Provider]:
    project = project_tree(
        jobs={"deploy.py": _JOB},
        extra_files={
            "config.dev.toml": _declarations("token", "same", "differs"),
            "config.base.toml": _declarations("base_only"),
            "config.prod.toml": _declarations("prod_only"),
        },
    )
    provider = _Provider()

    def discover(registry: ProviderRegistry) -> None:
        registry.register_remote_provider(provider)

    monkeypatch.setattr(ProviderRegistry, "_discover_remote_entry_points", discover)
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY)
    monkeypatch.setenv("FUNCTUALIZE_ENV", "dev")
    return project, provider


def _put(cli_run: Any, project: Path, field: str, environment: str = "dev") -> None:
    input_file = project.parent / "value"
    input_file.write_text(_VALUE)
    result = cli_run(
        [
            "builtin",
            "vault",
            "put",
            "--group",
            "deploy",
            "--field",
            field,
            "--file",
            str(input_file),
        ],
        cwd=project,
        env={"FUNCTUALIZE_ENV": environment},
    )
    assert result.exit_code == 0, (result.stdout, result.stderr)


def test_push_one_entry_only(
    cli_run: Any, push_project: tuple[Path, _Provider]
) -> None:
    project, provider = push_project
    _put(cli_run, project, "token")
    _put(cli_run, project, "same")

    result = cli_run(
        [*_PUSH, "--group", "deploy", "--field", "token", "--json"], cwd=project
    )

    assert result.exit_code == 0, (result.stdout, result.stderr)
    (entry,) = json.loads(result.stdout)["results"]
    assert (entry["field"], entry["environment"], entry["outcome"]) == (
        "token",
        "dev",
        "pushed",
    )
    assert entry["destination"] == "push-fixture://token"
    assert provider.writes == ["token"]
    assert provider.reads == ["token", "token"]
    assert _VALUE not in result.stdout + result.stderr


@pytest.mark.parametrize("flags", [[], ["--field", "token", "--all"]])
def test_field_and_all_are_mutually_exclusive(
    cli_run: Any, push_project: tuple[Path, _Provider], flags: list[str]
) -> None:
    project, provider = push_project
    result = cli_run([*_PUSH, "--group", "deploy", *flags, "--json"], cwd=project)
    assert result.exit_code == 2, (result.stdout, result.stderr)
    assert json.loads(result.stdout)["reason"] == "field_or_all_required"
    assert provider.reads == provider.writes == []


def test_batch_requires_confirmation_and_only_lists_the_active_environment(
    cli_run: Any, push_project: tuple[Path, _Provider]
) -> None:
    project, provider = push_project
    _put(cli_run, project, "base_only", "base")
    _put(cli_run, project, "prod_only", "prod")
    for field in ("token", "same", "differs", "direct"):
        _put(cli_run, project, field)
    argv = [*_PUSH, "--group", "deploy", "--all", "--replace"]

    text = cli_run(argv, cwd=project)
    assert text.exit_code == 1, (text.stdout, text.stderr)
    assert "confirmation_required" in text.stderr
    assert "Push plan for environment dev" in text.stdout
    assert provider.writes == []

    blocked = cli_run([*argv, "--json"], cwd=project)
    assert blocked.exit_code == 1, (blocked.stdout, blocked.stderr)
    plan = json.loads(blocked.stdout)
    assert plan["reason"] == "confirmation_required"
    assert plan["environment"] == "dev"
    assert {row["field"]: row["state"] for row in plan["results"]} == {
        "token": "new",
        "same": "same",
        "differs": "differs",
        "direct": "no destination",
    }
    assert all(row["environment"] == "dev" for row in plan["results"])
    assert provider.writes == []

    pushed = cli_run([*argv, "--yes", "--json"], cwd=project)
    assert pushed.exit_code == 0, (pushed.stdout, pushed.stderr)
    assert {
        row["field"]: row["outcome"] for row in json.loads(pushed.stdout)["results"]
    } == {
        "token": "pushed",
        "same": "unchanged",
        "differs": "replaced",
        "direct": "no destination",
    }
    assert set(provider.writes) == {"token", "differs"}
    assert _VALUE not in blocked.stdout + blocked.stderr + pushed.stdout + pushed.stderr


def test_declined_batch_does_not_run_provider_writes(
    cli_run: Any, push_project: tuple[Path, _Provider], monkeypatch: pytest.MonkeyPatch
) -> None:
    project, provider = push_project
    _put(cli_run, project, "token")
    prompts = []

    def decline(message: str, *, default: bool) -> bool:
        assert provider.writes == []
        assert not default
        prompts.append(message)
        return False

    monkeypatch.setattr(functualize._cli.vault_cmd, "_interactive", lambda _: True)
    monkeypatch.setattr("click.confirm", decline)
    result = cli_run([*_PUSH, "--group", "deploy", "--all"], cwd=project)
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert prompts == ["Publish these entries?"]
    assert "push-fixture://token: new" in result.stdout
    assert provider.writes == []


@pytest.mark.skipif(sys.platform == "win32", reason="requires a POSIX terminal")
def test_terminal_lists_before_prompt_and_decline_leaves_entry_untouched(
    push_project: tuple[Path, _Provider],
) -> None:
    project, _provider = push_project
    env = {
        **os.environ,
        "HOME": str(project.parent / "home"),
        "XDG_DATA_HOME": str(project.parent / "data"),
        "XDG_CONFIG_HOME": str(project.parent / "config"),
        "XDG_CACHE_HOME": str(project.parent / "cache"),
        "XDG_STATE_HOME": str(project.parent / "state"),
    }
    func = str(Path(sys.executable).parent / "func")
    put = subprocess.run(
        [
            func,
            "builtin",
            "vault",
            "put",
            "--group",
            "deploy",
            "--field",
            "direct",
            "--stdin",
        ],
        input=_VALUE,
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert put.returncode == 0, put.stderr
    with pexpect.spawn(
        func,
        [*_PUSH, "--group", "deploy", "--all"],
        cwd=str(project),
        env=env,
        encoding="utf-8",
        timeout=30,
    ) as child:
        child.expect_exact("Push plan for environment dev:")
        child.expect_exact("--group deploy --field direct -> -: no destination")
        child.expect_exact("Publish these entries?")
        child.sendline("n")
        child.expect(pexpect.EOF)
        assert _VALUE not in child.before
    assert child.exitstatus == 1
