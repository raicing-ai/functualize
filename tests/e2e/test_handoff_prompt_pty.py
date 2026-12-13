"""AC-5: a live job handed off from bare ``func`` answers with a typed value.

Route R3: the inline TUI resolves the live job to a STDOUT handoff
(``FUNCTUALIZE_TUI_DEFAULT_SURFACE=stdout``), steps aside, the run's stdout
surface asks, the job receives the declared choice value, and the TUI comes
back. The handoff has no machine-format grammar (P6), so there is no
``--emit-format`` case here.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.e2e._prompt_e2e import FUNC_ARGV, env_for, make_project

pexpect = pytest.importorskip("pexpect")

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="pexpect requires a POSIX PTY"),
]


def test_a_handed_off_live_job_answers_a_select_and_the_tui_returns(
    tmp_path: Path,
) -> None:
    root = make_project(tmp_path)
    env = env_for(root, case="select")
    env["FUNCTUALIZE_TUI_DEFAULT_SURFACE"] = "stdout"
    child = pexpect.spawn(
        FUNC_ARGV[0],
        FUNC_ARGV[1:],
        cwd=str(root),
        env=env,
        timeout=30,
        dimensions=(40, 120),
    )
    try:
        child.expect("\u2581".encode())  # the shell's input box is drawn
        # Let the shell finish mounting its input before typing: keys sent
        # while Textual is still composing the screen are dropped.
        child.expect(pexpect.TIMEOUT, timeout=4)
        child.send("live_ask")
        child.expect(pexpect.TIMEOUT, timeout=1)
        child.send("\r")
        child.expect(r"Select \(number\)")
        child.send("2\r")
        child.expect(r"RESULT:'us'\|user")
        child.expect(r"\(local\)")  # the shell is back, listing jobs
    finally:
        child.terminate(force=True)
