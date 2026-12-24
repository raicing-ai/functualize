"""S1 / MCH-334 witnesses: text a PANEL job prints reaches the output panel.

Witness file for the Contract Slice Lab S1 contract (private), revision 5.
Drives the real panel: a real ``FunctualizeInlineTUI`` under ``run_test``, the
real ``action_execute`` -> ``run_job`` -> thread worker -> ``execute_job_sync``
path, real jobs registered with ``register_dynamic_job``, and the real
``RichLog``.

Rules for this file:
- Waits are on explicit signals or bounded UI conditions, never on fixed
  sleeps. ``BOUND`` is a failure bound only. A job that blocks records whether
  the test released it or its bound ran out; a bound running out is a harness
  failure, never a pass.
- All synchronisation state lives in one ``Harness`` per test, created by the
  fixture and released on every exit path. No module-level mutable state.
- Every thread a test creates is registered with the harness, joined and
  asserted ended at teardown; a thread still alive fails the test. Every test
  that blocks a job releases its gates in a local ``finally``. Waits for the
  app's workers are bounded. Witness and mutation runs also run under an
  external process deadline (contract §6.3).
- Assertions read a per-run delta of the panel (lines after this run's
  "Running" header), so earlier runs cannot satisfy a later assertion.
- Nothing here imports a capture helper: the file must collect and run on the
  unchanged product pin, where the missing-feature witnesses fail on their
  assertions and the controls pass.
- Tests print to the process-wide streams, so they must not run in parallel
  with each other inside one process (xdist runs each file in one worker).
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import RichLog

from functualize import RunContext
from functualize._cli.tui import job_execution
from functualize._cli.tui.app import FunctualizeInlineTUI
from functualize._cli.tui.job_execution import execute_job_sync
from functualize.app.core import FunctualizeApp
from functualize.job import TTY, surface_hint

BOUND = 5.0  # seconds; a failure bound, never an ordering mechanism
RUNNING = "▶ Running:"
DONE = "✓ Done"
FAILED = "✗ Failed"
ERROR = "✗ Error"
FOOTERS = (DONE, FAILED, ERROR)


# ---------------------------------------------------------------- harness


class Gate:
    """A point a job blocks at until the test releases it."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.entered = threading.Event()
        self.release = threading.Event()
        self.returned = threading.Event()
        self.timed_out = False

    def block(self) -> None:
        self.entered.set()
        if not self.release.wait(BOUND):
            self.timed_out = True
            raise RuntimeError(f"harness: gate {self.name} was never released")


class Hold:
    """W12: a UI callback that keeps the app's message queue busy."""

    def __init__(self) -> None:
        self.scheduled: bool | None = None
        self.entered = threading.Event()
        self.acknowledged = False
        self.active_at_write: bool | None = None
        self.reason: str | None = None  # "footer" or "deadline"
        self.done = threading.Event()


class Harness:
    def __init__(self) -> None:
        self.app: FunctualizeInlineTUI | None = None
        self.gates = {
            name: Gate(name) for name in ("live", "flush", "shutdown", "own_a", "own_b")
        }
        self.hold = Hold()
        self.calls: dict[str, int] = {}
        self.thread_alive_after_join: dict[str, bool] = {}
        self.late_print_error: BaseException | None = None
        self.saw_shutdown: bool | None = None
        self.capture_calls: list[tuple[str, Any, bool, bool]] = []
        self.helper_threads: list[threading.Thread] = []
        # W9: the complete execute_job_sync call made by the job worker.
        self.exec_done = threading.Event()
        self.exec_result: list[Any] = []
        self.exec_error: BaseException | None = None
        self.streams_before: tuple[Any, Any] = (sys.stdout, sys.stderr)
        self.held_streams_were_app_streams: bool | None = None

    def register(self, t: threading.Thread) -> threading.Thread:
        self.helper_threads.append(t)
        return t

    def count(self, job: str) -> None:
        self.calls[job] = self.calls.get(job, 0) + 1

    def release_all(self) -> None:
        for gate in self.gates.values():
            gate.release.set()
        alive = []
        for t in self.helper_threads:
            if t.ident is None:  # registered but never started
                continue
            t.join(BOUND)
            if t.is_alive():
                alive.append(t.name)
        assert not alive, f"harness: test threads still alive at teardown: {alive}"


