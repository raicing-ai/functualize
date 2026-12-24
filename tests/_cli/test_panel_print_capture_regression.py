"""Regression tests for inline TUI panel print capture lifecycle and ordering.

Covers pre-start sessions, transient panel write errors, modal screen stacking,
shutdown races, stalled and slow event loops, takeover delivery barriers, and
serialized ownership across concurrent callers.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import io
import sys
import threading
import time
from typing import Any

import pytest
from textual.app import App, ComposeResult
from textual.screen import ModalScreen
from textual.widgets import Label, RichLog

from functualize._cli.tui.app import FunctualizeInlineTUI
from functualize._cli.tui.job_execution import execute_job_sync
from functualize._cli.tui.panel_print_capture import PanelPrintCapture
from functualize.app.core import FunctualizeApp

BOUND = 5.0
SLOW_BOUND = 10.0
RUNNING = "▶ Running:"
DONE = "✓ Done"
FAILED = "✗ Failed"
ERROR = "✗ Error"
FOOTERS = (DONE, FAILED, ERROR)


class _PrintMsg:
    """Minimal print-event payload carrying the attributes Textual emits."""

    def __init__(self, text: str, stderr: bool = False) -> None:
        self.text = text
        self.stderr = stderr


class _ModalQuestion(ModalScreen[None]):
    def compose(self) -> ComposeResult:
        yield Label("question")


class _RecordingLog(RichLog):
    """RichLog that records each write along with the calling thread ID."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.writes: list[tuple[str, int]] = []

    def write(self, content: Any, *args: Any, **kwargs: Any) -> Any:
        text = getattr(content, "plain", str(content))
        self.writes.append((text, threading.get_ident()))
        return super().write(content, *args, **kwargs)


class _MinimalPanelApp(App[None]):
    def compose(self) -> ComposeResult:
        yield RichLog(id="output-log")


class _RecordingPanelApp(App[None]):
    def compose(self) -> ComposeResult:
        yield _RecordingLog(id="output-log")


class _FakeLog:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.warnings: list[str] = []

    def warning(self, msg: str, *args: Any) -> None:
        text = msg % args if args else msg
        with self._lock:
            self.warnings.append(text)


class _FakeWidget:
    def __init__(self, *, unavailable: bool = False) -> None:
        self._lock = threading.Lock()
        self._lines: list[str] = []
        self.unavailable = unavailable

    def write(self, content: Any) -> None:
        if self.unavailable:
            raise RuntimeError("panel unavailable")
        text = getattr(content, "plain", None)
        if text is None:
            text = str(content)
        with self._lock:
            self._lines.append(text)

    def snapshot(self) -> list[str]:
        with self._lock:
            return list(self._lines)


class _DeferredUiApp:
    """Minimal app double whose call_later queue is drained explicitly."""

    _thread_id: int | None = None

    def __init__(self, *, unavailable: bool = False, is_running: bool = True) -> None:
        self._thread_id = threading.get_ident()
        self.is_running = is_running
        self._widget = _FakeWidget(unavailable=unavailable)
        self._lock = threading.Lock()
        self._scheduled: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []
        self.log = _FakeLog()

    def query_one(self, _selector: str) -> _FakeWidget:
        if self._widget.unavailable:
            raise RuntimeError("panel unavailable")
        return self._widget

    def call_later(self, callback: Any, *args: Any, **kwargs: Any) -> bool:
        if not self.is_running:
            return False
        with self._lock:
            self._scheduled.append((callback, args, kwargs))
        return True

    def pump(self) -> None:
        while True:
            with self._lock:
                if not self._scheduled:
                    return
                callback, args, kwargs = self._scheduled.pop(0)
            callback(*args, **kwargs)

    def lines(self) -> list[str]:
        return self._widget.snapshot()


class _BusyUiApp:
    """App double whose call_later queue holds work until the test drops it."""

    _thread_id: int | None = None

    def __init__(self) -> None:
        self.shown: list[str] = []
        self.queued: list[tuple[Any, tuple[Any, ...]]] = []
        self.log = _FakeLog()

    def call_later(self, fn: Any, *args: Any) -> bool:
        self.queued.append((fn, args))
        return True

    def query_one(self, _selector: str) -> Any:
        shown = self.shown

        class _Log:
            def write(self, text: Any) -> None:
                shown.append(text.plain)

        return _Log()


async def _until(pilot: Any, condition: Any, what: str, timeout: float = BOUND) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out waiting for: {what}")
        await pilot.pause(0.02)


def _base_panel_lines(app: App[Any]) -> list[str]:
    log = app.screen_stack[0].query_one("#output-log", RichLog)
    return [line.text for line in log.lines]


def _run_delta(app: FunctualizeInlineTUI, job: str) -> list[str]:
    lines = _base_panel_lines(app)
    header = f"{RUNNING} func {job}"
    starts = [i for i, text in enumerate(lines) if text.startswith(header)]
    assert starts, f"no Running header for {job!r}:\n" + "\n".join(lines)
    delta = lines[starts[-1] + 1 :]
    if delta and set(delta[0]) == {"─"}:
        delta = delta[1:]
    return delta


def _has_footer(delta: list[str]) -> bool:
    return any(t.startswith(FOOTERS) for t in delta)


def _footer_index(delta: list[str]) -> int:
    return next(i for i, t in enumerate(delta) if t.startswith(FOOTERS))


