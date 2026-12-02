"""Public CLI probes for the two-stream prompt boundary.

Each child has a private home and a hard timeout. A blocked or accidental
terminal read therefore fails this suite instead of hanging the test runner.
"""

from __future__ import annotations

import contextlib
import os
import pty
import select
import signal
import subprocess
import sys
from importlib.metadata import entry_points
from pathlib import Path

import pexpect
import pytest

_FUNC = str(Path(sys.executable).with_name("func"))
_PIPE = b"PIPE-SENTINEL-7bf1\n"
_INTENTS = (
    "secret_input",
    "text_input",
    "confirm_destructive",
    "confirm_neutral",
    "select",
    "multi_select",
    "acknowledge",
)
_JOBS = """
import os
import sys
from pathlib import Path
from pydantic import BaseModel
from functualize.job import Live, RunContext, Shell, job
from functualize.types import Secret
from functualize._types.interactivity import (
    InputNotAvailable, PromptChoice, PromptIntent, PromptRequest,
)

class DeployConfig(BaseModel):
    token: Secret[str]

@job
def deploy(config: DeployConfig) -> None:
    Path("ran-deploy").write_text("yes")
    print("RAN_DEPLOY")

@job
def required(rc: RunContext) -> None:
    intent = PromptIntent(os.environ["PROBE_INTENT"])
    rc.prompts.ask(PromptRequest(question="Answer?", intent=intent, required=True))
    print("RAN_REQUIRED")

@job
def live_required(rc: RunContext, live: Live) -> None:
    rc.prompts.ask(PromptRequest(
        question="Live action?", intent=PromptIntent.CONFIRM_DESTRUCTIVE,
        required=True,
    ))
    print("RAN_LIVE")

@job
def sudo(sh: Shell) -> None:
    sh.sudo(["true"])
    print("RAN_SUDO")

@job
def defaulted(rc: RunContext) -> None:
    response = rc.prompts.ask(PromptRequest(
        question="Proceed?", intent=PromptIntent.CONFIRM_DESTRUCTIVE,
        default=False, required=False,
    ))
    print(f"DEFAULT:{response.source}:{response.value!r}")
    print(f"PIPE:{sys.stdin.buffer.read()!r}")

@job
def matrix(rc: RunContext) -> None:
    for intent in PromptIntent:
        if intent.value == "confirm_proceed":
            continue
        for with_default in (False, True):
            request = PromptRequest(
                question="Matrix?", intent=intent,
                choices=[PromptChoice(value="one"), PromptChoice(value="two")]
                    if intent in (PromptIntent.SELECT, PromptIntent.MULTI_SELECT) else None,
                # A choice default must be an enabled choice (an invalid
                # one is a ValueError before anything is asked).
                default=(
                    None if not with_default
                    else "one" if intent is PromptIntent.SELECT
                    else ["one"] if intent is PromptIntent.MULTI_SELECT
                    else "declared"
                ),
                required=True,
            )
            try:
                response = rc.prompts.ask(request)
            except InputNotAvailable:
                print(f"CASE:{intent.value}:{int(with_default)}:REFUSED")
            else:
                print(f"CASE:{intent.value}:{int(with_default)}:{response.source}:{response.value!r}")
    if os.environ.get("PROBE_READ_PIPE") == "1":
        print(f"PIPE:{sys.stdin.buffer.read()!r}")
"""

