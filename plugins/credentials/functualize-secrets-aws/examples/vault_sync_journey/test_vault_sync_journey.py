"""The example's README, run as written, against the emulator.

Seed → preflight → `func builtin vault sync` → `func deploy` with every network
connection refused. The fingerprints the job prints must be the seeded values',
and no output anywhere may contain a value or the emulator credentials.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

import pytest

from conftest import emulator, journey

HERE = Path(__file__).parent
DB_PASSWORD = "example-db-password-7d1f"  # gitleaks:allow
API_TOKEN = "example-api-token-c42e"  # gitleaks:allow


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


@pytest.fixture
def project(tmp_path: Path, emulator_url: str) -> tuple[object, dict[str, str]]:
    made = journey.Project.from_directory(tmp_path, HERE)
    env = {**emulator.credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": "88" * 32}
    return made, env


def test_the_published_flow_works_and_leaks_nothing(project: tuple) -> None:
    made, env = project
    seeded = made.run((sys.executable, "seed.py"), env=env)
    checked = made.run((sys.executable, "preflight.py"), env=env)
    synced = made.func("builtin", "vault", "sync", env=env)
    ran = made.func("deploy", env=env, block_network=True)

    refused = made.run(
        (sys.executable, "seed.py"),
        env={k: v for k, v in env.items() if k != "AWS_ENDPOINT_URL"},
    )
    assert refused.returncode == 2, "seed.py must never write without an emulator"
    assert seeded.returncode == 0, seeded.output
    assert checked.returncode == 0, checked.output
    assert checked.output.count("ok   ") == 2
    assert synced.returncode == 0, synced.output
    assert "2 synced" in synced.output
    assert ran.returncode == 0, ran.output
    assert f"db_password fingerprint {_fingerprint(DB_PASSWORD)}" in ran.output
    assert f"api_token fingerprint {_fingerprint(API_TOKEN)}" in ran.output
    assert ran.connections == ()
    for name, fp in (("db_password", DB_PASSWORD), ("api_token", API_TOKEN)):
        assert _fingerprint(fp) in checked.output, name
    vault_outputs = journey.vault_surfaces(made, env=env, block_network=True)
    assert set(vault_outputs) == {
        f"vault {command}{suffix}"
        for command in ("status", "list", "inspect")
        for suffix in ("", " --json")
    }
    info = made.func(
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
        ("seed", seeded),
        ("preflight", checked),
        ("sync", synced),
        ("run", ran),
        ("INFO status", info),
    ):
        surfaces[f"{name} stdout"] = outcome.stdout
        surfaces[f"{name} stderr, logs and exception text"] = outcome.stderr
    sentinels = {
        "db password": DB_PASSWORD,
        "api token": API_TOKEN,
        "secret access key": emulator.SECRET_ACCESS_KEY,
    }
    assert journey.leaks(surfaces, sentinels) == []


def test_preflight_names_each_failure_with_its_remedy(project: tuple) -> None:
    made, env = project
    assert made.run((sys.executable, "seed.py"), env=env).returncode == 0
    broken = made.root / "broken.toml"
    shutil.copy(made.root / "config.base.toml", broken)
    broken.write_text(
        broken.read_text()
        .replace('db-password"', 'absent"')
        .replace('api-token"', 'api-token?account=111111111111"')
    )

    checked = made.run((sys.executable, "preflight.py", "broken.toml"), env=env)

    assert checked.returncode == 1
    assert "SecretNotFoundError" in checked.output
    assert "AccountMismatchError" in checked.output
    assert "Refusing rather than reading a different account's value" in checked.output
