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
RESULT = re.compile(r"RESULT:(.*?)\|(\w+)")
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
            [FUNC, "--help"],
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
        [FUNC, *args],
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
