"""A forced stop ends in time, and one step that hangs does not stop the others."""

from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import pytest

if sys.platform == "win32":
    pytest.skip("no pseudo-terminals", allow_module_level=True)

import termios

NOT_DONE = b"force stopped. deploy (run-1) did not finish and stays unfinished."


@dataclass
class Stopped:
    code: int
    seconds: float
    output: bytes
    settings_are_back: bool
    command_ended: bool
    left_in_terminal: bytes


def _alive(pid: int) -> bool:
    with suppress(OSError):
        return Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[0] != "Z"
    if not Path("/proc").exists():
        with suppress(OSError):
            os.kill(pid, 0)
            return True
    return False


def stop(tmp_path: Path, fault: str = "none", reply: bytes = b"\x1b[?62c") -> Stopped:
    person, func = os.openpty()
    before = termios.tcgetattr(func)
    log = tmp_path / "log"
    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("_forced_stop.py")), fault, log],
        stdin=func,
        stdout=func,
        stderr=func,
        start_new_session=True,
    )
    output = bytearray()
    stalled = threading.Event()
    over = threading.Event()

    def terminal() -> None:
        answered = False
        while not over.is_set():
            if stalled.is_set():
                time.sleep(0.01)
            elif select.select([person], [], [], 0.02)[0]:
                output.extend(os.read(person, 65536))
                if reply and not answered and b"\x1b[c" in output:
                    answered = True
                    os.write(person, reply)

    screen = threading.Thread(target=terminal)
    screen.start()
    end = time.monotonic() + 10
    while "ready" not in (log.read_text() if log.exists() else ""):
        assert time.monotonic() < end
        assert child.poll() is None
        time.sleep(0.01)
    if fault == "terminal stalls":
        stalled.set()
        time.sleep(0.3)
    os.write(person, b"!")
    code = child.wait(10)
    ended = time.time()
    time.sleep(0.1)
    over.set()
    screen.join()
    words = log.read_text().split()
    command = int(words[words.index("command") + 1])
    result = Stopped(
        code,
        ended - float(words[words.index("read") + 1]),
        bytes(output),
        termios.tcgetattr(func) == before,
        not _alive(command),
        b"",
    )
    os.set_blocking(func, False)
    with suppress(OSError):
        os.write(person, b"\r")
        result.left_in_terminal = os.read(func, 1000).strip()
    with suppress(ProcessLookupError):
        os.killpg(command, signal.SIGKILL)
    os.close(person)
    os.close(func)
    return result


def test_everything_works(tmp_path):
    stopped = stop(tmp_path)
    assert stopped.code == 130
    assert stopped.seconds < 0.6
    assert stopped.settings_are_back
    assert stopped.command_ended
    assert NOT_DONE in stopped.output
    assert b"Sent a kill signal to 1 command started" in stopped.output
    assert stopped.left_in_terminal == b""
    assert b"\x1b[?25h" in stopped.output
    assert b"\x1b[?1049l" not in stopped.output


@pytest.mark.parametrize(
    "fault",
    [
        "settings hang",
        "message hangs",
        "signal refused",
        "a step fails",
        "terminal stalls",
        "busy jobs",
        "screen draws",
    ],
)
def test_one_step_goes_wrong(tmp_path, fault):
    stopped = stop(tmp_path, fault)
    assert stopped.code == 130
    assert stopped.seconds < 1.1
    if fault != "settings hang":
        assert stopped.settings_are_back
    if fault != "signal refused":
        assert stopped.command_ended
    else:
        assert (
            b"Could not send a kill signal to 1 command: deploy.sh." in stopped.output
        )
        assert b"Sent a kill" not in stopped.output
    if fault not in ("message hangs", "terminal stalls"):
        assert NOT_DONE in stopped.output


def test_a_terminal_that_never_replies(tmp_path):
    stopped = stop(tmp_path, reply=b"")
    assert stopped.seconds < 1.1
    assert NOT_DONE in stopped.output


def test_the_screen_draws_nothing_afterwards(tmp_path):
    output = stop(tmp_path, "screen draws").output
    assert b"DRAWN" in output
    assert b"DRAWN" not in output[output.index(NOT_DONE) :]


def test_a_result_that_was_already_saved(tmp_path):
    output = stop(tmp_path, "saved").output
    assert b"deploy (run-1) had already finished: success." in output


def test_the_full_screen_page_is_left(tmp_path):
    output = stop(tmp_path, "full page").output
    assert output.index(b"\x1b[?1049l") < output.index(NOT_DONE)
