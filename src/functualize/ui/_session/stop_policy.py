"""What a Ctrl+C means at this moment. Rules only, no input or output."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["GRACE", "Press", "StopPolicy"]

GRACE: Final = 1.0
"""Seconds after a cancel in which a further Ctrl+C does nothing."""


class Press(Enum):
    """What to do about one Ctrl+C."""

    TO_SCREEN = "to_screen"
    CANCEL = "cancel"
    REMIND = "remind"
    FORCE = "force"


class StopPolicy:
    """The first press cancels the run; one second later a press ends ``func``."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._running = False
        self._cancelled_at: float | None = None

    def run_started(self) -> None:
        self._running = True
        self._cancelled_at = None

    def run_ended(self) -> None:
        self._running = False
        self._cancelled_at = None

    def press(self) -> Press:
        """Decide about a Ctrl+C that was read now."""
        if not self._running:
            return Press.TO_SCREEN
        now = self._clock()
        if self._cancelled_at is None:
            self._cancelled_at = now
            return Press.CANCEL
        if now - self._cancelled_at < GRACE:
            return Press.REMIND
        return Press.FORCE
