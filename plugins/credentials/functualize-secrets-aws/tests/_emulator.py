"""The local AWS emulator the integration, identity and journey tests run against.

One rule decides what a missing emulator means, and it is the reason this module
exists:

* ``FUNCTUALIZE_REQUIRE_EMULATOR=1`` (set by CI): an unreachable endpoint is a
  **failure**. A green run that silently tested nothing is how this plugin went a
  whole release with its only emulator test skipped.
* otherwise (a contributor's laptop): a **skip** whose reason names the variable
  and the exact ``docker run`` line.

The endpoint comes from ``AWS_ENDPOINT_URL``, which botocore honours by itself,
so the plugin needs no knowledge of an emulator. The image is pinned by digest
(floci 2.5.0) so a moving ``latest`` tag cannot change what CI measures.

Credentials are deliberately distinctive rather than ``test``/``test``: the
emulator accepts anything, and a value nobody would type by accident is one the
leak scans can search for without false positives.
"""

from __future__ import annotations

import os
import socket
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import pytest

#: Set to ``1`` to turn "no emulator reachable" from a skip into a failure.
REQUIRE_VAR = "FUNCTUALIZE_REQUIRE_EMULATOR"

#: floci 2.5.0, released 2026-11-15. Bump deliberately, never by tag.
PINNED_IMAGE = (
    "floci/floci@sha256:"
    "a0fbf944d7f338cc0856f1ef83831ea749ff2be71956eb7a7fce08fc21458e19"
)

#: The host port the documented local container listens on.
LOCAL_PORT = 4576

#: The account floci reports for every caller.
EMULATOR_ACCOUNT = "000000000000"

#: Sentinel credentials: accepted by the emulator, searched for by leak scans.
ACCESS_KEY_ID = "AKIAFUNCTUALIZETESTKEY"
SECRET_ACCESS_KEY = "functualize-emulator-secret-access-key-sentinel"  # gitleaks:allow
REGION = "us-east-1"

DOCKER_HINT = (
    f"docker run -d --name functualize-secrets-aws-floci "
    f"-p 127.0.0.1:{LOCAL_PORT}:4566 {PINNED_IMAGE}\n"
    f"export AWS_ENDPOINT_URL=http://localhost:{LOCAL_PORT}"
)


def endpoint() -> str:
    """The configured endpoint, or ``""``."""
    return os.environ.get("AWS_ENDPOINT_URL", "")


def reachable(url: str) -> bool:
    """Whether something accepts TCP connections at ``url``'s host and port."""
    if not url:
        return False
    parsed = urlparse(url)
    if parsed.hostname is None:
        return False
    try:
        with socket.create_connection(
            (parsed.hostname, parsed.port or 443), timeout=1.5
        ):
            return True
    except OSError:
        return False


def required() -> bool:
    return os.environ.get(REQUIRE_VAR) == "1"


def require_or_skip() -> str:
    """Return the reachable endpoint, or fail/skip per the module rule."""
    url = endpoint()
    if reachable(url):
        return url
    reason = (
        f"No AWS emulator reachable at AWS_ENDPOINT_URL={url!r}. Start one with:\n"
        f"{DOCKER_HINT}"
    )
    if required():
        pytest.fail(f"{REQUIRE_VAR}=1 and {reason}", pytrace=False)
    pytest.skip(reason)
    raise AssertionError("unreachable")  # pragma: no cover - skip raises


def credentials_env(url: str) -> dict[str, str]:
    """The environment a process needs to reach the emulator, and nothing more."""
    return {
        "AWS_ENDPOINT_URL": url,
        "AWS_ACCESS_KEY_ID": ACCESS_KEY_ID,
        "AWS_SECRET_ACCESS_KEY": SECRET_ACCESS_KEY,
        "AWS_DEFAULT_REGION": REGION,
        "AWS_EC2_METADATA_DISABLED": "true",
    }


def client(service: str, url: str) -> Any:
    """A boto3 client for seeding, built explicitly: it never reads the ambient
    chain, so seeding cannot accidentally use a developer's real identity."""
    import boto3

    return boto3.client(
        service,
        endpoint_url=url,
        region_name=REGION,
        aws_access_key_id=ACCESS_KEY_ID,
        aws_secret_access_key=SECRET_ACCESS_KEY,
    )


@dataclass
class Seeder:
    """Creates uniquely named secrets and parameters, and removes them after.

    Every name carries a per-instance uuid prefix, so a re-run against a
    long-lived container can never pass on a previous run's leftovers.
    """

    url: str
    prefix: str = field(
        default_factory=lambda: f"functualize-test/{uuid.uuid4().hex[:10]}"
    )
    _secrets: list[str] = field(default_factory=list)
    _parameters: list[str] = field(default_factory=list)

    def secret(self, suffix: str, value: str | bytes) -> str:
        """Create a Secrets Manager secret; return its name."""
        name = f"{self.prefix}/{suffix}"
        sm = client("secretsmanager", self.url)
        if isinstance(value, bytes):
            sm.create_secret(Name=name, SecretBinary=value)
        else:
            sm.create_secret(Name=name, SecretString=value)
        self._secrets.append(name)
        return name

    def parameter(self, suffix: str, value: str, *, secure: bool = False) -> str:
        """Create an SSM parameter (``String`` or ``SecureString``); return its name."""
        name = f"/{self.prefix}/{suffix}"
        client("ssm", self.url).put_parameter(
            Name=name, Value=value, Type="SecureString" if secure else "String"
        )
        self._parameters.append(name)
        return name

    def cleanup(self) -> None:
        sm = client("secretsmanager", self.url)
        ssm = client("ssm", self.url)
        for name in self._secrets:
            sm.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
        for name in self._parameters:
            ssm.delete_parameter(Name=name)
        self._secrets.clear()
        self._parameters.clear()


@pytest.fixture(scope="module")
def emulator_url() -> str:
    """The reachable endpoint; fails or skips per :data:`REQUIRE_VAR`."""
    return require_or_skip()


@pytest.fixture(scope="module")
def emulator_env(emulator_url: str) -> Iterator[str]:
    """Point this process's ambient AWS chain at the emulator for the module.

    Set through ``os.environ`` rather than ``monkeypatch`` because the
    module-scoped seeder builds clients before any function-scoped fixture runs.
    Restored exactly afterwards.
    """
    wanted = credentials_env(emulator_url)
    saved = {
        key: os.environ.get(key)
        for key in (*wanted, "AWS_PROFILE", "AWS_SESSION_TOKEN")
    }
    os.environ.pop("AWS_PROFILE", None)
    os.environ.pop("AWS_SESSION_TOKEN", None)
    os.environ.update(wanted)
    yield emulator_url
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture(scope="module")
def seeder(emulator_env: str) -> Iterator[Seeder]:
    made = Seeder(emulator_env)
    yield made
    made.cleanup()
