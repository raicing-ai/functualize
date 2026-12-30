"""The terminal's settings: change them once for a session, and always check.

Textual restores a terminal without saying when that failed. Here every restore
is followed by a look at what the terminal really has.
"""

from __future__ import annotations

import sys
from contextlib import suppress
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from typing import TextIO

__all__ = ["TerminalState"]

_LEAVE_SCREEN: Final = (
    "\x1b[<u"  # the newer keyboard protocol
    "\x1b[?25h"  # show the cursor
    "\x1b[?1000l\x1b[?1003l\x1b[?1015l\x1b[?1006l"  # the mouse
    "\x1b[?1004l"  # focus reports
    "\x1b[?2048l"  # size reports
    "\x1b[?7h"  # wrap long lines
)
# The full-screen page. The first also puts the cursor back to where it was
# before that page, which is wrong if the page was not open.
_LEAVE_PAGE: Final = "\x1b[?1049l"
_LEAVE_PAGE_IF_OPEN: Final = "\x1b[?1047l"
_MARK_PASTES: Final = "\x1b[?2004h"
_DO_NOT_MARK_PASTES: Final = "\x1b[?2004l"


class TerminalState:
    """Settings of the terminal before, during and after a session.

    During a session keys arrive one by one and are not echoed, also between two
    screens. Nothing typed then is shown, and Ctrl+C can be read.
    """

    def __init__(self, fd: int, output: TextIO) -> None:
        self._fd = fd
        self._output = output
        self._before: list[Any] | None = None
        self._session: list[Any] | None = None
        #: Whether the current screen uses the full-screen page.
        self.full_page = False

    @property
    def before(self) -> list[Any] | None:
        """The settings from before the session."""
        return self._before

    @property
    def leaving(self) -> str:
        """The codes that end whatever a screen may have begun."""
        page = _LEAVE_PAGE if self.full_page else _LEAVE_PAGE_IF_OPEN
        return page + _LEAVE_SCREEN

    def enter(self) -> bool:
        """Begin the session; say whether the terminal took the settings."""
        import termios

        self._before = termios.tcgetattr(self._fd)
        wanted = termios.tcgetattr(self._fd)
        wanted[0] &= ~(
            termios.IXON | termios.IXOFF | termios.ICRNL | termios.INLCR | termios.IGNCR
        )
        wanted[3] &= ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
        wanted[6][termios.VMIN] = 1
        wanted[6][termios.VTIME] = 0
        self._session = wanted
        self._send(_MARK_PASTES)
        return self._bring_back(wanted)

    def after_screen(self) -> bool:
        """A screen has closed. Say whether the terminal is in order."""
        self._send(self.leaving + _MARK_PASTES)
        self.full_page = False
        return self._session is not None and self._bring_back(self._session)

    def leave(self) -> bool:
        """End the session with the settings from before it."""
        self._send(self.leaving + _DO_NOT_MARK_PASTES)
        return self._before is None or self._bring_back(self._before)

    def _bring_back(self, wanted: list[Any]) -> bool:
        """Set ``wanted`` if the terminal has something else, and look again."""
        import termios

        with suppress(termios.error, OSError):
            if _same(termios.tcgetattr(self._fd), wanted):
                return True
            termios.tcsetattr(self._fd, termios.TCSANOW, wanted)
        with suppress(termios.error, OSError):
            return _same(termios.tcgetattr(self._fd), wanted)
        return False

    def _send(self, codes: str) -> None:
        with suppress(OSError, ValueError):
            self._output.write(codes)
            self._output.flush()


def _same(one: list[Any], other: list[Any]) -> bool:
    """Compare settings, without a flag that the system sets by itself."""
    import termios

    pending = getattr(termios, "PENDIN", 0) if sys.platform == "darwin" else 0
    return (
        one[:3] == other[:3]
        and one[3] & ~pending == other[3] & ~pending
        and one[4:] == other[4:]
    )
