"""Surface-stack routing: event fan-out ordering and stack-scoped collect."""

from __future__ import annotations

import contextlib
from types import SimpleNamespace

import pytest

from functualize._engine.capabilities import stdin_collector
from functualize._engine.capabilities.tty import TTY
from functualize._engine.surface_routing import active_collector, iter_fanout_surfaces
from functualize.app.core import FunctualizeApp


class _Render:
    def __init__(self, name: str, terminal: bool = True) -> None:
        self.name = name
        self.needs_terminal = terminal

    def handle_event(self, event: object) -> None:  # Surface
        pass


class _Collector(_Render):
    def collect(self, request: object) -> object:  # + PromptCollector
        return None


def _app(surfaces: list, stack: list) -> SimpleNamespace:
    return SimpleNamespace(_surfaces=surfaces, _surface_stack=stack)


# --- fan-out ordering -------------------------------------------------------


def test_fanout_registered_then_stacked() -> None:
    # A headless stacked surface does not open an exclusive window, so all
    # surfaces receive in registered-then-stacked order.
    a, b = _Render("a"), _Render("b")
    c = _Render("c", terminal=False)
    out = iter_fanout_surfaces(_app([a, b], [c]))
    assert out == [a, b, c]


def test_fanout_skips_terminal_surfaces_during_exclusive_window() -> None:
    panel = _Render("panel", terminal=True)
    logfile = _Render("logfile", terminal=False)  # headless
    exclusive = _Render("job-app", terminal=True)  # pushed, owns the terminal

    out = iter_fanout_surfaces(_app([panel, logfile], [exclusive]))
    # The registered terminal panel is skipped; the headless log and the
    # active exclusive surface both receive.
    assert panel not in out
    assert logfile in out
    assert exclusive in out


def test_fanout_no_exclusive_window_delivers_to_all() -> None:
    panel = _Render("panel", terminal=True)
    logfile = _Render("logfile", terminal=False)
    out = iter_fanout_surfaces(_app([panel, logfile], []))
    assert set(out) == {panel, logfile}


# --- collect resolution -----------------------------------------------------


def test_active_collector_prefers_registered_collector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(stdin_collector.StdinCollector, "is_available", lambda: True)
    coll = _Collector("bar")
    assert active_collector(_app([_Render("panel"), coll], [])) is coll


def test_active_collector_top_of_stack_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stdin_collector.StdinCollector, "is_available", lambda: True)
    registered = _Collector("registered")
    stacked = _Collector("stacked")
    assert active_collector(_app([registered], [stacked])) is stacked


@pytest.mark.parametrize(
    ("stdin_tty", "stdout_tty", "eligible"),
    [
        (True, True, True),
        (False, True, False),
        (True, False, False),
        (False, False, False),
    ],
)
def test_terminal_eligibility_checks_both_streams(
    monkeypatch: pytest.MonkeyPatch, stdin_tty: bool, stdout_tty: bool, eligible: bool
) -> None:
    monkeypatch.setattr(
        stdin_collector.sys, "stdin", SimpleNamespace(isatty=lambda: stdin_tty)
    )
    monkeypatch.setattr(
        stdin_collector.sys, "stdout", SimpleNamespace(isatty=lambda: stdout_tty)
    )
    terminal = _Collector("terminal")
    app = FunctualizeApp(name="routing")
    app.extensions.register_surface(terminal)
    if eligible:
        assert app.collector() is terminal
    else:
        assert app.collector() is None


def test_terminal_probe_error_refuses_collector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken_probe() -> bool:
        raise OSError("stream closed")

    monkeypatch.setattr(
        stdin_collector.sys, "stdin", SimpleNamespace(isatty=broken_probe)
    )
    app = FunctualizeApp(name="routing")
    app.extensions.register_surface(_Collector("terminal"))
    assert app.collector() is None


