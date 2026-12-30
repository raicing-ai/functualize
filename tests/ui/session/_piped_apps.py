"""Started by ``test_key_reader_pty.py``: two screens after each other, on a pty.

It logs what the fields get, which files are opened for reading, and the settings.
"""

from __future__ import annotations

import json
import os
import sys
import termios

from textual.app import App, ComposeResult
from textual.widgets import Input

from functualize.ui._session.key_reader import KeyReader
from functualize.ui._session.piped_app import PipedApp
from functualize.ui._session.terminal_state import TerminalState

LOG = open(sys.argv[1], "a", buffering=1)  # noqa: SIM115
TERMINAL = sys.__stdin__.fileno()
reads: dict[str, int] = {}
_read = os.read


def log(**entry: object) -> None:
    print(json.dumps(entry), file=LOG)


def counting_read(fd: int, size: int) -> bytes:
    import threading

    if fd == TERMINAL:
        reads[threading.current_thread().name] = 1
    return _read(fd, size)


os.read = counting_read


class Screen(PipedApp, App[None]):
    CSS = "Screen { height: auto; }"

    def __init__(self, name: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.which = name

    def compose(self) -> ComposeResult:
        yield Input()

    def on_ready(self) -> None:
        self.query_one(Input).focus()
        self.release_input()
        log(ready=self.which)

    def on_input_changed(self, event: Input.Changed) -> None:
        log(screen=self.which, field=event.value)


class Listener:
    app: Screen | None = None
    switched = False

    def interrupt(self) -> bool:
        log(interrupt=True)
        return True

    def switch(self) -> None:
        self.switched = True
        self.app.call_later(self.app.exit)

    def lock_changed(self, locked: bool) -> None:
        log(locked=locked)


before = termios.tcgetattr(TERMINAL)
listener = Listener()
state = TerminalState(TERMINAL, sys.__stderr__)
state.enter()
keys = KeyReader(TERMINAL, listener)
keys.begin_gap()
keys.start()
which = "inline"
while True:
    listener.app, listener.switched = Screen(which, keys=keys), False
    listener.app.run(inline=which == "inline")
    log(closed=which, in_order=state.after_screen())
    if not listener.switched:
        break
    which = "full" if which == "inline" else "inline"
keys.close()
log(restored=state.leave(), same=termios.tcgetattr(TERMINAL) == before)
log(readers=sorted(reads))
