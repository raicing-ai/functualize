"""At the levels a user runs by default, ``vault sync`` prints no secret (spec B9; K-C5).

``func`` configures the root logger at the user's ``--log-level`` with a bare
``%(message)s`` format (``src/functualize/_cli/main.py``), so every library
logger reaches stderr. botocore logs request headers and response bodies at
DEBUG, and the body of a ``GetSecretValue`` response *is* the secret.

Measured (floci 2.5.0): ``func --log-level DEBUG builtin vault sync`` prints
the synced secret and the access key id; at INFO it prints neither. That DEBUG
output is botocore's own wire logging, and the member decided it passes
through unchanged (spec D9; the README warns about it). What stays a
requirement: INFO is clean, and a job run is clean at any level because it
never calls AWS.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from ._emulator import ACCESS_KEY_ID, SECRET_ACCESS_KEY, Seeder, credentials_env
from ._journey import Project, leaks

pytestmark = pytest.mark.integration

_KEY = "44" * 32


@pytest.fixture
def project(seeder: Seeder, tmp_path: Path) -> tuple[Project, str]:
    value = f"debug-sentinel-{uuid.uuid4().hex[:12]}"
    made = Project.create(tmp_path)
    made.declare(f"aws-sm://{seeder.secret(f'debug-{uuid.uuid4().hex[:8]}', value)}")
    return made, value


def _sentinels(value: str) -> dict[str, str]:
    return {
        "the secret": value,
        "the access key id": ACCESS_KEY_ID,
        "the secret access key": SECRET_ACCESS_KEY,
    }


def test_sync_at_info_prints_no_secret(
    project: tuple[Project, str], emulator_url: str
) -> None:
    made, value = project
    env = {**credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": _KEY}

    result = made.func("--log-level", "INFO", "builtin", "vault", "sync", env=env)

    assert result.returncode == 0, result.returncode
    assert leaks({"sync at INFO": result.output}, _sentinels(value)) == []


def test_a_run_at_debug_prints_no_secret(
    project: tuple[Project, str], emulator_url: str
) -> None:
    made, value = project
    env = {**credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": _KEY}
    made.func("builtin", "vault", "sync", env=env)

    result = made.func("--log-level", "DEBUG", "db", env=env, block_network=True)

    assert result.returncode == 0
    assert leaks({"run at DEBUG": result.output}, _sentinels(value)) == []
