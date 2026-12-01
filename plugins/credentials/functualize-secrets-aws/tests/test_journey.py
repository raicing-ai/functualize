"""The whole user journey, every source × every door (spec B5, B6, B9; K-C3).

Each cell: an empty vault → ``vault sync`` against the emulator → the job reads
the value on a **cold** discovery cache → the job reads it again on a **warm**
cache with every outbound connection refused, and makes none (ADR-016: a run
reads the vault, never the network). At every step nothing a user can see —
stdout, stderr, ``vault status``/``list`` plain and ``--json`` — carries the
secret or the credentials that fetched it.

This module holds the cells whose vault key comes from
``FUNCTUALIZE_VAULT_KEY``. The keyring half of the cross-product needs core's
public ``FakeKeyring`` and lands once that is on master (tasks.md wave 9).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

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


@pytest.mark.parametrize("door", DOORS)
@pytest.mark.parametrize("kind", SOURCES)
def test_sync_then_read_cold_then_warm_offline(
    kind: str, door: str, seeder: Seeder, emulator_url: str, tmp_path: Path
) -> None:
    value = f"journey-{kind}-{uuid.uuid4().hex[:12]}"
    sentinels = {
        "the secret": value,
        "the access key id": ACCESS_KEY_ID,
        "the secret access key": SECRET_ACCESS_KEY,
    }
    project = Project.create(tmp_path)
    project.declare(_declare(seeder, kind, value))
    env = {**credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": _KEY}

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
    surfaces = {
        "sync": synced.output,
        "cold run": cold.output,
        "warm run": warm.output,
        **vault_surfaces(project, env=env, block_network=True),
    }
    assert leaks(surfaces, sentinels) == []
