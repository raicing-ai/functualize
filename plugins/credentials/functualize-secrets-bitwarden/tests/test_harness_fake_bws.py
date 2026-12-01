"""The fake SDK stands in for the real one under the real provider, in a child and in-process.

Every assertion runs ``SecretsManagerProvider`` itself — the fake is only ever
observed through the plugin, as a ``func`` child would observe it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from functualize_secrets_bitwarden import BitwardenAuthError, SecretsManagerProvider

from tests._harness.fake_bws import FakeBws, Secret

if TYPE_CHECKING:
    from pathlib import Path

TOKEN = "0.fake-machine-account.access-token-for-account-a"  # gitleaks:allow
ORG = "11111111-2222-3333-4444-555555555555"
SECRET = Secret(
    id="8a9c2f0e-1b3d-4c5e-9f70-2a1b3c4d5e6f",
    key="DB_PASSWORD",
    value="BWS-FAKE-SDK-value-4b1f-not-real",  # gitleaks:allow
)

_FETCH = (
    "from functualize_secrets_bitwarden import SecretsManagerProvider\n"
    "import sys\n"
    "try:\n"
    "    print(SecretsManagerProvider().fetch(sys.argv[1]))\n"
    "except Exception as exc:\n"
    "    print(type(exc).__name__)\n"
)


def _child(ref: str, env: dict[str, str]) -> str:
    result = subprocess.run(
        [sys.executable, "-c", _FETCH, ref],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture
def bws(tmp_path: Path) -> FakeBws:
    return FakeBws(tmp_path / "bws").add_account(TOKEN, ORG, [SECRET])


def _env(bws: FakeBws, token: str = TOKEN) -> dict[str, str]:
    return {
        **os.environ,
        **bws.env(),
        "BWS_ACCESS_TOKEN": token,
        "BWS_ORGANIZATION_ID": ORG,
    }


def test_a_child_fetches_by_uuid_and_by_key_through_the_real_provider(
    bws: FakeBws,
) -> None:
    env = _env(bws)

    assert _child(SECRET.id, env) == SECRET.value
    assert _child(SECRET.key, env) == SECRET.value
    calls = [c["call"] for c in bws.calls()]
    assert calls.count("login") == 2  # one per process
    assert "list" in calls


def test_the_call_log_never_holds_the_token(bws: FakeBws) -> None:
    _child(SECRET.id, _env(bws))

    log = (bws.root / "bws-calls.jsonl").read_text(encoding="utf-8")
    assert TOKEN not in log
    assert any(c["call"] == "login" for c in bws.calls())


def test_the_settings_the_plugin_builds_reach_the_sdk(bws: FakeBws) -> None:
    env = {
        **_env(bws),
        "BWS_API_URL": "https://bitwarden.example.test/api",
        "BWS_IDENTITY_URL": "https://bitwarden.example.test/identity",
    }

    _child(SECRET.id, env)

    settings = next(c for c in bws.calls() if c["call"] == "settings")
    assert settings["apiUrl"] == "https://bitwarden.example.test/api"
    assert settings["identityUrl"] == "https://bitwarden.example.test/identity"


def test_an_unknown_token_is_refused_as_auth(bws: FakeBws) -> None:
    assert _child(SECRET.id, _env(bws, token="0.someone.else")) == "BitwardenAuthError"


def test_activate_puts_this_process_on_the_fake_and_restores_it(
    bws: FakeBws, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BWS_ACCESS_TOKEN", TOKEN)
    before = sys.modules.get("bitwarden_sdk")

    with bws.activate():
        assert SecretsManagerProvider().fetch(SECRET.id) == SECRET.value

    assert sys.modules.get("bitwarden_sdk") is before
    assert "FUNCTUALIZE_FAKE_BWS_STATE" not in os.environ


def test_activate_refuses_an_unknown_token_like_the_real_service(
    bws: FakeBws, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BWS_ACCESS_TOKEN", "0.someone.else")

    with bws.activate(), pytest.raises(BitwardenAuthError):
        SecretsManagerProvider().fetch(SECRET.id)
