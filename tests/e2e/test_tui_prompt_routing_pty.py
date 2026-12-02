"""Real-terminal acceptance for the inline TUI prompt host (B2 H4–H6)."""

from __future__ import annotations

import os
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


def _spawn(project: Path) -> pexpect.spawn:
    home = project / "home"
    home.mkdir()
    env = dict(os.environ)
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        XDG_DATA_HOME=str(home / "data"),
        XDG_CACHE_HOME=str(home / "cache"),
        TERM="xterm-256color",
    )
    return pexpect.spawn(
        str(FUNC),
        cwd=str(project),
        env=env,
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
    while time.monotonic() < deadline:
        if path.exists() and (not returns_to_tui or "Type a command" in output):
            break
        try:
            output += child.read_nonblocking(size=8192, timeout=0.1)
        except pexpect.TIMEOUT:
            continue
        except pexpect.EOF:
            break
    if returns_to_tui:
        assert "Type a command" in output, "handoff did not return to the TUI"
    return path.read_text()


def _start_job(child: pexpect.spawn, name: str) -> None:
    child.expect("Type a command")
    child.send(name + "\r")
    child.expect("Ctrl\\+Enter run")
    child.send("\r")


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


def test_stdout_handoff_uses_direct_inline_widget(project_tree) -> None:
    project = _project(project_tree)
    child = _spawn(project)
    try:
        _start_job(child, "stdout_handoff")
        child.expect("Handoff region?")
        time.sleep(0.2)
        child.send("\x1b[B")
        time.sleep(0.1)
        child.send("\r")
        assert (
            _wait_for_answer(child, project / "handoff-answer.txt", returns_to_tui=True)
            == "ap"
        )
        _quit(child)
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
