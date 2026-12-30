"""End ``func`` now, whatever the screen, the job, the store or a command does.

Runs in the thread that read the key. It takes no lock that a job or a screen can
hold, and gives every step that can wait a limit of its own.
"""

from __future__ import annotations

import os
import re
import select
import sys
import threading
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Final, NoReturn

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize._primitives.run_control import RunControl
    from functualize.ui._session.terminal_state import TerminalState

__all__ = ["EXIT_CODE", "force_stop"]

EXIT_CODE: Final = 130

# Seconds. Together they leave some of the promised 1.1 s for everything else.
_CODES: Final = 0.25
_LAST_REPLY: Final = 0.4
_SETTINGS: Final = 0.05
_MESSAGE: Final = 0.25
_AT_THE_LATEST: Final = 1.05

_ASK_FOR_REPLY: Final = b"\x1b[c"
_REPLY: Final = re.compile(rb"\x1b\[\?[\d;]*c")


def force_stop(
    terminal: TerminalState, fd: int, control: RunControl, job_name: str
) -> NoReturn:
    """Stop saving, end the commands, tidy the terminal, say so, and exit.

    Args:
        terminal: Knows the settings from before the session.
        fd: The terminal's input.
        control: The run that is being given up.
        job_name: Its job.
    """
    control.tree.freeze()
    try:
        threading.Thread(target=_exit_at_the_latest, daemon=True).start()
        sys.setswitchinterval(0.0005)  # a busy job must not take the time
        sent, failed = control.tree.kill()
        screen, stderr = fd, 2
        with suppress(Exception):
            screen, stderr = _take_output_away(fd)
        if _within(_CODES, lambda: _write(screen, _codes(terminal))):
            with suppress(Exception):
                _collect_last_reply(fd)
        _within(_SETTINGS, lambda: _bring_back_settings(terminal, fd))
        text = _message(control, job_name, sent, failed)
        _within(_MESSAGE, lambda: _write(stderr, text.encode(errors="replace")))
    finally:
        os._exit(EXIT_CODE)


def _exit_at_the_latest() -> None:
    time.sleep(_AT_THE_LATEST)
    os._exit(EXIT_CODE)


def _within(limit: float, step: Callable[[], None]) -> bool:
    """Do ``step`` in a thread of its own; say whether it ended in time."""
    done = threading.Event()

    def work() -> None:
        with suppress(Exception):
            step()
            done.set()

    threading.Thread(target=work, daemon=True).start()
    return done.wait(limit)


def _take_output_away(fd: int) -> tuple[int, int]:
    """Keep the terminal and stderr for this module alone.

    The screen may go on drawing. From here on it draws nowhere.
    """
    import fcntl

    stderr = os.dup(2)
    both_ways = fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDWR
    screen = fd if both_ways else stderr
    nowhere = os.open(os.devnull, os.O_WRONLY)
    for stream in (1, 2):
        with suppress(OSError):
            os.dup2(nowhere, stream)
    return screen, stderr


def _write(fd: int, data: bytes) -> None:
    while data:
        data = data[os.write(fd, data) :]


def _codes(terminal: TerminalState) -> bytes:
    codes = terminal.leaving + "\x1b[?2004l\r\x1b[J"
    return codes.encode() + _ASK_FOR_REPLY


def _collect_last_reply(fd: int) -> None:
    """Read until the terminal answers the last question it was asked.

    What it still had to say would otherwise appear in the shell.
    """
    end = time.monotonic() + _LAST_REPLY
    got = b""
    while not _REPLY.search(got):
        left = end - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            return
        data = os.read(fd, 4096)
        if not data:
            return
        got = got[-64:] + data


def _bring_back_settings(terminal: TerminalState, fd: int) -> None:
    import termios

    if terminal.before is not None:
        termios.tcsetattr(fd, termios.TCSANOW, terminal.before)


def _message(control: RunControl, job_name: str, sent: int, failed: list[str]) -> str:
    run = f"{job_name} ({control.run_id or 'not recorded'})"
    if control.saved is None:
        lines = [
            f"functualize: force stopped. {run} did not finish and stays unfinished."
        ]
    else:
        lines = [
            f"functualize: force stopped. {run} had already finished: {control.saved}."
        ]
    if sent:
        lines.append(
            f"Sent a kill signal to {_count(sent)} started through Functualize; "
            f"not checked whether {'it' if sent == 1 else 'they'} ended. "
            "Programs the job started in other ways may still be running."
        )
    if failed:
        lines.append(
            f"Could not send a kill signal to {_count(len(failed))}: "
            f"{', '.join(failed)}."
        )
    return "\n".join(lines) + "\n"


def _count(n: int) -> str:
    return f"{n} command" + ("" if n == 1 else "s")
