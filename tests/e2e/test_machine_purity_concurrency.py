"""AC-15 (k): machine stdout stays pure with app-wide event fan-out (S3-B).

``func --emit-format json purity``: a live, prompting, event-producing json run
starts a concurrent ``auto`` ``app.execute`` run in the same process that
produces events (and, per the explicit restriction, never writes stdout
itself). The question is asked on stderr; stdout parses as only the document.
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


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_project(tmp_path_factory.mktemp("ac15k"))


@pytest.mark.parametrize("boot", ["cold", "warm"])
@pytest.mark.parametrize("redirect", ["pipe", "file"])
def test_stdout_is_only_the_document_while_another_run_produces_events(
    project: Path, tmp_path: Path, boot: str, redirect: str
) -> None:
    set_boot(project, boot)
    code, stdout, terminal = run_on_terminal(
        project,
        ["--emit-format", "json", "purity"],
        answer=b"2\n",
        wait_for=b"Select (number)",
        stdout_to=tmp_path / "out.json" if redirect == "file" else None,
        case="select",
    )
    assert code == 0, terminal.decode(errors="replace")
    assert json.loads(stdout.decode()) == {"value": "us", "source": "user"}
    assert b"Q-select?" in terminal
    assert b"chatter" not in stdout
