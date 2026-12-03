"""The plain prompt presentation — numbered lists and typed answers on a stream.

What every terminal gets when nothing richer may draw: the kernel's stdin fallback
(``StdinCollector``) for an embedder at a TTY, and the direct CLI's inline prompt
when ``TERM=dumb``, off the main thread, or with no TTY to draw a widget on. The
wording and layout are the ones ``StdinCollector`` always printed; the *values*
come from :mod:`functualize._primitives.prompt_answers`, so this presentation and
the Textual ones cannot disagree about what an answer means.

**A bounded read (spec B5, Q2 → b).** ``input()`` cannot honour
``request.timeout``: it blocks until a line arrives. On POSIX this reads the
stream's file descriptor one byte at a time behind ``select``, so an elapsed
budget returns :func:`~functualize._primitives.prompt_answers.timed_out` instead of
waiting for ever, and never consumes bytes past the newline that a later prompt
would need. ``SECRET_INPUT`` turns terminal echo off with ``termios`` around the
same read. Where the descriptor cannot be selected on (Windows consoles, a stream
with no ``fileno``), the read is unbounded and a timed prompt says
``(no timeout on this platform)`` on its prompt line.

Ctrl-C and EOF while a prompt is open are a cancel, never a guessed default.

Stdlib only; no module-level mutable state.
"""

from __future__ import annotations

import os
import sys
import time
from typing import IO, TYPE_CHECKING, Final

from functualize._primitives import prompt_answers
from functualize._types.interactivity import PromptIntent

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize._types.interactivity import PromptRequest, PromptResponse

__all__ = ["NO_TIMEOUT_NOTE", "PlainPrompter"]

NO_TIMEOUT_NOTE: Final = "(no timeout on this platform)"
"""Appended to a timed prompt's line where the read cannot be bounded."""


class _TimedOutError(Exception):
    """The request's budget elapsed before a full line arrived."""


def _selectable_fd(stream: IO[str]) -> int | None:
    """Return ``stream``'s descriptor when a bounded read is possible, else None."""
    if os.name != "posix":
        return None
    try:
        return stream.fileno()
    except (AttributeError, OSError, ValueError):
        return None


