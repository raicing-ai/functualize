"""The real ``bitwarden-sdk``, not the fake: does the provider name its failures?

Every other ``bws`` test runs on the fake SDK, which can only restate what we
believe the SDK does. These run the installed one, offline. A malformed token
fails inside the SDK, and an unreachable server is ``127.0.0.1:9``, where
nothing listens. They check two things: the calls the provider makes still
exist in this SDK version, and the SDK's own failure (a bare ``Exception`` in
2.x) reaches the user as this plugin's named class, with no token in it.

``test_packaging.py`` runs this module again with the SDK at its declared floor
(AC-4). ``FUNCTUALIZE_EXPECT_SDK`` names the version that run must have.
"""

from __future__ import annotations

import base64
import importlib.metadata
import os
import uuid

import pytest
from functualize_secrets_bitwarden import (
    BitwardenAuthError,
    SecretsManagerProvider,
    _client,
)

_NOWHERE = "https://127.0.0.1:9"
#: Shaped like a machine-account token, so the SDK gets as far as the network.
_WELL_FORMED = (
    f"0.{uuid.uuid4()}.real-sdk-secret-never-rendered-000:"  # gitleaks:allow
    + base64.b64encode(b"never-a-real-key").decode()
)
_MALFORMED = "0.real-sdk-malformed-token-never-rendered"  # gitleaks:allow


def test_this_is_the_sdk_version_the_run_asked_for() -> None:
    expected = os.environ.get("FUNCTUALIZE_EXPECT_SDK")
    installed = importlib.metadata.version("bitwarden-sdk")
    if expected:
        assert installed == expected


@pytest.mark.parametrize(
    "token", [_MALFORMED, _WELL_FORMED], ids=["malformed", "unreachable"]
)
def test_a_failed_login_is_named_and_carries_no_token(token: str) -> None:
    with pytest.raises(BitwardenAuthError) as raised:
        _client.build_client((token, f"{_NOWHERE}/api", f"{_NOWHERE}/identity"))

    error = raised.value
    assert token not in f"{error!s} {error!r}"
    assert error.__cause__ is None and error.__context__ is None, (
        "the SDK's exception, whose frames hold the token, is chained on"
    )


def test_a_fetch_against_an_unreachable_server_is_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BWS_ACCESS_TOKEN", _WELL_FORMED)
    monkeypatch.setenv("BWS_API_URL", f"{_NOWHERE}/api")
    monkeypatch.setenv("BWS_IDENTITY_URL", f"{_NOWHERE}/identity")

    with pytest.raises(BitwardenAuthError) as raised:
        SecretsManagerProvider().fetch(str(uuid.uuid4()))

    assert _WELL_FORMED not in str(raised.value)
