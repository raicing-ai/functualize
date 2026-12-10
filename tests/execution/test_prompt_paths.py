"""AC-3 and AC-7 across every collection path, without a terminal harness.

The same S1 rows (value and source asserted separately) through the three
in-process paths that answer at a terminal — the stdout surface, the stdin
fallback and ``rc.prompts.ask`` in a real run — on a scripted pseudo-terminal;
then the invalid-default rule (D1) on every path: a terminal answer that would
not use the default, an empty answer, a timeout, a busy owner, no owner, and a
machine-format run. Each refusal is asserted to have drawn, paused and read
nothing.
"""

from __future__ import annotations

import io
import os
import select
import sys
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import IO, Any

import pytest

pytest.importorskip("rich")

from rich.console import Console  # noqa: E402

from functualize._app.state import AppState  # noqa: E402
from functualize._engine.capabilities.stdin_collector import (
    StdinCollector,  # noqa: E402
)
from functualize._engine.surface_routing import active_collector  # noqa: E402
from functualize._primitives.terminal_owner import ACQUIRED  # noqa: E402
from functualize._types.interactivity import (  # noqa: E402
    PromptChoice,
    PromptIntent,
    PromptRequest,
)
from functualize._types.run_request import RunRequest, resolve_interaction  # noqa: E402
from functualize.app.core import FunctualizeApp  # noqa: E402
from functualize.job import RunContext  # noqa: E402, TC001 - DI
from functualize.ui import StdoutSurface  # noqa: E402

PI = PromptIntent
pytestmark = pytest.mark.skipif(os.name != "posix", reason="pty-driven")

CHOICES = [
    PromptChoice(value="eu"),
    PromptChoice(value="us"),
    PromptChoice(value="ap", disabled=True),
]

# (intent, request kwargs, typed line, value, source) — spec S1 and S3.
ROWS: list[tuple[PromptIntent, dict[str, Any], bytes, Any, str]] = [
    (PI.CONFIRM_NEUTRAL, {}, b"y\n", True, "user"),
    (PI.CONFIRM_NEUTRAL, {}, b"n\n", False, "user"),
    (PI.CONFIRM_NEUTRAL, {"default": False}, b"\n", False, "default"),
    (PI.CONFIRM_NEUTRAL, {}, b"\n", True, "user"),
    (PI.CONFIRM_PROCEED, {}, b"nope\n", False, "user"),
    (PI.CONFIRM_DESTRUCTIVE, {}, b"y e s\n", True, "user"),
    (PI.CONFIRM_DESTRUCTIVE, {}, b"y\n", False, "user"),
    (PI.CONFIRM_DESTRUCTIVE, {"default": True}, b"\n", False, "user"),
    (PI.SELECT, {"choices": CHOICES}, b"2\n", "us", "user"),
    (PI.SELECT, {"choices": CHOICES}, b"3\n1\n", "eu", "user"),
    (PI.SELECT, {"choices": CHOICES, "default": "us"}, b"\n", "us", "default"),
    (PI.MULTI_SELECT, {"choices": CHOICES}, b"3,2,1\n", ["eu", "us"], "user"),
    (
        PI.MULTI_SELECT,
        {"choices": CHOICES, "default": ["us"]},
        b"\n",
        ["us"],
        "default",
    ),
    (PI.MULTI_SELECT, {"choices": CHOICES, "default": ["us"]}, b"-\n", [], "user"),
    (PI.MULTI_SELECT, {"choices": CHOICES}, b"\n", [], "user"),
    (PI.TEXT_INPUT, {}, b"hi\n", "hi", "user"),
    (PI.TEXT_INPUT, {"default": "d"}, b"\n", "d", "default"),
    (PI.TEXT_INPUT, {}, b"\n", "", "user"),
    (PI.SECRET_INPUT, {"default": "s"}, b"\n", "s", "default"),
    (PI.ACKNOWLEDGE, {}, b"anything\n", True, "user"),
    (PI.ACKNOWLEDGE, {}, b"\n", True, "user"),
    (PI.TEXT_INPUT, {"default": "d"}, b"\x04", None, "cancelled"),
    (
        PI.SELECT,
        {"choices": CHOICES, "default": "us", "timeout": 0.2},
        b"",
        "us",
        "timeout",
    ),
]
IDS = [f"{r[0].value}-{i}" for i, r in enumerate(ROWS)]


class _Pty:
    def __init__(self) -> None:
        self.master, self.slave = os.openpty()
        self.read: IO[str] = os.fdopen(os.dup(self.slave), "r")
        self.write: IO[str] = os.fdopen(os.dup(self.slave), "w")

    def type(self, data: bytes) -> None:
        if data:
            os.write(self.master, data)

    def unread(self) -> bool:
        """Whether typed input is still waiting on the terminal (nothing read)."""
        return bool(select.select([self.slave], [], [], 0.2)[0])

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


@pytest.fixture(autouse=True)
def _in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    yield
    AppState.reset()


def _request(intent: PromptIntent, **kw: Any) -> PromptRequest:
    kw.setdefault("source_job", "paths")
    return PromptRequest(question="Q?", intent=intent, **kw)