class PlainPrompter:
    """Ask a :class:`PromptRequest` on plain text streams.

    Args:
        stdin: Stream to read answers from; ``sys.stdin`` at call time when None.
        stdout: Stream the question is written to; ``sys.stdout`` at call time
            when None. The direct CLI passes ``sys.stderr`` under machine output
            formats so the document on stdout stays clean.
        clock: Monotonic clock, injectable for tests.
    """

    def __init__(
        self,
        stdin: IO[str] | None = None,
        stdout: IO[str] | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._stdin = stdin
        self._stdout = stdout
        self._clock = clock

    # ── public ───────────────────────────────────────────────────────────

    def ask(self, request: PromptRequest) -> PromptResponse:
        """Ask ``request`` and return the answer per spec B4–B5.

        Never raises for Ctrl-C, EOF or a timeout: those are ``cancelled`` and
        ``timeout`` responses.
        """
        stdin = self._stdin if self._stdin is not None else sys.stdin
        out = self._stdout if self._stdout is not None else sys.stdout
        fd = _selectable_fd(stdin)
        deadline = (
            self._clock() + request.timeout if request.timeout is not None else None
        )
        note = f" {NO_TIMEOUT_NOTE}" if deadline is not None and fd is None else ""
        reader = _LineReader(stdin, out, fd, deadline, self._clock)
        try:
            return self._dispatch(request, reader, out, note)
        except _TimedOutError:
            out.write("\n")
            out.flush()
            return prompt_answers.timed_out(request)
        except (KeyboardInterrupt, EOFError):
            return prompt_answers.cancelled()

    # ── per intent ───────────────────────────────────────────────────────

    def _dispatch(
        self, request: PromptRequest, reader: _LineReader, out: IO[str], note: str
    ) -> PromptResponse:
        intent = request.intent
        if request.context_message:
            out.write(f"  {request.context_message}\n")
        if intent is PromptIntent.CONFIRM_DESTRUCTIVE:
            raw = reader.ask(f"⚠ {request.question} (type 'yes' to confirm){note}: ")
            return prompt_answers.answer(request, raw)
        if intent in (PromptIntent.CONFIRM_NEUTRAL, PromptIntent.CONFIRM_PROCEED):
            # Empty means the default, and True with none (prompt_answers.empty).
            hint = "[y/N]" if request.default is False else "[Y/n]"
            raw = reader.ask(f"{request.question} {hint}{note}: ")
            return prompt_answers.answer(request, raw)
        if intent is PromptIntent.SELECT:
            return self._select(request, reader, out, note)
        if intent is PromptIntent.MULTI_SELECT:
            self._list_choices(request, out)
            raw = reader.ask(f"Select (comma-separated numbers){note}: ")
            return prompt_answers.answer(request, self._numbers_to_values(request, raw))
        if intent is PromptIntent.ACKNOWLEDGE:
            reader.ask(f"{request.question} [Press Enter to continue]{note}: ")
            return prompt_answers.answer(request, True)
        default_hint = (
            f" [{request.default}]"
            if request.default is not None and intent is PromptIntent.TEXT_INPUT
            else ""
        )
        raw = reader.ask(
            f"{request.question}{default_hint}{note}: ",
            secret=intent is PromptIntent.SECRET_INPUT,
        )
        return prompt_answers.answer(request, raw)

    def _select(
        self, request: PromptRequest, reader: _LineReader, out: IO[str], note: str
    ) -> PromptResponse:
        self._list_choices(request, out)
        choices = request.choices or []
        while True:
            raw = reader.ask(f"Select (number){note}: ").strip()
            if raw == "" and request.default is not None:
                return prompt_answers.empty(request)
            values = self._numbers_to_values(request, raw, keep_disabled=True)
            if len(values) == 1:
                picked = next(c for c in choices if c.value == values[0])
                if not picked.disabled:
                    return prompt_answers.answer(request, picked.value)
                out.write("  That option is disabled.\n")
            else:
                out.write(f"  Enter a number from 1 to {len(choices)}.\n")

    # ── helpers ──────────────────────────────────────────────────────────

    @staticmethod
    def _list_choices(request: PromptRequest, out: IO[str]) -> None:
        out.write(f"{request.question}\n")
        for i, choice in enumerate(request.choices or [], 1):
            label = choice.label or choice.value
            disabled = " [disabled]" if choice.disabled else ""
            desc = f" — {choice.description}" if choice.description else ""
            out.write(f"  {i}. {label}{desc}{disabled}\n")

    @staticmethod
    def _numbers_to_values(
        request: PromptRequest, raw: str, *, keep_disabled: bool = False
    ) -> list[str]:
        choices = request.choices or []
        values: list[str] = []
        for part in raw.split(","):
            try:
                idx = int(part.strip()) - 1
            except ValueError:
                continue
            if 0 <= idx < len(choices) and (keep_disabled or not choices[idx].disabled):
                values.append(choices[idx].value)
        return values


class _LineReader:
    """One prompt's reads, sharing the request's deadline across re-asks."""

    def __init__(
        self,
        stdin: IO[str],
        out: IO[str],
        fd: int | None,
        deadline: float | None,
        clock: Callable[[], float],
    ) -> None:
        self._stdin = stdin
        self._out = out
        self._fd = fd
        self._deadline = deadline
        self._clock = clock

    def ask(self, prompt: str, *, secret: bool = False) -> str:
        """Write ``prompt`` and return one line without its terminator.

        Raises:
            EOFError: the stream closed before a line arrived.
            _TimedOutError: the request's budget elapsed.
        """
        self._out.write(prompt)
        self._out.flush()
        restore = self._echo_off() if secret else None
        try:
            line = self._read_line()
        finally:
            if restore is not None:
                restore()
                self._out.write("\n")
                self._out.flush()
        return line.rstrip("\r\n")

    def _read_line(self) -> str:
        if self._fd is None:
            line = self._stdin.readline()
            if line == "":
                raise EOFError
            return line
        import select

        buf = bytearray()
        while True:
            timeout = None
            if self._deadline is not None:
                timeout = self._deadline - self._clock()
                if timeout <= 0:
                    raise _TimedOutError
            ready, _, _ = select.select([self._fd], [], [], timeout)
            if not ready:
                continue
            chunk = os.read(self._fd, 1)
            if not chunk:
                if buf:
                    return buf.decode("utf-8", "replace")
                raise EOFError
            buf += chunk
            if chunk == b"\n":
                return buf.decode("utf-8", "replace")

    def _echo_off(self) -> Callable[[], None] | None:
        """Turn terminal echo off; return the restore callable, or None."""
        if self._fd is None or not os.isatty(self._fd):
            return None
        try:
            import termios
        except ImportError:  # pragma: no cover - POSIX always has termios
            return None
        fd = self._fd
        saved = termios.tcgetattr(fd)
        quiet = termios.tcgetattr(fd)
        quiet[3] &= ~termios.ECHO
        termios.tcsetattr(fd, termios.TCSADRAIN, quiet)

        def restore() -> None:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)

        return restore
