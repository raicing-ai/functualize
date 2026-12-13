"""The whole user journey, every source × every door (spec B5, B6, B9; K-C3).

Each cell: an empty vault → ``vault sync`` against the emulator → the job reads
the value on a **cold** discovery cache → the job reads it again on a **warm**
cache with every outbound connection refused, and makes none (ADR-016: a run
reads the vault, never the network). At every step nothing a user can see —
stdout, stderr, ``vault status``/``list`` plain and ``--json`` — carries the
secret or the credentials that fetched it.

The vault key comes from ``FUNCTUALIZE_VAULT_KEY`` or from the OS keyring.
The keyring is core's public ``FakeKeyring`` (``functualize.testing``): the real
``keyring`` backend and functualize's real adapter run on top of a fake Secret
Service, so no test ever touches the machine's keyring. 3 sources × 3 doors ×
2 key sources = 18 journeys.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from functualize.testing import FakeKeyring

from ._emulator import ACCESS_KEY_ID, SECRET_ACCESS_KEY, Seeder, credentials_env
from ._journey import DOORS, Project, leaks, sha, vault_surfaces

pytestmark = pytest.mark.integration

_KEY = "33" * 32

SOURCES = ("aws-sm", "aws-ssm-string", "aws-ssm-securestring")


def _declare(seeder: Seeder, kind: str, value: str) -> str:
    suffix = f"journey-{uuid.uuid4().hex[:8]}"
    if kind == "aws-sm":
        return f"aws-sm://{seeder.secret(suffix, value)}"
    secure = kind == "aws-ssm-securestring"
    return f"aws-ssm://{seeder.parameter(suffix, value, secure=secure)}"


KEY_SOURCES = ("env", "keyring")


def _key_env(source: str, tmp_path: Path) -> tuple[dict[str, str], FakeKeyring | None]:
    if source == "env":
        return {"FUNCTUALIZE_VAULT_KEY": _KEY}, None
    keyring = FakeKeyring(tmp_path / "keyring", state="unlocked", key=_KEY)
    return keyring.env(), keyring


@pytest.mark.parametrize("key_source", KEY_SOURCES)
@pytest.mark.parametrize("door", DOORS)
@pytest.mark.parametrize("kind", SOURCES)
def test_sync_then_read_cold_then_warm_offline(
    kind: str,
    door: str,
    key_source: str,
    seeder: Seeder,
    emulator_url: str,
    tmp_path: Path,
) -> None:
    value = f"journey-{kind}-{uuid.uuid4().hex[:12]}"
    sentinels = {
        "the secret": value,
        "the access key id": ACCESS_KEY_ID,
        "the secret access key": SECRET_ACCESS_KEY,
    }
    project = Project.create(tmp_path)
    project.declare(_declare(seeder, kind, value))
    key_env, keyring = _key_env(key_source, tmp_path)
    env = {**credentials_env(emulator_url), **key_env}

    synced = project.sync(door, env=env)
    cold = project.job(door, env=env)
    warm = project.job(door, env=env, block_network=True)

    assert synced.returncode == 0, synced.output
    assert "synced" in synced.output
    assert cold.returncode == 0, cold.output
    assert sha(value) in cold.output
    assert warm.returncode == 0, warm.output
    assert sha(value) in warm.output
    assert warm.connections == (), "a run reached for the network"
    if door != "app":
        cache = project.home / ".cache"
        assert any(cache.rglob("*")), (
            "the second run had no discovery cache to be warm on"
        )
    for outcome in (synced, cold, warm):
        assert "Traceback" not in outcome.output
    vault_outputs = vault_surfaces(project, env=env, block_network=True)
    assert set(vault_outputs) == {
        f"vault {command}{suffix}"
        for command in ("status", "list", "inspect")
        for suffix in ("", " --json")
    }
    info = project.func(
        "--log-level",
        "INFO",
        "builtin",
        "vault",
        "status",
        env=env,
        block_network=True,
    )
    assert info.returncode == 0
    surfaces = {**vault_outputs}
    for name, outcome in (
        ("sync", synced),
        ("cold run", cold),
        ("warm run", warm),
        ("INFO status", info),
    ):
        surfaces[f"{name} stdout"] = outcome.stdout
        surfaces[f"{name} stderr, logs and exception text"] = outcome.stderr
    assert leaks(surfaces, sentinels) == []
    if keyring is not None:
        calls = keyring.calls()
        assert "get_secret" in calls, "the key did not come from the keyring"
        assert "unlock" not in calls, "a run asked the keyring to unlock"
