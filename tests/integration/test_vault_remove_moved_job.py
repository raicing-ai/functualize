"""A job that moves into a group leaves its old vault entry behind.

``--job d`` then finds the job ``deploy.d``, while the old entry is still stored
for ``d``. Removing or inspecting ``d`` has to mean ``d``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_JOB = """
from pydantic import BaseModel

from functualize.job import job
from functualize.types import Secret


class Config(BaseModel):
    api_key: Secret[str] = Secret("")


@job{group}
def move_me(config: Config) -> None:
    print("length", len(config.api_key.get_secret_value()))
"""
_FIELD = ("--field", "api_key")
_SHORT = ("--job", "move-me")
_FULL = ("--group", "deploy", "--job", "move-me")


class _Project:
    def __init__(self, root: Path) -> None:
        self.cwd = root / "project"
        (self.cwd / "jobs").mkdir(parents=True)
        (self.cwd / "pyproject.toml").write_text(
            '[project]\nname = "p"\nversion = "0"\n'
            '[tool.functualize]\njobs_directories = ["jobs"]\n'
        )
        self.env = {
            **os.environ,
            "HOME": str(root / "home"),
            "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_DATA_HOME": str(root / "data"),
            "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_STATE_HOME": str(root / "state"),
            "FUNCTUALIZE_VAULT_KEY": "ab" * 32,
            "FUNCTUALIZE_ENV": "dev",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def func(self, *args: str, stdin: str = "") -> tuple[int, str, str]:
        done = subprocess.run(
            [str(Path(sys.executable).parent / "func"), *args],
            cwd=self.cwd,
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout, done.stderr

    def job_in(self, group: str | None) -> None:
        source = _JOB.format(group=f'(group="{group}")' if group else "")
        (self.cwd / "jobs" / "work.py").write_text(source)

    def put(self, *target: str, value: str) -> None:
        put = ("builtin", "vault", "put", *target, *_FIELD, "--stdin")
        code, _, err = self.func(*put, stdin=value)
        assert code == 0, err

    def remove(self, *target: str, field: str = "api_key") -> tuple[int, str, str]:
        flags = ("--field", field, "--yes")
        return self.func("builtin", "vault", "remove", *target, *flags)

    def inspect(self, *target: str) -> dict[str, object]:
        ask = ("builtin", "vault", "inspect", *target, *_FIELD, "--json")
        return json.loads(self.func(*ask)[1])  # type: ignore[no-any-return]

    def works(self) -> bool:
        return "length 4" in self.func("deploy", "move-me")[1]


@pytest.fixture
def moved(tmp_path: Path) -> _Project:
    """``move-me`` had a secret, then became ``deploy.move-me``."""
    project = _Project(tmp_path)
    project.job_in(None)
    project.put(*_SHORT, value="old")
    project.job_in("deploy")
    return project


@pytest.mark.parametrize("typed", [("move-me", "api_key"), ("move_me", "api-key")])
def test_the_old_entry_goes_and_the_live_one_stays(
    moved: _Project, typed: tuple[str, str]
) -> None:
    moved.put(*_FULL, value="live")
    name, field = typed

    code, out, err = moved.remove("--job", name, field=field)

    assert code == 0, err
    assert "Removed --job move-me --field api_key" in out
    assert moved.works()


def test_the_old_entry_can_be_removed_when_it_is_the_only_one(moved: _Project) -> None:
    code, out, _ = moved.remove(*_SHORT)
    assert (code, "Removed" in out) == (0, True)

    code, out, _ = moved.remove(*_SHORT)
    assert code == 0
    assert "Nothing stored at --job move-me --field api_key in environment 'dev'" in out


def test_a_short_name_is_refused_with_the_full_address(moved: _Project) -> None:
    """Running the same clean-up twice must not reach the live entry."""
    moved.put(*_FULL, value="live")
    assert moved.remove(*_SHORT)[0] == 0

    code, _, err = moved.remove(*_SHORT)

    assert code == 2
    assert "Nothing is stored for job 'move-me' in environment 'dev'" in err
    assert "--group deploy --job move-me --field api_key" in err
    assert moved.works()
    assert "Removed" in moved.remove(*_FULL)[1]
    assert not moved.works()


def test_inspect_describes_the_entry_of_the_name_typed(moved: _Project) -> None:
    moved.put(*_FULL, value="live")

    old = moved.inspect(*_SHORT)
    assert (old["target"], old["exists"], old["eligible"]) == ("move-me", True, False)
    assert old["mismatch"] == "no_declared_field"

    moved.remove(*_SHORT)
    # Nothing is lost by completing the name here, and the answer names the job.
    live = moved.inspect(*_SHORT)
    assert (live["target"], live["exists"]) == ("deploy.move-me", True)