def _stdout_surface(pty: _Pty) -> tuple[StdoutSurface, io.StringIO]:
    out = io.StringIO()
    console = Console(file=out, force_terminal=True, color_system=None, width=80)
    return StdoutSurface(console=console, stdin=pty.read), out


def _attach(monkeypatch: pytest.MonkeyPatch, pty: _Pty, *, stderr: bool = True) -> None:
    monkeypatch.setattr(sys, "stdin", pty.read)
    monkeypatch.setattr(sys, "stdout", pty.write)
    monkeypatch.setattr(sys, "stderr", pty.write if stderr else io.StringIO())


def _ask_in_a_run(
    request: PromptRequest, surface: str = "func.job", fmt: str = "auto"
) -> Any:
    app = FunctualizeApp(name="paths")

    def ask(rc: RunContext) -> Any:
        return rc.prompts.ask(request)

    app.register_dynamic_job("ask", ask)
    result = app._execution_engine.run(
        RunRequest(job_name="ask", surface=surface, output_format=fmt)  # type: ignore[arg-type]
    )
    if result.exception is not None:
        raise result.exception
    return result.return_value


# ── AC-3: one answer table on every path ────────────────────────────────────


@pytest.mark.parametrize(("intent", "kw", "typed", "value", "source"), ROWS, ids=IDS)
@pytest.mark.parametrize("path", ["stdout-surface", "stdin-fallback", "rc.prompts"])
def test_every_path_answers_from_the_one_table(
    pty: _Pty,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    intent: PromptIntent,
    kw: dict[str, Any],
    typed: bytes,
    value: Any,
    source: str,
) -> None:
    request = _request(intent, **kw)
    pty.type(typed)
    if path == "stdout-surface":
        response = _stdout_surface(pty)[0].collect(request)
    elif path == "stdin-fallback":
        response = StdinCollector(pty.read, io.StringIO()).collect(request)
    else:
        _attach(monkeypatch, pty)
        response = _ask_in_a_run(request)
    assert response.value == value
    assert response.source == source


def test_a_direct_stdout_collect_off_a_terminal_neither_reads_nor_defaults() -> None:
    from functualize._types.interactivity import InputNotAvailable

    stdin = io.StringIO("typed\n")
    surface = StdoutSurface(console=Console(file=io.StringIO()), stdin=stdin)
    with pytest.raises(InputNotAvailable):
        surface.collect(_request(PI.TEXT_INPUT))
    assert stdin.read() == "typed\n"


# ── AC-7: an invalid choice default is refused first, everywhere ────────────

INVALID = [
    pytest.param(PI.SELECT, "mars", id="select-unknown"),
    pytest.param(PI.SELECT, "ap", id="select-disabled"),
    pytest.param(PI.MULTI_SELECT, ["eu", "ap"], id="multi-one-disabled"),
    pytest.param(PI.MULTI_SELECT, ["eu", "mars"], id="multi-one-unknown"),
]


@pytest.mark.parametrize(("intent", "default"), INVALID)
@pytest.mark.parametrize(
    "path",
    [
        "stdout-answer",
        "stdout-empty",
        "stdout-timeout",
        "stdin-answer",
        "rc-terminal",
        "rc-machine-format",
        "rc-no-owner",
        "busy",
    ],
)
def test_an_invalid_default_raises_before_anything_happens(
    pty: _Pty,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    intent: PromptIntent,
    default: Any,
) -> None:
    timeout = 0.2 if path == "stdout-timeout" else None
    request = _request(intent, choices=CHOICES, default=default, timeout=timeout)
    typed = b"\n" if path == "stdout-empty" else b"1\n"
    pty.type(typed)
    drawn = io.StringIO()
    with pytest.raises(ValueError, match="not an enabled choice") as exc:
        if path.startswith("stdout"):
            surface, drawn = _stdout_surface(pty)
            surface.collect(request)
        elif path == "stdin-answer":
            StdinCollector(pty.read, drawn).collect(request)
        elif path == "rc-terminal":
            _attach(monkeypatch, pty)
            _ask_in_a_run(request)
        elif path == "rc-machine-format":
            _attach(monkeypatch, pty)
            _ask_in_a_run(request, fmt="json")
        elif path == "rc-no-owner":
            _attach(monkeypatch, pty)
            _ask_in_a_run(request, surface="http")
        else:
            _attach(monkeypatch, pty)
            app = FunctualizeApp(name="busy")
            grant = resolve_interaction(RunRequest(job_name="j", surface="func.job"))
            selected = active_collector(app, grant)
            assert selected is not None
            with app._terminal_owner.claim(pty.read) as state:
                assert state == ACQUIRED
                selected.collect(request)  # would be busy; refused first
    # rc.prompts stamps the asking job ('ask'); direct paths keep 'paths'.
    assert "'paths'" in str(exc.value) or "'ask'" in str(exc.value)
    assert drawn.getvalue() == ""
    assert pty.unread(), "the typed answer was consumed"
