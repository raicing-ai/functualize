"""The journey harness is trustworthy before any journey relies on it.

One smoke cell through each door, and the two tripwires shown to fire: a check
that a blocked run touched no provider means nothing until a blocked run that
*does* touch one is seen to be caught.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from tests._harness.backends import install_bw_shim
from tests._harness.project import JourneyProject, digest
from tests.conftest import ITEM_ID, PASSWORD_VALUE, SESSION_KEY, pm_item

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_SOURCE = f"bwpm://{ITEM_ID}/password"
_SENTINELS = {"secret": PASSWORD_VALUE, "session": SESSION_KEY}


def _project(tmp_path: Path) -> JourneyProject:
    project = JourneyProject.create(tmp_path, source=_SOURCE)
    shim = install_bw_shim(project.fakes, items=[pm_item()], session=SESSION_KEY)
    return project.use(shim.env()).with_env_key()


def test_the_func_door_syncs_reads_and_reads_again_with_the_provider_blocked(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)

    synced = project.func("builtin", "vault", "sync")
    first = project.func("deploy")
    second = project.func("deploy", blocked=True)

    assert synced.returncode == 0, synced.stderr
    assert "synced" in synced.stdout
    assert first.received() == digest(PASSWORD_VALUE), first.stderr
    assert second.received() == digest(PASSWORD_VALUE), second.stderr
    assert project.provider_touches() == []
    assert project.leaks(_SENTINELS, synced, first, second) == []


def test_the_app_door_does_the_same_in_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)

    with project.in_process(monkeypatch):
        report = project.app_sync()
        first = project.app_run()
    with project.in_process(monkeypatch, blocked=True):
        second = project.app_run()

    assert report.ok, report
    assert first.received() == digest(PASSWORD_VALUE), first.stderr
    assert second.received() == digest(PASSWORD_VALUE), second.stderr
    assert project.provider_touches() == []
    assert project.leaks(_SENTINELS, first, second) == []


def test_the_bw_tripwire_catches_a_blocked_run_that_spawns_bw(tmp_path: Path) -> None:
    """Sync is the one thing that *must* reach the provider; blocked, it is caught."""
    project = _project(tmp_path)

    project.func("builtin", "vault", "sync", blocked=True)

    assert any(touch.startswith("bw: ") for touch in project.provider_touches())


def test_the_network_block_catches_a_blocked_child_opening_a_socket(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    env = {**project.env, **project._blocked_env()}

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import socket\n"
            "try:\n"
            "    socket.create_connection(('192.0.2.1', 443), timeout=1)\n"
            "except OSError as exc:\n"
            "    print('refused:', exc)\n",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert "network blocked by the journey harness" in result.stdout, result.stderr
    assert any(touch.startswith("net: ") for touch in project.provider_touches())