@pytest.fixture()
def s1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    h = Harness()

    # Registration-lifetime instrumentation (W14): record every capture
    # (de)registration the TUI makes, without changing what it does.
    begin = FunctualizeInlineTUI.begin_capture_print
    end = FunctualizeInlineTUI.end_capture_print

    def spy_begin(
        self: Any, target: Any, stdout: bool = True, stderr: bool = True
    ) -> None:
        h.capture_calls.append(("begin", target, stdout, stderr))
        begin(self, target, stdout=stdout, stderr=stderr)

    def spy_end(self: Any, target: Any) -> None:
        h.capture_calls.append(("end", target, False, False))
        end(self, target)

    monkeypatch.setattr(FunctualizeInlineTUI, "begin_capture_print", spy_begin)
    monkeypatch.setattr(FunctualizeInlineTUI, "end_capture_print", spy_end)

    # Whole-execution instrumentation (W9): wrap the public execute_job_sync
    # that the TUI's job worker calls, and record how the complete call ended
    # (return value or exception). Behaviour is unchanged.
    real_execute_job_sync = job_execution.execute_job_sync

    def recorded_execute_job_sync(*args: Any, **kwargs: Any) -> Any:
        try:
            result = real_execute_job_sync(*args, **kwargs)
            h.exec_result.append(result)
            return result
        except BaseException as exc:
            h.exec_error = exc
            raise
        finally:
            h.exec_done.set()

    monkeypatch.setattr(job_execution, "execute_job_sync", recorded_execute_job_sync)

    func_app = FunctualizeApp(name="s1capture")

    def live() -> str:
        try:
            print("W1-LIVE-SENTINEL")
            h.gates["live"].block()
            return "ok"
        finally:
            h.gates["live"].returned.set()

    def streams() -> str:
        print("W2-STDOUT-LINE")
        print("W2-STDERR-PRINT", file=sys.stderr)
        sys.stderr.write("W2-STDERR-WRITE\n")
        return "ok"

    def fragments() -> str:
        print("a", end="")
        sys.stdout.write("")
        print("b")
        sys.stdout.write("W3-L1\nW3-L2\n")
        print("")
        print("W3-[bold]literal[/bold]")
        print("   W3-INDENTED   x")
        print("W3-TRAILING   ")
        print("W3-TAIL", end="")
        return "ok"

    def mixed() -> str:
        sys.stdout.write("out-")
        sys.stderr.write("err-")
        sys.stdout.write("complete\n")
        sys.stderr.write("complete\n")
        sys.stdout.write("out-tail")
        sys.stderr.write("err-tail")
        return "ok"

    def flushes() -> str:
        try:
            sys.stdout.write("W3-FLUSHED")
            sys.stdout.flush()
            sys.stderr.write("W3-FLUSH-MARK\n")
            h.gates["flush"].block()
            sys.stdout.write("-END\n")
            return "ok"
        finally:
            h.gates["flush"].returned.set()

    def first() -> str:
        h.count("first")
        print("W4-A-OUT")
        return "ok"

    def second() -> str:
        h.count("second")
        print("W4-B-OUT")
        return "ok"

    def fails() -> str:
        print("W5-F-OUT")
        print("W5-F-TAIL", end="")
        raise ValueError("planned failure")

    def logs(rc: RunContext) -> str:
        rc.log("W6-LOGGED")
        return "ok"

    def threaded() -> str:
        def worker() -> None:
            print("W8-THREAD-OUT")
            print("W8-THREAD-ERR", file=sys.stderr)

        t = h.register(threading.Thread(target=worker, name="w8-worker"))
        t.start()
        t.join(BOUND)
        h.thread_alive_after_join["threaded"] = t.is_alive()
        return "ok"

    @surface_hint("stdout")
    def loud() -> str:
        h.count("loud")
        print("W7-SHOULD-NOT-RUN")
        return "ok"

    def terminal(tty: TTY) -> str:
        h.count("terminal")
        print("W7-TTY-SHOULD-NOT-RUN")
        return "ok"

    def busy_ui() -> str:
        app = h.app
        hold = h.hold

        async def hold_ui_queue() -> None:
            # Runs as an app message handler, so the app's message queue
            # stays busy while it awaits; the event loop itself keeps running.
            hold.entered.set()
            deadline = time.monotonic() + BOUND
            try:
                while True:
                    # The run's header may not be in the panel yet when
                    # the hold starts; that is "no footer yet", not an error.
                    if _has_footer(_run_delta_or_empty(app, "busy_ui")):
                        hold.reason = "footer"
                        return
                    if time.monotonic() > deadline:
                        hold.reason = "deadline"
                        return
                    await asyncio.sleep(0.01)
            finally:
                hold.done.set()

        hold.scheduled = app.call_later(hold_ui_queue)
        if not hold.scheduled:
            raise RuntimeError("harness: could not schedule the UI hold")
        if not hold.entered.wait(BOUND):
            raise RuntimeError("harness: the UI hold never started")
        hold.acknowledged = True
        hold.active_at_write = hold.reason is None
        print("W12-LAST", end="")
        return "ok"

    def shutdown_job() -> str:
        gate = h.gates["shutdown"]
        try:
            # The streams the app installed while it runs; a job (or a
            # logging handler it set up) can keep such a reference.
            held_out, held_err = sys.stdout, sys.stderr
            h.held_streams_were_app_streams = (
                held_out is not h.streams_before[0]
                and held_err is not h.streams_before[1]
            )
            gate.block()
            # Proceed only once the app's shutdown is under way.
            deadline = time.monotonic() + BOUND
            while h.app.is_running and time.monotonic() < deadline:
                time.sleep(0.005)
            h.saw_shutdown = not h.app.is_running
            try:
                # Late writes through the app's own stream objects reach the
                # capture path while the UI can no longer render, and through
                # whatever the process streams are now.
                print("W9-LATE-HELD", file=held_out)
                print("W9-LATE-HELD-PARTIAL", end="", file=held_out)
                print("W9-LATE-HELD-ERR", file=held_err)
                print("W9-LATE")
                print("W9-LATE-PARTIAL", end="")
            except BaseException as exc:  # recorded, asserted by the test
                h.late_print_error = exc
            return "ok"
        finally:
            gate.returned.set()

    def own_a() -> str:
        try:
            print("W13-A-1")
            print("W13-A-TAIL", end="")
            h.gates["own_a"].block()
            # Written after run B has taken the capture over (rule 3/7).
            print("W13-A-LATE")
            return "ok"
        finally:
            h.gates["own_a"].returned.set()

    def own_b() -> str:
        try:
            print("W13-B-1")
            h.gates["own_b"].block()
            print("W13-B-2", end="")
            return "ok"
        finally:
            h.gates["own_b"].returned.set()

    for name, fn in {
        "live": live,
        "streams": streams,
        "fragments": fragments,
        "mixed": mixed,
        "flushes": flushes,
        "first": first,
        "second": second,
        "fails": fails,
        "logs": logs,
        "threaded": threaded,
        "loud": loud,
        "terminal": terminal,
        "busy_ui": busy_ui,
        "shutdown_job": shutdown_job,
        "own_a": own_a,
        "own_b": own_b,
    }.items():
        func_app.register_dynamic_job(name, fn)
    h.app = FunctualizeInlineTUI(func_app)
    try:
        yield h
    finally:
        h.release_all()
        h.app = None


