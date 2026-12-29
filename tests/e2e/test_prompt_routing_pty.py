"""Real-terminal acceptance for the direct CLI prompt host (B2 H1/H3)."""

from __future__ import annotations

import builtins
import json
import os
import pty
import select
import shlex
import subprocess
import sys
from pathlib import Path

import pexpect
import pytest
from textual.app import App as TextualApp

from functualize._app.state import AppState
from functualize._cli.scaffold.generator import ScaffoldGenerator
from functualize.app.core import FunctualizeApp, request_for
from functualize.job import RunContext, RunStatus

FIXTURE = Path(__file__).parent / "fixtures" / "prompt_routing_cli" / "deploy.py"
FUNC = Path(sys.executable).parent / "func"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="requires a Unix PTY"),
]


def _env(tmp_path: Path, **changes: str) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ)
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        XDG_DATA_HOME=str(home / "data"),
        XDG_CACHE_HOME=str(home / "cache"),
        TERM="xterm-256color",
    )
    env.update(changes)
    return env


def _spawn(tmp_path: Path, *args: str, **env_changes: str) -> pexpect.spawn:
    child = pexpect.spawn(
        str(FUNC),
        [str(FIXTURE), *args],
        cwd=str(tmp_path),
        env=_env(tmp_path, **env_changes),
        timeout=20,
        dimensions=(24, 80),
        encoding="utf-8",
    )
    return child


def _guard_headless(tmp_path: Path, env: dict[str, str]) -> Path:
    """Leave proof if a headless child calls input or constructs a Textual app."""
    guard = tmp_path / "guard"
    guard.mkdir(exist_ok=True)
    marker = guard / "terminal-use.txt"
    (guard / "sitecustomize.py").write_text(
        "import builtins, getpass, os\n"
        "from pathlib import Path\n"
        "from textual.app import App\n"
        "def forbidden(*args, **kwargs):\n"
        "    Path(os.environ['PROMPT_SENTINEL']).write_text('terminal used')\n"
        "    raise AssertionError('headless run used the terminal')\n"
        "builtins.input = forbidden\n"
        "getpass.getpass = forbidden\n"
        "App.__init__ = forbidden\n"
    )
    env["PROMPT_SENTINEL"] = str(marker)
    env["PYTHONPATH"] = str(guard) + os.pathsep + env.get("PYTHONPATH", "")
    return marker


def _finish(child: pexpect.spawn) -> str:
    try:
        child.expect(pexpect.EOF)
        return child.before
    finally:
        if child.isalive():
            child.terminate(force=True)
        child.close()


@pytest.mark.parametrize("warm", [False, True], ids=["cold", "warm"])
def test_shape_job_is_answered_by_widget_keys(tmp_path: Path, warm: bool) -> None:
    """The actual `func <file> run` path answers both intents, including a warm boot."""
    for attempt in range(2 if warm else 1):
        child = _spawn(tmp_path, "run")
        try:
            child.expect("Deploy to production?")
            child.send("yes\r")
            child.expect("Which region?")
            child.send("\x1b[B\r")
            transcript = _finish(child)
            assert child.exitstatus == 0, (attempt, transcript)
            assert "region=eu-west-1" in transcript
            assert "Traceback" not in transcript
            assert "falling back to CLI" not in transcript
        finally:
            if child.isalive():
                child.terminate(force=True)


@pytest.mark.parametrize(
    ("term", "width", "extra_env"),
    [
        ("dumb", 80, {}),
        ("xterm-256color", 40, {}),
        ("xterm-256color", 80, {"NO_COLOR": "1"}),
        ("xterm-256color", 80, {"CI": "1"}),
    ],
)
def test_terminal_variants_still_answer(
    tmp_path: Path, term: str, width: int, extra_env: dict[str, str]
) -> None:
    child = _spawn(tmp_path, "run", TERM=term, **extra_env)
    child.setwinsize(24, width)
    try:
        child.expect("Deploy to production?")
        child.send("yes\r")
        child.expect("Which region?")
        if term == "dumb":
            child.send("2\r")
        else:
            child.send("\x1b[B\r")
        transcript = _finish(child)
        assert child.exitstatus == 0, transcript
        assert "region=eu-west-1" in transcript
        if width == 40:
            assert "Which region?" in transcript
    finally:
        if child.isalive():
            child.terminate(force=True)


@pytest.mark.parametrize("key", ["c", "d"], ids=["ctrl-c", "eof"])
def test_interrupt_mid_prompt_cancels_without_guessing_default(
    tmp_path: Path, key: str
) -> None:
    child = _spawn(tmp_path, "run", **({"TERM": "dumb"} if key == "d" else {}))
    try:
        child.expect("Deploy to production?")
        child.sendcontrol(key)
        transcript = _finish(child)
        assert "region=" not in transcript
        assert "Traceback" not in transcript
        assert "cancelled" in transcript.lower()
    finally:
        if child.isalive():
            child.terminate(force=True)


@pytest.mark.parametrize("key", ["c", "d"], ids=["ctrl-c", "eof"])
def test_an_interrupt_is_reported_as_cancelled_not_as_the_default(
    tmp_path: Path, key: str
) -> None:
    child = _spawn(tmp_path, "interrupted", **({"TERM": "dumb"} if key == "d" else {}))
    try:
        child.expect("Keep the data?")
        child.sendcontrol(key)
        assert "value=None source=cancelled" in _finish(child)
    finally:
        if child.isalive():
            child.terminate(force=True)


