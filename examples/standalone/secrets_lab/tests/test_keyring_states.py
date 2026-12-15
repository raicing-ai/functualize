"""Step 7: test what your project does in each keyring state.

On a workstation the vault key usually lives in the OS keyring, and a keyring is
not always open: it can be locked, empty, or not there at all. Each of those is
a different answer from a run, and a test must never produce them by locking or
prompting on the machine's real keyring.

`functualize.testing.FakeKeyring` is a stand-in Secret Service (the Linux
keyring) that a test configures by state. functualize's real keyring code runs
on top of it — so what this file asserts is what a user's run would do.

    activate()  this process (an embedding FunctualizeApp, as here)
    env()       a `func` child process (merge into its environment)
    calls()     what the run touched — "unlock" means it asked to unlock
    locked      the state after the run
    stored_key  the vault key the keyring holds now, or None
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from functualize.app import FunctualizeApp, JobSources
from functualize.app.core import request_for
from functualize.app.vault import (
    VaultEntryUnreadableError,
    VaultIdentity,
    vault_init,
    vault_put,
)
from functualize.testing import FakeKeyring, FakeKeyringState

pytest.importorskip("keyring", reason="the keyring extra is not installed")
pytestmark = pytest.mark.skipif(
    sys.platform in ("darwin", "win32"),
    reason="FakeKeyring stands in for the Linux Secret Service",
)

_ROOT = Path(__file__).parent.parent

#: The vault key the keyring holds. 64 hex characters, as `vault keygen` prints.
_KEY = "ab" * 32
_TOKEN = "lab-keyring-token-31e9-not-a-real-credential"  # gitleaks:allow
_REPORT_TOKEN = VaultIdentity("job", "report", "token")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`report`'s token stored in the vault, then the env key taken away.

    Storing uses the environment key; running does not have it — so a run can
    only open the vault through the keyring, which is what is under test.
    """
    work = tmp_path / "lab"
    (work / ".functualize").mkdir(parents=True)
    (work / "jobs").mkdir()
    shutil.copy(_ROOT / "jobs" / "report.py", work / "jobs" / "report.py")
    # For the `func` child: where this project's jobs are.
    (work / "pyproject.toml").write_text(
        '[tool.functualize]\njobs_directories = ["jobs"]\n'
    )
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY)
    monkeypatch.chdir(work)

    vault_init(key_source="env")
    vault_put(_app(work), _REPORT_TOKEN, _TOKEN)

    monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
    return work


def _app(project: Path) -> FunctualizeApp:
    return FunctualizeApp(
        "secrets-lab",
        job_sources=JobSources(directories=[str(project / "jobs")], lazy=False),
    )


def test_an_unlocked_keyring_lets_the_run_read_its_secret(
    project: Path, tmp_path: Path
) -> None:
    keyring = FakeKeyring(tmp_path / "keyring", state="unlocked", key=_KEY)

    with keyring.activate():
        result = _app(project).execute(request_for("report"))

    assert result.return_value == "report written to ./out"
    assert keyring.stored_key == _KEY
    assert "get_secret" in keyring.calls()
    assert "unlock" not in keyring.calls()


@pytest.mark.parametrize(
    ("state", "says"),
    [("locked", "keyring is locked"), ("absent", "no OS keyring is reachable")],
)
def test_a_closed_keyring_refuses_and_never_asks_to_unlock(
    state: FakeKeyringState, says: str, project: Path, tmp_path: Path
) -> None:
    """A run never prompts: a locked keyring is a refusal that names the way
    out, and opening it stays a deliberate `func builtin vault unlock`."""
    keyring = FakeKeyring(tmp_path / "keyring", state=state, key=_KEY)

    with keyring.activate(), pytest.raises(VaultEntryUnreadableError, match=says):
        _app(project).execute(request_for("report"))

    assert "unlock" not in keyring.calls()
    assert keyring.locked is (state == "locked")
    assert keyring.stored_key == (_KEY if state == "locked" else None)


def test_the_same_refusal_from_a_func_process(project: Path, tmp_path: Path) -> None:
    """`env()` is the door for a child: merge it into the child's environment."""
    keyring = FakeKeyring(tmp_path / "keyring", state="locked", key=_KEY)
    func = Path(sys.executable).parent / "func"

    run = subprocess.run(  # noqa: S603
        [str(func), "report"],
        cwd=project,
        env={**os.environ, **keyring.env()},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert run.returncode != 0
    assert "keyring is locked" in run.stderr
    assert _TOKEN not in run.stdout + run.stderr
    assert keyring.calls()[0] == "import"  # the child loaded the fake
    assert keyring.locked is True
