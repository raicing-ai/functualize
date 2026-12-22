"""Who may answer a run's prompt: the router's eligibility contract (C7).

A compositional matrix over the run's grant, its output format and which of its
streams are terminals, plus the early run-scoped ownership witnesses: two
terminal runs contend through the app's terminal owner (AC-15 a, c), a headless
run is never eligible and never waits (d), a pushed surface answers only its own
lineage (f), and a collector that cannot show machine-safe streams is excluded
before presentation (AC-14 c). Synchronized with events; no sleeps.
"""

from __future__ import annotations

import io
import os
import sys
import threading
from collections.abc import Iterator
from typing import IO, Any

import pytest

from functualize._engine.capabilities.stdin_collector import StdinCollector
from functualize._engine.surface_routing import (
    _Arbitrated,
    active_collector,
    active_live_zone,
)
from functualize._primitives import prompt_answers as pa
from functualize._types.interactivity import (
    InputNotAvailable,
    PromptRequest,
    PromptResponse,
)
from functualize._types.run_request import RunRequest, resolve_interaction
from functualize.app import FunctualizeApp

pytestmark = pytest.mark.skipif(os.name != "posix", reason="pty-driven")


class _Pty:
    def __init__(self) -> None:
        self.master, self.slave = os.openpty()
        self.read: IO[str] = os.fdopen(os.dup(self.slave), "r")
        self.write: IO[str] = os.fdopen(os.dup(self.slave), "w")

    def type(self, data: bytes) -> None:
        os.write(self.master, data)

    def close(self) -> None:
        self.read.close()
        self.write.close()
        os.close(self.master)
        os.close(self.slave)


@pytest.fixture
def pty() -> Iterator[_Pty]:
    p = _Pty()
    try:
        yield p
    finally:
        p.close()


def _streams(
    monkeypatch: pytest.MonkeyPatch,
    pty: _Pty,
    *,
    stdin: bool = True,
    stdout: bool = True,
    stderr: bool = True,
) -> dict[str, Any]:
    chosen = {
        "stdin": pty.read if stdin else io.StringIO(),
        "stdout": pty.write if stdout else io.StringIO(),
        "stderr": pty.write if stderr else io.StringIO(),
    }
    for name, stream in chosen.items():
        monkeypatch.setattr(sys, name, stream)
    return chosen


def _request(surface: str = "func.job", fmt: str = "auto") -> RunRequest:
    return resolve_interaction(
        RunRequest(job_name="j", surface=surface, output_format=fmt)  # type: ignore[arg-type]
    )


class _Collector:
    """A registered collector; terminal-dependent unless told otherwise."""

    def __init__(self, *, terminal: bool = True, output: Any = None) -> None:
        self.needs_terminal = terminal
        if output is not None:
            self.prompt_output = output
        self.calls = 0

    def handle_event(self, event: object) -> None:
        pass

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.calls += 1
        return PromptResponse(value="from-collector", source="user")


class _Zone(_Collector):
    def add(self, construct: object) -> None:
        pass

    def panel(self, construct: object) -> None:
        pass


def _inner(selected: Any) -> Any:
    return selected.inner if isinstance(selected, _Arbitrated) else selected


# ── the fallback on the run's pair ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("fmt", "ttys", "expected_out"),
    [
        ("auto", {"stdin": True, "stdout": True, "stderr": False}, "stdout"),
        ("raw", {"stdin": True, "stdout": True, "stderr": False}, "stdout"),
        ("json", {"stdin": True, "stdout": False, "stderr": True}, "stderr"),
        ("ndjson", {"stdin": True, "stdout": True, "stderr": True}, "stderr"),
        ("auto", {"stdin": True, "stdout": False, "stderr": True}, None),
        ("auto", {"stdin": False, "stdout": True, "stderr": True}, None),
        ("json", {"stdin": True, "stdout": True, "stderr": False}, None),
        ("json", {"stdin": False, "stdout": True, "stderr": True}, None),
    ],
)
def test_the_fallback_is_built_on_the_runs_own_pair(
    monkeypatch: pytest.MonkeyPatch,
    pty: _Pty,
    fmt: str,
    ttys: dict[str, bool],
    expected_out: str | None,
) -> None:
    streams = _streams(monkeypatch, pty, **ttys)
    selected = active_collector(FunctualizeApp(name="a"), _request(fmt=fmt))
    if expected_out is None:
        assert selected is None
        return
    assert isinstance(selected, _Arbitrated)
    assert isinstance(selected.inner, StdinCollector)
    assert selected.inner.prompt_output is streams[expected_out]


@pytest.mark.parametrize(
    "door",
    ["http", "mcp.tool", "mcp.run-job", "mcp.async", "lambda", "event.job-submit"],
)
def test_a_wire_door_never_gets_a_terminal_collector(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty, door: str
) -> None:
    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    app.extensions.register_surface(_Collector())
    assert active_collector(app, _request(surface=door)) is None