async def _run_tui_job(app: FunctualizeInlineTUI, pilot: Any, job: str) -> list[str]:
    app._smart_bar.value = job
    await pilot.pause()
    app.action_execute()
    await pilot.pause()
    await asyncio.wait_for(app.workers.wait_for_complete(), BOUND)
    await _until(pilot, lambda: _has_footer(_run_delta(app, job)), f"footer of {job}")
    await pilot.pause()
    return _run_delta(app, job)


def _stalled_running_loop() -> asyncio.AbstractEventLoop:
    """Create a running event loop wedged in one callback (daemon thread)."""
    loop = asyncio.new_event_loop()
    entered = threading.Event()
    never = threading.Event()

    def _stuck() -> None:
        entered.set()
        never.wait()

    loop.call_soon(_stuck)
    threading.Thread(target=loop.run_forever, daemon=True).start()
    assert entered.wait(BOUND)
    return loop


def _run_with_stalled_loop(action: Any) -> dict[str, str]:
    async def scenario() -> dict[str, str]:
        app = _MinimalPanelApp()
        outcome: dict[str, str] = {}
        async with app.run_test() as pilot:
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]
            stalled = _stalled_running_loop()
            live = app._loop

            def job_thread() -> None:
                try:
                    action(capture, app, stalled, live)
                    outcome["result"] = "returned"
                except BaseException as exc:
                    outcome["result"] = f"raised {type(exc).__name__}: {exc}"

            worker = threading.Thread(target=job_thread, daemon=True)
            worker.start()
            await asyncio.to_thread(worker.join, BOUND)
            app._loop = live
            await pilot.pause()
        return outcome

    return asyncio.run(scenario())


# ------------------------------------------- pre-start and write-error recovery


