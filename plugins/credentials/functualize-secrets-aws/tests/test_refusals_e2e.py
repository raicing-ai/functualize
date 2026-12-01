"""Every refusal, as a user meets it: through ``func builtin vault sync`` (spec B8).

Core prints a failed entry as ``<provider>: <ExceptionClass> during fetch`` and
deliberately never the exception's text, which may carry credentials
(``src/functualize/app/utils.py``, pinned by core's own tests). So the class
name is the whole message, and each failure needs one that says what went
wrong. For every row: exit ``REFUSED`` (3), that class name, no traceback, no
secret or credential anywhere in the output, and, where the failure is one
entry's rather than the whole environment's, the good entry beside it still
syncs.

Two rows of spec B8 are not driven here: **access denied** (floci does not
enforce IAM; covered with a real botocore ``ClientError`` in ``test_errors.py``)
and **plugin not installed** (core's row; covered by the uninstall shim).
The expired SSO login is driven in ``test_readiness.py``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from ._emulator import ACCESS_KEY_ID, SECRET_ACCESS_KEY, Seeder, credentials_env
from ._journey import Project, leaks, sha

pytestmark = pytest.mark.integration

_KEY = "22" * 32
_GOOD_VALUE = "refusal-good-value-5d1c"  # gitleaks:allow
REFUSED = 3

_NEW_CLASS = (
    "B8: the plugin does not yet raise this named class (fixed by task 4.1/5.1)"
)


@dataclass(frozen=True)
class Case:
    id: str
    source: str  # "{good}" / "{binary}" / "{prefix}" are filled in per run
    expected: str
    #: The failure is the whole environment's, so no entry can sync.
    env_wide: bool = False
    env: dict[str, str] = field(default_factory=dict)
    drop: tuple[str, ...] = ()
    xfail: bool = False


CASES = [
    Case(
        "unknown-override",
        "aws-sm://{good}?porfile=prod",
        "aws-sm: UnknownOverrideError",
        xfail=True,
    ),
    Case(
        "malformed-account",
        "aws-sm://{good}?account=12",
        "aws-sm: InvalidReferenceError",
    ),
    Case(
        "account-mismatch",
        "aws-sm://{good}?account=111111111111",
        "aws-sm: AccountMismatchError",
    ),
    Case("secret-not-found", "aws-sm://{prefix}/absent", "aws-sm: SecretNotFoundError"),
    Case(
        "parameter-not-found",
        "aws-ssm:///{prefix}/absent",
        "aws-ssm: SecretNotFoundError",
    ),
    Case("binary-secret", "aws-sm://{binary}", "aws-sm: BinarySecretError", xfail=True),
    Case(
        "no-credentials",
        "aws-sm://{good}",
        "aws-sm: CredentialsNotFoundError",
        env_wide=True,
        drop=("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"),
        xfail=True,
    ),
    Case(
        "no-region",
        "aws-sm://{good}",
        "aws-sm: RegionNotSetError",
        env_wide=True,
        drop=("AWS_DEFAULT_REGION",),
        xfail=True,
    ),
    Case(
        "endpoint-unreachable",
        "aws-sm://{good}",
        "aws-sm: EndpointUnreachableError",
        env_wide=True,
        # Port 1 on loopback: refused at once, no DNS, no real host.
        env={"AWS_ENDPOINT_URL": "http://127.0.0.1:1", "AWS_MAX_ATTEMPTS": "1"},
        xfail=True,
    ),
]


@pytest.fixture(scope="module")
def seeded(seeder: Seeder) -> dict[str, str]:
    return {
        "good": seeder.secret(f"good-{uuid.uuid4().hex[:8]}", _GOOD_VALUE),
        "binary": seeder.secret(f"binary-{uuid.uuid4().hex[:8]}", b"\x00\x01binary"),
        "prefix": seeder.prefix,
    }


def _params() -> list[object]:
    return [
        pytest.param(
            case,
            id=case.id,
            marks=[pytest.mark.xfail(strict=True, reason=_NEW_CLASS)]
            if case.xfail
            else [],
        )
        for case in CASES
    ]


@pytest.mark.parametrize("case", _params())
def test_the_refusal_names_its_class_and_nothing_else(
    case: Case, seeded: dict[str, str], emulator_url: str, tmp_path: Path
) -> None:
    project = Project.create(tmp_path)
    failing = case.source.format(**seeded)
    project.declare_jobs({"db": failing, "cache": f"aws-sm://{seeded['good']}"})
    env = {**credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": _KEY, **case.env}
    for name in case.drop:
        project.env.pop(name, None)
        env.pop(name, None)

    result = project.sync("cwd", env=env)

    assert result.returncode == REFUSED, result.output
    assert f"{case.expected} during fetch" in result.output
    assert "Traceback" not in result.output
    assert (
        leaks(
            {"sync": result.output},
            {
                "the good secret": _GOOD_VALUE,
                "the access key id": ACCESS_KEY_ID,
                "the secret access key": SECRET_ACCESS_KEY,
            },
        )
        == []
    )
    if not case.env_wide:
        assert "1 synced, 1 failed" in result.output
        ran = project.func("cache", env=env)
        assert sha(_GOOD_VALUE) in ran.output, ran.output