@pytest.mark.parametrize("failed_stream", ["stdin", "stdout"])
def test_unexpected_probe_error_still_routes_headless_only(
    monkeypatch: pytest.MonkeyPatch, failed_stream: str
) -> None:
    def broken_probe() -> bool:
        raise RuntimeError("embedded stream probe failed")

    good = SimpleNamespace(isatty=lambda: True)
    broken = SimpleNamespace(isatty=broken_probe)
    monkeypatch.setattr(
        stdin_collector,
        "sys",
        SimpleNamespace(
            stdin=broken if failed_stream == "stdin" else good,
            stdout=broken if failed_stream == "stdout" else good,
        ),
    )
    app = FunctualizeApp(name="routing")
    app.extensions.register_surface(_Collector("terminal"))
    assert app.collector() is None

    headless = _Collector("headless", terminal=False)
    app.extensions.register_surface(headless)
    assert app.collector() is headless


@pytest.mark.parametrize("failed_stream", ["stdin", "stdout"])
def test_second_probe_error_refuses_stdin_fallback(
    monkeypatch: pytest.MonkeyPatch, failed_stream: str
) -> None:
    probe_calls = 0

    def fails_after_first_probe() -> bool:
        nonlocal probe_calls
        probe_calls += 1
        if probe_calls == 1:
            return True
        raise RuntimeError("second stream probe failed")

    good = SimpleNamespace(isatty=lambda: True)
    failing = SimpleNamespace(isatty=fails_after_first_probe)
    monkeypatch.setattr(
        stdin_collector,
        "sys",
        SimpleNamespace(
            stdin=failing if failed_stream == "stdin" else good,
            stdout=failing if failed_stream == "stdout" else good,
        ),
    )
    app = FunctualizeApp(name="routing")
    assert app.collector() is None
    assert probe_calls == 2


def test_headless_priority_skips_terminal_collectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(stdin_collector.StdinCollector, "is_available", lambda: False)
    registered_terminal = _Collector("registered-terminal")
    registered_headless = _Collector("registered-headless", terminal=False)
    stacked_terminal = _Collector("stacked-terminal")
    stacked_headless = _Collector("stacked-headless", terminal=False)
    assert (
        active_collector(
            _app(
                [registered_terminal, registered_headless],
                [stacked_headless, stacked_terminal],
            )
        )
        is stacked_headless
    )
    assert (
        active_collector(
            _app([registered_terminal, registered_headless], [stacked_terminal])
        )
        is registered_headless
    )


def test_unflagged_collector_requires_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stdin_collector.StdinCollector, "is_available", lambda: False)

    class Unflagged:
        def collect(self, request: object) -> object:
            return None

    assert active_collector(_app([Unflagged()], [])) is None


# --- TTY.run pushes the app as the active surface ---------------------------


def test_tty_run_pushes_and_pops_surface_app() -> None:
    stack: list = []
    funcapp = SimpleNamespace(
        _surfaces=[],
        _surface_stack=stack,
        push_surface=lambda s, lineage=None: stack.append(s),
        pop_surface=lambda s=None: stack.pop(),
    )

    class _App(_Render):
        def __init__(self) -> None:
            super().__init__("job-app")
            self.on_stack_during_run: bool | None = None

        def run(self) -> str:
            # While the app runs it must be the active surface.
            self.on_stack_during_run = self in stack
            return "done"

    app = _App()
    tty = TTY(caps={}, available=True, funcapp=funcapp)
    assert tty.run(app) == "done"
    assert app.on_stack_during_run is True
    assert stack == []  # popped in finally


def test_tty_run_pops_on_exception() -> None:
    stack: list = []
    funcapp = SimpleNamespace(
        _surfaces=[],
        _surface_stack=stack,
        push_surface=lambda s, lineage=None: stack.append(s),
        pop_surface=lambda s=None: stack.pop(),
    )

    class _App(_Render):
        def __init__(self) -> None:
            super().__init__("job-app")

        def run(self) -> None:
            raise RuntimeError("boom")

    tty = TTY(caps={}, available=True, funcapp=funcapp)
    with contextlib.suppress(RuntimeError):
        tty.run(_App())
    assert stack == []  # unwound despite the crash
