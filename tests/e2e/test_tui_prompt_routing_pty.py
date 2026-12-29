"""Real-terminal acceptance for the inline TUI prompt host (B2 H4–H6)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pexpect
import pytest

FUNC = Path(sys.executable).parent / "func"
JOBS = Path(__file__).parent / "fixtures" / "prompt_routing_tui" / "jobs.py"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="requires a Unix PTY"),
]


def _project(project_tree) -> Path:
    return project_tree(jobs={"jobs.py": JOBS.read_text()}, convention_dirs=True)


def _env(project: Path) -> dict[str, str]:
    home = project / "home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ)
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        XDG_DATA_HOME=str(home / "data"),
        XDG_CACHE_HOME=str(home / "cache"),
        XDG_STATE_HOME=str(home / "state"),
        PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring",
        DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent/functualize-test-bus",
        TERM="xterm-256color",
    )
    return env


def _spawn(project: Path) -> pexpect.spawn:
    return pexpect.spawn(
        str(FUNC),
        cwd=str(project),
        env=_env(project),
        timeout=20,
        encoding="utf-8",
        dimensions=(30, 100),
    )


def _wait_for_answer(
    child: pexpect.spawn, path: Path, *, returns_to_tui: bool = False
) -> str:
    """Drain the PTY while the TUI repaints; an unread PTY can block it."""
    deadline = time.monotonic() + 10
    output = ""
    answered = False
    while time.monotonic() < deadline:
        if path.exists() and not answered and path.read_text():
            # write_text creates the file before its content is visible.
            answered = True
            output = ""  # only a redraw after the answer proves the return
        if answered and (not returns_to_tui or "func — functualize" in output):
            break
        try:
            output += child.read_nonblocking(size=8192, timeout=0.1)
        except pexpect.TIMEOUT:
            continue
        except pexpect.EOF:
            break
    if returns_to_tui:
        assert "func — functualize" in output, "handoff did not return to the TUI"
    return path.read_text()


def _start_job(child: pexpect.spawn, name: str) -> None:
    child.expect("Type a command")
    child.send(name + "\r")
    child.expect("Ctrl\\+Enter run")
    child.send("\r")


def _expect_phase(child: pexpect.spawn, phase: str) -> None:
    """Match a live value whether Rich styles its parts or NO_COLOR is set."""
    sgr = r"(?:\x1b\[[0-9;]*m)*"
    child.expect(rf"phase{sgr}={sgr}{phase}")


def _read_for(child: pexpect.spawn, seconds: float) -> str:
    """Everything the program draws in the next ``seconds``."""
    output = ""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            output += child.read_nonblocking(size=8192, timeout=0.1)
        except pexpect.TIMEOUT:
            continue
    return output


def _quit(child: pexpect.spawn) -> None:
    child.sendcontrol("q")
    child.expect(pexpect.EOF)
    child.close()
    assert child.exitstatus == 0


def test_panel_prompt_is_answered_by_keys_in_bare_func(project_tree) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, "panel")
        child.expect("Panel region?")
        child.expect("ap")
        time.sleep(0.2)  # let Textual finish mounting and focus the option list
        child.send("\x1b[B")
        time.sleep(0.1)
        child.send("\r")
        assert _wait_for_answer(child, project / "panel-answer.txt") == "ap"
        _quit(child)
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()


def test_stdout_handoff_answers_a_text_prompt(project_tree) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, "stdout_handoff_text")
        # The H2 zone and the stdin fallback share the plain presentation since
        # ADR-048, so the prompt line no longer tells them apart; that the
        # handoff attaches the zone is asserted in-process by
        # tests/_cli/test_orchestrator_handoff.py. This proves the answer.
        child.expect(r"Handoff label\? \[Sage\]: ")
        time.sleep(0.2)
        child.send("Ada\r")
        assert (
            _wait_for_answer(
                child, project / "handoff-text-answer.txt", returns_to_tui=True
            )
            == "Ada"
        )
        _quit(child)
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()


@pytest.mark.xfail(
    strict=True,
    reason="the STDOUT zone picks a choice by its number, not with arrow keys",
)
def test_stdout_handoff_select_uses_typed_choice_keys(project_tree) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, "stdout_handoff")
        child.expect("Handoff region?")
        time.sleep(0.2)
        child.send("\x1b[B")
        time.sleep(0.1)
        child.send("\r")
        answer = _wait_for_answer(child, project / "handoff-answer.txt")
        _quit(child)
        assert answer == "ap"
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()


@pytest.mark.parametrize(
    ("job", "question", "marker"),
    [
        ("required_tty", "Exclusive name?", "required-answer.txt"),
        ("optional_modal", "Optional name?", "optional-modal.txt"),
    ],
)
def test_job_owned_modal_answers_during_handoff(
    project_tree, job: str, question: str, marker: str
) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, job)
        child.expect("job-owned terminal")
        child.expect(question)
        time.sleep(0.2)
        child.send("Ada\r")
        assert _wait_for_answer(child, project / marker, returns_to_tui=True) == "Ada"
        _quit(child)
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()


def test_optional_tty_without_run_returns_to_tui(project_tree) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, "optional_plain")
        assert (
            _wait_for_answer(child, project / "optional-plain.txt", returns_to_tui=True)
            == "handle"
        )
        _quit(child)
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()


def test_optional_tty_has_a_handle_directly_and_none_off_terminal(project_tree) -> None:
    project = _project(project_tree)
    marker = project / "optional-plain.txt"
    child = pexpect.spawn(
        str(FUNC),
        ["optional_plain"],
        cwd=str(project),
        env=_env(project),
        timeout=20,
        encoding="utf-8",
    )
    try:
        child.expect(pexpect.EOF)
        child.close()
        assert child.exitstatus == 0
        assert marker.read_text() == "handle"
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()

    marker.unlink()
    proc = subprocess.Popen(
        [str(FUNC), "optional_plain"],
        cwd=project,
        env=_env(project),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        proc.wait(timeout=10)  # stdin stays open and unwritten
        _stdout, stderr = proc.communicate(timeout=2)
        assert proc.returncode == 0, stderr.decode()
        assert marker.read_text() == "none"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.parametrize(
    ("job", "question", "marker", "returns_to_tui"),
    [
        ("live_panel", "Panel live name?", "live-panel.txt", False),
        ("live_stdout", "Stdout live name?", "live-stdout.txt", True),
    ],
)
def test_live_updates_resume_after_text_prompt(
    project_tree, job: str, question: str, marker: str, returns_to_tui: bool
) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, job)
        _expect_phase(child, "before")
        child.expect(re.escape(f"{question}: " if returns_to_tui else question))
        while_open = _read_for(child, 1.2)
        assert "during" not in while_open, "live output was drawn under the question"
        child.send("Ada\r")
        _expect_phase(child, "after")
        assert (
            _wait_for_answer(child, project / marker, returns_to_tui=returns_to_tui)
            == "Ada"
        )
        _quit(child)
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()


@pytest.mark.xfail(
    strict=True,
    reason="the STDOUT zone picks a choice by its number, not with arrow keys",
)
def test_live_stdout_select_has_typed_choice_semantics(project_tree) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, "live_stdout_select")
        _expect_phase(child, "before")
        child.expect("Stdout live region?")
        child.send("\x1b[B\r")
        _expect_phase(child, "after")
        answer = _wait_for_answer(
            child, project / "live-stdout-select.txt", returns_to_tui=True
        )
        _quit(child)
        assert answer == "ap"
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()
