"""AC-4 (format resolved once, per run) and AC-15 (a, b) in one process.

- An embedding root's ambient ``--emit-format`` reaches the surface through the
  built request (P5); another app's ambient dict is ignored.
- Two runs in one process, ``json`` then ``auto`` (and the reverse), each ask on
  their own pair's stream; neither inherits the other's.
- Concurrent runs, same format and mixed formats: each binds its own stream,
  one prompts, the other's simultaneous prompt is busy, and neither reads the
  other's input.
"""

from __future__ import annotations

import contextlib
import os
import select
import sys
import threading
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import IO, Any

import click
import pytest

from functualize._app.state import AppState
from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize._types.run_request import RunRequest
from functualize.app.core import FunctualizeApp
from functualize.job import RunContext  # noqa: TC001 - resolved at runtime for DI

pytestmark = pytest.mark.skipif(os.name != "posix", reason="pty-driven")


@pytest.fixture(autouse=True)
def _in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    yield
    AppState.reset()


class _Pty:
    def __init__(self) -> None:
        self.master, self.slave = os.openpty()
        self.read: IO[str] = os.fdopen(os.dup(self.slave), "r")
        self.write: IO[str] = os.fdopen(os.dup(self.slave), "w")
        self.shown = b""

    def drain(self) -> bytes:
        while select.select([self.master], [], [], 0.1)[0]:
            try:
                self.shown += os.read(self.master, 65536)
            except OSError:
                break
        return self.shown

    def wait_for(self, text: str) -> None:
        while text.encode() not in self.shown:
            ready, _, _ = select.select([self.master], [], [], 10)
            assert ready, f"{text!r} never appeared"
            self.shown += os.read(self.master, 65536)

    def close(self) -> None:
        self.read.close()
        self.write.close()
        os.close(self.master)
        os.close(self.slave)


@pytest.fixture
def terminals() -> Iterator[tuple[_Pty, _Pty]]:
    """Two terminals: ``out`` for stdout, ``err`` for stdin and stderr."""
    out, err = _Pty(), _Pty()
    try:
        yield out, err
    finally:
        out.close()
        err.close()


def _attach(monkeypatch: pytest.MonkeyPatch, out: _Pty, err: _Pty) -> None:
    monkeypatch.setattr(sys, "stdin", err.read)
    monkeypatch.setattr(sys, "stdout", out.write)
    monkeypatch.setattr(sys, "stderr", err.write)


def _app() -> FunctualizeApp:
    app = FunctualizeApp(name="formats")

    def ask(rc: RunContext, question: str = "Q?", default: str | None = None) -> Any:
        return rc.prompts.ask(PromptRequest(question, default=default))

    app.register_dynamic_job("ask", ask)
    return app


def _run(app: FunctualizeApp, fmt: str, **kwargs: Any) -> Any:
    result = app._execution_engine.run(
        RunRequest(job_name="ask", surface="func.job", output_format=fmt, kwargs=kwargs)
    )
    assert result.exception is None, result.exception
    return result.return_value


# ── the format is resolved once, from the embedding root's own ambient ──────


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list:
    from functualize.app.adapters import surface_gate

    sessions: list = []

    @contextlib.contextmanager
    def session(app, descriptor=None, *, request):  # type: ignore[no-untyped-def]
        sessions.append(request)
        yield None

    monkeypatch.setattr(surface_gate, "wants_stdout_surface", lambda *a, **k: True)
    monkeypatch.setattr("functualize.ui.stdout_live_session", session)
    return sessions


@pytest.mark.parametrize(("owner", "expected"), [("this", "json"), ("other", "auto")])
def test_the_surface_opens_from_the_embedding_roots_own_ambient_format(
    opened: list, owner: str, expected: str
) -> None:
    from functualize.app.adapters.click_params import create_job_click_command

    app = _app()
    ambient_app = app if owner == "this" else FunctualizeApp(name="host")
    command = create_job_click_command(
        name="ask", function=lambda: None, app=app, surface="app.cli"
    )
    root = click.Group("root")
    obj = {"app": ambient_app, "output_format": "json"}
    with click.Context(root, obj=obj), contextlib.suppress(SystemExit):
        command.callback()  # type: ignore[misc]
    assert [r.output_format for r in opened] == [expected]


# ── two runs in one process, one after the other ────────────────────────────


@pytest.mark.parametrize("order", [("json", "auto"), ("auto", "json")])
def test_sequential_runs_each_ask_on_their_own_pair(
    monkeypatch: pytest.MonkeyPatch,
    terminals: tuple[_Pty, _Pty],
    order: tuple[str, str],
) -> None:
    out, err = terminals
    _attach(monkeypatch, out, err)
    app = _app()
    for index, fmt in enumerate(order):
        question = f"Q{index}-{fmt}?"
        os.write(err.master, b"ans\n")
        assert _run(app, fmt, question=question) == PromptResponse("ans", "user")
        on_stdout = question.encode() in out.drain()
        on_stderr = question.encode() in err.drain()
        assert (on_stdout, on_stderr) == (
            (False, True) if fmt == "json" else (True, False)
        )


# ── two runs at once ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "formats", [("auto", "auto"), ("json", "auto"), ("auto", "json")]
)
def test_concurrent_runs_bind_their_own_stream_and_the_second_is_busy(
    monkeypatch: pytest.MonkeyPatch,
    terminals: tuple[_Pty, _Pty],
    formats: tuple[str, str],
) -> None:
    """AC-15 (a) same format, (b) mixed formats."""
    out, err = terminals
    _attach(monkeypatch, out, err)
    app = _app()
    first_fmt, second_fmt = formats
    result: dict[str, Any] = {}
    t = threading.Thread(
        target=lambda: result.setdefault(
            "first", _run(app, first_fmt, question="First?")
        )
    )
    t.start()
    (err if first_fmt == "json" else out).wait_for("First?")
    second = _run(app, second_fmt, question="Second?", default="d")
    assert second == PromptResponse("d", "default")
    os.write(err.master, b"mine\n")
    t.join(10)
    assert result["first"] == PromptResponse("mine", "user")
    assert b"Second?" not in out.drain() + err.drain()
