"""The commands of the README, run by the real ``func`` in a copy of the lab."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_LAB = Path(__file__).parent.parent
_FUNC = Path(sys.executable).parent / "func"
_NOT_COPIED = shutil.ignore_patterns("tests", "__pycache__", ".functualize", ".venv")
_README = (_LAB / "README.md").read_text(encoding="utf-8")


def _command(step: int) -> str:
    """The command of one row of the README."""
    found = re.search(rf"^\| {step} \| `(func .+?)` \|", _README, re.MULTILINE)
    assert found is not None, f"the README has no step {step}"
    return found.group(1)


def _starts() -> list[str]:
    block = _README.split("Start four runs first:")[1].split("```")[1]
    return [line for line in block.splitlines() if line.startswith("func ")]


@pytest.fixture(scope="module")
def func(tmp_path_factory: pytest.TempPathFactory):
    base = tmp_path_factory.mktemp("tags_lab")
    lab = base / "lab"
    shutil.copytree(_LAB, lab, ignore=_NOT_COPIED)
    env = {
        **os.environ,
        "XDG_CACHE_HOME": str(base / "cache"),
        "XDG_CONFIG_HOME": str(base / "config"),
        "FUNCTUALIZE_CLI_OUTPUT": "plain",
    }

    def run(command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(_FUNC), *shlex.split(command)[1:]],
            cwd=lab,
            env=env,
            capture_output=True,
            text=True,
        )

    starts = _starts()
    assert len(starts) == 4
    for command in starts:
        run(command)
    return run


@pytest.mark.parametrize(
    ("step", "jobs"),
    [
        (1, ["check", "invoices", "load"]),
        (2, ["check", "invoices"]),
        (3, ["check", "load"]),
        (4, ["site.preview", "site.publish"]),
        (5, ["site.publish"]),
        (6, ["site.publish"]),
    ],
)
def test_find_jobs(func, step: int, jobs: list[str]) -> None:
    result = func(_command(step))
    assert result.returncode == 0, result.stderr
    assert [line.split()[0] for line in result.stdout.splitlines()] == jobs


@pytest.mark.parametrize(
    ("step", "jobs"),
    [
        (7, ["check", "load"]),
        (8, ["check"]),
        (9, ["site.publish"]),
        (10, ["site.preview"]),
        (11, ["site.publish", "check", "load"]),
    ],
)
def test_find_runs(func, step: int, jobs: list[str]) -> None:
    result = func(_command(step))
    assert result.returncode == 0, result.stderr
    assert [line.split()[1] for line in result.stdout.splitlines()] == jobs


def test_a_mistake_is_marked(func) -> None:
    result = func(_command(12))
    assert (result.returncode, result.stdout) == (2, "")
    assert "  team=data env=prod\n            ^\n" in result.stderr


def test_the_names_of_functualize_are_refused(func) -> None:
    result = func(_command(13))
    assert (result.returncode, result.stdout) == (2, "")
    assert "belong to Functualize" in result.stderr


def test_a_run_shows_where_each_tag_came_from(func) -> None:
    listed = func("func builtin run list --where nightly")
    shown = func(f"func builtin run show {listed.stdout.split()[0]}")
    assert (
        "tags:\n"
        "  job    slow\n"
        "  job    team=data\n"
        "  job    area=ingest\n"
        "  start  env=prod\n"
        "  start  nightly\n"
    ) in shown.stdout


def test_a_job_tags_its_own_run_and_the_job_it_starts(func) -> None:
    assert "\nfunc invoices\n" in _README
    done = func("func invoices")
    assert done.returncode == 0, done.stderr
    for step, jobs in (
        (14, ["load", "invoices"]),
        (15, ["invoices"]),
        (16, ["load"]),
    ):
        result = func(_command(step))
        assert result.returncode == 0, result.stderr
        assert [line.split()[1] for line in result.stdout.splitlines()] == jobs
