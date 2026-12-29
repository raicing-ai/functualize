"""The direct CLI's inline prompt collector (spec B2 H1, B5, B6; AC-8, AC-11 H1)."""

from __future__ import annotations

import contextlib
import io
import os
import pty
import sys
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("textual")

from functualize._types.interactivity import (  # noqa: E402
    InputNotAvailable,
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)
from functualize.ui import inline_prompt_session  # noqa: E402
from functualize.ui._inline_prompt import (  # noqa: E402
    InlinePromptCollector,
    _InlinePromptApp,
)

PI = PromptIntent
CHOICES = [PromptChoice("eu"), PromptChoice("us", disabled=True), PromptChoice("ap")]


def req(intent: PromptIntent, default: Any = None, **kw: Any) -> PromptRequest:
    return PromptRequest(question="Region?", intent=intent, default=default, **kw)


# ── the inline app, driven by keys ──────────────────────────────────────────

CASES = [
    (req(PI.CONFIRM_DESTRUCTIVE), ["y", "e", "s", "enter"], "yes\n", (True, "user")),
    (req(PI.CONFIRM_NEUTRAL, default=False), ["enter"], "\n", (False, "default")),
    (req(PI.SELECT, choices=CHOICES), ["down", "enter"], "3\n", ("ap", "user")),
    (
        req(PI.MULTI_SELECT, choices=CHOICES),
        ["space", "tab", "enter"],
        "1\n",
        (["eu"], "user"),
    ),
    (req(PI.TEXT_INPUT, default="d"), ["enter"], "\n", ("d", "default")),
    (req(PI.SECRET_INPUT), ["p", "enter"], "p\n", ("p", "user")),
    (req(PI.ACKNOWLEDGE), ["enter"], "\n", (True, "user")),
]
IDS = [c[0].intent.value for c in CASES]


async def _pilot(request: PromptRequest, keys: list[str]) -> Any:
    app = _InlinePromptApp(request)
    async with app.run_test(size=(80, 12)) as pilot:
        await pilot.pause()
        for key in keys:
            await pilot.press(key)
        await pilot.pause()
    return app.return_value


@pytest.mark.parametrize(("request_", "keys", "typed", "expected"), CASES, ids=IDS)
async def test_inline_app_answers_per_intent(
    request_: PromptRequest, keys: list[str], typed: str, expected: tuple[Any, str]
) -> None:
    assert await _pilot(request_, keys) == PromptResponse(*expected)


async def test_inline_app_cancel() -> None:
    assert await _pilot(req(PI.TEXT_INPUT, default="d"), ["escape"]) == PromptResponse(
        None, "cancelled"
    )


async def test_inline_app_timeout_returns_the_default() -> None:
    app = _InlinePromptApp(req(PI.SELECT, default="eu", choices=CHOICES, timeout=0.2))
    async with app.run_test(size=(80, 12)) as pilot:
        await pilot.pause(0.6)
    assert app.return_value == PromptResponse("eu", "timeout")


async def test_no_color_is_honoured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Textual reads NO_COLOR itself; every rendered line passes a colour filter."""
    from textual.filter import Monochrome, NoColor

    monkeypatch.setenv("NO_COLOR", "1")
    app = _InlinePromptApp(req(PI.TEXT_INPUT))
    async with app.run_test(size=(80, 12)) as pilot:
        await pilot.pause()
        assert app.no_color
        assert any(isinstance(f, (NoColor, Monochrome)) for f in app._filters)
        await pilot.press("escape")
    assert app.return_value == PromptResponse(None, "cancelled")


# ── the collector: presentation choice, plain path, busy ────────────────────


class _Terminal:
    """stdin and stderr on a real PTY; ``master`` is where keys are typed.

    pytest's capture re-installs ``sys.stderr`` between fixture setup and the
    test call, so each test calls :meth:`attach` first.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._mp = monkeypatch
        self.master, slave = pty.openpty()
        self._in = os.fdopen(slave, "r")
        self._err = os.fdopen(os.dup(slave), "w")

    def attach(self) -> int:
        self._mp.setenv("TERM", "xterm-256color")
        self._mp.setattr(sys, "stdin", self._in)
        self._mp.setattr(sys, "stderr", self._err)
        return self.master

    def close(self) -> None:
        self._in.close()
        self._err.close()
        os.close(self.master)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Terminal]:
    term = _Terminal(monkeypatch)
    try:
        yield term
    finally:
        term.close()