async def test_pre_start_execute_job_sync_does_not_disable_capture_once_app_runs(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pre-start capture usage on a real FunctualizeInlineTUI must not disable it."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    func_app = FunctualizeApp(name="pre-start-real-tui")
    func_app.register_dynamic_job("greet", lambda: print("AFTER-START-LINE"))
    app = FunctualizeInlineTUI(func_app)

    # Opening/closing capture before the app starts (e.g. a direct session call
    # before run_test enters the event loop) must leave capture usable.
    token = app._panel_print_capture.open()
    assert app._panel_print_capture.post_message(_PrintMsg("PRE-START-LINE\n"))
    app._panel_print_capture.close(token)

    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        delta = await _run_tui_job(app, pilot, "greet")
        assert "AFTER-START-LINE" in delta, "\n".join(delta)
        assert delta.index("AFTER-START-LINE") < _footer_index(delta)


def test_capture_used_before_app_starts_still_works_once_running() -> None:
    """A session opened and closed before app start never permanently disables capture."""

    async def scenario() -> list[str]:
        app = _MinimalPanelApp()
        cap = PanelPrintCapture(app)  # type: ignore[arg-type]
        token = cap.open()
        assert cap.post_message(_PrintMsg("BEFORE-START\n"))
        cap.close(token)
        async with app.run_test() as pilot:
            await pilot.pause()

            def job() -> None:
                run_token = cap.open()
                assert cap.post_message(_PrintMsg("RUNNING\n"))
                cap.close(run_token)

            await asyncio.to_thread(job)
            await pilot.pause(0.2)
            return _base_panel_lines(app)

    assert "RUNNING" in asyncio.run(scenario())


def test_session_open_across_app_start_is_delivered() -> None:
    """A session opened before start and still open while running delivers normally."""

    async def scenario() -> list[str]:
        app = _MinimalPanelApp()
        cap = PanelPrintCapture(app)  # type: ignore[arg-type]
        token = cap.open()
        async with app.run_test() as pilot:
            await pilot.pause()

            def job() -> None:
                assert cap.post_message(_PrintMsg("ACROSS\n"))
                cap.close(token)

            await asyncio.to_thread(job)
            await pilot.pause(0.2)
            return _base_panel_lines(app)

    assert asyncio.run(scenario()) == ["ACROSS"]


async def test_panel_write_error_on_running_tui_does_not_disable_capture(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A single exception writing to #output-log must not disable later output or runs."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    func_app = FunctualizeApp(name="write-error-real-tui")

    def flaky_job() -> None:
        print("FIRST-FAILS")
        time.sleep(0.15)
        print("SECOND-SUCCEEDS")

    def next_job() -> None:
        print("NEXT-JOB-LINE")

    func_app.register_dynamic_job("flaky", flaky_job)
    func_app.register_dynamic_job("next_job", next_job)
    app = FunctualizeInlineTUI(func_app)

    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        log = app.query_one("#output-log", RichLog)
        orig_write = log.write
        tripped = [False]

        def fail_first_print(content: Any, *args: Any, **kwargs: Any) -> Any:
            if not tripped[0] and getattr(content, "plain", "") == "FIRST-FAILS":
                tripped[0] = True
                raise ValueError("one-off render error")
            return orig_write(content, *args, **kwargs)

        log.write = fail_first_print  # type: ignore[method-assign]

        delta_first = await _run_tui_job(app, pilot, "flaky")
        assert tripped[0] is True, "harness: first captured write did not raise"
        assert "SECOND-SUCCEEDS" in delta_first, "\n".join(delta_first)
        assert delta_first.index("SECOND-SUCCEEDS") < _footer_index(delta_first)

        delta_second = await _run_tui_job(app, pilot, "next_job")
        assert "NEXT-JOB-LINE" in delta_second, "\n".join(delta_second)
        assert delta_second.index("NEXT-JOB-LINE") < _footer_index(delta_second)


def test_one_drawing_error_does_not_disable_capture() -> None:
    """A single exception from panel write drops that batch and keeps capture active."""

    async def scenario() -> tuple[bool, bool, list[str]]:
        app = _MinimalPanelApp()
        cap = PanelPrintCapture(app)  # type: ignore[arg-type]
        result: dict[str, bool] = {}
        async with app.run_test() as pilot:
            await pilot.pause()
            log = app.query_one("#output-log", RichLog)
            orig = log.write
            calls = [0]

            def flaky(*args: Any, **kwargs: Any) -> Any:
                calls[0] += 1
                if calls[0] == 1:
                    raise ValueError("one-off render error")
                return orig(*args, **kwargs)

            log.write = flaky  # type: ignore[method-assign]

            def job() -> None:
                token = cap.open()
                cap.post_message(_PrintMsg("ONE\n"))
                time.sleep(0.3)
                result["after_error"] = cap.post_message(_PrintMsg("TWO\n"))
                cap.close(token)
                next_token = cap.open()
                result["next_session"] = cap.post_message(_PrintMsg("NEXT-RUN\n"))
                cap.close(next_token)

            worker = threading.Thread(target=job, daemon=True)
            worker.start()
            await asyncio.to_thread(worker.join, SLOW_BOUND)
            assert not worker.is_alive()
            await pilot.pause(0.3)
            return (
                result["after_error"],
                result["next_session"],
                _base_panel_lines(app),
            )

    after_error, next_session, panel = asyncio.run(scenario())
    assert after_error and next_session
    assert panel == ["TWO", "NEXT-RUN"], panel


def test_output_reaches_panel_while_modal_screen_is_open() -> None:
    """Captured output continues to reach #output-log under a pushed ModalScreen."""

    async def scenario() -> list[str]:
        app = _MinimalPanelApp()
        cap = PanelPrintCapture(app)  # type: ignore[arg-type]
        async with app.run_test() as pilot:
            await pilot.pause()
            app.push_screen(_ModalQuestion())
            await pilot.pause()

            def job() -> None:
                token = cap.open()
                cap.post_message(_PrintMsg("UNDER-MODAL\n"))
                cap.close(token)

            await asyncio.to_thread(job)
            await pilot.pause(0.2)
            return _base_panel_lines(app)

    assert asyncio.run(scenario()) == ["UNDER-MODAL"]


# -------------------------------------------- shutdown and session ownership


def test_late_write_and_close_against_unavailable_ui_do_not_raise_or_hang() -> None:
    """A late write and close against an unreachable panel neither raise nor hang."""
    fake = _DeferredUiApp(unavailable=True, is_running=False)
    capture = PanelPrintCapture(fake)  # type: ignore[arg-type]
    errors: list[BaseException] = []

    def exercise() -> None:
        try:
            token = capture.open()
            assert token > 0
            assert capture.post_message(_PrintMsg("LATE-STDOUT\n", False)) is True
            assert capture.post_message(_PrintMsg("LATE-PARTIAL", True)) is True
            capture.close(token)
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=exercise, daemon=True)
    worker.start()
    worker.join(BOUND)
    assert not worker.is_alive(), "late write/close hung against an unavailable UI"
    assert errors == [], [repr(e) for e in errors]


@pytest.mark.asyncio
async def test_app_shutdown_late_write_and_close_return_within_bound(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After app exit, late writes through held streams raise nothing and restore streams."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    entered = threading.Event()
    release = threading.Event()
    returned = threading.Event()
    late_errors: list[BaseException] = []
    results: list[int] = []
    exec_errors: list[BaseException] = []
    thread_errors: list[Any] = []
    monkeypatch.setattr(threading, "excepthook", thread_errors.append)
    app_holder: list[Any] = [None]
    state = {"saw_shutdown": False, "held_streams_were_app_streams": False}
    stdout_before, stderr_before = sys.stdout, sys.stderr

    func_app = FunctualizeApp(name="shutdown-capture")

    def shutdown_job() -> str:
        held_out, held_err = sys.stdout, sys.stderr
        state["held_streams_were_app_streams"] = (
            held_out is not stdout_before and held_err is not stderr_before
        )
        entered.set()
        try:
            if not release.wait(BOUND):
                raise RuntimeError("release gate timed out")
            deadline = time.monotonic() + BOUND
            app = app_holder[0]
            while app.is_running and time.monotonic() < deadline:
                time.sleep(0.005)
            state["saw_shutdown"] = not app.is_running
            try:
                print("LATE-HELD", file=held_out)
                print("LATE-HELD-PARTIAL", end="", file=held_out)
                print("LATE-HELD-ERR", file=held_err)
                print("LATE-PROCESS")
            except BaseException as exc:
                late_errors.append(exc)
            return "ok"
        finally:
            returned.set()

    func_app.register_dynamic_job("shutdown_job", shutdown_job)
    app = FunctualizeInlineTUI(func_app)
    app_holder[0] = app

    def run_execution() -> None:
        try:
            results.append(execute_job_sync(app, "shutdown_job", {}))
        except BaseException as exc:
            exec_errors.append(exc)

    worker = threading.Thread(target=run_execution, name="shutdown-exec", daemon=True)

    async def _drive() -> None:
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            try:
                worker.start()
                await _until(pilot, entered.is_set, "job body entered")
                app.exit()
            finally:
                release.set()

    await asyncio.wait_for(_drive(), BOUND * 2)
    assert await asyncio.to_thread(returned.wait, BOUND), "job body never ended"
    await asyncio.to_thread(worker.join, BOUND)
    assert not worker.is_alive(), "execute_job_sync did not return within the bound"
    assert state["held_streams_were_app_streams"] is True
    assert state["saw_shutdown"] is True
    assert late_errors == [], [repr(e) for e in late_errors]
    assert exec_errors == [], [repr(e) for e in exec_errors]
    assert results == [0], f"execute_job_sync returned {results!r}"
    assert thread_errors == [], repr(thread_errors)
    assert sys.stdout is stdout_before and sys.stderr is stderr_before


def test_no_ended_capture_session_state_reaches_subsequent_execution() -> None:
    """A closed session leaves no residual prefix or pending text for a later session."""
    fake = _DeferredUiApp()
    capture = PanelPrintCapture(fake)  # type: ignore[arg-type]

    first = capture.open()
    assert capture.post_message(_PrintMsg("OLD-LINE\n", False)) is True
    assert capture.post_message(_PrintMsg("OLD-TAIL", False)) is True
    capture.close(first)
    assert fake.lines() == ["OLD-LINE", "OLD-TAIL"]

    second = capture.open()
    assert second != first
    assert capture.post_message(_PrintMsg("NEW-LINE\n", False)) is True
    assert capture.post_message(_PrintMsg("NEW-TAIL", True)) is True
    capture.close(second)
    fake.pump()
    assert fake.lines() == ["OLD-LINE", "OLD-TAIL", "NEW-LINE", "NEW-TAIL"]


def test_pending_delivery_cannot_replay_ended_sessions_text() -> None:
    """Queued delivery work from an ended session never replays into a later session."""
    fake = _DeferredUiApp()
    capture = PanelPrintCapture(fake)  # type: ignore[arg-type]

    first = capture.open()
    assert capture.post_message(_PrintMsg("REPLAY-OLD\n", False)) is True
    capture.close(first)
    assert fake.lines() == ["REPLAY-OLD"]

    second = capture.open()
    assert capture.post_message(_PrintMsg("REPLAY-NEW\n", False)) is True
    fake.pump()
    capture.close(second)
    fake.pump()
    assert fake.lines() == ["REPLAY-OLD", "REPLAY-NEW"]


def test_stale_and_duplicate_closes_cannot_end_current_session() -> None:
    """Stale and duplicate closes have no effect on the active session."""
    fake = _DeferredUiApp()
    capture = PanelPrintCapture(fake)  # type: ignore[arg-type]

    first = capture.open()
    assert capture.post_message(_PrintMsg("A-1\n", False)) is True
    assert capture.post_message(_PrintMsg("A-TAIL", False)) is True
    second = capture.open()
    assert second != first
    assert capture.post_message(_PrintMsg("B-1\n", False)) is True

    capture.close(first)  # stale
    assert capture.post_message(_PrintMsg("B-2\n", False)) is True
    fake.pump()
    assert fake.lines() == ["A-1", "A-TAIL", "B-1", "B-2"]

    capture.close(second)
    capture.close(second)  # duplicate
    third = capture.open()
    assert third != second
    capture.close(second)  # stale during third
    assert capture.post_message(_PrintMsg("C-1\n", False)) is True
    capture.close(third)
    fake.pump()
    assert fake.lines() == ["A-1", "A-TAIL", "B-1", "B-2", "C-1"]


@pytest.mark.asyncio
async def test_ownership_changes_are_serialized() -> None:
    """Concurrent open/close/post calls yield unique tokens and exact-once delivery."""
    nthreads = 4
    per_thread = 8
    tokens: list[int] = []
    accepted: list[str] = []
    token_lock = threading.Lock()
    accepted_lock = threading.Lock()
    errors: list[BaseException] = []
    barrier = threading.Barrier(nthreads)
    app = _MinimalPanelApp()
    capture = PanelPrintCapture(app)  # type: ignore[arg-type]

    def worker(worker_id: int) -> None:
        try:
            barrier.wait(timeout=BOUND)
            for index in range(per_thread):
                token = capture.open()
                with token_lock:
                    tokens.append(token)
                marker = f"OWN-T{worker_id}-{index}"
                if capture.post_message(_PrintMsg(marker + "\n", False)):
                    with accepted_lock:
                        accepted.append(marker)
                capture.close(token)
        except BaseException as exc:
            errors.append(exc)

    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        threads = [
            threading.Thread(target=worker, args=(i,), daemon=True, name=f"own-{i}")
            for i in range(nthreads)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            await asyncio.to_thread(thread.join, BOUND)
            assert not thread.is_alive(), "ownership worker hung"
        assert errors == [], [repr(e) for e in errors]
        await pilot.pause()

        delivered = _base_panel_lines(app)
        assert all(line.startswith("OWN-T") for line in delivered), delivered
        assert len(delivered) == len(set(delivered)), "duplicate delivered line"
        assert sorted(delivered) == sorted(accepted)
        assert len(set(tokens)) == len(tokens) == nthreads * per_thread

        old = capture.open()
        assert capture.post_message(_PrintMsg("OWN-A\n", False)) is True
        new = capture.open()
        assert new != old
        assert capture.post_message(_PrintMsg("OWN-B1\n", False)) is True
        capture.close(old)
        assert capture.post_message(_PrintMsg("OWN-B2\n", False)) is True
        capture.close(new)
        await pilot.pause()
        all_lines = _base_panel_lines(app)
        assert all_lines[-3:] == ["OWN-A", "OWN-B1", "OWN-B2"], all_lines

        assert capture.post_message(_PrintMsg("OWN-AFTER-ALL\n", False)) is False
        await pilot.pause()
        assert _base_panel_lines(app) == all_lines


@pytest.mark.asyncio
async def test_takeover_from_worker_thread_delivers_earlier_output_before_newer_body(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a real TUI, takeover delivers earlier residual output before newer body runs."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    a_entered = threading.Event()
    a_release = threading.Event()
    b_entered = threading.Event()
    b_release = threading.Event()
    b_start_lines: list[list[str]] = []
    results: list[int] = []
    errors: list[BaseException] = []
    app_holder: list[Any] = [None]

    func_app = FunctualizeApp(name="takeover-worker")

    def takeover_a() -> str:
        try:
            print("WTAKE-A-LINE")
            print("WTAKE-A-TAIL", end="")
            a_entered.set()
            if not a_release.wait(BOUND):
                raise RuntimeError("takeover gate A timed out")
            return "ok"
        finally:
            a_entered.set()

    def takeover_b() -> str:
        try:
            log = app_holder[0].query_one("#output-log")
            b_start_lines.append([line.text for line in log.lines])
            print("WTAKE-B-BODY")
            b_entered.set()
            if not b_release.wait(BOUND):
                raise RuntimeError("takeover gate B timed out")
            return "ok"
        finally:
            b_entered.set()

    func_app.register_dynamic_job("takeover_a", takeover_a)
    func_app.register_dynamic_job("takeover_b", takeover_b)
    app = FunctualizeInlineTUI(func_app)
    app_holder[0] = app

    def start_execution(job: str, name: str) -> threading.Thread:
        def run() -> None:
            try:
                results.append(execute_job_sync(app, job, {}))
            except BaseException as exc:
                errors.append(exc)

        return threading.Thread(target=run, name=name, daemon=True)

    thread_a = start_execution("takeover_a", "takeover-a")
    thread_b = start_execution("takeover_b", "takeover-b")
    final_lines: list[str] = []

    async def _drive() -> None:
        nonlocal final_lines
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            output = app.query_one("#output-log", RichLog)
            output.add_class("visible")
            output.write("WTAKE-PANEL-READY")
            await _until(
                pilot,
                lambda: "WTAKE-PANEL-READY" in _base_panel_lines(app),
                "output panel rendered and sized",
            )
            thread_a.start()
            await _until(pilot, a_entered.is_set, "earlier job body entered")
            await _until(
                pilot,
                lambda: "WTAKE-A-LINE" in _base_panel_lines(app),
                "earlier session line delivered",
            )
            thread_b.start()
            await _until(pilot, b_entered.is_set, "newer job body entered")
            try:
                assert b_start_lines
                before = b_start_lines[0]
                assert "WTAKE-A-TAIL" in before, before
                assert "WTAKE-A-LINE" in before, before
                assert before.index("WTAKE-A-LINE") < before.index("WTAKE-A-TAIL")
            finally:
                a_release.set()
                b_release.set()
            await asyncio.to_thread(thread_a.join, BOUND)
            assert not thread_a.is_alive()
            await asyncio.to_thread(thread_b.join, BOUND)
            assert not thread_b.is_alive()
            await _until(
                pilot,
                lambda: "WTAKE-B-BODY" in _base_panel_lines(app),
                "newer body line delivered",
            )
            final_lines = _base_panel_lines(app)

    try:
        await asyncio.wait_for(_drive(), BOUND * 2)
    finally:
        a_release.set()
        b_release.set()
    assert errors == [], [repr(e) for e in errors]
    assert results == [0, 0]
    assert final_lines.count("WTAKE-A-LINE") == 1
    assert final_lines.count("WTAKE-A-TAIL") == 1
    assert final_lines.count("WTAKE-B-BODY") == 1
    assert (
        final_lines.index("WTAKE-A-LINE")
        < final_lines.index("WTAKE-A-TAIL")
        < final_lines.index("WTAKE-B-BODY")
    )


@pytest.mark.asyncio
async def test_close_and_open_while_app_is_stopping_return_within_bound(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """close() and open() while the app is stopping return within bound without raising."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)
    func_app = FunctualizeApp(name="stopping-capture")
    app = FunctualizeInlineTUI(func_app)
    capture = PanelPrintCapture(app)
    token = capture.open()
    assert capture.post_message(_PrintMsg("STOPPING-TAIL", True)) is True
    saw_stopping: dict[str, bool] = {}
    outcome: dict[str, Any] = {}
    errors: list[BaseException] = []
    done = threading.Event()

    def during_stopping() -> None:
        try:
            deadline = time.monotonic() + BOUND
            while app.is_running and time.monotonic() < deadline:
                time.sleep(0.005)
            saw_stopping["not_running"] = not app.is_running
            capture.close(token)
            outcome["reopened"] = capture.open()
        except BaseException as exc:
            errors.append(exc)
        finally:
            done.set()

    worker = threading.Thread(
        target=during_stopping, name="stopping-calls", daemon=True
    )

    async def _drive() -> None:
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            worker.start()
            app.exit()
            deadline = time.monotonic() + BOUND
            while app.is_running and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
            assert not app.is_running
            assert await asyncio.to_thread(done.wait, BOUND)
            loop_capture = PanelPrintCapture(app)
            loop_token = loop_capture.open()
            assert loop_capture.post_message(_PrintMsg("STOPPING-LOOP-TAIL", False))
            loop_capture.close(loop_token)

    await asyncio.wait_for(_drive(), BOUND * 2)
    await asyncio.to_thread(worker.join, BOUND)
    assert not worker.is_alive()
    assert saw_stopping.get("not_running") is True
    assert errors == [], [repr(e) for e in errors]
    assert done.is_set()
    assert outcome["reopened"] > token


def test_open_and_close_after_app_loop_closed_return_within_bound(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the app stops and its loop closes, open() and close() return safely."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.chdir(tmp_path)

    async def _run_once() -> tuple[Any, PanelPrintCapture, int, PanelPrintCapture, int]:
        func_app = FunctualizeApp(name="after-loop-closed")
        app = FunctualizeInlineTUI(func_app)
        takeover_capture = PanelPrintCapture(app)
        close_capture = PanelPrintCapture(app)
        takeover_token = takeover_capture.open()
        close_token = close_capture.open()
        assert takeover_capture.post_message(_PrintMsg("AFTER-LOOP-TAIL", False))
        assert close_capture.post_message(_PrintMsg("AFTER-LOOP-CLOSE-TAIL", True))
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            await pilot.exit(None)
        return app, takeover_capture, takeover_token, close_capture, close_token

    app, takeover_capture, takeover_token, close_capture, close_token = asyncio.run(
        _run_once()
    )
    assert app._loop is not None and app._loop.is_closed()
    outcome: dict[str, Any] = {}
    errors: list[BaseException] = []

    def after_stop() -> None:
        try:
            outcome["takeover_token"] = takeover_capture.open()
            close_capture.close(close_token)
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=after_stop, name="after-loop-closed", daemon=True)
    worker.start()
    worker.join(BOUND)
    assert not worker.is_alive()
    assert errors == [], [repr(e) for e in errors]
    assert outcome["takeover_token"] > takeover_token


# ------------------------------------ takeover, scheduling, and stalled loops


def test_takeover_delivers_earlier_session_before_newer_body_on_busy_ui() -> None:
    """With call_later deferred, open() delivers all earlier output before returning."""
    app = _BusyUiApp()
    capture = PanelPrintCapture(app)  # type: ignore[arg-type]
    capture.open()
    capture.post_message(_PrintMsg("A-LINE\n"))
    capture.post_message(_PrintMsg("A-TAIL"))
    capture.open()
    assert app.shown == ["A-LINE", "A-TAIL"]


def test_late_close_after_app_exited_does_not_raise() -> None:
    """Closing a session after the app has exited returns cleanly without raising."""

    class _Tiny(App[None]):
        pass

    async def run_and_exit() -> tuple[PanelPrintCapture, int]:
        app = _Tiny()
        async with app.run_test() as pilot:
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]
            token = capture.open()
            await pilot.exit(None)
        return capture, token

    capture, token = asyncio.run(run_and_exit())
    outcome: dict[str, str] = {}

    def late_close() -> None:
        try:
            capture.close(token)
            outcome["result"] = "returned"
        except Exception as exc:
            outcome["result"] = f"raised {type(exc).__name__}: {exc}"

    worker = threading.Thread(target=late_close, daemon=True)
    worker.start()
    worker.join(BOUND)
    assert outcome.get("result") == "returned"


def test_takeover_from_worker_thread_delivers_on_app_thread_before_open_returns() -> (
    None
):
    """Widget writes triggered by takeover happen on the app thread before open() returns."""

    async def scenario() -> tuple[list[str], int, int | None, list[tuple[str, int]]]:
        app = _RecordingPanelApp()
        async with app.run_test() as pilot:
            log = app.query_one("#output-log", _RecordingLog)
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]

            def job_thread() -> tuple[list[str], int]:
                capture.open()
                capture.post_message(_PrintMsg("A-LINE\n"))
                capture.post_message(_PrintMsg("A-TAIL"))
                capture.open()
                return [text for text, _ in log.writes], threading.get_ident()

            shown_at_takeover, job_ident = await asyncio.wait_for(
                asyncio.to_thread(job_thread), BOUND
            )
            await pilot.pause()
            return shown_at_takeover, job_ident, app._thread_id, list(log.writes)

    shown_at_takeover, _job_ident, app_ident, writes = asyncio.run(scenario())
    assert shown_at_takeover[-2:] == ["A-LINE", "A-TAIL"]
    off_thread = [text for text, ident in writes if ident != app_ident]
    assert not off_thread, f"panel written off app thread: {off_thread!r}"


def test_close_returns_when_app_loop_exists_but_is_not_running() -> None:
    """close() returns promptly when the app loop exists (not closed) but is idle."""

    class _Tiny(App[None]):
        pass

    app = _Tiny()
    idle = asyncio.new_event_loop()
    app._loop = idle
    app._thread_id = -1
    capture = PanelPrintCapture(app)  # type: ignore[arg-type]
    token = capture.open()
    capture.post_message(_PrintMsg("LATE-LINE\n"))
    outcome: dict[str, str] = {}

    def late_close() -> None:
        try:
            capture.close(token)
            outcome["result"] = "returned"
        except BaseException as exc:
            outcome["result"] = f"raised {type(exc).__name__}: {exc}"

    worker = threading.Thread(target=late_close, daemon=True)
    worker.start()
    worker.join(BOUND)
    idle.close()
    assert outcome.get("result") == "returned"


def test_close_lets_no_exception_from_ui_scheduling_escape() -> None:
    """Scheduling errors (e.g. CancelledError) never escape close()."""

    async def scenario() -> dict[str, str]:
        app = _MinimalPanelApp()
        outcome: dict[str, str] = {}
        async with app.run_test() as pilot:
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]

            def job_thread() -> None:
                token = capture.open()
                capture.post_message(_PrintMsg("ENDING\n"))

                def cancelled(*_args: Any, **_kwargs: Any) -> None:
                    raise concurrent.futures.CancelledError()

                orig_loop_schedule = app._loop.call_soon_threadsafe  # type: ignore[union-attr]
                app.call_from_thread = cancelled  # type: ignore[method-assign]
                app._loop.call_soon_threadsafe = cancelled  # type: ignore[union-attr,method-assign]
                try:
                    capture.close(token)
                    outcome["result"] = "returned"
                except BaseException as exc:
                    outcome["result"] = f"raised {type(exc).__name__}: {exc}"
                finally:
                    app._loop.call_soon_threadsafe = orig_loop_schedule  # type: ignore[union-attr,method-assign]

            await asyncio.wait_for(asyncio.to_thread(job_thread), BOUND)
            await pilot.pause()
        return outcome

    assert asyncio.run(scenario()).get("result") == "returned"


def test_close_returns_within_bound_when_loop_stalls_after_accepting_delivery() -> None:
    """close() returns within bound even when a running loop never executes the flush."""

    def action(capture: PanelPrintCapture, app: Any, stalled: Any, _live: Any) -> None:
        token = capture.open()
        capture.post_message(_PrintMsg("LAST-LINE\n"))
        capture.post_message(_PrintMsg("LAST-TAIL"))
        app._loop = stalled
        capture.close(token)

    assert _run_with_stalled_loop(action).get("result") == "returned"


def test_takeover_returns_within_bound_when_loop_stalls_after_accepting_delivery() -> (
    None
):
    """open() takeover returns within bound even when a running loop never runs the flush."""

    def action(capture: PanelPrintCapture, app: Any, stalled: Any, _live: Any) -> None:
        capture.open()
        capture.post_message(_PrintMsg("EARLIER-TAIL"))
        app._loop = stalled
        capture.open()

    assert _run_with_stalled_loop(action).get("result") == "returned"


# ----------------------------------------- slow live UI and single outbox order


def test_slow_live_ui_keeps_accepted_output_and_later_capture() -> None:
    """A 3 s busy UI loop never discards queued output or disables later sessions."""

    async def scenario() -> tuple[dict[str, Any], list[str]]:
        app = _MinimalPanelApp()
        result: dict[str, Any] = {}
        async with app.run_test() as pilot:
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]

            def job_thread() -> None:
                token = capture.open()
                capture.post_message(_PrintMsg("SLOW-UI-A\n"))
                app._loop.call_soon_threadsafe(time.sleep, 3.0)  # type: ignore[union-attr]
                capture.close(token)
                later = capture.open()
                result["later_accepted"] = capture.post_message(
                    _PrintMsg("SLOW-UI-B\n")
                )
                capture.close(later)

            worker = threading.Thread(target=job_thread, daemon=True)
            worker.start()
            await asyncio.to_thread(worker.join, SLOW_BOUND)
            result["job_returned"] = not worker.is_alive()
            await _until(
                pilot,
                lambda: any("SLOW-UI-B" in line for line in _base_panel_lines(app)),
                "second line after slow UI",
                timeout=SLOW_BOUND,
            )
            return result, _base_panel_lines(app)

    result, lines = asyncio.run(scenario())
    assert result.get("job_returned") is True
    assert result.get("later_accepted") is True
    assert [line for line in lines if "SLOW-UI" in line] == [
        "SLOW-UI-A",
        "SLOW-UI-B",
    ]


def test_takeover_waits_for_earlier_output_already_being_written() -> None:
    """open() waits for an in-flight write of the earlier session before returning."""

    async def scenario() -> dict[str, bool]:
        app = _MinimalPanelApp()
        result: dict[str, bool] = {}
        async with app.run_test() as pilot:
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]
            log = app.query_one("#output-log", RichLog)
            original_write = log.write
            writing = threading.Event()
            written = threading.Event()

            def slow_write(content: Any, *args: Any, **kwargs: Any) -> Any:
                if "IN-FLIGHT-A" in str(content):
                    writing.set()
                    time.sleep(0.5)
                    out = original_write(content, *args, **kwargs)
                    written.set()
                    return out
                return original_write(content, *args, **kwargs)

            log.write = slow_write  # type: ignore[method-assign]

            def job_thread() -> None:
                capture.open()
                capture.post_message(_PrintMsg("IN-FLIGHT-A\n"))
                result["write_started"] = writing.wait(SLOW_BOUND)
                capture.open()
                result["earlier_written_when_takeover_returned"] = written.is_set()

            worker = threading.Thread(target=job_thread, daemon=True)
            worker.start()
            await asyncio.to_thread(worker.join, SLOW_BOUND)
            await pilot.pause()
        return result

    result = asyncio.run(scenario())
    assert result.get("write_started") is True
    assert result.get("earlier_written_when_takeover_returned") is True


def test_takeover_leftover_write_cannot_overtake_earlier_session_output() -> None:
    """Fresh output written during a busy takeover stays strictly after earlier output."""

    async def scenario() -> list[str]:
        app = _MinimalPanelApp()
        async with app.run_test() as pilot:
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]
            release_ui = threading.Event()
            ui_blocked = threading.Event()

            def block_ui() -> None:
                ui_blocked.set()
                release_ui.wait(SLOW_BOUND)

            def job_thread() -> None:
                capture.open()
                capture.post_message(_PrintMsg("ORDER-A-1\n"))
                app._loop.call_soon_threadsafe(block_ui)  # type: ignore[union-attr]
                assert ui_blocked.wait(BOUND)
                capture.post_message(_PrintMsg("ORDER-A-TAIL"))
                # Trigger takeover while UI thread is blocked: wait expires after
                # WAIT_SECONDS, leaving ORDER-A-* queued ahead of ORDER-B-*.
                t_b = capture.open()
                capture.post_message(_PrintMsg("ORDER-B-1\n"))
                release_ui.set()
                capture.close(t_b)

            worker = threading.Thread(target=job_thread, daemon=True)
            try:
                worker.start()
                await asyncio.to_thread(worker.join, SLOW_BOUND)
                assert not worker.is_alive()
            finally:
                release_ui.set()
            await _until(
                pilot,
                lambda: "ORDER-B-1" in _base_panel_lines(app),
                "ORDER-B-1 delivered",
                timeout=SLOW_BOUND,
            )
            return _base_panel_lines(app)

    lines = [line for line in asyncio.run(scenario()) if line.startswith("ORDER-")]
    assert lines == ["ORDER-A-1", "ORDER-A-TAIL", "ORDER-B-1"], lines


def test_app_thread_flush_cannot_overtake_timed_out_batch() -> None:
    """A delivery triggered on the app thread stays behind an earlier timed-out batch."""

    async def scenario() -> tuple[bool, list[str]]:
        app = _MinimalPanelApp()
        async with app.run_test() as pilot:
            capture = PanelPrintCapture(app)  # type: ignore[arg-type]
            release_ui = threading.Event()
            ui_blocked = threading.Event()
            ui_done = threading.Event()
            state: dict[str, bool] = {}

            def block_ui() -> None:
                ui_blocked.set()
                release_ui.wait(SLOW_BOUND)
                # While the earlier queued _flush_on_ui is still pending behind
                # us on the app loop, deliver a second batch directly on the
                # app thread. Single-outbox ordering must keep FIFO-1 first.
                token2 = capture.open()
                capture.post_message(_PrintMsg("FIFO-2\n"))
                capture.close(token2)
                ui_done.set()

            def job_thread() -> None:
                try:
                    token = capture.open()
                    capture.post_message(_PrintMsg("FIFO-1\n"))
                    app._loop.call_soon_threadsafe(block_ui)  # type: ignore[union-attr]
                    assert ui_blocked.wait(BOUND)
                    # Wait expires after WAIT_SECONDS while block_ui holds the
                    # app thread, leaving FIFO-1 queued in the single outbox.
                    capture.close(token)
                    state["timed_out_before_release"] = not ui_done.is_set()
                finally:
                    release_ui.set()

            worker = threading.Thread(target=job_thread, daemon=True)
            worker.start()
            await asyncio.to_thread(worker.join, SLOW_BOUND)
            assert not worker.is_alive()
            assert await asyncio.to_thread(ui_done.wait, BOUND)
            await pilot.pause(0.2)
            return state.get("timed_out_before_release", False), _base_panel_lines(app)

    timed_out, all_lines = asyncio.run(scenario())
    assert timed_out is True
    lines = [line for line in all_lines if line.startswith("FIFO-")]
    assert lines == ["FIFO-1", "FIFO-2"], lines


def test_panel_write_error_diagnostic_is_nonrecursive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Capture diagnostics write to sys.__stderr__ without app.log or re-entry."""
    stderr_buf = io.StringIO()
    monkeypatch.setattr(sys, "__stderr__", stderr_buf)
    fake = _DeferredUiApp(unavailable=True, is_running=True)
    capture = PanelPrintCapture(fake)  # type: ignore[arg-type]
    post_calls: list[str] = []
    orig_post = capture.post_message

    def spy_post(message: Any) -> bool:
        post_calls.append(getattr(message, "text", ""))
        return orig_post(message)

    capture.post_message = spy_post  # type: ignore[method-assign]
    token = capture.open()
    assert orig_post(_PrintMsg("BOOM\n")) is True
    capture.close(token)

    assert post_calls == []
    assert fake.log.warnings == []
    assert (
        stderr_buf.getvalue()
        == "TUI could not write panel print output (RuntimeError).\n"
    )
