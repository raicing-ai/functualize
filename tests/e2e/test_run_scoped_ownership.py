"""AC-15 end to end, through real ``func`` processes, cold and warm.

- (j) two applications, one terminal (S3-A): two separate ``func`` processes
  share one pseudo-terminal; the first prompts and holds the terminal device
  lock, the second's simultaneous prompt is busy and resolves to its default,
  and it never reads the first's input.
- (e) nested parallel: ``func builtin parallel`` items and ``rc.invoke_parallel``
  items share one grant and lineage and contend through the owner: exactly
  one prompts, the other resolves busy.

The in-process witnesses for (a)–(d), (f)–(i) are
``tests/execution/test_prompt_eligibility.py``,
``tests/execution/test_routing_authority_integration.py``,
``tests/engine/test_interaction_resolution.py``,
``tests/app/test_execute_parallel_authority.py``,
``tests/execution/test_prompt_authority_concurrency.py`` and
``tests/ui/test_stdout_surface_ownership.py``; (k) is
``tests/e2e/test_machine_purity_concurrency.py``.
"""

from __future__ import annotations

import os
import pty
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.e2e._prompt_e2e import (
    FUNC_ARGV,
    RESULT,
    env_for,
    make_project,
    plain,
    set_boot,
)

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX terminal device lock"),
]


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_project(tmp_path_factory.mktemp("ac15"))


def _read_until(
    master: int, needle: bytes, shown: bytearray, timeout: float = 20
) -> None:
    deadline = time.monotonic() + timeout
    while needle not in shown:
        assert time.monotonic() < deadline, (
            f"{needle!r} never appeared:\n{bytes(shown)!r}"
        )
        if select.select([master], [], [], 0.2)[0]:
            try:
                shown.extend(os.read(master, 65536))
            except OSError:
                break


def _spawn_on(
    slave: int, root: Path, args: list[str], **probe: str
) -> subprocess.Popen:
    return subprocess.Popen(  # noqa: S603
        [*FUNC_ARGV, *args],
        cwd=root,
        env=env_for(root, **probe),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
    )


@pytest.mark.parametrize("boot", ["cold", "warm"])
def test_two_processes_on_one_terminal_one_reads_the_other_is_busy(
    project: Path, boot: str
) -> None:
    """(j): the device lock arbitrates across applications and processes."""
    set_boot(project, boot)
    master, slave = pty.openpty()
    shown = bytearray()
    first = second = None
    try:
        first = _spawn_on(slave, project, ["plain_ask"], case="text")
        _read_until(master, b"Q-text?", shown)
        second = _spawn_on(
            slave, project, ["plain_ask"], case="neutral", default="false"
        )
        second.wait(timeout=30)
        _read_until(master, b"RESULT:False|default", shown)
        # The first run asks in core's inline prompt, which reads keys in raw
        # mode: Enter is a carriage return (a plain prompt maps it too).
        os.write(master, b"mine\r")
        first.wait(timeout=30)
        _read_until(master, b"RESULT:'mine'|user", shown)
    finally:
        for child in (first, second):
            if child is not None and child.poll() is None:
                child.kill()
        os.close(slave)
        os.close(master)
    transcript = plain(bytes(shown))
    assert "Q-neutral?" not in transcript  # the busy prompt drew nothing
    assert first.returncode == 0 and second.returncode == 0


@pytest.mark.parametrize("boot", ["cold", "warm"])
@pytest.mark.parametrize(
    "args",
    [["builtin", "parallel", "plain_ask", "plain_ask"], ["fanout"]],
    ids=["func-builtin-parallel", "rc-invoke-parallel"],
)
def test_parallel_items_contend_through_the_owner(
    project: Path, boot: str, args: list[str]
) -> None:
    """(e): one item prompts, the simultaneous other is busy."""
    set_boot(project, boot)
    master, slave = pty.openpty()
    shown = bytearray()
    child = None
    try:
        child = _spawn_on(slave, project, args, case="text", default="d")
        _read_until(master, b"Q-text?", shown)
        _read_until(master, b"RESULT:'d'|default", shown)
        os.write(master, b"mine\n")
        _read_until(master, b"RESULT:'mine'|user", shown)
        child.wait(timeout=30)
    finally:
        if child is not None and child.poll() is None:
            child.kill()
        os.close(slave)
        os.close(master)
    results = RESULT.findall(plain(bytes(shown)))
    assert sorted(results) == [("'d'", "default"), ("'mine'", "user")]