@pytest.fixture
def no_textual(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbidden(*_a: Any, **_k: Any) -> None:
        pytest.fail("a Textual app was started on the plain path")

    monkeypatch.setattr(_InlinePromptApp, "run", _forbidden)


@pytest.mark.parametrize(("request_", "keys", "typed", "expected"), CASES, ids=IDS)
def test_term_dumb_gives_identical_answers_on_the_plain_path(
    terminal: _Terminal,
    no_textual: None,
    monkeypatch: pytest.MonkeyPatch,
    request_: PromptRequest,
    keys: list[str],
    typed: str,
    expected: tuple[Any, str],
) -> None:
    master = terminal.attach()
    monkeypatch.setenv("TERM", "dumb")
    os.write(master, typed.encode())
    assert InlinePromptCollector().collect(request_) == PromptResponse(*expected)


def test_a_worker_thread_prompt_takes_the_plain_path(
    terminal: _Terminal, no_textual: None
) -> None:
    os.write(terminal.attach(), b"typed\n")
    out: list[Any] = []

    def worker() -> None:
        try:
            out.append(InlinePromptCollector().collect(req(PI.TEXT_INPUT, timeout=5)))
        except BaseException as exc:  # pragma: no cover - reported below
            out.append(exc)

    t = threading.Thread(target=worker)
    t.start()
    t.join(timeout=10)
    assert out == [PromptResponse("typed", "user")]


def test_can_draw_needs_main_thread_terminals_and_not_dumb(
    terminal: _Terminal, monkeypatch: pytest.MonkeyPatch
) -> None:
    terminal.attach()
    assert InlinePromptCollector.can_draw()
    monkeypatch.setenv("TERM", "dumb")
    assert not InlinePromptCollector.can_draw()
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    assert not InlinePromptCollector.can_draw()


def test_a_second_concurrent_prompt_is_busy(
    terminal: _Terminal, no_textual: None
) -> None:
    master = terminal.attach()
    collector = InlinePromptCollector()
    first: list[Any] = []
    t = threading.Thread(
        target=lambda: first.append(
            collector.collect(PromptRequest(question="First?", timeout=10))
        )
    )
    t.start()
    deadline = time.monotonic() + 5
    while not collector._flight.busy and time.monotonic() < deadline:
        time.sleep(0.01)
    started = time.monotonic()
    with pytest.raises(InputNotAvailable) as exc:
        collector.collect(PromptRequest(question="Second?", source_job="deploy"))
    assert time.monotonic() - started < 1.0
    text = str(exc.value)
    assert "deploy" in text and "Second?" in text and "busy" in text
    defaulted = collector.collect(PromptRequest(question="Third?", default="d"))
    assert defaulted == PromptResponse("d", "default")
    os.write(master, b"one\n")
    t.join(timeout=10)
    assert first == [PromptResponse("one", "user")]


# ── the session ─────────────────────────────────────────────────────────────


class _Host:
    def __init__(self) -> None:
        self._surface_stack: list[Any] = []
        self.lineages: list[object] = []

    def push_surface(self, s: Any, *, lineage: object = None) -> None:
        self._surface_stack.append(s)
        self.lineages.append(lineage)

    def pop_surface(self, s: Any = None) -> None:
        i = self._surface_stack.index(s)
        del self._surface_stack[i]
        del self.lineages[i]


def _request() -> Any:
    from functualize.app.utils import RunRequest, with_interaction

    return with_interaction(RunRequest(job_name="deploy", surface="app.execute"))


def test_session_attaches_for_the_window_and_pops_on_error() -> None:
    host = _Host()
    request = _request()
    with (
        contextlib.suppress(RuntimeError),
        inline_prompt_session(host, request=request) as collector,
    ):
        assert host._surface_stack == [collector]
        # Bound to the run that attached it, so it answers no other run.
        assert host.lineages == [request.interaction.lineage]
        raise RuntimeError("job failed")
    assert host._surface_stack == []


def test_the_collector_is_terminal_bound_and_presents_on_stderr() -> None:
    """The router offers it only to a terminal run, and under a machine format
    only because it shows that it draws on stderr (ADR-048)."""
    from functualize._types.interactivity import needs_terminal

    collector = InlinePromptCollector()
    assert needs_terminal(collector)
    assert collector.prompt_output is sys.stderr
