"""The travel_plan example reaches the model, hermetically.

Runs the documented command, `func travel_plan.py run --city Tokyo`, as a real
`func` process. `AI_MODEL=test` selects PydanticAI's `TestModel`, which answers
with a schema-valid `TravelPlan` without leaving the machine. The `AI`
parameter is injected by the installed `functualize-ai-pydantic` provider; the
caller never supplies it, so `--help` offers no flag for it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip(
    "functualize_ai_pydantic",
    reason="workspace plugins not installed; run `uv sync --all-packages`",
)

EXAMPLE = Path(__file__).parent / "travel_plan.py"
FUNC = Path(sys.executable).parent / "func"


def _func(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    home = tmp_path / "home"
    env = {
        **os.environ,
        # `func` writes an install registry under HOME; every root is private.
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "AI_MODEL": "test",
    }
    return subprocess.run(
        [str(FUNC), str(EXAMPLE), *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_the_documented_command_reaches_the_model(tmp_path: Path) -> None:
    result = _func(tmp_path, "run", "--city", "Tokyo")
    assert result.returncode == 0, result.stderr[-2000:]
    # `rc.log` writes to stderr when stdout is not a terminal.
    logged = result.stdout + result.stderr
    assert "Planning 3 days in Tokyo..." in logged, logged
    # Logged only after `ai.complete` returned a TravelPlan.
    assert "Best days:" in logged, logged
    assert "Pack:" in logged, logged


def test_the_ai_parameter_is_not_a_caller_input(tmp_path: Path) -> None:
    result = _func(tmp_path, "run", "--help")
    assert result.returncode == 0, result.stderr[-2000:]
    assert "--city" in result.stdout, result.stdout
    assert "--ai" not in result.stdout, result.stdout
