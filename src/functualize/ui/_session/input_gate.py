"""Which bytes from the terminal may reach a screen.

While screens change, a person may still be typing, or a paste may still be
arriving. None of that may answer the question in the next screen. The gate cuts
the terminal's bytes into keys, pastes and replies, drops what is old, and locks the
input when more of the same may follow.

It does no input or output. The reader feeds it bytes and tells it the time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["QUIET", "InputGate", "Kind", "Token"]

QUIET: Final = 0.05
"""Seconds without a byte after which a burst of input is over."""

_PASTE_START: Final = b"\x1b[200~"
_PASTE_END: Final = b"\x1b[201~"
_ESC: Final = b"\x1b"

# Each key twice: as it was always sent, and in the newer keyboard protocol.
# There, 64 and 128 say that Caps Lock and Num Lock are on.
_CTRL: Final = rb"(?:5|69|133|197)(?::[12])?"
_INTERRUPT: Final = re.compile(rb"\x03|\x1b\[99;" + _CTRL + rb"u")
_SWITCH: Final = re.compile(rb"\x14|\x1b\[116;" + _CTRL + rb"u")
_UNLOCK: Final = re.compile(
    rb"\x1bOQ|\x1b\[\[B|\x1b\[12(?:;(?:1|65|129|193))?~"
    rb"|\x1b\[(?:1(?:;(?:1|65|129|193)(?::1)?)?)?Q"
)

_ESCAPE: Final = re.compile(
    rb"\x1b(?:\[\[[A-E]|\[[0-?]*[ -/]*[@-Z\\-~]|O[ -~]|[^\[O\x03\x1b])", re.DOTALL
)
_MOUSE: Final = re.compile(rb"\x1b\[<[\d;]*[Mm]")
_REPLY: Final = re.compile(
    rb"\x1b\[(?:\?[\d;]*\$?[A-Za-z]|\d+;\d+R|[IO]|48;[\d;:]*t|\d+;\d+\$y)"
)
_REPLY_OR_MOUSE: Final = re.compile(_REPLY.pattern + rb"|" + _MOUSE.pattern)
# What may still become the end of a paste, or the unlock key.
_HALF: Final = re.compile(rb"\x1b(?:O|\[[\d;:\[]{0,12})?\Z")


class Kind(Enum):
    """What a token is, for the reader."""

    PASS = "pass"  # noqa: S105 - bytes for the screen
    INTERRUPT = "interrupt"
    SWITCH = "switch"


@dataclass(frozen=True, slots=True)
class Token:
    """One thing the reader has to act on, in order."""

    kind: Kind
    data: bytes = b""


class InputGate:
    """Decides, byte by byte, what a screen gets.

    Input is old between :meth:`begin_gap` and :meth:`screen_ready`. The reader
    calls both around a change of screens, and right before it shows a question.
    The key that changes the screen begins a gap by itself.
    """

    def __init__(self) -> None:
        self._buffer = b""
        self._last = float("-inf")
        self._in_paste = False
        self._gap = False
        # Why the input is locked. Only the unlock key ends the first one.
        self._typed = False
        self._old_paste = False
        self._old_tail = False
        # Unlocked in a paste that had not ended: its rest may still come.
        self._loose = False
        self._held = b""

    @property
    def locked(self) -> bool:
        """Whether the screen gets no input until it is unlocked."""
        return not self._gap and (self._typed or self._old_paste or self._old_tail)

    @property
    def waiting(self) -> bool:
        """Whether :meth:`tick` may have something to do soon."""
        return bool(self._held or self._buffer) and not self._gap

    @property
    def paste_open(self) -> bool:
        """Whether the screen has got the beginning of a paste and not its end."""
        return self._in_paste and not self._old_paste and not self._gap

    # ── The moments ──────────────────────────────────────────────────────

    def begin_gap(self) -> None:
        """From now on everything that arrives is old."""
        self._gap = True

    def screen_ready(self, *, dropped: bool = False) -> None:
        """A screen can take input. It is locked if old input arrived.

        ``dropped`` says that the screen itself has thrown some away.
        """
        self._gap = False
        self._typed = self._typed or dropped or bool(self._held)
        self._held = b""
        self._old_paste = self._in_paste
        self._old_tail = bool(self._buffer) and not self._in_paste

    # ── Bytes and time ───────────────────────────────────────────────────

    def feed(self, data: bytes, now: float) -> list[Token]:
        """Take bytes from the terminal; return what to act on."""
        out = self.tick(now)
        self._last = now
        if self._loose:
            presses = _INTERRUPT.findall(data)
            if b"".join(presses) == data:
                return out + [Token(Kind.INTERRUPT) for _ in presses]
            data = self._after_unlock(data)
        out.extend(self._parse(data))
        return out

    def tick(self, now: float) -> list[Token]:
        """Time has passed. It ends a burst; it never opens a lock."""
        if now - self._last < QUIET:
            return []
        if self._held:
            return self._end_burst()
        if self._buffer and not (self._in_paste or self._gap or self.locked):
            # Escape on its own, or a sequence that nobody will finish.
            data, self._buffer = self._buffer, b""
            return [Token(Kind.PASS, data)]
        return []

    # ── After the unlock key in a paste that has not ended ───────────────

    def _after_unlock(self, data: bytes) -> bytes:
        """Hold a burst back until it is clear what it is; return what is new."""
        self._held += data
        if self._held.startswith(_PASTE_START):
            rest = self._held
        else:
            _, end, rest = self._held.partition(_PASTE_END)
            if not end:
                return b""
        self._loose, self._held = False, b""
        return rest

    def _end_burst(self) -> list[Token]:
        """A key that comes alone was pressed; more at once is the old paste."""
        held, self._held = self._held, b""
        self._buffer = held
        key = self._next_key()
        self._buffer = b""
        if key == held:
            return list(self._key(key))
        self._typed = self._typed or self._gap
        return []

    # ── Cutting bytes into keys and pastes ───────────────────────────────

    def _parse(self, data: bytes) -> Iterator[Token]:
        if self._buffer and not self._in_paste:
            # A reply of the terminal can come between two halves of a sequence.
            for match in _REPLY_OR_MOUSE.finditer(data):
                yield from self._reply(match[0])
            data = _REPLY_OR_MOUSE.sub(b"", data)
        self._buffer += data
        while self._buffer:
            if self._in_paste:
                part = self._paste()
                if part:
                    yield Token(Kind.PASS, part)
                if self._in_paste or self._loose:
                    return
            elif self._buffer.startswith(_PASTE_START):
                old = self._gap or self.locked
                self._buffer = self._buffer[len(_PASTE_START) :]
                self._in_paste = True
                self._old_paste, self._old_tail = old, False
                if not old:
                    yield Token(Kind.PASS, _PASTE_START)
            else:
                key = self._next_key()
                if key is None:
                    return
                self._buffer = self._buffer[len(key) :]
                yield from self._key(key)

    def _next_key(self) -> bytes | None:
        """The first whole key of the buffer, or None when it is unfinished."""
        buffer = self._buffer
        if buffer[:1] == _ESC:
            match = _ESCAPE.match(buffer)
            if match:
                return match[0]
            # A control character ends a sequence that is not finished.
            for index in range(1, len(buffer)):
                if buffer[index] < 0x20:
                    return buffer[:index]
            return None
        first = buffer[0]
        size = 1 if first < 0xC0 else 2 if first < 0xE0 else 3 if first < 0xF0 else 4
        for index in range(1, min(size, len(buffer))):
            if not 0x80 <= buffer[index] < 0xC0:
                return buffer[:index]
        return buffer[:size] if len(buffer) >= size else None

    def _key(self, key: bytes) -> Iterator[Token]:
        """Act on one whole key."""
        locked = self.locked
        rest_of_old, self._old_tail = self._old_tail and locked, False
        if _INTERRUPT.fullmatch(key):
            yield Token(Kind.INTERRUPT)
        elif _REPLY_OR_MOUSE.fullmatch(key):
            yield from self._reply(key)
        elif self._gap:
            self._typed = True
        elif rest_of_old:
            return
        elif locked:
            if _UNLOCK.fullmatch(key):
                self._typed = False
        elif _SWITCH.fullmatch(key):
            # The rest of what was just read is already old.
            self._gap = True
            yield Token(Kind.SWITCH)
        else:
            yield Token(Kind.PASS, key)

    def _reply(self, reply: bytes) -> Iterator[Token]:
        """Nobody typed it, so it never locks. A click does nothing while locked."""
        if not self._gap and not (self.locked and _MOUSE.fullmatch(reply)):
            yield Token(Kind.PASS, reply)

    def _paste(self) -> bytes:
        """Take content from the buffer; return what the screen gets."""
        old = self._old_paste or self._gap
        content, end, rest = self._buffer.partition(_PASTE_END)
        unlock = _UNLOCK.search(content) if self.locked else None
        if unlock:
            self._typed = self._old_paste = self._in_paste = False
            self._loose = True
            self._buffer = b""
            if end:
                self._loose, self._buffer = False, rest
            else:
                self._held = content[unlock.end() :]
            return b""
        if end:
            self._in_paste = self._old_paste = False
            self._typed = self._typed or self._gap
            self._buffer = rest
        else:
            half = _HALF.search(content)
            cut = half.start() if half else len(content)
            content, self._buffer = content[:cut], content[cut:]
        return b"" if old else content + end
