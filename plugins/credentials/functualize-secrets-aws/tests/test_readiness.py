"""Readiness tells the truth about per-value identity (spec B4; research R3).

``vault sync`` asks ``is_ready()`` before every fetch and, on ``False``, skips
the fetch and reports "credentials are not present in the environment". The
plugin answers from the **ambient** chain only, so a value that names its own
``?profile=`` is judged by a chain it does not use.

Measured before the fix, through ``func builtin vault sync`` (floci 2.5.0):

* ``?profile=`` with static keys, empty ambient chain → ``aws-sm: not ready —
  its credentials are not present in the environment``; nothing fetched.
* ambient SSO profile, token expired → ``aws-sm: UnauthorizedSSOTokenError during
  fetch``, preceded on stderr by botocore's warning and a full traceback.
* ``?profile=<sso>`` with that expired token, empty ambient chain →
  ``not ready — … not present``: an expired login reported as an absent one.

Every case runs with the network guard on: none of them may need the network
to reach its verdict (the SSO cases), or may need more than the emulator.

botocore's own warning and traceback on a failed SSO refresh are its logging,
passed through by decision (spec D9), so these tests assert the class name and
the absence of the token, not the absence of a traceback.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

import pytest

from ._emulator import ACCESS_KEY_ID, SECRET_ACCESS_KEY, Seeder
from ._journey import Project, leaks, sha

pytestmark = pytest.mark.integration

_KEY = "11" * 32
_START_URL = "https://example.awsapps.com/start"
_SSO_TOKEN = "functualize-expired-sso-token-sentinel"  # gitleaks:allow

_R3 = (
    "R3: is_ready() reads only the ambient chain and cannot see a per-value "
    "profile (fixed by task 5.1; remove this marker then)"
)
_R3_SSO = (
    "R3/B8: an expired SSO login surfaces as botocore's class, or as 'not "
    "present', with a traceback on stderr (fixed by task 5.1)"
)


def _static_profile(project: Project, name: str) -> None:
    aws = project.home / ".aws"
    aws.mkdir(exist_ok=True)
    (aws / "credentials").write_text(
        f"[{name}]\naws_access_key_id = {ACCESS_KEY_ID}\n"
        f"aws_secret_access_key = {SECRET_ACCESS_KEY}\n"
    )
    (aws / "config").write_text(f"[profile {name}]\nregion = us-east-1\n")


def _expired_sso_profile(project: Project, name: str) -> None:
    """An SSO profile whose cached token expired in 2020 — no network needed."""
    aws = project.home / ".aws"
    cache = aws / "sso" / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    (aws / "config").write_text(
        f"[profile {name}]\nsso_start_url = {_START_URL}\nsso_region = us-east-1\n"
        "sso_account_id = 123456789012\nsso_role_name = Dev\nregion = us-east-1\n"
    )
    token_file = hashlib.sha1(_START_URL.encode()).hexdigest() + ".json"  # noqa: S324 - botocore's cache key
    (cache / token_file).write_text(
        json.dumps(
            {
                "startUrl": _START_URL,
                "region": "us-east-1",
                "accessToken": _SSO_TOKEN,
                "expiresAt": "2020-01-01T00:00:00Z",
            }
        )
    )


@pytest.fixture
def secret(seeder: Seeder) -> tuple[str, str]:
    value = "readiness-value-0b7e"
    return seeder.secret(f"readiness-{uuid.uuid4().hex[:8]}", value), value


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project.create(tmp_path)


def _env(emulator_url: str, **extra: str) -> dict[str, str]:
    return {"AWS_ENDPOINT_URL": emulator_url, "FUNCTUALIZE_VAULT_KEY": _KEY, **extra}


@pytest.mark.xfail(strict=True, reason=_R3)
def test_a_value_naming_its_own_profile_syncs_with_an_empty_ambient_chain(
    project: Project, secret: tuple[str, str], emulator_url: str
) -> None:
    name, value = secret
    _static_profile(project, "journeyprof")
    project.declare(f"aws-sm://{name}?profile=journeyprof")

    synced = project.sync("cwd", env=_env(emulator_url))
    ran = project.job("cwd", env=_env(emulator_url))

    assert synced.returncode == 0, synced.output
    assert sha(value) in ran.output


@pytest.mark.xfail(strict=True, reason=_R3_SSO)
def test_an_expired_ambient_sso_login_is_named_without_a_traceback(
    project: Project, secret: tuple[str, str], emulator_url: str
) -> None:
    name, _ = secret
    _expired_sso_profile(project, "ssoprof")
    project.declare(f"aws-sm://{name}")

    result = project.sync(
        "cwd", env=_env(emulator_url, AWS_PROFILE="ssoprof"), block_network=True
    )

    assert result.returncode != 0
    assert "aws-sm: SsoSessionExpiredError during fetch" in result.output
    assert result.connections == ()
    assert leaks({"sync": result.output}, {"sso token": _SSO_TOKEN}) == []


@pytest.mark.xfail(strict=True, reason=_R3_SSO)
def test_an_expired_sso_login_named_per_value_is_not_called_absent(
    project: Project, secret: tuple[str, str], emulator_url: str
) -> None:
    name, _ = secret
    _expired_sso_profile(project, "ssoprof")
    project.declare(f"aws-sm://{name}?profile=ssoprof")

    result = project.sync("cwd", env=_env(emulator_url), block_network=True)

    assert result.returncode != 0
    assert "aws-sm: SsoSessionExpiredError during fetch" in result.output
    assert "not present" not in result.output
    assert result.connections == ()


def test_today_an_expired_login_never_leaks_its_token(
    project: Project, secret: tuple[str, str], emulator_url: str
) -> None:
    """What already holds, and must keep holding through the fix."""
    name, _ = secret
    _expired_sso_profile(project, "ssoprof")
    project.declare(f"aws-sm://{name}")

    result = project.sync(
        "cwd", env=_env(emulator_url, AWS_PROFILE="ssoprof"), block_network=True
    )

    assert leaks({"sync": result.output}, {"sso token": _SSO_TOKEN}) == []
    assert result.connections == ()
