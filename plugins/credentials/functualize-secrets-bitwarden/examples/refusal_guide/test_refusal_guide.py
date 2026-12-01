"""The refusal guide covers every refusal, and its advice meets real reports."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from typing import Any

import functualize_secrets_bitwarden as plugin
import pytest
from tests._harness.backends import install_bw_shim
from tests._harness.fake_bws import FakeBws, Secret
from tests._harness.project import JourneyProject

sys.path.insert(0, str(Path(__file__).resolve().parent))

import refusal_guide  # noqa: E402

_ORG = "11111111-2222-3333-4444-555555555555"
_TOKEN = "0.refusal-guide.token-never-rendered"  # gitleaks:allow
_VALUE = "GUIDE-value-never-rendered"  # gitleaks:allow


def _raisable() -> set[type[Exception]]:
    exported = (getattr(plugin, name) for name in plugin.__all__)
    return {e for e in exported if isinstance(e, type) and issubclass(e, Exception)}


def test_every_exception_the_plugin_exports_has_a_remedy() -> None:
    assert set(refusal_guide.REMEDIES) == _raisable()


def test_a_real_sync_report_line_finds_its_remedy(tmp_path: Path) -> None:
    """The guide reads what sync actually prints, not a line written for it."""
    item = {"id": str(uuid.uuid4()), "name": "guide", "type": 1, "login": {}}
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{item['id']}/password"
    )
    shim = install_bw_shim(project.fakes / "bw", items=[item], state="locked")
    project.use(shim.env()).with_env_key()

    report = project.func("builtin", "vault", "sync").stderr

    assert "bw unlock" in refusal_guide.remedy_for(report), report[-800:]


def test_not_ready_is_answered_too() -> None:
    advice = refusal_guide.remedy_for("bws: not ready — its credentials are not")
    assert plugin.ACCESS_TOKEN_VAR in advice


@pytest.mark.parametrize(
    ("source", "says"),
    [
        (f"bwpm://{'3f2b9c81-5d4e-4a77-8b21-9c0d2e4f6a88'}/totp", "item id"),
        ("bwpm://deploy-token/field:api-key", "custom field 'api-key'"),
        ("bws://8a9c2f0e-1b3d-4c5e-9f70-2a1b3c4d5e6f", "secret id"),
        ("bws://DB_PASSWORD", f"${plugin.ORGANIZATION_VAR}"),
        (f"bws://DB_PASSWORD?project={_ORG}", f"project {_ORG}"),
    ],
)
def test_describe_reads_both_grammars(source: str, says: str) -> None:
    assert says in refusal_guide.describe(source)


@pytest.mark.parametrize(
    "source", ["bwpm://deploy-token/pasword", "bws://K?colour=red", "op://vault/x"]
)
def test_describe_refuses_a_malformed_source(source: str) -> None:
    with pytest.raises(plugin.InvalidReferenceError):
        refusal_guide.describe(source)


def test_the_command_line_prints_the_fix(capsys: Any) -> None:
    assert refusal_guide.main(["bwpm: ItemNotFoundError during fetch"]) == 0
    assert "bw list items" in capsys.readouterr().out
    assert refusal_guide.main(["bwpm://deploy-token/"]) == 1
    assert "No field after the '/'" in capsys.readouterr().out


def test_diagnose_names_the_bwpm_refusal(bw_shim: Any) -> None:
    bw_shim(items=[], session="guide-session")

    advice = refusal_guide.diagnose(f"bwpm://{uuid.uuid4()}/password")

    assert advice.startswith("ItemNotFoundError: ")


def test_diagnose_names_the_bws_refusal_and_never_the_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    twins = [Secret(str(uuid.uuid4()), "K", _VALUE) for _ in range(2)]
    bws = FakeBws(tmp_path / "bws").add_account(_TOKEN, _ORG, twins)
    monkeypatch.setenv(plugin.ACCESS_TOKEN_VAR, _TOKEN)
    monkeypatch.setenv(plugin.ORGANIZATION_VAR, _ORG)

    with bws.activate():
        ambiguous = refusal_guide.diagnose("bws://K")
        resolved = refusal_guide.diagnose(f"bws://{twins[0].id}")

    assert ambiguous.startswith("AmbiguousKeyError: ")
    assert resolved.startswith("ok: ")
    assert _VALUE not in ambiguous + resolved


def test_diagnose_without_a_token_says_not_ready() -> None:
    assert refusal_guide.diagnose("bws://K") == refusal_guide.NOT_READY
