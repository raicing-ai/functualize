#!/usr/bin/env python3
"""SessionStart hook: show the index state, then repair it out of band.

Contract: the per-checkout index lifecycle (scripts/index-preflight.py,
scripts/index-finalize.py, scripts/index-session.py).

Invariants this file must never lose:
  * It ALWAYS exits 0, including on internal error. A hook that fails closed
    would block every session start in the repository, and a validator that
    cannot decide must not decide.
  * The report is synchronous because the session should see it on its first
    turn; the repair is detached because embedding builds cost minutes and a
    hook that waits would hold session start hostage. ``INDEX_SESSION_ENSURE=0``
    turns the repair off entirely.
  * It owns no policy. Both modes are the entrypoint's; this file only runs it
    and forwards its stdout.
  * It adds zero model tokens: no prompt, no model call, just subprocesses.
  * Standard library only. It runs outside the project venv, in clean clones.
  * The entrypoint is the one installed beside this hook, not one looked up
    under the session's cwd: the cwd is where the session opened (a
    subdirectory is common), while the script belongs to the checkout the hook
    was installed in. Only the ROOT argument follows the session, and only when
    the cwd is itself a checkout.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

TIMEOUT = 60
#: Proving the serena cache costs a language-server start — measured 10-20 s on
#: an 8-core host — and the report runs while the session waits, so it reports
#: the cache as ``unproven`` and the detached repair probes it. The hook is the
#: only caller that opts out; a direct `--mode report` pays for the real answer.
REPORT_ENV = {"INDEX_PREFLIGHT_SERENA_PROBE": "0"}


def _installed() -> Path:
    """The checkout this hook is installed in."""
    return Path(__file__).resolve().parents[2]


def _ensure_env() -> dict[str, str]:
    """This process's environment without the report's opt-out."""
    return {name: value for name, value in os.environ.items() if name not in REPORT_ENV}


def _root() -> Path:
    """The tree to report on: the session's cwd when it is a checkout.

    A SessionStart payload names the directory the session opened in — the
    checkout in the normal case, and every worktree (whose ``.git`` is a file,
    hence the existence test rather than a directory test). Anything else,
    including a missing payload, falls back to the checkout this hook belongs
    to, which is where the script and the indexes live.
    """
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except (ValueError, OSError):
        payload = {}
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    if isinstance(cwd, str) and cwd:
        candidate = Path(cwd).resolve()
        if (candidate / ".git").exists():
            return candidate
    return _installed()


def main() -> int:
    root = _root()
    script = _installed() / "scripts" / "index-session.py"
    if not script.is_file():
        return 0
    try:
        report = subprocess.run(
            [sys.executable, str(script), str(root), "--mode", "report"],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            env={**os.environ, **REPORT_ENV},
        )
    except (OSError, subprocess.SubprocessError):
        return 0
    if report.stdout:
        print(report.stdout, end="")
    if report.returncode != 0 and report.stderr:
        print(report.stderr, end="", file=sys.stderr)
    if os.environ.get("INDEX_SESSION_ENSURE", "1") != "0":
        try:
            subprocess.Popen(
                [sys.executable, str(script), str(root), "--mode", "ensure"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(root),
                start_new_session=True,
                # The repair is where the probe is paid for, so it must not
                # inherit the report's opt-out.
                env=_ensure_env(),
            )
        except OSError:
            return 0
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - a hook never blocks the session
        sys.exit(0)
