"""Shared harness for the typed-prompt end-to-end witnesses.

Builds a throwaway project carrying ``fixtures/stdout_prompt_intent/jobs.py``,
runs a real ``func`` either cold (no discovery cache) or warm (cache built
first), and isolates ``HOME`` and every ``XDG_*`` root, as every test that
spawns ``func`` must.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

FIXTURE = Path(__file__).parent / "fixtures" / "stdout_prompt_intent" / "jobs.py"
FUNC = str(Path(sys.executable).with_name("func"))
#: The argv that starts ``func``. ``PROMPT_E2E_MODULE=1`` runs it as
#: ``python -m functualize`` on this interpreter instead of the venv script, so
#: a ``uv run --with textual==…`` overlay (the AC-11 floor/latest check) is the
#: environment the spawned process actually uses.
FUNC_ARGV = (
    [sys.executable, "-m", "functualize"]
    if os.environ.get("PROMPT_E2E_MODULE") == "1"
    else [FUNC]
)
RESULT = re.compile(r"RESULT:(.*?)\|(user|default|timeout|cancelled)")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def make_project(tmp_path: Path, *, inline: bool = False) -> Path:
    """A project whose ``jobs/probes.py`` is the fixture; inline plugin on or off."""
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    (root / "jobs").mkdir()
    shutil.copy(FIXTURE, root / "jobs" / "probes.py")
    config = 'jobs_directories = ["jobs"]\nroot = true\n'
    if not inline:
        config += '\n[plugins]\ndisabled = ["inline"]\n'
    (root / ".functualize.toml").write_text(config)
    return root


def env_for(root: Path, **probe: str) -> dict[str, str]:
    """An isolated environment: HOME and the four XDG roots under the project."""
    home = root.parent / "home"
    home.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / "config"),
        XDG_DATA_HOME=str(home / "data"),
        XDG_CACHE_HOME=str(home / "cache"),
        XDG_STATE_HOME=str(home / "state"),
        PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring",
        TERM="xterm",
    )
    env.pop("FUNCTUALIZE_VAULT_KEY", None)
    for key in ("PROBE_CASE", "PROBE_DEFAULT", "PROBE_TIMEOUT", "PROBE_READ_PIPE"):
        env.pop(key, None)
    env.update({f"PROBE_{k.upper()}": v for k, v in probe.items()})
    return env


def set_boot(root: Path, boot: str) -> None:
    """``cold``: no discovery cache; ``warm``: a cache built by ``func --help``."""
    cache = root / ".functualize" / "cache.json"
    if boot == "cold":
        cache.unlink(missing_ok=True)
        return
    if not cache.exists():
        subprocess.run(  # noqa: S603
            [*FUNC_ARGV, "--help"],
            cwd=root,
            env=env_for(root),
            capture_output=True,
            check=True,
            timeout=60,
        )
    assert cache.exists(), "func --help did not build the discovery cache"


def result_of(transcript: str) -> tuple[str, str]:
    """The job's printed ``(repr(value), source)``."""
    match = RESULT.search(transcript)
    assert match, f"no RESULT line in:\n{transcript}"
    return match.group(1), match.group(2)


def plain(text: Any) -> str:
    """Decoded transcript with ANSI sequences removed."""
    if isinstance(text, bytes):
        text = text.decode(errors="replace")
    return ANSI.sub("", str(text))


