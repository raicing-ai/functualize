"""The stdout surface's presentation window and run-bound session (S7, S8, C5).

Four separate witnesses for AC-9, each synchronized with ``threading.Event`` —
no sleeps decide an outcome: (a) a second prompt is busy without touching the
first, (b) events and writes are held and then written once each in order,
(c) construct updates produce one resume frame with the final state, (d) every
failure path releases the owner, restores echo, flushes and resumes. Plus the
typed answers through a real terminal pair (AC-3) and the session's stream and
lineage binding.
"""

from __future__ import annotations

import io
import os
import threading
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import IO, Any

import pytest

pytest.importorskip("rich")

from rich.console import Console  # noqa: E402
from rich.text import Text  # noqa: E402

from functualize._primitives import prompt_answers as pa  # noqa: E402
from functualize._primitives.terminal_owner import ACQUIRED, TerminalOwner  # noqa: E402
from functualize._types.interactivity import (  # noqa: E402
    InputNotAvailable,
    PromptChoice,
    PromptIntent,
    PromptRequest,
)
from functualize._types.run_request import (  # noqa: E402
    RunRequest,
    resolve_interaction,
)
from functualize.ui import StdoutSurface, stdout_live_session  # noqa: E402

PI = PromptIntent
pytestmark = pytest.mark.skipif(os.name != "posix", reason="pty-driven")
NO_BLOCK = 1.0  # seconds a producer may take while a prompt is open


class _Signal(io.StringIO):
    """A terminal console's file that signals once a marker is written."""

    def __init__(self, marker: str) -> None:
        super().__init__()
        self.marker = marker
        self.seen = threading.Event()

    def write(self, s: str) -> int:
        n = super().write(s)
        if self.marker in self.getvalue():
            self.seen.set()
        return n


class _Pty:
    def __init__(self) -> None:
        self.master, self.slave = os.openpty()
        self.stdin: IO[str] = os.fdopen(os.dup(self.slave), "r")

    def type(self, data: bytes) -> None:
        os.write(self.master, data)

    def close(self) -> None:
        self.stdin.close()
        os.close(self.master)
        os.close(self.slave)


@pytest.fixture
def pty() -> Iterator[_Pty]:
    p = _Pty()
    try:
        yield p
    finally:
        p.close()


class _Construct:
    def __init__(self) -> None:
        self.n = 0

    def __rich__(self) -> Text:
        return Text(f"count={self.n}")


def _surface(pty: _Pty, marker: str = "Q?") -> tuple[StdoutSurface, _Signal]:
    out = _Signal(marker)
    console = Console(file=out, force_terminal=True, width=60, color_system=None)
    return StdoutSurface(console=console, stdin=pty.stdin), out


def _ask_in_thread(
    surface: StdoutSurface, request: PromptRequest
) -> tuple[threading.Thread, dict[str, Any]]:
    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["response"] = surface.collect(request)
        except BaseException as exc:  # noqa: BLE001 — the test inspects it
            result["error"] = exc

    t = threading.Thread(target=run)
    t.start()
    return t, result


# ── AC-3: typed answers through a real terminal pair ────────────────────────


CHOICES = [PromptChoice(value="eu", label="EU"), PromptChoice(value="us", label="US")]


@pytest.mark.parametrize(
    ("request_", "typed", "value", "source"),
    [
        (PromptRequest("Q?", intent=PI.CONFIRM_NEUTRAL), b"n\n", False, "user"),
        (PromptRequest("Q?", intent=PI.CONFIRM_DESTRUCTIVE), b"y\n", False, "user"),
        (PromptRequest("Q?", intent=PI.SELECT, choices=CHOICES), b"2\n", "us", "user"),
        (
            PromptRequest("Q?", intent=PI.MULTI_SELECT, choices=CHOICES),
            b"1,2\n",
            ["eu", "us"],
            "user",
        ),
        (PromptRequest("Q?", intent=PI.ACKNOWLEDGE), b"ok\n", True, "user"),
        (PromptRequest("Q?", intent=PI.SECRET_INPUT), b"pw\n", "pw", "user"),
        (PromptRequest("Q?", default="d"), b"\n", "d", "default"),
        (PromptRequest("Q?", default="d"), b"\x04", None, "cancelled"),
    ],
)
def test_collect_answers_by_intent(
    pty: _Pty, request_: PromptRequest, typed: bytes, value: object, source: str
) -> None:
    surface, out = _surface(pty)
    t, result = _ask_in_thread(surface, request_)
    assert out.seen.wait(5)
    pty.type(typed)
    t.join(5)
    response = result["response"]
    assert response.value == value
    assert response.source == source
    assert "pw" not in out.getvalue().replace("Q?", "")