# ---------------------------------------------------------------- helpers


def _lines(app: FunctualizeInlineTUI) -> list[str]:
    log = app.query_one("#output-log", RichLog)
    return [line.text for line in log.lines]


def _run_delta_or_empty(app: FunctualizeInlineTUI, job: str) -> list[str]:
    """Like ``_run_delta``, but [] while the run's header is not shown yet."""
    header = f"{RUNNING} func {job}"
    if not any(t.startswith(header) for t in _lines(app)):
        return []
    return _run_delta(app, job)


def _run_delta(app: FunctualizeInlineTUI, job: str) -> list[str]:
    """Panel lines after the most recent ``Running: func <job>`` header."""
    lines = _lines(app)
    header = f"{RUNNING} func {job}"
    starts = [i for i, text in enumerate(lines) if text.startswith(header)]
    assert starts, f"no Running header for {job!r}:\n" + "\n".join(lines)
    delta = lines[starts[-1] + 1 :]
    if delta and set(delta[0]) == {"─"}:  # the header's rule line
        delta = delta[1:]
    return delta


async def _workers_done(app: FunctualizeInlineTUI) -> None:
    """Wait for the app's workers, bounded: a hang fails the test."""
    try:
        await asyncio.wait_for(app.workers.wait_for_complete(), BOUND)
    except TimeoutError:
        pytest.fail("timed out waiting for the app's workers to complete")


