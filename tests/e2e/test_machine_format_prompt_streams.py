"""AC-4: under ``--emit-format json|ndjson`` prompts live on stderr, the
document alone on stdout — cold and warm, live and non-live, piped or file.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.e2e._prompt_e2e import make_project, run_on_terminal, set_boot

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX pty"),
]

ROUTES = [
    ("emit_ask", "cold"),
    ("emit_ask", "warm"),
    ("emit_plain", "cold"),
    ("emit_plain", "warm"),
]
BOX = "─│╭╮╰╯┌┐└┘"


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_project(tmp_path_factory.mktemp("ac4"))


def _documents(stdout: bytes, fmt: str) -> list[object]:
    text = stdout.decode()
    if fmt == "json":
        return [json.loads(text)]
    return [json.loads(line) for line in text.splitlines() if line.strip()]


@pytest.mark.parametrize(("job", "boot"), ROUTES)
@pytest.mark.parametrize("fmt", ["json", "ndjson"])
@pytest.mark.parametrize("redirect", ["pipe", "file"])
def test_the_prompt_is_on_stderr_and_stdout_is_only_the_document(
    project: Path, tmp_path: Path, job: str, boot: str, fmt: str, redirect: str
) -> None:
    set_boot(project, boot)
    # A non-live job at a terminal is answered by core's inline prompt, which
    # presents on stderr; TERM=dumb selects its plain presentation, the one this
    # matrix types into. The widget under json is the routing suite's.
    code, stdout, terminal = run_on_terminal(
        project,
        ["--emit-format", fmt, job],
        answer=b"2\n",
        wait_for=b"Select (number)",
        stdout_to=tmp_path / "out.json" if redirect == "file" else None,
        extra_env={"TERM": "dumb"} if job == "emit_plain" else None,
        case="select",
    )
    assert code == 0, terminal.decode(errors="replace")
    assert _documents(stdout, fmt) == [{"value": "us", "source": "user"}]
    text = stdout.decode()
    assert "Q-select" not in text
    assert "\x1b" not in text
    assert not any(ch in text for ch in BOX)
    assert b"Q-select?" in terminal


@pytest.mark.parametrize(("job", "boot"), ROUTES)
@pytest.mark.parametrize("missing", ["stdin", "stderr"])
def test_without_the_runs_pair_nothing_is_asked(
    project: Path, job: str, boot: str, missing: str
) -> None:
    set_boot(project, boot)
    code, stdout, terminal = run_on_terminal(
        project,
        ["--emit-format", "json", job],
        answer=b"2\n",
        wait_for=b"Select",
        stdin_tty=missing != "stdin",
        stderr_tty=missing != "stderr",
        case="select",
        default="eu",
    )
    assert code == 0, terminal.decode(errors="replace")
    assert _documents(stdout, "json") == [{"value": "eu", "source": "default"}]
    assert b"Q-select?" not in terminal
