"""The terminal-input owner: one in-app flight plus a POSIX device lock.

Claims never block: a second claim while one is open is ``busy``, a terminal
whose lock cannot be taken at all is ``unavailable``, and an exit releases only
what was acquired.
"""

from __future__ import annotations

import io
import os
import sys
import threading
from collections.abc import Iterator

import pytest

from functualize._primitives import prompt_answers as pa
from functualize._primitives.terminal_owner import (
    ACQUIRED,
    BUSY,
    UNAVAILABLE,
    TerminalOwner,
)

posix_only = pytest.mark.skipif(os.name != "posix", reason="device lock is POSIX")


class _FdStream(io.StringIO):
    """A text stream that reports a given descriptor."""

    def __init__(self, fd: int) -> None:
        super().__init__()
        self._fd = fd

    def fileno(self) -> int:
        return self._fd


@pytest.fixture
def pty_stream() -> Iterator[_FdStream]:
    master, slave = os.openpty()
    try:
        yield _FdStream(slave)
    finally:
        os.close(master)
        os.close(slave)


@posix_only
def test_a_claim_on_a_terminal_is_acquired_and_released(
    pty_stream: _FdStream,
) -> None:
    owner = TerminalOwner(pty_stream)
    with owner.claim() as state:
        assert state == ACQUIRED
        assert owner.busy
    assert not owner.busy
    with owner.claim() as again:
        assert again == ACQUIRED


@posix_only
def test_a_second_claim_of_one_owner_is_busy(pty_stream: _FdStream) -> None:
    owner = TerminalOwner(pty_stream)
    seen: list[str] = []
    with owner.claim() as first:
        assert first == ACQUIRED
        t = threading.Thread(target=lambda: seen.append(_claim_state(owner)))
        t.start()
        t.join(timeout=5)
    assert seen == [BUSY]


def _claim_state(owner: TerminalOwner) -> str:
    with owner.claim() as state:
        return state


@posix_only
def test_two_owners_on_one_terminal_exclude_each_other(pty_stream: _FdStream) -> None:
    """Two apps, one pty (S3-A): the device lock is the cross-app layer."""
    a, b = TerminalOwner(pty_stream), TerminalOwner(pty_stream)
    with a.claim() as first:
        assert first == ACQUIRED
        with b.claim() as second:
            assert second == BUSY
    with b.claim() as after_release:
        assert after_release == ACQUIRED


@posix_only
def test_a_stream_with_no_terminal_is_unavailable() -> None:
    read, write = os.pipe()
    try:
        owner = TerminalOwner(_FdStream(read))
        with owner.claim() as state:
            assert state == UNAVAILABLE
        assert not owner.busy
    finally:
        os.close(read)
        os.close(write)


def test_a_stream_without_a_descriptor_is_unavailable_on_posix() -> None:
    owner = TerminalOwner(io.StringIO())
    with owner.claim() as state:
        assert state == (UNAVAILABLE if os.name == "posix" else ACQUIRED)


@posix_only
def test_a_lock_error_other_than_busy_is_unavailable(
    pty_stream: _FdStream, monkeypatch: pytest.MonkeyPatch
) -> None:
    import fcntl

    def refuse(fd: int, op: int) -> None:
        raise OSError("locks unsupported here")

    monkeypatch.setattr(fcntl, "flock", refuse)
    with TerminalOwner(pty_stream).claim() as state:
        assert state == UNAVAILABLE


@posix_only
def test_release_happens_after_an_exception(pty_stream: _FdStream) -> None:
    a, b = TerminalOwner(pty_stream), TerminalOwner(pty_stream)
    with pytest.raises(RuntimeError), a.claim():
        raise RuntimeError
    assert not a.busy
    with b.claim() as state:
        assert state == ACQUIRED


def test_windows_takes_only_the_in_app_flight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The documented Windows boundary: one app per process prompting at a time."""
    monkeypatch.setattr(os, "name", "nt")
    owner = TerminalOwner(io.StringIO())
    with owner.claim() as state:
        assert state == ACQUIRED
        with owner.claim() as second:
            assert second == BUSY


@pytest.mark.parametrize(
    ("state", "reason"),
    [(ACQUIRED, None), (BUSY, pa.TERMINAL_BUSY), (UNAVAILABLE, pa.NO_TERMINAL_OWNER)],
)
def test_a_claim_that_is_not_acquired_maps_to_a_refusal(
    state: str, reason: str | None
) -> None:
    assert TerminalOwner.refusal_reason(state) == reason  # type: ignore[arg-type]


def test_default_stream_is_sys_stdin_at_claim_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = io.StringIO()
    monkeypatch.setattr(sys, "stdin", probe)
    with TerminalOwner().claim() as state:
        assert state == (UNAVAILABLE if os.name == "posix" else ACQUIRED)