async def _until(pilot: Any, condition: Any, what: str) -> None:
    deadline = time.monotonic() + BOUND
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out waiting for: {what}")
        await pilot.pause(0.02)


def _has_footer(delta: list[str]) -> bool:
    return any(t.startswith(FOOTERS) for t in delta)


async def _start(app: FunctualizeInlineTUI, pilot: Any, job: str) -> None:
    app._smart_bar.value = job
    await pilot.pause()
    app.action_execute()
    await pilot.pause()


async def _run(app: FunctualizeInlineTUI, pilot: Any, job: str) -> list[str]:
    """Start ``job`` through the real smart bar and wait for its footer."""
    await _start(app, pilot, job)
    await _workers_done(app)
    await _until(pilot, lambda: _has_footer(_run_delta(app, job)), f"footer of {job}")
    await pilot.pause()
    return _run_delta(app, job)


def _footer_index(delta: list[str]) -> int:
    return next(i for i, t in enumerate(delta) if t.startswith(FOOTERS))


def _once_before_footer(delta: list[str], text: str) -> None:
    joined = "\n".join(delta)
    assert delta.count(text) == 1, f"{text!r} exactly once:\n{joined}"
    assert delta.index(text) < _footer_index(delta), (
        f"{text!r} before footer:\n{joined}"
    )


def _style_colors(app: FunctualizeInlineTUI, text: str) -> set[str]:
    """Colors of the segments that render the panel line equal to ``text``."""
    log = app.query_one("#output-log", RichLog)
    for line in log.lines:
        if line.text == text:
            return {
                seg.style.color.name
                for seg in line
                if seg.style is not None and seg.style.color is not None
            }
    raise AssertionError(f"line {text!r} not in panel")


# ---------------------------------------------------------------- W1


async def test_w1_stdout_reaches_the_panel_while_the_job_runs(s1) -> None:
    app, gate = s1.app, s1.gates["live"]
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        try:
            await _start(app, pilot, "live")
            await _until(pilot, gate.entered.is_set, "job body entered")
            await _until(
                pilot,
                lambda: "W1-LIVE-SENTINEL" in _run_delta(app, "live"),
                "live sentinel in the panel while the job is still blocked",
            )
            # Still inside the job body, not released by the test, no footer.
            assert not gate.returned.is_set() and not gate.timed_out
            assert not gate.release.is_set()
            assert not _has_footer(_run_delta(app, "live"))
        finally:
            gate.release.set()
        await _workers_done(app)
        await _until(pilot, lambda: _has_footer(_run_delta(app, "live")), "footer")
        assert not gate.timed_out
        delta = _run_delta(app, "live")
        assert delta[_footer_index(delta)].startswith(DONE)
        _once_before_footer(delta, "W1-LIVE-SENTINEL")


# ---------------------------------------------------------------- W2


async def test_w2_stderr_reaches_the_panel_styled(s1) -> None:
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        delta = await _run(app, pilot, "streams")
        for text in ("W2-STDOUT-LINE", "W2-STDERR-PRINT", "W2-STDERR-WRITE"):
            _once_before_footer(delta, text)
        assert "red" in _style_colors(app, "W2-STDERR-PRINT")
        assert "red" in _style_colors(app, "W2-STDERR-WRITE")
        assert _style_colors(app, "W2-STDOUT-LINE") == set()


# ---------------------------------------------------------------- W3


