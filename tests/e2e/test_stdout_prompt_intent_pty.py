"""AC-1: typed answers on the stdout surface, cold and warm, by keystroke.

A real ``func live_ask`` on a pseudo-terminal (routes R1 cold and R2 warm):
the run's ``StdoutSurface`` asks, and the job sees the shared table's value
and source through ``rc.prompts.ask`` — no convenience coercion between.
"""

from __future__ import annotations

import sys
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

BOOTS = ["cold", "warm"]

# (case, default, steps, expected value repr, expected source)
# Each step is (pattern to wait for, keys to send).
CASES = [
    ("select", None, [("Select", "2\r")], "'us'", "user"),
    (
        "select",
        None,
        [
            ("Select", "9\r"),
            ("Enter a number", ""),
            ("Select", "3\r"),
            ("disabled", ""),
            ("Select", "1\r"),
        ],
        "'eu'",
        "user",
    ),
    ("neutral", None, [("Q-neutral", "n\r")], "False", "user"),
    ("neutral", "false", [("Q-neutral", "\r")], "False", "default"),
    ("destructive", None, [("type 'yes'", "y\r")], "False", "user"),
    ("destructive", None, [("type 'yes'", "yes\r")], "True", "user"),
    ("destructive", None, [("type 'yes'", "YES\r")], "True", "user"),
    ("destructive", None, [("type 'yes'", "y e s\r")], "True", "user"),
    ("multi", None, [("Select", "2,1\r")], "['eu', 'us']", "user"),
    ("ack", None, [("Press Enter", "\r")], "True", "user"),
    ("text", None, [("Q-text", "hello\r")], "'hello'", "user"),
]


def _spawn(root: Path, job: str, **probe: str) -> object:
    return pexpect.spawn(
        FUNC_ARGV[0],
        [*FUNC_ARGV[1:], job],
        cwd=str(root),
        env=env_for(root, **probe),
        timeout=30,
        dimensions=(40, 120),
    )


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_project(tmp_path_factory.mktemp("ac1"))


@pytest.mark.parametrize("boot", BOOTS)
@pytest.mark.parametrize(
    ("case", "default", "steps", "value", "source"),
    CASES,
    ids=[f"{c[0]}-{i}" for i, c in enumerate(CASES)],
)
def test_keystrokes_reach_the_job_as_typed_answers(
    project: Path,
    boot: str,
    case: str,
    default: str | None,
    steps: list[tuple[str, str]],
    value: str,
    source: str,
) -> None:
    set_boot(project, boot)
    probe = {"case": case}
    if default is not None:
        probe["default"] = default
    child = _spawn(project, "live_ask", **probe)
    for pattern, keys in steps:
        child.expect(pattern)
        if keys:
            child.send(keys)
    child.expect(pexpect.EOF)
    transcript = plain(child.before)
    assert result_of(transcript) == (value, source), transcript
    # The live zone rendered before the prompt and again after it.
    assert "phase=before" in transcript
    assert "phase=after" in transcript


@pytest.mark.parametrize("boot", BOOTS)
@pytest.mark.parametrize("key", ["\x04", "\x03"], ids=["ctrl-d", "ctrl-c"])
def test_end_of_input_and_interrupt_cancel_even_with_a_default(
    project: Path, boot: str, key: str
) -> None:
    set_boot(project, boot)
    child = _spawn(project, "live_ask", case="select", default="eu")
    child.expect("Select")
    child.send(key)
    child.expect(pexpect.EOF)
    assert result_of(plain(child.before)) == ("None", "cancelled")


@pytest.mark.parametrize("boot", BOOTS)
def test_an_elapsed_timeout_returns_the_default_labelled_timeout(
    project: Path, boot: str
) -> None:
    set_boot(project, boot)
    child = _spawn(project, "live_ask", case="select", default="us", timeout="0.5")
    child.expect(pexpect.EOF)
    assert result_of(plain(child.before)) == ("'us'", "timeout")


@pytest.mark.parametrize("boot", BOOTS)
def test_a_typed_secret_never_appears_in_the_transcript(
    project: Path, boot: str
) -> None:
    set_boot(project, boot)
    child = _spawn(project, "live_ask", case="secret")
    child.expect("Q-secret")
    child.send("s3cr3t-value\r")
    child.expect(pexpect.EOF)
    transcript = plain(child.before)
    assert "s3cr3t-value" not in transcript
    assert result_of(transcript) == ("<12 chars>", "user")
