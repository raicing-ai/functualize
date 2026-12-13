"""Who is reading the terminal right now — the terminal-input owner.

Eligibility (a run's interaction grant) says a run *may* ask at a terminal.
Ownership says it *is* asking, right now, and nobody else is. Every
terminal-dependent prompt is collected inside :meth:`TerminalOwner.claim`, and a
second one while the first is open resolves as busy instead of reading input the
first one owns.

Two layers, released in reverse order:

- **in-app**: one :class:`~functualize._primitives.prompt_answers.SingleFlight`
  per owner, and one owner per app — the fast path for prompts of one app;
- **the terminal device** (POSIX): a non-blocking exclusive ``flock`` on a
  *fresh* open of the terminal named by ``os.ttyname`` of the run's stdin, held
  for the prompt window. ``flock`` locks belong to an open file description, so
  two independent opens of one terminal exclude each other — across apps in one
  process and across processes sharing the terminal. The lock lives in the OS on
  the terminal itself: no Python-global registry.

When the device lock is held elsewhere the claim is ``busy``. When it cannot be
taken at all (no terminal name, the open or the lock unsupported) the claim is
``unavailable``, and the caller refuses rather than reading unarbitrated.

**Windows** has no device lock here, so the supported boundary there is one
application per process prompting at a terminal at a time; the in-app layer
still serializes prompts of one app.

Stdlib only; no module-level mutable state.
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from typing import IO, TYPE_CHECKING, Final, Literal

from functualize._primitives.prompt_answers import (
    NO_TERMINAL_OWNER,
    TERMINAL_BUSY,
    SingleFlight,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["ACQUIRED", "BUSY", "UNAVAILABLE", "ClaimState", "TerminalOwner"]

ClaimState = Literal["acquired", "busy", "unavailable"]

ACQUIRED: Final = "acquired"
BUSY: Final = "busy"
UNAVAILABLE: Final = "unavailable"


class TerminalOwner:
    """The terminal-input owner of one app.

    Args:
        stdin: The stream whose terminal is claimed; ``sys.stdin`` at claim time
            when None. :meth:`claim` may name another.
    """

    __slots__ = ("_flight", "_stdin")

    def __init__(self, stdin: IO[str] | None = None) -> None:
        self._stdin = stdin
        self._flight = SingleFlight()

    @property
    def busy(self) -> bool:
        """``True`` while a claim of this owner is open."""
        return self._flight.busy

    @staticmethod
    def refusal_reason(state: ClaimState) -> str | None:
        """The no-owner reason for a claim that is not ``acquired``, else None."""
        if state == BUSY:
            return TERMINAL_BUSY
        if state == UNAVAILABLE:
            return NO_TERMINAL_OWNER
        return None

    @contextmanager
    def claim(self, stdin: IO[str] | None = None) -> Iterator[ClaimState]:
        """Claim the terminal for one prompt window; never blocks.

        Yields ``acquired``, ``busy`` or ``unavailable`` and, on exit, releases
        only what it acquired: the device lock first, then the in-app flight.
        Only an ``acquired`` claim may read the terminal.
        """
        if not self._flight.try_enter():
            yield BUSY
            return
        device: int | None = None
        try:
            stream = stdin if stdin is not None else self._stdin
            state, device = _lock_device(stream if stream is not None else sys.stdin)
            yield state
        finally:
            if device is not None:
                _unlock_device(device)
            self._flight.leave()


def _lock_device(stream: IO[str]) -> tuple[ClaimState, int | None]:
    """Take the exclusive device lock of ``stream``'s terminal, non-blocking."""
    if os.name != "posix":
        # No device lock on Windows: the in-app flight is the boundary.
        return ACQUIRED, None
    import fcntl

    try:
        name = os.ttyname(stream.fileno())
        device = os.open(name, os.O_RDWR | os.O_NOCTTY)
    except (AttributeError, OSError, ValueError):
        return UNAVAILABLE, None
    try:
        fcntl.flock(device, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(device)
        return BUSY, None
    except OSError:
        os.close(device)
        return UNAVAILABLE, None
    return ACQUIRED, device


def _unlock_device(device: int) -> None:
    import fcntl

    try:
        fcntl.flock(device, fcntl.LOCK_UN)
    finally:
        os.close(device)
