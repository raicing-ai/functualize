"""A stop reaches the job's own code, once, and never Functualize's."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import types

import pytest

from functualize._primitives.run_control import RunControl, RunTree
from functualize.types import RunStopped

# Functions that look like Functualize's own code to the control.
_inside = types.ModuleType("functualize._pretend.save")
exec(  # noqa: S102
    """
import time
log = []
def save(control, seconds=0.0):
    log.append("start")
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pass
    log.append("end")
    control.checkpoint()
""",
    _inside.__dict__,
)


@pytest.fixture
def saves():
    _inside.log.clear()
    return _inside


class Job(threading.Thread):
    def __init__(self, control: RunControl, body, **kwargs) -> None:
        super().__init__(daemon=True)
        self.control, self.body, self.kwargs = control, body, kwargs
        self.outcome: object = None
        self.ended = 0.0
        self.start()

    def run(self) -> None:
        try:
            self.outcome = self.control.call(self.body, self.kwargs)
        except BaseException as exc:  # noqa: BLE001
            self.outcome = exc
        self.ended = time.monotonic()

    def stopped(self) -> RunStopped:
        self.join(5)
        assert not self.is_alive(), "the job did not stop"
        assert isinstance(self.outcome, RunStopped), self.outcome
        return self.outcome


def stop_soon(control: RunControl, after: float = 0.05) -> float:
    time.sleep(after)
    control.stop("cancelled")
    return time.monotonic()


def test_without_a_stop_the_body_is_only_called():
    assert RunControl().call(lambda a, b: a + b, {"a": 1, "b": 2}) == 3
    with pytest.raises(ValueError, match="mine"):
        RunControl().call(lambda: (_ for _ in ()).throw(ValueError("mine")), {})


def _loop():
    n = 0
    while True:
        n += 1
        if n > 10:
            n = 0


def _one_line():
    while True:
        pass  # noqa: E701


def _swallows_exceptions():
    while True:
        try:
            for _ in range(1000):
                pass
        except Exception:  # noqa: BLE001, S110
            pass


@pytest.mark.parametrize("body", [_loop, _one_line, _swallows_exceptions])
def test_a_loop_stops_at_once(body):
    control = RunControl()
    job = Job(control, body)
    at = stop_soon(control)
    assert job.stopped().reason == "cancelled"
    assert job.ended - at < 0.5


def test_a_waiting_call_stops_when_it_returns():
    control = RunControl()
    after = []

    def body():
        time.sleep(0.3)
        after.append(1)

    job = Job(control, body)
    stop_soon(control)
    job.stopped()
    assert after == []


def test_cleanup_runs_to_its_end():
    control = RunControl()
    done = []

    def body():
        try:
            while True:
                pass
        finally:
            end = time.monotonic() + 0.1
            while time.monotonic() < end:
                pass
            done.append(1)

    job = Job(control, body)
    stop_soon(control)
    job.stopped()
    assert done == [1]


def test_a_caught_stop_is_not_raised_again():
    control = RunControl()

    def body():
        try:
            while True:
                pass
        except RunStopped:
            end = time.monotonic() + 0.1
            while time.monotonic() < end:
                pass
            return "mine"

    job = Job(control, body)
    stop_soon(control)
    control.stop("cancelled")
    job.join(5)
    assert job.outcome == "mine"
    assert not control.pending


def test_a_save_is_never_cut(saves):
    control = RunControl()

    def body():
        while True:
            saves.save(control, 0.003)

    for _ in range(20):
        control = RunControl()
        saves.log.clear()
        job = Job(control, body)
        at = stop_soon(control, 0.02)
        job.stopped()
        assert job.ended - at < 0.5
        assert saves.log.count("start") == saves.log.count("end")


def test_a_checkpoint_outside_the_job_does_nothing(saves):
    control = RunControl()
    control.stop("cancelled")
    saves.save(control)
    assert control.pending


def test_a_stop_before_the_body_starts():
    control = RunControl()
    control.stop("cancelled")
    ran = []
    with pytest.raises(RunStopped):
        control.call(lambda: ran.append(1), {})
    assert ran == []


def test_a_body_that_ends_at_the_same_moment():
    """The result is the body's or the stop, and nothing arrives afterwards."""
    results = {"mine": 0, "stop": 0}
    for i in range(200):
        control = RunControl()
        length = 0.004 + (i % 20) * 0.0002

        def body(length=length):
            end = time.monotonic() + length
            while time.monotonic() < end:
                pass
            return "mine"

        late: list[BaseException] = []

        def run(control=control, body=body, late=late):
            try:
                try:
                    out = control.call(body, {})
                except RunStopped:
                    out = "stop"
                results[out] += 1
                end = time.monotonic() + 0.005
                while time.monotonic() < end:
                    pass
            except BaseException as exc:  # noqa: BLE001
                late.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        time.sleep(0.006)
        control.stop("cancelled")
        thread.join(5)
        assert late == []
    assert sum(results.values()) == 200
    assert results["mine"]


def test_the_watcher_ends_with_the_job():
    control = RunControl()
    job = Job(control, lambda: time.sleep(0.05))
    job.join(5)
    control.stop("cancelled")
    waiting = Job(second := RunControl(), lambda: time.sleep(0.2))
    stop_soon(second)
    waiting.join(5)
    time.sleep(0.05)
    assert "functualize-stop" not in {t.name for t in threading.enumerate()}


def test_the_first_reason_stays_and_a_missing_answer_is_remembered():
    control = RunControl()
    assert control.stop("cancelled")
    assert not control.stop("not_answered")
    assert control.reason == "cancelled"
    assert control.unanswered


@pytest.mark.skipif(sys.platform == "win32", reason="process groups")
class TestForcedStop:
    @staticmethod
    def _sleep() -> subprocess.Popen[bytes]:
        return subprocess.Popen(["sleep", "30"], start_new_session=True)

    def test_freeze(self):
        tree = RunTree()
        assert tree.may_save()
        tree.freeze()
        assert not tree.may_save()

    def test_kill_reaches_what_runs(self):
        tree = RunTree()
        ended = tree.start(self._sleep, "gone")
        ended.kill()
        ended.wait(5)
        running = [tree.start(self._sleep, "a"), tree.start(self._sleep, "b")]
        assert tree.kill() == (2, [])
        assert [p.wait(5) for p in running] == [-9, -9]
        assert tree.kill() == (0, [])

    def test_a_signal_that_cannot_be_sent(self, monkeypatch):
        tree = RunTree()
        process = tree.start(self._sleep, "deploy.sh")

        def refuse(*_):
            raise PermissionError

        monkeypatch.setattr("os.killpg", refuse)
        assert tree.kill() == (0, ["deploy.sh"])
        process.kill()
        process.wait(5)

    def test_no_command_starts_afterwards(self):
        tree = RunTree()
        tree.freeze()
        started = []
        threading.Thread(
            target=lambda: tree.start(lambda: started.append(1), "x"), daemon=True
        ).start()
        time.sleep(0.05)
        assert started == []

    def test_a_command_that_starts_at_that_moment_is_killed(self):
        tree = RunTree()
        started = []

        def begin():
            started.append(self._sleep())
            tree.freeze()
            return started[0]

        threading.Thread(target=lambda: tree.start(begin, "x"), daemon=True).start()
        time.sleep(0.2)
        assert started[0].wait(5) == -9


def test_the_job_sees_why_it_is_stopped():
    control = RunControl()
    job = Job(control, _loop)
    time.sleep(0.05)
    control.stop("not_answered")
    stopped = job.stopped()
    assert stopped.reason == "not_answered"
    assert type(stopped).__name__ == "RunStopped"