_FAILED_PROBE_WRAPPER = """
import os
import sys
from types import SimpleNamespace

from functualize._cli.main import main
from functualize._engine import surface_routing
from functualize._engine.capabilities import stdin_collector, tty

probe_calls = 0
def broken_isatty():
    global probe_calls
    probe_calls += 1
    if os.environ.get("PROBE_SECOND_ONLY") == "1" and probe_calls == 1:
        return True
    raise RuntimeError("embedded stream probe failed")

good = SimpleNamespace(isatty=lambda: True)
broken = SimpleNamespace(isatty=broken_isatty)
failed = os.environ["PROBE_FAILED_STREAM"]
# Probe the actual console collector route as well as the engine route.
streams = SimpleNamespace(
    stdin=broken if failed == "stdin" else good,
    stdout=broken if failed == "stdout" else good,
    stderr=good,
)
stdin_collector.sys = streams
surface_routing.sys = streams
tty.sys = streams
if os.environ.get("PROBE_SECOND_ONLY") == "1":
    assert tty.terminal_available(), "the preflight probe must succeed"
sys.argv = [os.path.join(os.path.dirname(sys.executable), "func"), "deploy"]
code = 0
try:
    main()
except SystemExit as exc:
    code = exc.code
finally:
    print(f"PROBE_CALLS:{probe_calls}", file=sys.stderr)
    print(f"REMAINING:{sys.stdin.buffer.read()!r}", file=sys.stderr)
raise SystemExit(code)
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    (root / "jobs").mkdir()
    (root / "jobs" / "probes.py").write_text(_JOBS)
    return root


def _configure(root: Path, *, inline: bool) -> None:
    assert any(
        ep.name == "inline" for ep in entry_points(group="functualize.plugins")
    ), "sync all workspace packages before comparing core and inline routes"
    config = 'jobs_directories = ["jobs"]\nroot = true\n'
    if not inline:
        config += '\n[plugins]\ndisabled = ["inline"]\n'
    (root / ".functualize.toml").write_text(config)


def _env(
    root: Path, *, intent: str | None = None, read_pipe: bool = False
) -> dict[str, str]:
    env = os.environ.copy()
    home = root.parent / "home"
    home.mkdir(exist_ok=True)
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        XDG_DATA_HOME=str(home / "data"),
        XDG_CACHE_HOME=str(home / "cache"),
        XDG_STATE_HOME=str(home / "state"),
        PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring",
        PROBE_READ_PIPE="1" if read_pipe else "0",
    )
    env.pop("FUNCTUALIZE_VAULT_KEY", None)
    if intent is not None:
        env["PROBE_INTENT"] = intent
    return env


def _run(
    root: Path,
    job: str,
    *,
    stdin_mode: str,
    stdout_mode: str,
    input_bytes: bytes = _PIPE,
    intent: str | None = None,
    read_pipe: bool = False,
) -> tuple[int, str]:
    """Run with any off-terminal stream pair and no controlling TTY."""
    master, slave = pty.openpty()
    stdin = (
        slave
        if stdin_mode == "tty"
        else (subprocess.PIPE if stdin_mode == "pipe" else subprocess.DEVNULL)
    )
    stdout = slave if stdout_mode == "tty" else subprocess.PIPE
    try:
        child = subprocess.Popen(  # noqa: S603
            [_FUNC, job],
            cwd=root,
            env=_env(root, intent=intent, read_pipe=read_pipe),
            stdin=stdin,
            stdout=stdout,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        os.close(slave)
        slave = -1
        try:
            out, err = child.communicate(
                input=input_bytes if stdin_mode == "pipe" else None, timeout=20
            )
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate(timeout=5)
            pytest.fail(f"{job} hung at stdin={stdin_mode}, stdout={stdout_mode}")
        pty_output = bytearray()
        if stdout_mode == "tty":
            while select.select([master], [], [], 0.1)[0]:
                try:
                    pty_output.extend(os.read(master, 65536))
                except OSError:
                    break
        output = (out or b"") + bytes(pty_output) + (err or b"")
        return child.returncode, output.decode(errors="replace")
    finally:
        if slave >= 0:
            os.close(slave)
        os.close(master)


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
@pytest.mark.parametrize(
    ("stdin_mode", "stdout_mode"),
    [
        ("pipe", "pipe"),
        ("closed", "pipe"),
        ("pipe", "tty"),
        ("closed", "tty"),
        ("tty", "pipe"),
    ],
)
def test_off_terminal_intent_default_matrix(
    project: Path, inline: bool, stdin_mode: str, stdout_mode: str
) -> None:
    _configure(project, inline=inline)
    code, output = _run(
        project,
        "matrix",
        stdin_mode=stdin_mode,
        stdout_mode=stdout_mode,
        read_pipe=stdin_mode == "pipe",
    )
    coordinate = f"inline={inline}, stdin={stdin_mode}, stdout={stdout_mode}"
    assert code == 0, f"{coordinate}: {output}"
    declared = {"select": "'one'", "multi_select": "['one']"}
    for intent in _INTENTS:
        assert f"CASE:{intent}:0:REFUSED" in output, f"{coordinate}: {output}"
        default = declared.get(intent, "'declared'")
        assert f"CASE:{intent}:1:default:{default}" in output, f"{coordinate}: {output}"
    if stdin_mode == "pipe":
        assert f"PIPE:{_PIPE!r}" in output, f"{coordinate}: {output}"
    assert "GetPassWarning" not in output
    assert "Password input may be echoed" not in output


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
@pytest.mark.parametrize(
    ("stdin_mode", "stdout_mode"),
    [("pipe", "pipe"), ("closed", "pipe"), ("pipe", "tty"), ("tty", "pipe")],
)
def test_missing_secret_keeps_validation_panel(
    project: Path, inline: bool, stdin_mode: str, stdout_mode: str
) -> None:
    _configure(project, inline=inline)
    code, output = _run(
        project, "deploy", stdin_mode=stdin_mode, stdout_mode=stdout_mode
    )
    assert code == 2, output
    assert "Required input 'token' is missing" in output, output
    assert "Validation failed for deploy" in output and "DEPLOY_<FIELD>" in output, (
        output
    )
    assert "RAN_DEPLOY" not in output and "PIPE-SENTINEL" not in output, output
    assert "GetPassWarning" not in output
    assert "Password input may be echoed" not in output
    assert not (project / "ran-deploy").exists()


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
@pytest.mark.parametrize("failed_stream", ["stdin", "stdout"])
def test_unexpected_isatty_error_preserves_validation_and_pipe(
    project: Path, inline: bool, failed_stream: str
) -> None:
    """A custom stream's arbitrary probe error keeps D1=A and all pipe bytes."""
    _configure(project, inline=inline)
    env = _env(project)
    env["PROBE_FAILED_STREAM"] = failed_stream
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _FAILED_PROBE_WRAPPER],
        cwd=project,
        env=env,
        input=_PIPE,
        capture_output=True,
        start_new_session=True,
        timeout=20,
        check=False,
    )
    output = (result.stdout + result.stderr).decode(errors="replace")
    coordinate = f"inline={inline}, failed_stream={failed_stream}"
    assert result.returncode == 2, f"{coordinate}: {output}"
    assert "Required input 'token' is missing" in output, f"{coordinate}: {output}"
    assert "Validation failed for deploy" in output, f"{coordinate}: {output}"
    assert "DEPLOY_<FIELD>" in output, f"{coordinate}: {output}"
    assert f"REMAINING:{_PIPE!r}" in output, f"{coordinate}: {output}"
    assert "GetPassWarning" not in output, f"{coordinate}: {output}"
    assert "Password input may be echoed" not in output, f"{coordinate}: {output}"
    assert "RAN_DEPLOY" not in output, f"{coordinate}: {output}"
    assert not (project / "ran-deploy").exists(), coordinate


