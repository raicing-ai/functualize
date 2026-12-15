"""AC-6 and AC-14 with the legacy inline plugin installed and active.

The plugin's ``collect`` is replaced by a recorder (``SPY_WRAPPER``) that
answers ``from-plugin``, so each case can tell which collector answered.

- AC-6: on R1/R2 (live job, cold and warm) the run's stdout surface answers
  and the plugin is never called; on R4 (non-live, normal format) the plugin
  still answers — its eligibility is unchanged.
- AC-14: under ``--emit-format json`` the plugin, which cannot show that it
  presents on stderr, is never called: (a) stdout redirected to a file and
  (b) stdout on its own terminal hold only the document; (d) the question is on
  stderr; (e) with stdin or stderr off a terminal nothing is asked; (f) wire
  doors in a terminal process never prompt; (g) a secret answered on stderr is
  never echoed and the terminal attributes are restored.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from tests.e2e._prompt_e2e import (
    make_project,
    result_of,
    run_on_terminal,
    set_boot,
    spy_command,
)

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX pty"),
]

LIVE = [("live_ask", "cold"), ("live_ask", "warm")]
EMIT = [
    ("emit_ask", "cold"),
    ("emit_ask", "warm"),
    ("emit_plain", "cold"),
    ("emit_plain", "warm"),
]


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_project(tmp_path_factory.mktemp("ac6"), inline=True)


def _spied(
    project: Path, tmp_path: Path, args: list[str], **kw: object
) -> tuple[int, bytes, bytes, list[str]]:
    spy = tmp_path / "spy.txt"
    code, out, terminal = run_on_terminal(
        project,
        args,
        command=spy_command(),
        extra_env={"SPY_FILE": str(spy)},
        **kw,  # type: ignore[arg-type]
    )
    calls = spy.read_text().splitlines() if spy.exists() else []
    return code, out, terminal, calls


# ── AC-6 ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("job", "boot"), LIVE)
def test_the_plugin_cannot_pre_empt_the_runs_stdout_surface(
    project: Path, tmp_path: Path, job: str, boot: str
) -> None:
    set_boot(project, boot)
    code, out, terminal, calls = _spied(
        project,
        tmp_path,
        [job],
        answer=b"2\n",
        wait_for=b"Select (number)",
        stdout_tty=True,
        case="select",
    )
    assert code == 0, (out + terminal).decode(errors="replace")
    assert calls == []
    assert result_of(out.decode(errors="replace")) == ("'us'", "user")


@pytest.mark.parametrize("boot", ["cold", "warm"])
def test_a_non_live_normal_format_run_is_still_answered_by_the_plugin(
    project: Path, tmp_path: Path, boot: str
) -> None:
    set_boot(project, boot)
    code, out, terminal, calls = _spied(
        project,
        tmp_path,
        ["plain_ask"],
        answer=b"",
        wait_for=b"never shown",
        stdout_tty=True,
        case="select",
    )
    assert code == 0, (out + terminal).decode(errors="replace")
    assert calls == ["Q-select?"]
    assert result_of(out.decode(errors="replace")) == ("'from-plugin'", "user")


# ── AC-14 ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("job", "boot"), EMIT)
@pytest.mark.parametrize("stdout", ["file", "terminal"])
def test_machine_format_excludes_the_plugin_and_keeps_stdout_pure(
    project: Path, tmp_path: Path, job: str, boot: str, stdout: str
) -> None:
    """AC-14 (a), (b), (d)."""
    set_boot(project, boot)
    code, out, terminal, calls = _spied(
        project,
        tmp_path,
        ["--emit-format", "json", job],
        answer=b"2\n",
        wait_for=b"Select (number)",
        stdout_to=tmp_path / "out.json" if stdout == "file" else None,
        stdout_tty=stdout == "terminal",
        case="select",
    )
    assert code == 0, (out + terminal).decode(errors="replace")
    assert calls == []
    document = out.decode().replace("\r\n", "\n")
    assert json.loads(document) == {"value": "us", "source": "user"}
    assert "Q-select" not in document
    assert b"Q-select?" in terminal


@pytest.mark.parametrize(("job", "boot"), EMIT)
@pytest.mark.parametrize("missing", ["stdin", "stderr"])
def test_no_eligible_collector_resolves_without_reading(
    project: Path, tmp_path: Path, job: str, boot: str, missing: str
) -> None:
    """AC-14 (e)."""
    set_boot(project, boot)
    code, out, terminal, calls = _spied(
        project,
        tmp_path,
        ["--emit-format", "json", job],
        answer=b"2\n",
        wait_for=b"Select",
        stdin_tty=missing != "stdin",
        stderr_tty=missing != "stderr",
        case="select",
        default="eu",
    )
    assert code == 0, (out + terminal).decode(errors="replace")
    assert calls == []
    assert json.loads(out.decode()) == {"value": "eu", "source": "default"}


@pytest.mark.parametrize(
    ("job", "boot"), [("emit_ask", "cold"), ("emit_plain", "warm")]
)
def test_a_secret_on_stderr_is_never_echoed_and_the_terminal_is_restored(
    project: Path, tmp_path: Path, job: str, boot: str
) -> None:
    """AC-14 (g)."""
    set_boot(project, boot)
    code, out, terminal, calls = _spied(
        project,
        tmp_path,
        ["--emit-format", "json", job],
        answer=b"hunter2-secret\n",
        wait_for=b"Q-secret?",
        case="secret",
    )
    assert code == 0, (out + terminal).decode(errors="replace")
    assert calls == []
    assert b"hunter2-secret" not in terminal
    assert json.loads(out.decode()) == {"value": "hunter2-secret", "source": "user"}


# ── AC-14 (f): wire doors never prompt, even in a terminal process ──────────


@pytest.mark.parametrize("door", ["http", "mcp.tool"])
def test_wire_doors_never_prompt_with_the_plugin_registered(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, door: str
) -> None:
    from functualize_inline.plugin import InlinePlugin

    from functualize._app.state import AppState
    from functualize._types.interactivity import PromptRequest, PromptResponse
    from functualize._types.run_request import RunRequest
    from functualize.app.core import FunctualizeApp
    from functualize.job import RunContext  # noqa: TC001 - DI

    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    calls: list[str] = []
    monkeypatch.setattr(
        InlinePlugin, "collect", lambda self, r: calls.append(r.question) or None
    )
    master, slave = os.openpty()
    reader = os.fdopen(os.dup(slave), "r")
    writer = os.fdopen(os.dup(slave), "w")
    try:
        monkeypatch.setattr(sys, "stdin", reader)
        monkeypatch.setattr(sys, "stdout", writer)
        app = FunctualizeApp(name="wire")
        InlinePlugin()(app)

        def ask(rc: RunContext) -> object:
            return rc.prompts.ask(PromptRequest("Q?", default="d"))

        app.register_dynamic_job("ask", ask)
        result = app._execution_engine.run(RunRequest(job_name="ask", surface=door))
    finally:
        reader.close()
        writer.close()
        os.close(master)
        os.close(slave)
        AppState.reset()
    assert result.return_value == PromptResponse("d", "default")
    assert calls == []
