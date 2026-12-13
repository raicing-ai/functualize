"""Per-value identity against a real STS (spec B3; K-C4).

``test_providers.py`` proves the order of operations with fakes. These prove
the overrides *act* against floci's STS, which implements ``GetCallerIdentity``
(every caller is account ``000000000000``) and ``AssumeRole`` (research R7):

* no override uses the ambient chain;
* ``profile`` uses that profile, even when the ambient chain is empty;
* ``region`` reaches the client: the seeded value lives in ``us-east-1``, so
  asking ``eu-west-1`` finds nothing there;
* ``account`` passes on a match and refuses on a mismatch, before any value is
  read;
* ``role`` is assumed, and composes with ``account``.

Each runs for Secrets Manager and Parameter Store. Nothing is written under the
isolated home except the config the test put there.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ProfileNotFound
from functualize_secrets_aws import (
    AccountMismatchError,
    ParameterStoreProvider,
    SecretNotFoundError,
    SecretsManagerProvider,
)

from ._emulator import (
    ACCESS_KEY_ID,
    EMULATOR_ACCOUNT,
    SECRET_ACCESS_KEY,
    Seeder,
    client,
)

pytestmark = pytest.mark.integration

_VALUE = "identity-value-6e21"  # gitleaks:allow


@pytest.fixture(scope="module")
def stored(seeder: Seeder) -> dict[str, str]:
    tag = uuid.uuid4().hex[:8]
    return {
        "aws-sm": seeder.secret(f"identity-{tag}", _VALUE),
        "aws-ssm": seeder.parameter(f"identity-{tag}", _VALUE, secure=True),
    }


@pytest.fixture(scope="module")
def role_arn(emulator_env: str) -> str:
    name = f"functualize-identity-{uuid.uuid4().hex[:8]}"
    client("iam", emulator_env).create_role(
        RoleName=name,
        AssumeRolePolicyDocument=json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"AWS": "*"},
                        "Action": "sts:AssumeRole",
                    }
                ],
            }
        ),
    )
    return f"arn:aws:iam::{EMULATOR_ACCOUNT}:role/{name}"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An isolated home with one static-key profile, `idprof`."""
    aws = tmp_path / ".aws"
    aws.mkdir()
    (aws / "credentials").write_text(
        f"[idprof]\naws_access_key_id = {ACCESS_KEY_ID}\n"
        f"aws_secret_access_key = {SECRET_ACCESS_KEY}\n"
    )
    (aws / "config").write_text("[profile idprof]\nregion = us-east-1\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(aws / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(aws / "credentials"))
    return tmp_path


PROVIDERS = {"aws-sm": SecretsManagerProvider, "aws-ssm": ParameterStoreProvider}


@pytest.fixture(params=sorted(PROVIDERS))
def kind(request: pytest.FixtureRequest) -> str:
    return str(request.param)


def _fetch(kind: str, stored: dict[str, str], query: str = "") -> str:
    return PROVIDERS[kind]().fetch(stored[kind] + query)


def test_no_override_uses_the_ambient_chain(kind: str, stored: dict[str, str]) -> None:
    assert _fetch(kind, stored) == _VALUE


def test_a_profile_resolves_with_an_empty_ambient_chain(
    kind: str, stored: dict[str, str], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_ACCESS_KEY_ID")
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY")

    assert _fetch(kind, stored, "?profile=idprof") == _VALUE


def test_an_unknown_profile_is_botocores_refusal(
    kind: str, stored: dict[str, str], home: Path
) -> None:
    with pytest.raises(ProfileNotFound):
        _fetch(kind, stored, "?profile=nobody")


def test_the_region_reaches_the_client(kind: str, stored: dict[str, str]) -> None:
    assert _fetch(kind, stored, "?region=us-east-1") == _VALUE
    with pytest.raises(SecretNotFoundError):
        _fetch(kind, stored, "?region=eu-west-1")


def test_a_matching_account_passes(kind: str, stored: dict[str, str]) -> None:
    assert _fetch(kind, stored, f"?account={EMULATOR_ACCOUNT}") == _VALUE


def test_a_mismatched_account_refuses_and_names_both(
    kind: str, stored: dict[str, str]
) -> None:
    with pytest.raises(AccountMismatchError) as caught:
        _fetch(kind, stored, "?account=111111111111")

    message = str(caught.value)
    assert "111111111111" in message
    assert EMULATOR_ACCOUNT in message
    assert _VALUE not in message


def test_a_role_is_assumed_and_composes_with_account(
    kind: str, stored: dict[str, str], role_arn: str
) -> None:
    provider = PROVIDERS[kind]()

    assert provider.fetch(f"{stored[kind]}?role={role_arn}") == _VALUE
    assert (
        provider.fetch(f"{stored[kind]}?role={role_arn}&account={EMULATOR_ACCOUNT}")
        == _VALUE
    )
    assert provider._resolver._assumed, "the role was never assumed"


def test_assumed_credentials_are_never_written(
    kind: str, stored: dict[str, str], role_arn: str, home: Path
) -> None:
    before = sorted(p.relative_to(home) for p in home.rglob("*"))

    _fetch(kind, stored, f"?profile=idprof&role={role_arn}")

    after: list[Any] = sorted(p.relative_to(home) for p in home.rglob("*"))
    assert after == before
