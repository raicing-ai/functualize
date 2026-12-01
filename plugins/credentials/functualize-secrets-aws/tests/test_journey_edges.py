"""The journey's edges, with the vault key from the environment (spec B7).

A missing or wrong vault key must stop ``vault sync`` **before** any AWS call:
the network guard is on and must record nothing. Scoped declarations land in
their own identities (job, ``prod`` overlay, group option), a fallback chain
falls through to the entry that answers, and a stale vault warns without
stopping the run.

The keyring rows use core's public ``FakeKeyring``: a locked keyring, no
Secret Service at all, and the ``keyring`` library not installed. Each refuses
before any AWS call, and nothing ever asks the keyring to unlock.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

import pytest

from functualize.testing import FakeKeyring

from ._emulator import Seeder, credentials_env
from ._journey import BREAK_MODULES_VAR, Project, leaks, sha

pytestmark = pytest.mark.integration

KEY_A = "aa" * 32
KEY_B = "bb" * 32
REFUSED = 3


def _value(label: str) -> str:
    return f"edge-{label}-{uuid.uuid4().hex[:10]}"


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project.create(tmp_path)


@pytest.fixture
def env(emulator_url: str) -> dict[str, str]:
    return credentials_env(emulator_url)


def test_no_key_refuses_before_any_aws_call(
    project: Project, seeder: Seeder, env: dict[str, str]
) -> None:
    project.declare(
        f"aws-sm://{seeder.secret(f'nokey-{uuid.uuid4().hex[:8]}', _value('nokey'))}"
    )

    result = project.sync("cwd", env=env, block_network=True)

    assert result.returncode == REFUSED
    assert "FUNCTUALIZE_VAULT_KEY" in result.output
    assert result.connections == ()


def test_a_wrong_key_refuses_sync_before_any_aws_call_and_the_run_too(
    project: Project, seeder: Seeder, env: dict[str, str]
) -> None:
    value = _value("wrongkey")
    project.declare(f"aws-sm://{seeder.secret(f'wrong-{uuid.uuid4().hex[:8]}', value)}")
    assert (
        project.sync("cwd", env={**env, "FUNCTUALIZE_VAULT_KEY": KEY_A}).returncode == 0
    )

    resync = project.sync(
        "cwd", env={**env, "FUNCTUALIZE_VAULT_KEY": KEY_B}, block_network=True
    )
    run = project.job(
        "cwd", env={**env, "FUNCTUALIZE_VAULT_KEY": KEY_B}, block_network=True
    )

    assert resync.returncode == REFUSED
    assert "different key" in resync.output
    assert resync.connections == ()
    assert run.returncode == REFUSED
    assert sha(value) not in run.output
    assert run.connections == ()
    assert (
        leaks({"resync": resync.output, "run": run.output}, {"the secret": value}) == []
    )


def test_an_environment_overlay_lands_in_its_own_identity(
    project: Project, seeder: Seeder, env: dict[str, str]
) -> None:
    base, prod = _value("base"), _value("prod")
    tag = uuid.uuid4().hex[:8]
    project.declare(
        f"aws-sm://{seeder.secret(f'base-{tag}', base)}",
        overlay=f"aws-sm://{seeder.secret(f'prod-{tag}', prod)}",
    )
    keyed = {**env, "FUNCTUALIZE_VAULT_KEY": KEY_A}

    synced = project.sync("cwd", env={**keyed, "FUNCTUALIZE_ENV": "prod"})
    in_prod = project.job(
        "cwd", env={**keyed, "FUNCTUALIZE_ENV": "prod"}, block_network=True
    )
    by_default = project.job("cwd", env=keyed, block_network=True)

    assert "2 synced" in synced.output
    assert sha(prod) in in_prod.output
    assert sha(base) not in in_prod.output
    assert sha(base) in by_default.output
    assert sha(prod) not in by_default.output


def test_a_group_option_syncs_and_reaches_the_groups_jobs(
    project: Project, seeder: Seeder, env: dict[str, str]
) -> None:
    job_value, group_value = _value("job"), _value("group")
    tag = uuid.uuid4().hex[:8]
    project.declare(f"aws-sm://{seeder.secret(f'job-{tag}', job_value)}")
    project.add_ops_group(f"aws-sm://{seeder.secret(f'group-{tag}', group_value)}")
    keyed = {**env, "FUNCTUALIZE_VAULT_KEY": KEY_A}

    synced = project.sync("cwd", env=keyed)
    ran = project.func("ops", "status", env=keyed, block_network=True)

    assert "--group ops --field password" in synced.output
    assert ran.returncode == 0, ran.output
    assert sha(group_value) in ran.output
    assert ran.connections == ()


def test_a_fallback_chain_falls_through_to_the_entry_that_answers(
    project: Project, seeder: Seeder, env: dict[str, str]
) -> None:
    value = _value("fallback")
    parameter = seeder.parameter(f"fallback-{uuid.uuid4().hex[:8]}", value)
    project.declare(f"aws-sm://{seeder.prefix}/absent | aws-ssm://{parameter}")
    keyed = {**env, "FUNCTUALIZE_VAULT_KEY": KEY_A}

    synced = project.sync("cwd", env=keyed)
    ran = project.job("cwd", env=keyed, block_network=True)

    assert synced.returncode == 0, synced.output
    assert "(aws-ssm)" in synced.output
    assert sha(value) in ran.output


def test_a_stale_vault_warns_and_the_app_runs_on(
    project: Project, seeder: Seeder, env: dict[str, str]
) -> None:
    """Staleness is a `remote_first()` app's warning: an app that declares no
    remote source has nothing it could sync, so core gives it no threshold."""
    value = _value("stale")
    project.declare(f"aws-sm://{seeder.secret(f'stale-{uuid.uuid4().hex[:8]}', value)}")
    keyed = {**env, "FUNCTUALIZE_VAULT_KEY": KEY_A}
    assert project.sync("app", env=keyed).returncode == 0
    time.sleep(1.2)

    ran = project.job(
        "app", env={**keyed, "FUNCTUALIZE_VAULT_MAX_AGE": "1s"}, block_network=True
    )

    assert ran.returncode == 0, ran.output
    assert "past the 1s staleness threshold" in ran.output
    assert sha(value) in ran.output
    assert ran.connections == ()


@pytest.mark.parametrize(
    ("state", "extra", "remedy"),
    [
        ("locked", {}, "func builtin vault unlock"),
        ("absent", {}, "functualize[keychain]"),
        ("unlocked", {BREAK_MODULES_VAR: "keyring"}, "functualize[keychain]"),
    ],
    ids=["keyring-locked", "keyring-absent", "keyring-extra-not-installed"],
)
def test_an_unusable_keyring_refuses_before_any_aws_call(
    project: Project,
    seeder: Seeder,
    env: dict[str, str],
    tmp_path: Path,
    state: str,
    extra: dict[str, str],
    remedy: str,
) -> None:
    project.declare(
        f"aws-sm://{seeder.secret(f'kr-{uuid.uuid4().hex[:8]}', _value('kr'))}"
    )
    keyring = FakeKeyring(
        tmp_path / "keyring", state=state, key=None if state == "absent" else KEY_A
    )

    result = project.sync(
        "cwd", env={**env, **keyring.env(), **extra}, block_network=True
    )

    assert result.returncode == REFUSED
    assert remedy in result.output
    assert result.connections == ()
    assert "unlock" not in keyring.calls()