@pytest.mark.parametrize("stream", ["stdin", "stdout", "ci"])
def test_headless_child_returns_with_stdin_left_open(
    tmp_path: Path, stream: str
) -> None:
    """A required prompt must finish without waiting for input on every headless door."""
    env = _env(tmp_path)
    marker = _guard_headless(tmp_path, env)
    if stream == "ci":
        env["CI"] = "1"
    master, slave = pty.openpty()
    stdin = subprocess.PIPE if stream != "stdout" else slave
    stdout = subprocess.PIPE if stream != "stdin" else slave
    stderr = subprocess.PIPE if stream == "ci" else slave
    proc = subprocess.Popen(
        [str(FUNC), str(FIXTURE), "run"],
        cwd=tmp_path,
        env=env,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
    )
    os.close(slave)
    try:
        proc.wait(timeout=10)  # stdin is deliberately still open and unwritten
        stdout, stderr = proc.communicate(timeout=2)
        assert proc.returncode != 0, (stdout or b"").decode()
        terminal = bytearray()
        while select.select([master], [], [], 0.1)[0]:
            try:
                terminal.extend(os.read(master, 4096))
            except OSError:
                break
        diagnostic = (stderr or b"").decode() + terminal.decode(errors="replace")
        assert "no terminal owner" in diagnostic
        assert "Deploy to production?" in diagnostic
        assert "Traceback" not in diagnostic
        assert not marker.exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)


def test_headless_default_is_returned_without_reading_stdin(tmp_path: Path) -> None:
    env = _env(tmp_path)
    marker = _guard_headless(tmp_path, env)
    proc = subprocess.Popen(
        [str(FUNC), str(FIXTURE), "defaulted"],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        proc.wait(timeout=10)
        stdout, stderr = proc.communicate(timeout=2)
        assert proc.returncode == 0, stderr.decode()
        assert "region=eu-west-1" in stdout.decode()
        assert not marker.exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_embedder_without_a_host_has_no_terminal_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The MCP-style `app.execute` door has no CLI host to lend it a terminal."""
    monkeypatch.chdir(tmp_path)
    AppState.reset()

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("headless embedder attempted terminal input or Textual")

    monkeypatch.setattr(builtins, "input", forbidden)
    monkeypatch.setattr(TextualApp, "__init__", forbidden)

    def required(rc: RunContext) -> str:
        return rc.prompts.text("Required label?")

    def defaulted(rc: RunContext) -> str:
        return rc.prompts.text("Default label?", default="fallback")

    try:
        app = FunctualizeApp("prompt-embedder")
        app.register_dynamic_job("required", required)
        app.register_dynamic_job("defaulted", defaulted)
        failed = app.execute(request_for("required"))
        answered = app.execute(request_for("defaulted"))
        assert failed.status is RunStatus.FAILURE
        assert "Required label?" in str(failed.exception)
        assert answered.status is RunStatus.SUCCESS, answered.exception
        assert answered.return_value == "fallback"
    finally:
        AppState.reset()


@pytest.mark.parametrize("job", ["json-run", "json-flow-run"])
def test_json_stdout_stays_machine_readable_on_a_terminal(
    tmp_path: Path, job: str
) -> None:
    """Redirecting stdout preserves an interactive stderr prompt."""
    document = tmp_path / "result.json"
    command = " ".join(
        [
            "exec",
            shlex.quote(str(FUNC)),
            "--emit-format json",
            shlex.quote(str(FIXTURE)),
            job,
            ">",
            shlex.quote(str(document)),
        ]
    )
    child = pexpect.spawn(
        "/bin/bash",
        ["-c", command],
        cwd=str(tmp_path),
        env=_env(tmp_path),
        timeout=20,
        encoding="utf-8",
    )
    try:
        child.expect("Deploy to production?")
        child.send("yes\r")
        child.expect("Which region?")
        child.send("\x1b[B\r")
        transcript = _finish(child)
        assert child.exitstatus == 0, transcript
        payload = document.read_text()
        assert "eu-west-1" in str(json.loads(payload))
        assert "Deploy to production?" not in payload
        assert "\x1b[" not in payload and "┌" not in payload
    finally:
        if child.isalive():
            child.terminate(force=True)


def test_scaffolded_prompt_renders_on_a_terminal(tmp_path: Path) -> None:
    """A generated interactive job uses the direct CLI's prompt collector."""
    project = tmp_path / "project"
    ScaffoldGenerator().init_project("my-app", project, template="full-interactivity")
    job = project / "src" / "my_app" / "jobs" / "interactive_job.py"
    child = pexpect.spawn(
        str(FUNC),
        [str(job), "interactive", "run"],
        cwd=str(project),
        env=_env(tmp_path),
        timeout=20,
        encoding="utf-8",
    )
    try:
        child.expect("What is your name?")
        child.send("Alice\r")
        child.expect("Pick your favorite color:")
        child.send("\r")
        child.expect("Would you like to continue?")
        child.send("y\r")
        transcript = _finish(child)
        assert child.exitstatus == 0, transcript
        assert "Interactive job completed" in transcript
        assert "Traceback" not in transcript
    finally:
        if child.isalive():
            child.terminate(force=True)