async def test_w3_partial_and_multi_line_writes_are_whole_literal_lines(s1) -> None:
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        delta = await _run(app, pilot, "fragments")
        body = delta[: _footer_index(delta)]
        assert body == [
            "ab",
            "W3-L1",
            "W3-L2",
            "",
            "W3-[bold]literal[/bold]",
            "   W3-INDENTED   x",
            "W3-TRAILING   ",
            "W3-TAIL",
        ], "\n".join(delta)
        # Nothing of the run is delivered again after its footer.
        await pilot.pause()
        await pilot.pause()
        lines = _lines(app)
        for text in ("ab", "W3-L1", "W3-L2", "W3-TRAILING   ", "W3-TAIL"):
            assert lines.count(text) == 1, f"{text!r} exactly once:\n" + "\n".join(
                lines
            )


async def test_w3m_stdout_and_stderr_buffer_separately(s1) -> None:
    """Rule 6: separate partial-line buffers per stream; complete lines in
    the order their newlines arrive; at close stdout's rest before stderr's."""
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        delta = await _run(app, pilot, "mixed")
        body = delta[: _footer_index(delta)]
        assert body == ["out-complete", "err-complete", "out-tail", "err-tail"], (
            "\n".join(delta)
        )
        assert delta[_footer_index(delta)].startswith(DONE)
        for text in ("err-complete", "err-tail"):
            assert "red" in _style_colors(app, text), text
        for text in ("out-complete", "out-tail"):
            assert _style_colors(app, text) == set(), text


async def test_w3f_flush_does_not_force_a_partial_line_out(s1) -> None:
    """Rule 6: flush() does not emit an unfinished line; it shows on its newline."""
    app, gate = s1.app, s1.gates["flush"]
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        try:
            await _start(app, pilot, "flushes")
            await _until(pilot, gate.entered.is_set, "job body entered")
            # The later stderr line is delivered, so the flushed stdout
            # fragment has had its chance to appear and must not have.
            await _until(
                pilot,
                lambda: "W3-FLUSH-MARK" in _run_delta(app, "flushes"),
                "stderr mark in the panel while the job is blocked",
            )
            assert not gate.returned.is_set()
            assert not any("W3-FLUSHED" in t for t in _run_delta(app, "flushes"))
        finally:
            gate.release.set()
        await _workers_done(app)
        await _until(pilot, lambda: _has_footer(_run_delta(app, "flushes")), "footer")
        assert not gate.timed_out
        _once_before_footer(_run_delta(app, "flushes"), "W3-FLUSHED-END")


# ---------------------------------------------------------------- W4


async def test_w4_capture_ends_with_the_run_and_the_next_run_is_clean(s1) -> None:
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        await _run(app, pilot, "first")
        print("W4-AFTER-RUN")
        await pilot.pause()
        await pilot.pause()
        assert "W4-AFTER-RUN" not in _lines(app)
        delta_b = await _run(app, pilot, "second")
        assert "W4-A-OUT" not in delta_b
        assert "W4-AFTER-RUN" not in _lines(app)
        assert _lines(app).count("W4-A-OUT") <= 1


async def test_w4b_the_second_run_shows_its_own_output(s1) -> None:
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        delta_a = await _run(app, pilot, "first")
        _once_before_footer(delta_a, "W4-A-OUT")
        delta_b = await _run(app, pilot, "second")
        _once_before_footer(delta_b, "W4-B-OUT")
        assert "W4-A-OUT" not in delta_b


# ---------------------------------------------------------------- W5


def _raising_execute(request: Any) -> Any:
    print("W5-F-OUT")
    print("W5-F-TAIL", end="")
    raise RuntimeError("escaped the API")


@pytest.mark.parametrize(
    ("path", "footer"),
    [("returned", FAILED), ("escaped", ERROR)],
    ids=["returned-failure", "escaping-exception"],
)
async def test_w5_failed_run_keeps_its_output_and_the_next_run_is_clean(
    s1, monkeypatch, path: str, footer: str
) -> None:
    """Rules 3, 5: on both failure paths the run's complete and partial output
    is in the panel exactly once before the failure footer, the return code
    is unchanged, and the next run shows only its own output."""
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        if path == "returned":
            delta = await _run(app, pilot, "fails")
        else:
            with monkeypatch.context() as m:
                m.setattr(app._func_app, "execute", _raising_execute)
                delta = await _run(app, pilot, "first")
        assert delta[_footer_index(delta)].startswith(footer), "\n".join(delta)
        _once_before_footer(delta, "W5-F-OUT")
        _once_before_footer(delta, "W5-F-TAIL")
        assert app.return_code == 1

        delta_b = await _run(app, pilot, "second")
        assert delta_b[_footer_index(delta_b)].startswith(DONE)
        _once_before_footer(delta_b, "W4-B-OUT")
        assert not any(t.startswith("W5-") for t in delta_b), "\n".join(delta_b)
        assert app.return_code == 0
        assert _lines(app).count("W5-F-OUT") == 1
        assert _lines(app).count("W5-F-TAIL") == 1