@pytest.mark.parametrize("failed_stream", ["stdin", "stdout"])
def test_second_isatty_error_preserves_validation_and_pipe(
    project: Path, failed_stream: str
) -> None:
    """A stream that passed the probe but then fails is refused unread.

    The wrapper first probes successfully. The console delivery probe must
    detect that the same streams can no longer be used for collection.
    """
    _configure(project, inline=False)
    env = _env(project)
    env["PROBE_FAILED_STREAM"] = failed_stream
    env["PROBE_SECOND_ONLY"] = "1"
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _FAILED_PROBE_WRAPPER],
        cwd=project,
        env=env,
        input=_PIPE,
        capture_output=True,
        start_new_session=True,
        timeout=20,
        check=False,
    )
    output = (result.stdout + result.stderr).decode(errors="replace")
    calls = int(output.split("PROBE_CALLS:")[1].split()[0])
    assert calls >= 2, output
    assert result.returncode == 2, output
    assert "Required input 'token' is missing" in output, output
    assert "Validation failed for deploy" in output and "DEPLOY_<FIELD>" in output, (
        output
    )
    assert f"REMAINING:{_PIPE!r}" in output, output
    assert "GetPassWarning" not in output, output
    assert "Password input may be echoed" not in output, output
    assert "RAN_DEPLOY" not in output, output
    assert not (project / "ran-deploy").exists(), output


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
@pytest.mark.parametrize("intent", ["secret_input", "confirm_destructive"])
def test_required_prompt_refuses_without_reading(
    project: Path, inline: bool, intent: str
) -> None:
    _configure(project, inline=inline)
    code, output = _run(
        project, "required", stdin_mode="pipe", stdout_mode="pipe", intent=intent
    )
    assert code == 1, output
    assert "InputNotAvailable" in output, output
    assert "RAN_REQUIRED" not in output and "PIPE-SENTINEL" not in output, output
    assert "GetPassWarning" not in output


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
def test_default_keeps_piped_stdin_intact(project: Path, inline: bool) -> None:
    _configure(project, inline=inline)
    code, output = _run(project, "defaulted", stdin_mode="pipe", stdout_mode="pipe")
    assert code == 0, output
    assert "DEFAULT:default:False" in output, output
    assert f"PIPE:{_PIPE!r}" in output, output


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
def test_live_job_refuses_piped_confirmation_with_tty_output(
    project: Path, inline: bool
) -> None:
    _configure(project, inline=inline)
    code, output = _run(project, "live_required", stdin_mode="pipe", stdout_mode="tty")
    assert code == 1, output
    assert "InputNotAvailable" in output, output
    assert "RAN_LIVE" not in output and "PIPE-SENTINEL" not in output, output


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
def test_sudo_without_password_keeps_typed_refusal(project: Path, inline: bool) -> None:
    _configure(project, inline=inline)
    code, output = _run(project, "sudo", stdin_mode="closed", stdout_mode="pipe")
    assert code == 2, output
    assert "SHELL_SUDO_PASSWORD" in output, output
    assert "RAN_SUDO" not in output, output


@pytest.mark.parametrize("inline", [False, True], ids=["core", "inline"])
@pytest.mark.parametrize("intent", ["secret_input", "confirm_destructive"])
def test_both_tty_is_the_reachable_interactive_cell(
    project: Path, inline: bool, intent: str
) -> None:
    """The off-terminal matrix excludes tty/tty; this cell must still answer."""
    _configure(project, inline=inline)
    child = pexpect.spawn(
        _FUNC,
        ["required"],
        cwd=str(project),
        env=_env(project, intent=intent),
        timeout=15,
        encoding="utf-8",
    )
    try:
        child.expect("Answer?")
        answer = "MASKED-SECRET-3af2" if intent == "secret_input" else "yes"
        # Both streams are a terminal, so core's inline prompt answers: it reads
        # keys in raw mode, where Enter is a carriage return.
        child.send(answer + "\r")
        child.expect("RAN_REQUIRED")
        output = child.before
        child.expect(pexpect.EOF)
        output += child.before
        child.close()
        assert child.exitstatus == 0
        if intent == "secret_input":
            assert answer not in output
    finally:
        with contextlib.suppress(Exception):
            child.close(force=True)