def run_detached(
    root: Path,
    args: list[str],
    *,
    stdin_bytes: bytes = b"",
    timeout: float = 30,
    **probe: str,
) -> tuple[int, str, str]:
    """Run ``func`` with piped stdin/stdout/stderr and no controlling terminal.

    Returns ``(exit status, stdout, stderr)``; a run that outlives ``timeout``
    fails the test as a block.
    """
    import signal

    child = subprocess.Popen(  # noqa: S603
        [*FUNC_ARGV, *args],
        cwd=root,
        env=env_for(root, **probe),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out, err = child.communicate(input=stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.communicate(timeout=5)
        raise AssertionError(f"func {args} blocked with stdin open") from None
    return child.returncode, out.decode(errors="replace"), err.decode(errors="replace")


def run_on_terminal(
    root: Path,
    args: list[str],
    *,
    answer: bytes,
    wait_for: bytes,
    stdout_to: Path | None = None,
    stdin_tty: bool = True,
    stderr_tty: bool = True,
    stdout_tty: bool = False,
    command: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
    timeout: float = 30,
    **probe: str,
) -> tuple[int, bytes, bytes]:
    """Run ``func`` with stdin/stderr on a pty and stdout captured separately.

    Types ``answer`` once ``wait_for`` appears on the terminal. ``stdout_to``
    redirects stdout to that file (``> out.json``), else to a pipe. Returns
    ``(exit status, stdout bytes, terminal transcript)``. ``stdout_tty`` puts
    stdout on a second pty (its transcript is the returned stdout);
    ``command`` replaces ``FUNC_ARGV`` (a spy wrapper).
    """
    import pty
    import select
    import signal
    import time

    master, slave = pty.openpty()
    out_master, out_slave = pty.openpty() if stdout_tty else (-1, -1)
    sink: Any = subprocess.PIPE
    if stdout_to is not None:
        sink = open(stdout_to, "wb")  # noqa: SIM115
    elif stdout_tty:
        sink = out_slave
    env = env_for(root, **probe)
    env.update(extra_env or {})
    try:
        child = subprocess.Popen(  # noqa: S603
            [*(command or FUNC_ARGV), *args],
            cwd=root,
            env=env,
            stdin=slave if stdin_tty else subprocess.PIPE,
            stdout=sink,
            stderr=slave if stderr_tty else subprocess.PIPE,
            start_new_session=True,
        )
        os.close(slave)
        slave = -1
        if stdout_tty:
            os.close(out_slave)
            out_slave = -1
        shown = b""
        on_stdout = b""
        deadline = time.monotonic() + timeout
        answered = not stdin_tty or not stderr_tty
        watched = [master] + ([out_master] if stdout_tty else [])
        while not answered and time.monotonic() < deadline and child.poll() is None:
            for fd in select.select(watched, [], [], 0.2)[0]:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    continue
                if fd == master:
                    shown += chunk
                else:
                    on_stdout += chunk
            # Normal-format questions are on stdout, machine-format on stderr.
            if wait_for in shown or wait_for in on_stdout:
                os.write(master, answer)
                answered = True
        try:
            out, err = child.communicate(
                input=answer if not stdin_tty else None, timeout=timeout
            )
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate(timeout=5)
            raise AssertionError(f"func {args} blocked") from None
        while select.select([master], [], [], 0.2)[0]:
            try:
                shown += os.read(master, 65536)
            except OSError:
                break
        if stdout_to is not None:
            out = stdout_to.read_bytes()
        if stdout_tty:
            out = on_stdout
            while select.select([out_master], [], [], 0.2)[0]:
                try:
                    out += os.read(out_master, 65536)
                except OSError:
                    break
        return child.returncode, out or b"", shown + (err or b"")
    finally:
        if slave >= 0:
            os.close(slave)
        os.close(master)
        if stdout_tty:
            if out_slave >= 0:
                os.close(out_slave)
            os.close(out_master)
        if stdout_to is not None:
            sink.close()


SPY_WRAPPER = """
import os, sys
from functualize_inline import plugin as inline_plugin
from functualize.plugin import PromptResponse

def spied(self, request):
    with open(os.environ["SPY_FILE"], "a") as fh:
        fh.write(request.question + "\\n")
    return PromptResponse(value="from-plugin", source="user")

inline_plugin.InlinePlugin.collect = spied
from functualize._cli.main import main
sys.argv = [os.path.join(os.path.dirname(sys.executable), "func"), *sys.argv[1:]]
main()
"""
"""Runs ``func`` with the inline plugin's ``collect`` replaced by a recorder.

The recorder appends each question to ``$SPY_FILE`` and answers
``from-plugin``, so a test can tell whether the plugin was the collector.
"""


def spy_command() -> list[str]:
    return [sys.executable, "-c", SPY_WRAPPER]