# ---------------------------------------------------------------- W6


async def test_w6_rc_log_still_reaches_the_panel(s1) -> None:
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        delta = await _run(app, pilot, "logs")
        assert sum("W6-LOGGED" in t for t in delta) == 1, "\n".join(delta)


# ---------------------------------------------------------------- W7


@pytest.mark.parametrize(
    ("job", "sentinel"),
    [("loud", "W7-SHOULD-NOT-RUN"), ("terminal", "W7-TTY-SHOULD-NOT-RUN")],
    ids=["stdout-hint", "requires-tty"],
)
async def test_w7_terminal_surfaces_hand_off_without_a_panel_run(
    s1, monkeypatch, job: str, sentinel: str
) -> None:
    app = s1.app
    handoffs: list[list[str]] = []
    workers_started: list[Any] = []

    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        registry_before = dict(app._capture_print)
        real_run_worker = app.run_worker

        def spy_run_worker(*args: Any, **kwargs: Any) -> Any:
            workers_started.append(kwargs.get("name"))
            return real_run_worker(*args, **kwargs)

        monkeypatch.setattr(app, "request_handoff", handoffs.append)
        monkeypatch.setattr(app, "run_worker", spy_run_worker)
        await _start(app, pilot, job)
        await _workers_done(app)
        await pilot.pause()
        assert handoffs == [[job]]
        assert "cmd-exec" not in workers_started, workers_started
        assert s1.calls.get(job, 0) == 0
        assert sentinel not in _lines(app)
        assert dict(app._capture_print) == registry_before


# ---------------------------------------------------------------- W8


async def test_w8_a_secondary_thread_during_the_run_is_shown_once(s1) -> None:
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        delta = await _run(app, pilot, "threaded")
        assert s1.thread_alive_after_join.get("threaded") is False
        _once_before_footer(delta, "W8-THREAD-OUT")
        _once_before_footer(delta, "W8-THREAD-ERR")
        assert "red" in _style_colors(app, "W8-THREAD-ERR")


async def test_w8b_a_thread_printing_after_the_run_is_not_shown(s1) -> None:
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        await _run(app, pilot, "first")
        t = s1.register(
            threading.Thread(target=lambda: print("W8-AFTER-THREAD"), name="w8b-after")
        )
        t.start()
        await asyncio.to_thread(t.join, BOUND)
        assert not t.is_alive()
        await pilot.pause()
        await pilot.pause()
        assert "W8-AFTER-THREAD" not in _lines(app)


# ---------------------------------------------------------------- W9


async def test_w9_app_exit_while_a_job_is_blocked_shuts_down_cleanly(
    s1, monkeypatch, capfd
) -> None:
    """Rule 8: quitting mid-run does not hang; the job body runs to its end
    and its late prints raise nothing; the complete execute_job_sync call
    (job body and the capture cleanup after it) returns 0 within the bound
    and raises nothing; the process streams are restored."""
    app, gate = s1.app, s1.gates["shutdown"]
    thread_errors: list[Any] = []
    monkeypatch.setattr(threading, "excepthook", thread_errors.append)
    stdout_before, stderr_before = sys.stdout, sys.stderr

    async def _drive() -> None:
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            try:
                await _start(app, pilot, "shutdown_job")
                await _until(pilot, gate.entered.is_set, "job body entered")
                app.exit()
            finally:
                # Released now; the job itself waits until shutdown is under
                # way (the app stops running) before printing.
                gate.release.set()

    await asyncio.wait_for(_drive(), BOUND * 2)
    assert await asyncio.to_thread(gate.returned.wait, BOUND), "job body never ended"
    assert await asyncio.to_thread(s1.exec_done.wait, BOUND), (
        "execute_job_sync did not return after the job body ended"
    )
    assert not gate.timed_out
    assert s1.held_streams_were_app_streams is True, (
        "harness: the job did not see the app's own streams"
    )
    assert s1.saw_shutdown is True, "job printed before shutdown was under way"
    assert s1.late_print_error is None, repr(s1.late_print_error)
    assert s1.exec_error is None, repr(s1.exec_error)
    # The job body returned normally, so the run's outcome is unchanged by
    # shutdown (rule 5): return code 0, as on the unchanged pin. A capture
    # cleanup failure must not turn it into an error result (rule 8).
    assert s1.exec_result == [0], s1.exec_result
    assert thread_errors == [], thread_errors
    assert sys.stdout is stdout_before
    assert sys.stderr is stderr_before
    print("W9-AFTER-EXIT")  # must not raise once the app is gone
    out, _err = capfd.readouterr()
    assert "W9-AFTER-EXIT" in out


