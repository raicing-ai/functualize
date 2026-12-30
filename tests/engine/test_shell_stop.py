"""Commands of a run that is being stopped."""

from __future__ import annotations

import sys
import threading
import time

import pytest

from functualize._engine.capabilities.shell import WiredShell
from functualize._primitives.run_control import RunControl
from functualize._types.shell import Responder
from functualize.types import RunStopped

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="process groups")

WAYS = {
    "plain": {},
    "streamed": {"stream": lambda _: None},
    "watched": {"watchers": [Responder(pattern="never", response="")]},
    "pty": {"pty": True},
}


@pytest.fixture
def control() -> RunControl:
    return RunControl()


@pytest.fixture
def shell(control: RunControl) -> WiredShell:
    return WiredShell(control=control, tree=control.tree)


def in_thread(function) -> threading.Thread:
    thread = threading.Thread(target=function, daemon=True)
    thread.start()
    time.sleep(0.3)
    return thread


@pytest.mark.parametrize("way", WAYS)
def test_a_running_command_can_be_killed(shell, control, way):
    ended = []
    thread = in_thread(
        lambda: ended.append(shell(["sleep", "20"], check=False, **WAYS[way]))
    )
    assert control.tree.kill() == (1, [])
    thread.join(6)
    assert ended
    assert not ended[0].ok
    assert control.tree.kill() == (0, [])


def test_one_in_the_background_too(shell, control):
    shell(["sleep", "20"], background=True)
    assert control.tree.kill() == (1, [])


def test_a_command_that_ignores_other_signals(shell, control):
    ended = []
    thread = in_thread(
        lambda: ended.append(
            shell(
                "trap '' INT TERM HUP; while :; do sleep 0.1; done",
                shell=True,
                check=False,
            )
        )
    )
    assert control.tree.kill() == (1, [])
    thread.join(6)
    assert ended


@pytest.mark.parametrize("way", WAYS)
def test_a_finished_command_is_not_killed(shell, control, way):
    shell(["true"], **WAYS[way])
    assert control.tree.kill() == (0, [])


def test_the_job_does_not_go_on_after_its_command_was_killed(shell, control):
    went_on = []

    def job() -> None:
        shell(["sleep", "20"], check=False)
        went_on.append(1)

    in_thread(job)
    control.tree.freeze()
    control.tree.kill()
    time.sleep(0.5)
    assert went_on == []


def test_a_cancel_waits_for_the_command_and_leaves_it_alone(shell, control, tmp_path):
    done = tmp_path / "done"

    def job() -> None:
        while True:
            shell(["sh", "-c", f"sleep 0.4; touch {done}"])

    outcome = []

    def host() -> None:
        try:
            control.call(job, {})
        except RunStopped as stopped:
            outcome.append(stopped)

    thread = in_thread(host)
    control.stop("cancelled")
    assert not done.exists()
    thread.join(5)
    assert outcome
    assert done.exists()


def test_without_a_host_nothing_is_kept():
    assert WiredShell()(["true"]).ok
