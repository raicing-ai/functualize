"""Each app owns one terminal owner, and pushes are bound to a lineage (C11)."""

from __future__ import annotations

import io
import os
from collections.abc import Iterator

import pytest

from functualize._app.impl import pushed_surfaces
from functualize._primitives.terminal_owner import ACQUIRED, BUSY, TerminalOwner
from functualize.app import FunctualizeApp


class _FdStream(io.StringIO):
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


def test_each_app_owns_its_own_terminal_owner() -> None:
    a, b = FunctualizeApp(name="a"), FunctualizeApp(name="b")
    assert isinstance(a._terminal_owner, TerminalOwner)
    assert a._terminal_owner is not b._terminal_owner


@pytest.mark.skipif(os.name != "posix", reason="device lock is POSIX")
def test_two_apps_on_one_pty_the_second_is_busy_until_release(
    pty_stream: _FdStream,
) -> None:
    a, b = FunctualizeApp(name="a"), FunctualizeApp(name="b")
    with a._terminal_owner.claim(pty_stream) as first:
        assert first == ACQUIRED
        with b._terminal_owner.claim(pty_stream) as second:
            assert second == BUSY
    with b._terminal_owner.claim(pty_stream) as later:
        assert later == ACQUIRED


def test_an_entry_pushed_without_a_lineage_is_recorded_as_none() -> None:
    app = FunctualizeApp(name="a")
    surface = object()
    app.push_surface(surface)
    assert pushed_surfaces(app) == [(surface, None)]
    app.pop_surface(surface)
    assert pushed_surfaces(app) == []


def test_pushes_keep_their_lineage_and_pop_removes_both() -> None:
    app = FunctualizeApp(name="a")
    x, y, lx, ly = object(), object(), object(), object()
    app.push_surface(x, lineage=lx)
    app.push_surface(y, lineage=ly)
    assert pushed_surfaces(app) == [(x, lx), (y, ly)]
    app.pop_surface(x)  # out of order: the right lineage goes with it
    assert pushed_surfaces(app) == [(y, ly)]
    app.pop_surface()
    assert pushed_surfaces(app) == []
    app.pop_surface()  # tolerant of an empty stack


def test_a_stack_assigned_directly_reads_as_unbound() -> None:
    app = FunctualizeApp(name="a")
    s = object()
    app._surface_stack = [s]
    assert pushed_surfaces(app) == [(s, None)]