# ---------------------------------------------------------------- W10


async def test_w10_a_second_trigger_during_a_run_starts_no_second_run(s1) -> None:
    """A trigger while a job worker runs is ignored: no second job body."""
    app, gate = s1.app, s1.gates["live"]
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        try:
            await _start(app, pilot, "live")
            await _until(pilot, gate.entered.is_set, "first job body entered")
            await _start(app, pilot, "second")
            # The first run was still blocked when the second trigger came.
            assert not gate.returned.is_set() and not gate.release.is_set()
        finally:
            gate.release.set()
        await _workers_done(app)
        await _until(pilot, lambda: _has_footer(_run_delta(app, "live")), "footer")
        assert not gate.timed_out
        lines = _lines(app)
        assert not any(t.startswith(f"{RUNNING} func second") for t in lines)
        assert s1.calls.get("second", 0) == 0
        assert "W4-B-OUT" not in lines


# ---------------------------------------------------------------- W11


async def test_w11_headless_echo_to_the_real_streams_is_kept(s1, capfd) -> None:
    """Rule 9 control: headless mode still echoes printed text to the real
    standard streams, outside a run and during one."""
    # Textual writes headless echo to sys.__stdout__/sys.__stderr__. Drain
    # prior buffered writes before this test's own sentinels are produced.
    sys.__stdout__.flush()
    sys.__stderr__.flush()
    capfd.readouterr()
    app = s1.app
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        print("W11-OUTSIDE-OUT")
        print("W11-OUTSIDE-ERR", file=sys.stderr)
        await pilot.pause()
        await _run(app, pilot, "streams")
        print("W11-AFTER-OUT")
        await pilot.pause()
    # The original stdout is block-buffered when the runner redirects output
    # to a file. Flush while capfd is still active, before observing the FDs.
    sys.__stdout__.flush()
    sys.__stderr__.flush()
    out, err = capfd.readouterr()
    assert "W11-OUTSIDE-OUT" in out and "W11-AFTER-OUT" in out
    assert "W11-OUTSIDE-ERR" in err
    assert "W2-STDOUT-LINE" in out
    assert "W2-STDERR-PRINT" in err and "W2-STDERR-WRITE" in err


# ---------------------------------------------------------------- W12


async def test_w12_output_lands_before_the_footer_while_the_ui_is_busy(s1) -> None:
    """Rule 5: the run's text is in the panel before its footer even when the
    app's message queue is busy as the job ends. The harness proves the
    queue was held from before the last write until the footer appeared."""
    app, hold = s1.app, s1.hold
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        await _run(app, pilot, "busy_ui")
        assert await asyncio.to_thread(hold.done.wait, BOUND), "UI hold never ended"
        await _workers_done(app)
        await pilot.pause()
        await pilot.pause()
        assert hold.scheduled is True, "harness: UI hold not scheduled"
        assert hold.acknowledged, "harness: job did not see the UI hold start"
        assert hold.active_at_write is True, "harness: hold ended before the write"
        assert hold.reason == "footer", f"harness: hold released by {hold.reason}"
        delta = _run_delta(app, "busy_ui")
        assert delta[_footer_index(delta)].startswith(DONE), "\n".join(delta)
        _once_before_footer(delta, "W12-LAST")


