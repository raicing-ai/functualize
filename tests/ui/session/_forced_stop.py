"""Started by ``test_forced_stop_pty.py``: a busy process that is force stopped.

``argv[1]`` says what goes wrong. The process prints its times to ``argv[2]``.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time

from functualize._primitives.run_control import RunControl
from functualize.ui._session import forced_stop
from functualize.ui._session.terminal_state import TerminalState

fault, log_path = sys.argv[1:]
LOG = open(log_path, "a", buffering=1)  # noqa: SIM115

terminal = TerminalState(0, sys.__stderr__)
terminal.enter()
control = RunControl()
control.run_id = "run-1"
if fault == "saved":
    control.saved = "success"
if fault == "full page":
    terminal.full_page = True
    sys.__stderr__.write("\x1b[?1049h")

commands = [
    control.tree.start(
        lambda: subprocess.Popen(
            ["sh", "-c", "trap '' INT TERM HUP; while :; do sleep 0.1; done"],
            start_new_session=True,
        ),
        "deploy.sh",
    )
]
print("command", commands[0].pid, file=LOG)


def never(*_: object) -> None:
    threading.Event().wait()


def refuse(*_: object) -> None:
    raise PermissionError


if fault == "settings hang":
    forced_stop._bring_back_settings = never
if fault == "message hangs":
    write = forced_stop._write
    forced_stop._write = lambda fd, data: (
        never() if data.startswith(b"functualize") else write(fd, data)
    )
if fault == "signal refused":
    forced_stop.os.killpg = refuse
if fault == "a step fails":
    forced_stop._collect_last_reply = refuse
    forced_stop._take_output_away = lambda _: 1 / 0
if fault == "terminal stalls":

    def flood() -> None:
        while True:
            sys.__stderr__.write("x" * 1000)
            sys.__stderr__.flush()

    threading.Thread(target=flood, daemon=True).start()
if fault == "busy jobs":

    def spin() -> None:
        while True:
            pass

    for _ in range(4):
        threading.Thread(target=spin, daemon=True).start()
if fault == "screen draws":

    def draw() -> None:
        while True:
            sys.__stderr__.write("DRAWN\x1b[?25l")
            sys.__stderr__.flush()

    threading.Thread(target=draw, daemon=True).start()

print("ready", file=LOG)
sys.stdin.buffer.raw.read(1)
print("read", time.time(), file=LOG)
threading.Thread(
    target=forced_stop.force_stop, args=(terminal, 0, control, "deploy")
).start()
never()  # a stuck main thread