def test_collect_off_a_terminal_neither_reads_nor_defaults_a_required_prompt() -> None:
    stdin = io.StringIO("typed\n")
    surface = StdoutSurface(
        console=Console(file=io.StringIO(), force_terminal=False), stdin=stdin
    )
    with pytest.raises(InputNotAvailable, match="no terminal owner"):
        surface.collect(PromptRequest("Q?", source_job="j"))
    assert stdin.read() == "typed\n"
    optional = surface.collect(PromptRequest("Q?", default="d"))
    assert (optional.value, optional.source) == ("d", "default")


def test_an_invalid_default_raises_before_the_zone_pauses(pty: _Pty) -> None:
    surface, out = _surface(pty)
    construct = _Construct()
    surface.add(construct)
    before = out.getvalue()
    with pytest.raises(ValueError, match="not an enabled choice"):
        surface.collect(
            PromptRequest("Q?", intent=PI.SELECT, default="x", choices=CHOICES)
        )
    assert out.getvalue() == before
    assert surface._window_open is False


# ── AC-9 (a): a second prompt is busy and touches nothing of the first ──────


def test_a_second_prompt_is_busy_without_touching_the_first(pty: _Pty) -> None:
    surface, out = _surface(pty)
    owner = TerminalOwner(pty.stdin)
    first_answer: dict[str, Any] = {}

    def first() -> None:
        with owner.claim() as state:
            assert state == ACQUIRED
            first_answer["r"] = surface.collect(PromptRequest("Q?"))

    t = threading.Thread(target=first)
    t.start()
    assert out.seen.wait(5)
    snapshot = out.getvalue()
    with owner.claim() as state:
        assert state != ACQUIRED
        reason = TerminalOwner.refusal_reason(state)
        assert reason == pa.TERMINAL_BUSY
        second = pa.no_owner(PromptRequest("Q2?", default="d2"), reason)
    assert (second.value, second.source) == ("d2", "default")
    assert out.getvalue() == snapshot  # nothing drawn, paused or resumed
    assert surface._window_open is True
    pty.type(b"one\n")
    t.join(5)
    assert first_answer["r"].value == "one"


# ── AC-9 (b): output during the window is held, then written once, in order ─


def test_events_and_writes_are_held_then_written_once_in_order(pty: _Pty) -> None:
    surface, out = _surface(pty)
    t, result = _ask_in_thread(surface, PromptRequest("Q?"))
    assert out.seen.wait(5)

    produced = threading.Event()
    timings: list[float] = []

    def producer() -> None:
        for i in range(3):
            started = time.monotonic()
            surface.write(f"line-{i}")
            surface.handle_event(SimpleNamespace(event_name=f"ev-{i}", resource=""))
            timings.append(time.monotonic() - started)
        produced.set()

    threading.Thread(target=producer).start()
    assert produced.wait(5)
    during = out.getvalue()
    assert "line-0" not in during
    assert "ev-0" not in during
    assert max(timings) < NO_BLOCK

    pty.type(b"done\n")
    t.join(5)
    assert result["response"].value == "done"
    after = out.getvalue()
    order = [f"line-{i}" for i in range(3)]
    events = [f"ev-{i}" for i in range(3)]
    for name in order + events:
        assert after.count(name) == 1
    positions = [after.index(x) for x in ("line-0", "ev-0", "line-1", "ev-1", "line-2")]
    assert positions == sorted(positions)
    assert after.index("Q?") < after.index("line-0")


# ── AC-9 (c): construct updates coalesce into one final resume frame ────────


def test_construct_updates_produce_one_resume_frame_with_the_final_state(
    pty: _Pty,
) -> None:
    surface, out = _surface(pty)
    construct = _Construct()
    handle = surface.add(construct)
    t, result = _ask_in_thread(surface, PromptRequest("Q?"))
    assert out.seen.wait(5)
    mark = len(out.getvalue())
    for _ in range(3):
        construct.n += 1
        started = time.monotonic()
        handle.update()
        assert time.monotonic() - started < NO_BLOCK
    assert "count=1" not in out.getvalue()[mark:]
    pty.type(b"x\n")
    t.join(5)
    assert "response" in result
    resumed = out.getvalue()[mark:]
    assert "count=1" not in resumed
    assert "count=2" not in resumed
    assert resumed.count("count=3") == 1


