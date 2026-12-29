"""A live tag is in the store at once: for another process, and after a crash."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

_FUNC = Path(sys.executable).parent / "func"

_JOBS = """\
import os
import threading
import time
from pathlib import Path

from functualize.job import RunContext


def crash(rc: RunContext) -> None:
    rc.tag("quality=suspect")
    os._exit(9)


def wait(rc: RunContext) -> None:
    rc.tag("phase=waiting")
    Path("tagged").touch()
    end = time.monotonic() + 60
    while not Path("go").exists() and time.monotonic() < end:
        time.sleep(0.02)


def many(rc: RunContext) -> None:
    def work(worker: int) -> None:
        for n in range(4):
            rc.tag(f"w{worker}.{n}")

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
"""


@pytest.fixture(params=["files", "sqlite"])
def func(request: pytest.FixtureRequest, tmp_path: Path):
    """``func`` in a project of its own; ``func.start`` does not wait for it."""
    project = tmp_path / "project"
    (project / "jobs").mkdir(parents=True)
    (project / "jobs" / "pipe.py").write_text(_JOBS, encoding="utf-8")
    (project / "pyproject.toml").write_text(
        '[tool.functualize]\njobs_directories = ["jobs"]\n', encoding="utf-8"
    )
    if request.param == "sqlite":
        (project / "config.base.toml").write_text(
            f'[runtime_store]\nurl = "sqlite://{project / "state.db"}"\n',
            encoding="utf-8",
        )
    env = {
        **os.environ,
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "FUNCTUALIZE_CLI_OUTPUT": "plain",
    }

    def start(*args: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [str(_FUNC), *args],
            cwd=project,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
        )

    def rows(where: str) -> list[dict[str, object]]:
        listing = start("builtin", "run", "list", "--where", where, "--format", "json")
        out, err = listing.communicate(timeout=60)
        assert listing.returncode == 0, err
        stored_in_database = (project / "state.db").is_file()
        assert stored_in_database is (request.param == "sqlite")
        return json.loads(out)["runs"]

    start.rows = rows  # type: ignore[attr-defined]
    start.project = project  # type: ignore[attr-defined]
    return start


def test_a_crash_right_after_the_tag_keeps_it(func) -> None:
    crashed = func("crash")
    crashed.communicate(timeout=60)
    assert crashed.returncode == 9

    (row,) = func.rows("live/quality=suspect")
    assert row["job"] == "crash"
    assert row["ended_at"] is None


def test_another_process_finds_the_run_while_it_works(func) -> None:
    working = func("wait")
    try:
        end = time.monotonic() + 60
        while not (func.project / "tagged").exists() and time.monotonic() < end:
            assert working.poll() is None, working.communicate()
            time.sleep(0.02)
        (row,) = func.rows("live/phase=waiting")
        assert (row["job"], row["ended_at"]) == ("wait", None)
    finally:
        (func.project / "go").touch()
        working.communicate(timeout=60)
    assert working.returncode == 0


def test_eight_threads_lose_no_tag(func) -> None:
    done = func("many")
    _, err = done.communicate(timeout=60)
    assert done.returncode == 0, err
    (row,) = func.rows("func.job=many")
    assert sorted(tag["name"] for tag in row["tags"]) == sorted(
        f"w{worker}.{n}" for worker in range(8) for n in range(4)
    )