# ---------------------------------------------------------------- W13


async def test_w13_a_late_close_cannot_end_a_newer_session(s1) -> None:
    """Rules 3, 5, 7: if a PANEL execution starts while an earlier run's
    session is still open (the run guard bypassed, as when a worker stops being
    tracked while its thread lives on), the earlier session is ended and its
    text delivered before the new job body runs. Text the earlier run writes
    after that belongs to the newer session (process-wide capture), exactly
    once. The earlier run's own close, arriving later, does not end the newer
    session."""
    app = s1.app
    gate_a, gate_b = s1.gates["own_a"], s1.gates["own_b"]
    result_b: list[int] = []

    def run_b() -> None:
        result_b.append(execute_job_sync(app, "own_b", {}))

    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        t = s1.register(threading.Thread(target=run_b, name="w13-run-b"))
        try:
            await _start(app, pilot, "own_a")
            await _until(pilot, gate_a.entered.is_set, "run A body entered")
            await _until(
                pilot, lambda: "W13-A-1" in _lines(app), "A's line in the panel"
            )

            t.start()
            await _until(pilot, gate_b.entered.is_set, "run B body entered")
            await _until(
                pilot, lambda: "W13-B-1" in _lines(app), "B's line in the panel"
            )
            lines = _lines(app)
            assert lines.count("W13-A-1") == 1 and lines.count("W13-B-1") == 1
            # A's unfinished line was delivered when B's run began, before B's
            # job body printed anything.
            assert lines.count("W13-A-TAIL") == 1, "\n".join(lines)
            assert (
                lines.index("W13-A-1")
                < lines.index("W13-A-TAIL")
                < lines.index("W13-B-1")
            )

            # A writes a fresh line after the takeover, then ends; its stale
            # close happens now, while B's session is open.
            gate_a.release.set()
            await _workers_done(app)
            await _until(pilot, lambda: DONE in _lines(app), "A's footer")
            assert not gate_a.timed_out
            await _until(
                pilot, lambda: "W13-A-LATE" in _lines(app), "A's late line in the panel"
            )

            # B prints after A's close; it must still reach the panel.
            gate_b.release.set()
            await asyncio.to_thread(t.join, BOUND)
        finally:
            gate_a.release.set()
            gate_b.release.set()
        assert not t.is_alive() and not gate_b.timed_out
        assert result_b == [0]
        await _until(pilot, lambda: _lines(app).count(DONE) >= 2, "B's footer")
        await pilot.pause()
        await pilot.pause()
        lines = _lines(app)
        last_footer = max(i for i, x in enumerate(lines) if x.startswith(DONE))
        assert lines.count("W13-B-2") == 1, "\n".join(lines)
        assert lines.index("W13-B-1") < lines.index("W13-B-2") < last_footer
        # A's late write was accepted by B's session: once, after B's first
        # line, before B's footer.
        assert lines.count("W13-A-LATE") == 1, "\n".join(lines)
        assert lines.index("W13-B-1") < lines.index("W13-A-LATE") < last_footer
        for text in ("W13-A-1", "W13-A-TAIL", "W13-B-1"):
            assert lines.count(text) == 1, text


# ---------------------------------------------------------------- W14


async def test_w14_one_subscription_for_the_app_lifetime(s1, monkeypatch) -> None:
    """Rule 2 (implementation constraint): the TUI registers exactly one
    print subscriber, for stdout and stderr, while it is constructed, and
    never removes or re-adds it across successful and failed runs."""
    app = s1.app
    begins = [c for c in s1.capture_calls if c[0] == "begin"]
    assert len(begins) == 1, s1.capture_calls
    _, target, stdout, stderr = begins[0]
    assert stdout is True and stderr is True
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        assert target in app._capture_print
        await _run(app, pilot, "first")
        await _run(app, pilot, "fails")
        with monkeypatch.context() as m:
            m.setattr(app._func_app, "execute", _raising_execute)
            await _run(app, pilot, "second")
        await _run(app, pilot, "streams")
        assert target in app._capture_print
        assert s1.capture_calls == [begins[0]], s1.capture_calls