# ── AC-9 (d): every failure path releases, restores, flushes and resumes ────


@pytest.mark.parametrize("ending", ["cancel", "timeout", "exception", "flush"])
def test_failure_paths_release_restore_flush_and_resume(
    pty: _Pty, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    import termios

    surface, out = _surface(pty, marker="Token?")
    construct = _Construct()
    surface.add(construct)
    owner = TerminalOwner(pty.stdin)
    attrs_before = termios.tcgetattr(pty.slave)
    request = PromptRequest(
        "Token?", intent=PI.SECRET_INPUT, default="d", timeout=5, required=False
    )
    if ending == "timeout":
        request = PromptRequest(
            "Token?", intent=PI.SECRET_INPUT, default="d", timeout=0.3
        )

    real_print = surface._console.print
    if ending == "flush":
        calls = {"n": 0}

        def flaky(*args: Any, **kwargs: Any) -> None:
            calls["n"] += 1
            if calls["n"] == 2:  # the second held line fails to write
                raise OSError("terminal went away")
            real_print(*args, **kwargs)

    outcome: dict[str, Any] = {}

    def run() -> None:
        try:
            with owner.claim() as state:
                assert state == ACQUIRED
                outcome["r"] = surface.collect(request)
        except BaseException as exc:  # noqa: BLE001
            outcome["error"] = exc

    t = threading.Thread(target=run)
    t.start()
    assert out.seen.wait(5)
    surface.write("held-1")
    surface.write("held-2")
    surface.write("held-3")
    if ending == "cancel":
        pty.type(b"\x04")
    elif ending == "exception":

        def boom(fd: int, n: int) -> bytes:
            raise RuntimeError("presentation failed")

        monkeypatch.setattr(os, "read", boom)
        pty.type(b"x\n")
    elif ending == "flush":
        monkeypatch.setattr(surface._console, "print", flaky)
        pty.type(b"pw\n")
    t.join(5)
    monkeypatch.undo()

    assert not owner.busy  # released in the outer finally
    assert termios.tcgetattr(pty.slave) == attrs_before  # echo restored
    assert surface._window_open is False
    if ending == "cancel":
        assert outcome["r"].source == "cancelled"
    elif ending == "timeout":
        assert outcome["r"].source == "timeout"
    elif ending == "exception":
        assert isinstance(outcome["error"], RuntimeError)
    else:
        assert isinstance(outcome["error"], OSError)
        # The line that failed and the one after it stay queued, in order.
        assert [str(x) for x in surface._held] == ["held-2", "held-3"]
        return
    text = out.getvalue()
    assert [text.count(f"held-{i}") for i in (1, 2, 3)] == [1, 1, 1]
    assert text.index("held-1") < text.index("held-2") < text.index("held-3")
    assert surface._live is not None  # the zone resumed


# ── C5: the session picks its stream and lineage from the request ───────────


def _fake_app() -> tuple[SimpleNamespace, list[tuple[Any, object]]]:
    pushes: list[tuple[Any, object]] = []
    app = SimpleNamespace(
        _surfaces=[],
        push_surface=lambda s, lineage=None: pushes.append((s, lineage)),
        pop_surface=lambda s=None: None,
    )
    return app, pushes


@pytest.mark.parametrize(
    ("fmt", "stream"), [("json", "stderr"), ("ndjson", "stderr"), ("auto", "stdout")]
)
def test_the_session_draws_on_the_runs_stream(fmt: str, stream: str) -> None:
    import sys

    app, _ = _fake_app()
    request = resolve_interaction(
        RunRequest(job_name="j", surface="func.job", output_format=fmt)
    )
    with stdout_live_session(app, request=request) as surface:
        assert surface.prompt_output is getattr(sys, stream)


def test_the_session_push_is_bound_to_the_runs_lineage() -> None:
    app, pushes = _fake_app()
    request = resolve_interaction(RunRequest(job_name="j", surface="func.job"))
    assert request.interaction is not None
    with stdout_live_session(app, request=request) as surface:
        assert pushes == [(surface, request.interaction.lineage)]
