"""No log level makes ``vault sync`` print a secret (spec B9; K-C5).

``func`` configures the root logger at the user's ``--log-level`` with a bare
``%(message)s`` format (``src/functualize/_cli/main.py``), so every library
logger reaches stderr. botocore logs request headers and response bodies at
DEBUG, and the body of a ``GetSecretValue`` response *is* the secret.

Measured before any fix (floci 2.5.0): ``func --log-level DEBUG builtin vault
sync`` printed the synced secret and the access key id; at INFO it printed
neither. A job run at DEBUG never touches AWS and leaked nothing.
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


@pytest.mark.parametrize(
    "level",
    [
        "INFO",
        pytest.param(
            "DEBUG",
            marks=pytest.mark.xfail(
                strict=True,
                reason=(
                    "R11: botocore's DEBUG log of the response body reaches stderr "
                    "through func's root logger (fix decided at the wave-2 checkpoint)"
                ),
            ),
        ),
    ],
)
def test_sync_prints_no_secret_at_any_log_level(
    project: tuple[Project, str], emulator_url: str, level: str
) -> None:
    made, value = project
    env = {**credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": _KEY}

    result = made.func("--log-level", level, "builtin", "vault", "sync", env=env)

    assert result.returncode == 0, result.returncode
    assert leaks({f"sync at {level}": result.output}, _sentinels(value)) == []


def test_a_run_at_debug_prints_no_secret(
    project: tuple[Project, str], emulator_url: str
) -> None:
    made, value = project
    env = {**credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": _KEY}
    made.func("builtin", "vault", "sync", env=env)

    result = made.func("--log-level", "DEBUG", "db", env=env, block_network=True)

    assert result.returncode == 0
    assert leaks({"run at DEBUG": result.output}, _sentinels(value)) == []
