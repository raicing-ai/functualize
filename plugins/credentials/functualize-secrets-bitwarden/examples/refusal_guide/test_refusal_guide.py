"""The refusal guide covers every refusal, and its advice meets real reports.

Every test starts from what ``func`` actually prints: the guide is a decoder
for the plugin's own output, so a run in which the plugin is not registered
(its entry points removed) has nothing for it to decode and the assertions
fail rather than passing on a string written for the test.
"""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import functualize_secrets_bitwarden as plugin
import pytest
from tests._harness.fake_bws import FakeBws, Secret
from tests._harness.project import JourneyProject

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import refusal_guide  # noqa: E402

_ORG = "11111111-2222-3333-4444-555555555555"
_TOKEN = "0.refusal-guide.token-never-rendered"  # gitleaks:allow
_VALUE = "GUIDE-value-never-rendered"  # gitleaks:allow


def _raisable() -> set[type[Exception]]:
    exported = (getattr(plugin, name) for name in plugin.__all__)
    return {e for e in exported if isinstance(e, type) and issubclass(e, Exception)}


def _item(name: str) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "type": 1,
        "fields": [],
        "login": {"password": _VALUE, "uris": []},
    }


def _guide(*args: str) -> subprocess.CompletedProcess[str]:
    """The guide as its README runs it: a script, from this directory."""
    return subprocess.run(
        [sys.executable, str(HERE / "refusal_guide.py"), *args],
        cwd=HERE,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _sync_report(project: JourneyProject) -> str:
    """``func builtin vault sync``'s refusal text, as a user reads it."""
    run = project.func("builtin", "vault", "sync")
    assert "Traceback" not in run.stdout + run.stderr, run.stderr[-800:]
    return run.stderr


def _pw_project(source: str, tmp_path: Path, shim: Any) -> JourneyProject:
    """A project declaring one ``bwpm://`` reference behind an installed fake."""
    project = JourneyProject.create(tmp_path / "journey", source=source)
    return project.use(shim.env()).with_env_key()


def _sm_project(
    source: str,
    tmp_path: Path,
    *,
    secrets: list[Secret],
    token: str | None = _TOKEN,
    org: str | None = _ORG,
) -> JourneyProject:
    """A project declaring one ``bws://`` reference against the fake SDK."""
    bws = FakeBws(tmp_path / "bws").add_account(_TOKEN, _ORG, secrets)
    project = JourneyProject.create(tmp_path / "journey", source=source)
    project.use(bws.env())
    if token is not None:
        project.use({"BWS_ACCESS_TOKEN": token})
    if org is not None:
        project.use({"BWS_ORGANIZATION_ID": org})
    return project.with_env_key()


def test_every_refusal_a_sync_reports_has_a_remedy(
    bw_shim: Any, tmp_path: Path
) -> None:
    """The guide documents every class the plugin exports, keyed by the class a
    real sync prints — not a line written for the test."""
    project = _pw_project(
        f"bwpm://{uuid.uuid4()}/password",
        tmp_path,
        bw_shim(items=[], state="locked"),
    )

    report = _sync_report(project)

    assert "bwpm: BwSessionLockedError during fetch" in report, report[-800:]
    assert "bw unlock" in refusal_guide.remedy_for(report)
    assert {cls.__name__ for cls in refusal_guide.REMEDIES} == {
        cls.__name__ for cls in _raisable()
    }


def test_not_ready_is_answered_too(tmp_path: Path, monkeypatch: Any) -> None:
    """``bws: not ready`` is a refusal, not an exception — and the guide has it."""
    monkeypatch.delenv("BWS_ACCESS_TOKEN", raising=False)
    project = _sm_project(
        "bws://DB_PASSWORD",
        tmp_path,
        secrets=[Secret(str(uuid.uuid4()), "DB_PASSWORD", _VALUE)],
        token=None,
        org=None,
    )

    report = _sync_report(project)

    assert "bws: not ready" in report, report[-800:]
    assert plugin.ACCESS_TOKEN_VAR in refusal_guide.remedy_for(report)
    assert refusal_guide.diagnose("bws://DB_PASSWORD") == refusal_guide.NOT_READY


@pytest.mark.parametrize(
    ("source", "says"),
    [
        ("bwpm://3f2b9c81-5d4e-4a77-8b21-9c0d2e4f6a88/totp", "item id"),
        ("bwpm://deploy-token/field:api-key", "custom field 'api-key'"),
        ("bws://8a9c2f0e-1b3d-4c5e-9f70-2a1b3c4d5e6f", "secret id"),
        ("bws://DB_PASSWORD", f"${plugin.ORGANIZATION_VAR}"),
        (f"bws://DB_PASSWORD?project={_ORG}", f"project {_ORG}"),
    ],
)
def test_the_guide_parses_what_the_plugin_parses(
    source: str, says: str, bw_shim: Any, tmp_path: Path
) -> None:
    """Each grammar the guide explains is one the plugin accepts: sync reaches
    the provider with it instead of reporting the reference unregistered or
    malformed."""
    if source.startswith("bwpm://"):
        project = _pw_project(source, tmp_path, bw_shim(items=[_item("deploy-token")]))
    else:
        project = _sm_project(
            source,
            tmp_path,
            secrets=[Secret(str(uuid.uuid4()), "DB_PASSWORD", _VALUE)],
        )

    report = _sync_report(project)

    assert "no plugin registers" not in report, report[-800:]
    assert "InvalidReferenceError" not in report, report[-800:]
    assert says in refusal_guide.describe(source)


@pytest.mark.parametrize(
    "source", ["bwpm://deploy-token/pasword", "bws://K?colour=red"]
)
def test_the_guide_refuses_a_malformed_source(
    source: str, bw_shim: Any, tmp_path: Path
) -> None:
    """The guide and the plugin agree on what is malformed: the same reference
    is refused by the provider's own parser during sync."""
    kind = source.split("://", 1)[0]
    if kind == "bwpm":
        project = _pw_project(source, tmp_path, bw_shim(items=[_item("deploy-token")]))
    else:
        project = _sm_project(
            source,
            tmp_path,
            secrets=[Secret(str(uuid.uuid4()), "DB_PASSWORD", _VALUE)],
        )

    report = _sync_report(project)

    assert f"{kind}: InvalidReferenceError during fetch" in report, report[-800:]
    with pytest.raises(plugin.InvalidReferenceError):
        refusal_guide.describe(source)


def test_the_command_line_prints_the_fix(bw_shim: Any, tmp_path: Path) -> None:
    project = _pw_project(
        f"bwpm://{uuid.uuid4()}/password", tmp_path, bw_shim(items=[], state="locked")
    )
    line = next(
        line for line in _sync_report(project).splitlines() if "during fetch" in line
    ).strip()

    answered = _guide(line)
    malformed = _guide("bwpm://deploy-token/")
    unknown_scheme = _guide("op://vault/x")

    assert answered.returncode == 0, answered.stderr
    assert "bw unlock" in answered.stdout
    assert malformed.returncode == 1, malformed.stderr
    assert "No field after the '/'" in malformed.stdout
    assert unknown_scheme.returncode == 1, unknown_scheme.stderr
    assert "Expected bws:// or bwpm://" in unknown_scheme.stdout


def test_diagnose_names_the_bwpm_refusal(bw_shim: Any, tmp_path: Path) -> None:
    missing = str(uuid.uuid4())
    project = _pw_project(f"bwpm://{missing}/password", tmp_path, bw_shim(items=[]))

    report = _sync_report(project)

    assert "bwpm: ItemNotFoundError during fetch" in report, report[-800:]
    assert refusal_guide.diagnose(f"bwpm://{missing}/password").startswith(
        "ItemNotFoundError: "
    )


def test_diagnose_names_the_bws_refusal_and_never_the_value(
    tmp_path: Path, monkeypatch: Any
) -> None:
    twins = [Secret(str(uuid.uuid4()), "K", _VALUE) for _ in range(2)]
    project = _sm_project("bws://K", tmp_path, secrets=twins)
    monkeypatch.setenv(plugin.ACCESS_TOKEN_VAR, _TOKEN)
    monkeypatch.setenv(plugin.ORGANIZATION_VAR, _ORG)

    report = _sync_report(project)
    assert "bws: AmbiguousKeyError during fetch" in report, report[-800:]

    with FakeBws(tmp_path / "bws").add_account(_TOKEN, _ORG, twins).activate():
        ambiguous = refusal_guide.diagnose("bws://K")
        resolved = refusal_guide.diagnose(f"bws://{twins[0].id}")

    assert ambiguous.startswith("AmbiguousKeyError: ")
    assert resolved.startswith("ok: ")
    assert _VALUE not in report + ambiguous + resolved
