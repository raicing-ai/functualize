"""Surface-stack routing: event fan-out ordering and stack-scoped collect."""

from __future__ import annotations

import contextlib
import sys
from types import SimpleNamespace

import pytest  # noqa: TC002 - fixtures annotate with it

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
#
# The run-scoped matrix (grant, pair, lineage, owner) is
# `tests/execution/test_prompt_eligibility.py`. These pin what a caller with
# no run request gets: headless collectors only.


def test_no_request_sees_registered_headless_collectors_only() -> None:
    registered_terminal = _Collector("registered-terminal")
    registered_headless = _Collector("registered-headless", terminal=False)
    stacked_headless = _Collector("stacked-headless", terminal=False)
    app = _app([registered_terminal, registered_headless], [stacked_headless])
    assert active_collector(app, None) is registered_headless


def test_no_request_never_gets_a_terminal_collector() -> None:
    class Unflagged:
        def collect(self, request: object) -> object:
            return None

    assert active_collector(_app([Unflagged(), _Collector("t")], []), None) is None


def test_the_probe_errors_of_a_custom_stream_refuse_terminal_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from functualize._types.run_request import RunRequest, resolve_interaction

    def broken_probe() -> bool:
        raise RuntimeError("embedded stream probe failed")

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=broken_probe))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(isatty=lambda: True))
    app = FunctualizeApp(name="routing")
    app.extensions.register_surface(_Collector("terminal"))
    request = resolve_interaction(RunRequest(job_name="j", surface="func.job"))
    assert app.collector(request) is None
    headless = _Collector("headless", terminal=False)
    app.extensions.register_surface(headless)
    assert app.collector(request) is headless


# --- the stdin rung (spec B1 rung 2) ----------------------------------------


def test_stdin_rung_answers_at_a_terminal(monkeypatch) -> None:
    """No host, no registered collector, stdin and stdout a real PTY: the plain
    prompt asks and answers."""
    import os
    import pty
    import sys

    from functualize._engine.capabilities.stdin_collector import StdinCollector
    from functualize._primitives.terminal_owner import TerminalOwner
    from functualize._types.interactivity import (
        PromptIntent,
        PromptRequest,
        PromptResponse,
    )
    from functualize.app.utils import RunRequest, with_interaction

    master, slave = pty.openpty()
    tty_in = os.fdopen(slave, "r")
    tty_out = os.fdopen(os.dup(slave), "w")
    try:
        monkeypatch.setattr(sys, "stdin", tty_in)
        monkeypatch.setattr(sys, "stdout", tty_out)
        app = _app([_Render("panel")], [])
        app._terminal_owner = TerminalOwner()
        request = with_interaction(RunRequest(job_name="j", surface="func.job"))
        collector = active_collector(app, request)
        # Arbitrated by the app's terminal owner (ADR-048), around the plain
        # prompt on the run's own pair.
        assert isinstance(getattr(collector, "inner", None), StdinCollector)
        assert collector is not None
        os.write(master, b"eu\n")
        response = collector.collect(
            PromptRequest(question="Region?", intent=PromptIntent.TEXT_INPUT, timeout=5)
        )
        assert response == PromptResponse("eu", "user")
    finally:
        tty_in.close()
        tty_out.close()
        os.close(master)


def test_stdin_rung_is_none_off_a_terminal() -> None:
    # pytest captures stdin/stdout, so neither is a TTY here.
    from functualize.app.utils import RunRequest, with_interaction

    app = _app([_Render("panel")], [])
    request = with_interaction(RunRequest(job_name="j", surface="func.job"))
    assert active_collector(app, request) is None


def test_stdin_collector_is_not_cached() -> None:
    from functualize._engine.capabilities import stdin_collector

    assert not hasattr(stdin_collector, "_STDIN_COLLECTOR")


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
