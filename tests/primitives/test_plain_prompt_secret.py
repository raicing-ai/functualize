"""The plain presenter's corrections: validate first, echo off before the
question, the guarded Windows console read, and multi-select select-none.

POSIX cases run on a real pseudo-terminal so ``termios`` is exercised for real;
the Windows cases substitute ``getpass`` and the platform name.
"""

from __future__ import annotations

import contextlib
import getpass
import io
import os
import select
import sys
import warnings
from collections.abc import Iterator
from typing import IO, Any

import pytest

from functualize._primitives import plain_prompt
from functualize._primitives import prompt_answers as pa
from functualize._primitives.plain_prompt import SELECT_NONE, PlainPrompter
from functualize._types.interactivity import (
    InputNotAvailable,
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)

PI = PromptIntent
posix_only = pytest.mark.skipif(os.name != "posix", reason="termios is POSIX")

CHOICES = [
    PromptChoice(value="eu"),
    PromptChoice(value="us", disabled=True),
    PromptChoice(value="ap"),
]


def req(intent: PromptIntent, default: object = None, **kw: object) -> PromptRequest:
    kw.setdefault("source_job", "login")
    return PromptRequest(question="Token?", intent=intent, default=default, **kw)  # type: ignore[arg-type]


class _Pty:
    def __init__(self) -> None:
        self.master, self.slave = os.openpty()
        self.stdin: IO[str] = os.fdopen(os.dup(self.slave), "r")

    def type(self, data: bytes) -> None:
        os.write(self.master, data)

    def drain(self) -> bytes:
        """Everything the terminal sent back (echo) so far."""
        out = b""
        while select.select([self.master], [], [], 0.05)[0]:
            try:
                chunk = os.read(self.master, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        return out

    def attrs(self) -> list[Any]:
        import termios

        return termios.tcgetattr(self.slave)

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


# ── POSIX: echo off before the question, restored on every exit ─────────────


@posix_only
def test_a_secret_typed_at_a_terminal_is_not_echoed(pty: _Pty) -> None:
    before = pty.attrs()

    class TypesAfterTheQuestion(io.StringIO):
        """The user types once the question is on screen, as in real use."""

        def write(self, s: str) -> int:
            n = super().write(s)
            if "Token?" in s:
                pty.type(b"hunter2\n")
            return n

    out = TypesAfterTheQuestion()
    response = PlainPrompter(stdin=pty.stdin, stdout=out).ask(req(PI.SECRET_INPUT))
    assert response == PromptResponse("hunter2", "user")
    assert b"hunter2" not in pty.drain()
    assert "hunter2" not in out.getvalue()
    assert pty.attrs() == before


@posix_only
def test_echo_is_off_before_the_question_is_written(
    pty: _Pty, monkeypatch: pytest.MonkeyPatch
) -> None:
    import termios

    log: list[str] = []
    real = termios.tcsetattr

    def spy(fd: int, when: int, attrs: Any) -> None:
        log.append("echo-off" if not attrs[3] & termios.ECHO else "echo-on")
        real(fd, when, attrs)

    class Out(io.StringIO):
        def write(self, s: str) -> int:
            log.append(f"write:{s}")
            return super().write(s)

    monkeypatch.setattr(termios, "tcsetattr", spy)
    pty.type(b"x\n")
    PlainPrompter(stdin=pty.stdin, stdout=Out()).ask(req(PI.SECRET_INPUT))
    assert log[0] == "echo-off"
    assert log[1] == "write:Token?: "
    assert "echo-on" in log


@posix_only
@pytest.mark.parametrize("ending", ["eof", "ctrl-c", "timeout", "exception"])
def test_terminal_attributes_are_restored_on_every_exit(
    pty: _Pty, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    before = pty.attrs()
    request = req(PI.SECRET_INPUT, default="d", timeout=0.1)
    if ending == "eof":
        pty.type(b"\x04")
    elif ending in ("ctrl-c", "exception"):
        raised = KeyboardInterrupt if ending == "ctrl-c" else RuntimeError

        def boom(fd: int, n: int) -> bytes:
            raise raised

        pty.type(b"x\n")  # a full line, so the descriptor is readable
        monkeypatch.setattr(os, "read", boom)
    prompter = PlainPrompter(stdin=pty.stdin, stdout=io.StringIO())
    if ending == "exception":
        with pytest.raises(RuntimeError):
            prompter.ask(request)
    else:
        response = prompter.ask(request)
        expected = "timeout" if ending == "timeout" else "cancelled"
        assert response.source == expected
    monkeypatch.undo()
    assert pty.attrs() == before


@posix_only
@pytest.mark.parametrize(
    ("default", "outcome"), [("fallback", ("fallback", "default")), (None, "refused")]
)
def test_a_terminal_that_cannot_hide_input_is_never_read(
    pty: _Pty,
    monkeypatch: pytest.MonkeyPatch,
    default: str | None,
    outcome: object,
) -> None:
    import termios

    def refuse(fd: int, when: int, attrs: Any) -> None:
        raise termios.error("cannot change modes")

    reads: list[int] = []
    real_read = os.read
    monkeypatch.setattr(termios, "tcsetattr", refuse)
    monkeypatch.setattr(os, "read", lambda fd, n: reads.append(fd) or real_read(fd, n))
    pty.type(b"typed-secret\n")
    out = io.StringIO()
    prompter = PlainPrompter(stdin=pty.stdin, stdout=out)
    request = req(PI.SECRET_INPUT, default=default)
    if outcome == "refused":
        with pytest.raises(InputNotAvailable) as exc:
            prompter.ask(request)
        assert "cannot hide secret input" in str(exc.value)
    else:
        assert prompter.ask(request) == PromptResponse(*outcome)  # type: ignore[misc]
    assert reads == []
    assert out.getvalue() == ""
    assert "fallback" not in out.getvalue()


# ── Windows: getpass only on the real console stdin ─────────────────────────


class _Console(io.StringIO):
    def fileno(self) -> int:
        return 0


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """Pretend to be Windows with a console stdin; record getpass calls."""
    console = _Console()
    calls: list[str] = []
    state: dict[str, Any] = {"console": console, "calls": calls, "answer": "pw"}

    def fake_getpass(prompt: str = "Password: ", stream: Any = None) -> str:
        calls.append(prompt)
        hook = state.get("hook")
        if hook:
            hook()
        return str(state["answer"])

    monkeypatch.setattr(getpass, "getpass", fake_getpass)
    monkeypatch.setattr(sys, "stdin", console)
    monkeypatch.setattr(sys, "__stdin__", console)
    monkeypatch.setattr(
        plain_prompt.os, "isatty", lambda fd: state.get("console_tty", True)
    )
    with _as_windows(monkeypatch):
        yield state


@contextlib.contextmanager
def _as_windows(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(os, "name", "nt")
    try:
        yield
    finally:
        monkeypatch.setattr(os, "name", "posix" if os.sep == "/" else "nt")


def test_windows_console_secret_uses_getpass(windows: dict[str, Any]) -> None:
    response = PlainPrompter().ask(req(PI.SECRET_INPUT))
    assert response == PromptResponse("pw", "user")
    assert windows["calls"] == ["Token?: "]


def test_windows_replaced_stdin_is_refused_without_a_read(
    windows: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "stdin", _Console("typed\n"))
    with pytest.raises(InputNotAvailable, match="cannot hide secret input"):
        PlainPrompter().ask(req(PI.SECRET_INPUT))
    assert windows["calls"] == []
    assert sys.stdin.read() == "typed\n"


def test_windows_non_console_stdin_is_refused_without_a_read(
    windows: dict[str, Any],
) -> None:
    windows["console_tty"] = False
    response = PlainPrompter().ask(req(PI.SECRET_INPUT, default="d"))
    assert response == PromptResponse("d", "default")
    assert windows["calls"] == []


def test_windows_prompter_on_another_stream_is_refused(
    windows: dict[str, Any],
) -> None:
    with pytest.raises(InputNotAvailable):
        PlainPrompter(stdin=_Console("x\n")).ask(req(PI.SECRET_INPUT))
    assert windows["calls"] == []


def test_windows_getpass_warning_becomes_a_refusal(windows: dict[str, Any]) -> None:
    windows["hook"] = lambda: warnings.warn(
        "Can not control echo on the terminal.", getpass.GetPassWarning, stacklevel=1
    )
    windows["answer"] = "echoed!"
    with pytest.raises(InputNotAvailable):
        PlainPrompter().ask(req(PI.SECRET_INPUT))
    assert windows["calls"] == ["Token?: "]


# ── validation first ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("intent", "default"), [(PI.SELECT, "us"), (PI.MULTI_SELECT, ["eu", "mars"])]
)
def test_an_invalid_default_raises_before_anything_is_written_or_read(
    intent: PromptIntent, default: object
) -> None:
    stdin, out = io.StringIO("1\n"), io.StringIO()
    with pytest.raises(ValueError, match="not an enabled choice"):
        PlainPrompter(stdin=stdin, stdout=out).ask(
            req(intent, default, choices=CHOICES)
        )
    assert out.getvalue() == ""
    assert stdin.read() == "1\n"


# ── multi-select: Enter, select-none, explicit choices (M-1) ────────────────


@pytest.mark.parametrize(
    ("default", "typed", "expected"),
    [
        (["eu"], f"{SELECT_NONE}\n", ([], "user")),
        (None, f" {SELECT_NONE} \n", ([], "user")),
        (["eu"], "\n", (["eu"], "default")),
        ([], "\n", ([], "default")),
        (None, "\n", ([], "user")),
        (["eu"], "3,1\n", (["eu", "ap"], "user")),
    ],
)
def test_multi_select_answers(
    default: object, typed: str, expected: tuple[object, str]
) -> None:
    out = io.StringIO()
    response = PlainPrompter(stdin=io.StringIO(typed), stdout=out).ask(
        req(PI.MULTI_SELECT, default, choices=CHOICES)
    )
    assert response.value == expected[0]
    assert response.source == expected[1]
    assert f"{SELECT_NONE} for none" in out.getvalue()


def test_the_secret_reason_is_the_shared_constant() -> None:
    assert "cannot hide secret input" in pa.SECRET_ECHO_UNAVAILABLE
