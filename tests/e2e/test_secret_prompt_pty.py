"""AC-8: a secret is never echoed, and the terminal is restored on every exit.

A real ``func`` on a pseudo-terminal, cold and warm, through the stdout
surface (live job) and the stdin fallback (non-live job): the typed secret
never appears in the transcript, and the terminal attributes after the run
equal those before it — after an answer, Ctrl-D, Ctrl-C and a timeout. The
cannot-hide refusal and the raised-exception path are pinned in-process
(``tests/primitives/test_plain_prompt_secret.py``); Windows in T11.3.
"""

from __future__ import annotations

import sys
import termios
from pathlib import Path

import pytest

from tests.e2e._prompt_e2e import (
    FUNC_ARGV,
    env_for,
    make_project,
    plain,
    result_of,
    set_boot,
)

pexpect = pytest.importorskip("pexpect")

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="pexpect requires a POSIX PTY"),
]

ROUTES = [
    ("live_ask", "cold"),
    ("live_ask", "warm"),
    ("plain_ask", "cold"),
    ("plain_ask", "warm"),
]
SECRET = "Tr0ub4dor-secret"  # gitleaks:allow - a typed test value, not a credential


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_project(tmp_path_factory.mktemp("ac8"))


@pytest.mark.parametrize(("job", "boot"), ROUTES)
@pytest.mark.parametrize(
    ("ending", "expected"),
    [
        ("answer", (f"<{len(SECRET)} chars>", "user")),
        ("ctrl-d", ("None", "cancelled")),
        ("ctrl-c", ("None", "cancelled")),
        ("timeout", ("<8 chars>", "timeout")),  # the default, masked by length
    ],
)
def test_the_secret_is_hidden_and_the_terminal_restored(
    project: Path, job: str, boot: str, ending: str, expected: tuple[str, str]
) -> None:
    set_boot(project, boot)
    probe = {"case": "secret", "default": "fallback"}
    if ending == "timeout":
        probe["timeout"] = "0.5"
    child = pexpect.spawn(
        FUNC_ARGV[0],
        [*FUNC_ARGV[1:], job],
        cwd=str(project),
        env=env_for(project, **probe),
        timeout=30,
    )
    before = termios.tcgetattr(child.child_fd)
    child.expect("Q-secret")
    if ending == "answer":
        child.send(SECRET + "\r")
    elif ending == "ctrl-d":
        child.send("\x04")
    elif ending == "ctrl-c":
        child.send("\x03")
    child.expect(pexpect.EOF)
    transcript = plain(child.before)
    assert SECRET not in transcript
    assert "fallback" not in transcript  # the default never appears either
    assert result_of(transcript) == expected
    assert termios.tcgetattr(child.child_fd) == before
