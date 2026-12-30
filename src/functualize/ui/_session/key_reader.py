"""One thread reads the terminal, for the whole session.

If every screen read the terminal itself, bytes would be lost or cut each time the
screen changes, and a stuck screen could not be left. So a screen reads from a
pipe, and this reader puts into the pipe what the :class:`InputGate` lets through.
"""

from __future__ import annotations

import os
import select
import threading
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Final, Protocol

from functualize.ui._session.input_gate import QUIET, InputGate, Kind

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize.ui._session.input_gate import Token

__all__ = ["KeyListener", "KeyReader"]


_PASTE_END: Final = b"\x1b[201~"


class KeyListener(Protocol):
    """Told about keys that are not for the screen. Must not wait for anything."""

    def interrupt(self) -> bool:
        """Ctrl+C was read. True: handled; False: give it to the screen."""
        ...

    def switch(self) -> None:
        """The key that changes the screen was read; a gap has begun."""
        ...

    def lock_changed(self, locked: bool) -> None:
        """The input was locked or unlocked."""
        ...


class KeyReader:
    """Owns the terminal's input. :meth:`new_pipe` gives a screen its own."""

    def __init__(self, fd: int, listener: KeyListener) -> None:
        self._fd = fd
        self._listener = listener
        self._gate = InputGate()
        self._lock = threading.RLock()
        self._locked = False
        self._pipe: tuple[int, int] | None = None
        self._late = b""  # what did not fit into the pipe yet
        self._wake = os.pipe()
        self._thread = threading.Thread(
            target=self._run, name="functualize-keys", daemon=True
        )

    @property
    def locked(self) -> bool:
        """Whether the screen gets no input."""
        return self._locked

    def start(self) -> None:
        """Begin to read."""
        self._thread.start()

    def close(self) -> None:
        """Stop reading. What was typed and not read stays in the terminal."""
        os.write(self._wake[1], b"x")
        if self._thread is not threading.current_thread():
            self._thread.join(1)
        with self._lock:
            self._close_pipe()

    # ── Changing screens ─────────────────────────────────────────────────

    def new_pipe(self) -> int:
        """The end of a pipe from which the next screen reads."""
        with self._lock:
            self._close_pipe()
            read, write = os.pipe()
            os.set_blocking(write, False)
            self._pipe = (read, write)
            self._late = b""
            return read

    def begin_gap(self) -> None:
        """What arrives from now on is old."""
        with self._lock:
            if self._gate.paste_open:
                self.send(_PASTE_END)  # or the screen would wait for it
            self._gate.begin_gap()

    def screen_ready(self, *, dropped: bool = False) -> None:
        """The screen can take input. What is waiting in the terminal is old."""
        with self._lock:
            self._gate.begin_gap()
            while self._arrived():
                if not self._read():
                    break
            self._gate.screen_ready(dropped=dropped)
            self._tell_lock()

    def send(self, data: bytes) -> None:
        """Put ``data`` into the screen's pipe, after what is in it."""
        with self._lock:
            self._late += data
            self._pass_on()

    # ── The thread ───────────────────────────────────────────────────────

    def _run(self) -> None:
        while True:
            pipe = self._pipe
            write = [pipe[1]] if pipe and self._late else []
            wait = QUIET if self._gate.waiting else None
            try:
                ready, _, _ = select.select([self._fd, self._wake[0]], write, [], wait)
            except (OSError, ValueError):
                if pipe is not self._pipe:
                    continue  # it was closed for a new one
                return
            if self._wake[0] in ready:
                if b"x" in os.read(self._wake[0], 16):
                    return
                continue
            with self._lock:
                self._pass_on()
                if self._fd in ready:
                    if self._arrived() and not self._read():
                        return
                else:
                    self._act_on_time()

    def _arrived(self) -> bool:
        with suppress(OSError, ValueError):
            return bool(select.select([self._fd], [], [], 0)[0])
        return False

    def _read(self) -> bool:
        """Read once; False when the terminal is gone."""
        try:
            data = os.read(self._fd, 4096)
        except OSError:
            return False
        self._act(self._gate.feed, data, time.monotonic())
        return bool(data)

    def _act_on_time(self) -> None:
        self._act(self._gate.tick, time.monotonic())

    def _act(self, step: Callable[..., list[Token]], *args: object) -> None:
        for token in step(*args):
            if token.kind is Kind.SWITCH:
                self._listener.switch()
            elif token.kind is Kind.PASS:
                self.send(token.data)
            elif not self._listener.interrupt():
                self.send(b"\x03")
        self._tell_lock()

    def _tell_lock(self) -> None:
        if self._gate.locked != self._locked:
            self._locked = self._gate.locked
            self._listener.lock_changed(self._locked)

    def _pass_on(self) -> None:
        if self._pipe is None:
            self._late = b""
        while self._late and self._pipe is not None:
            try:
                sent = os.write(self._pipe[1], self._late)
            except BlockingIOError:
                # Let the thread wait until there is room.
                if self._thread is not threading.current_thread():
                    os.write(self._wake[1], b"w")
                return
            except OSError:
                self._late = b""
                return
            self._late = self._late[sent:]

    def _close_pipe(self) -> None:
        if self._pipe is not None:
            for end in self._pipe:
                with suppress(OSError):
                    os.close(end)
        self._pipe = None
