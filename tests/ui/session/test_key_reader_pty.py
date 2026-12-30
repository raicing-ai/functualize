"""One reader for the terminal, on a pseudo-terminal."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

if sys.platform == "win32":
    pytest.skip("no pseudo-terminals", allow_module_level=True)

import termios

import pexpect

from functualize.ui._session.key_reader import KeyReader
from functualize.ui._session.terminal_state import TerminalState


class Listener:
    def __init__(self) -> None:
        self.interrupts = 0
        self.switches = 0
        self.locks: list[bool] = []
        self.handles = True

    def interrupt(self) -> bool:
        self.interrupts += 1
        return self.handles

    def switch(self) -> None:
        self.switches += 1

    def lock_changed(self, locked: bool) -> None:
        self.locks.append(locked)


@pytest.fixture
def terminal():
    """The two ends of a terminal: where a person types, and what func reads."""
    person, func = os.openpty()
    yield person, func
    for fd in (person, func):
        os.close(fd)


@pytest.fixture
def state(terminal):
    state = TerminalState(terminal[1], open(os.devnull, "w"))  # noqa: SIM115
    assert state.enter()
    return state


@pytest.fixture
def listener() -> Listener:
    return Listener()


@pytest.fixture
def keys(terminal, state, listener):
    reader = KeyReader(terminal[1], listener)
    reader.start()
    yield reader
    reader.close()


def wait_for(condition, seconds: float = 3) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.002)


def read_all(fd: int, size: int) -> bytes:
    data = b""
    while len(data) < size:
        data += os.read(fd, size - len(data))
    return data


def test_all_keys_arrive_in_order(terminal, keys):
    pipe = keys.new_pipe()
    text = b"".join(b"%d\r" % n for n in range(3000))
    threading.Thread(target=os.write, args=(terminal[0], text), daemon=True).start()
    assert read_all(pipe, len(text)) == text


def test_more_than_the_pipe_holds_is_not_lost(terminal, keys):
    pipe = keys.new_pipe()
    text = b"0123456789abcdef" * 16_000

    def type_it() -> None:
        for start in range(0, len(text), 1024):
            os.write(terminal[0], text[start : start + 1024])

    threading.Thread(target=type_it, daemon=True).start()
    time.sleep(0.5)
    assert read_all(pipe, len(text)) == text


def test_a_stuck_screen_does_not_stop_ctrl_c(terminal, keys, listener):
    keys.new_pipe()
    for _ in range(100):
        os.write(terminal[0], b"x" * 1000)
        time.sleep(0.001)
    os.write(terminal[0], b"\x03")
    wait_for(lambda: listener.interrupts == 1)


def test_ctrl_c_goes_to_the_screen_when_nobody_takes_it(terminal, keys, listener):
    listener.handles = False
    pipe = keys.new_pipe()
    os.write(terminal[0], b"a\x03b")
    assert read_all(pipe, 3) == b"a\x03b"


def test_what_waits_in_the_terminal_is_old(terminal, state, listener):
    reader = KeyReader(terminal[1], listener)  # it does not read yet
    os.write(terminal[0], b"yes\r")
    wait_for(lambda: reader._arrived())
    pipe = reader.new_pipe()
    reader.screen_ready()
    assert reader.locked
    assert listener.locks == [True]
    reader.start()
    os.write(terminal[0], b"\x1bOQy")
    assert os.read(pipe, 10) == b"y"
    assert listener.locks == [True, False]
    reader.close()


def test_the_screen_key_begins_a_gap(terminal, keys, listener):
    pipe = keys.new_pipe()
    os.write(terminal[0], b"a\x14yes\r")
    wait_for(lambda: listener.switches == 1)
    assert os.read(pipe, 10) == b"a"
    keys.new_pipe()
    keys.screen_ready()
    assert keys.locked


class TestSettings:
    def test_come_back(self, terminal):
        before = termios.tcgetattr(terminal[1])
        state = TerminalState(terminal[1], open(os.devnull, "w"))  # noqa: SIM115
        assert state.enter()
        assert not termios.tcgetattr(terminal[1])[3] & termios.ECHO
        assert state.leave()
        assert termios.tcgetattr(terminal[1]) == before

    def test_wrong_once(self, terminal, state):
        attributes = termios.tcgetattr(terminal[1])
        attributes[3] |= termios.ECHO | termios.ICANON
        termios.tcsetattr(terminal[1], termios.TCSANOW, attributes)
        assert state.after_screen()
        assert not termios.tcgetattr(terminal[1])[3] & termios.ECHO

    def test_wrong_for_good(self, terminal, state, monkeypatch):
        attributes = termios.tcgetattr(terminal[1])
        attributes[3] |= termios.ECHO
        termios.tcsetattr(terminal[1], termios.TCSANOW, attributes)
        monkeypatch.setattr(termios, "tcsetattr", lambda *_: None)
        assert not state.after_screen()

    def test_a_terminal_that_refuses(self, terminal, state, monkeypatch):
        def refuse(*_):
            raise termios.error(5, "Input/output error")

        monkeypatch.setattr(termios, "tcgetattr", refuse)
        assert not state.after_screen()


def test_nothing_else_reads_the_terminal(tmp_path):
    """Both Textual drivers, through the pipe, over three changes."""
    log = tmp_path / "log"
    child = pexpect.spawn(
        sys.executable,
        [str(Path(__file__).with_name("_piped_apps.py")), str(log)],
        env={**os.environ, "TERM": "xterm-256color"},
        dimensions=(24, 80),
    )

    def entries() -> list[dict]:
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def seen(**entry) -> bool:
        while True:  # a terminal that nobody reads would stop func
            try:
                child.read_nonblocking(65536, 0)
            except (pexpect.TIMEOUT, pexpect.EOF):
                break
        return entry in entries()

    screens = ["inline", "full", "inline", "full"]
    for number, screen in enumerate(screens):
        wait_for(
            lambda n=number: (
                seen(ready=screens[n]) and sum("ready" in e for e in entries()) == n + 1
            ),
            15,
        )
        time.sleep(0.2)
        text = f"answer{number}"
        for key in text:
            child.send(key)
        wait_for(lambda s=screen, t=text: seen(screen=s, field=t), 5)
        child.send("\x14" if number < 3 else "\x11")
    wait_for(lambda: seen(readers=["functualize-keys"]), 10)
    assert {"restored": True, "same": True} in entries()
    assert not any("locked" in e for e in entries())
    assert [e["in_order"] for e in entries() if "closed" in e] == [True] * 4
    child.close(force=True)