def test_a_nested_door_without_a_grant_is_not_eligible(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    _streams(monkeypatch, pty)
    assert (
        active_collector(FunctualizeApp(name="a"), _request(surface="invoke")) is None
    )


def test_a_headless_collector_answers_even_a_headless_run(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    _streams(monkeypatch, pty, stdin=False, stdout=False, stderr=False)
    app = FunctualizeApp(name="a")
    recorder = _Collector(terminal=False)
    app.extensions.register_surface(recorder)
    assert active_collector(app, _request(surface="http")) is recorder


# ── machine formats: stream compatibility (D2) ──────────────────────────────


def test_a_terminal_collector_that_cannot_show_stderr_is_excluded(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    """AC-14 (c): excluded before presentation; the fallback answers."""
    streams = _streams(monkeypatch, pty, stdout=False)
    app = FunctualizeApp(name="a")
    legacy = _Collector()  # no prompt_output, like the legacy inline plugin
    app.extensions.register_surface(legacy)
    selected = active_collector(app, _request(fmt="json"))
    assert isinstance(selected, _Arbitrated)
    assert isinstance(selected.inner, StdinCollector)
    pty.type(b"typed\n")
    response = selected.collect(PromptRequest("Q?"))
    assert response.value == "typed"
    assert legacy.calls == 0
    assert streams["stdout"].getvalue() == ""


def test_a_terminal_collector_presenting_on_stderr_is_eligible(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    streams = _streams(monkeypatch, pty, stdout=False)
    app = FunctualizeApp(name="a")
    safe = _Collector(output=streams["stderr"])
    app.extensions.register_surface(safe)
    assert _inner(active_collector(app, _request(fmt="json"))) is safe


def test_normal_format_keeps_a_terminal_collector_eligible(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    legacy = _Collector()
    app.extensions.register_surface(legacy)
    selected = active_collector(app, _request())
    assert isinstance(selected, _Arbitrated)
    assert selected.inner is legacy


# ── order and lineage (ADR-001, C11) ────────────────────────────────────────


def test_pushed_of_the_runs_lineage_beats_registered_beats_fallback(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    request = _request()
    assert request.interaction is not None
    registered, pushed = _Collector(), _Collector()
    app.extensions.register_surface(registered)
    assert _inner(active_collector(app, request)) is registered
    app.push_surface(pushed, lineage=request.interaction.lineage)
    assert _inner(active_collector(app, request)) is pushed


@pytest.mark.parametrize("headless", [False, True])
def test_another_lineage_never_answers_through_a_pushed_surface(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty, headless: bool
) -> None:
    """AC-15 (f): applies to pushed headless collectors too (lineage first)."""
    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    mine, theirs = _request(), _request()
    assert mine.interaction is not None
    surface = _Zone(terminal=not headless)
    app.push_surface(surface, lineage=mine.interaction.lineage)
    assert _inner(active_collector(app, mine)) is surface
    other = active_collector(app, theirs)
    assert _inner(other) is not surface
    assert active_live_zone(app, mine) is surface
    assert active_live_zone(app, theirs) is None


def test_an_unbound_push_answers_no_run(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    surface = _Zone()
    app.push_surface(surface, lineage=None)
    assert _inner(active_collector(app, _request())) is not surface
    assert active_live_zone(app, _request()) is None


# ── one terminal owner: two runs contend, a headless run never waits ────────


def _blocked_reader(
    selected: Any, request: PromptRequest, pty: _Pty
) -> tuple[threading.Thread, dict[str, Any]]:
    """Start ``selected.collect`` in a thread; return once its question is shown."""
    import select

    result: dict[str, Any] = {}

    def run() -> None:
        result["r"] = selected.collect(request)

    t = threading.Thread(target=run)
    t.start()
    shown = b""
    while request.question.encode() not in shown:
        ready, _, _ = select.select([pty.master], [], [], 5)
        assert ready, "the question never appeared"
        shown += os.read(pty.master, 4096)
    return t, result


def test_two_terminal_runs_one_reads_and_the_other_is_busy(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    """AC-15 (a), (c): competing fresh fallbacks; exactly one reads."""
    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    first = active_collector(app, _request())
    second = active_collector(app, _request())
    assert isinstance(first, _Arbitrated) and isinstance(second, _Arbitrated)
    assert first.inner is not second.inner
    t, result = _blocked_reader(first, PromptRequest("First?"), pty)
    # The second collection must return at once (no-block budget): run it on a
    # thread so a regression that lets it read shows up red, not as a hang.
    second_out: dict[str, Any] = {}
    second_t = threading.Thread(
        target=lambda: second_out.setdefault(
            "r", second.collect(PromptRequest("Second?", default="d"))
        )
    )
    second_t.start()
    second_t.join(5)
    if second_t.is_alive():
        pty.type(b"unblock\nunblock\n")
        second_t.join(5)
        t.join(5)
        pytest.fail("the second prompt read the terminal instead of being busy")
    busy = second_out["r"]
    assert (busy.value, busy.source) == ("d", "default")
    with pytest.raises(InputNotAvailable, match=pa.TERMINAL_BUSY):
        second.collect(PromptRequest("Second?", source_job="j"))
    pty.type(b"mine\n")
    t.join(5)
    assert result["r"].value == "mine"
    assert not app._terminal_owner.busy


def test_a_headless_run_is_never_eligible_and_never_waits(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    """AC-15 (d)."""
    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    terminal = active_collector(app, _request())
    t, result = _blocked_reader(terminal, PromptRequest("Q?"), pty)
    assert active_collector(app, _request(surface="http")) is None
    pty.type(b"x\n")
    t.join(5)
    assert result["r"].value == "x"


def test_an_invalid_default_raises_before_the_owner_is_claimed(
    monkeypatch: pytest.MonkeyPatch, pty: _Pty
) -> None:
    from functualize._types.interactivity import PromptChoice, PromptIntent

    _streams(monkeypatch, pty)
    app = FunctualizeApp(name="a")
    selected = active_collector(app, _request())
    assert selected is not None
    from functualize._primitives.terminal_owner import TerminalOwner

    claims: list[object] = []
    real = TerminalOwner.claim
    monkeypatch.setattr(
        TerminalOwner, "claim", lambda self, *a: claims.append(a) or real(self, *a)
    )
    with pytest.raises(ValueError, match="not an enabled choice"):
        selected.collect(
            PromptRequest(
                "Q?",
                intent=PromptIntent.SELECT,
                default="x",
                choices=[PromptChoice(value="a")],
            )
        )
    assert claims == []
