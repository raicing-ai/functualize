"""AC-2: off a terminal nothing reads stdin, nothing waits, nothing echoes.

Routes R1 (cold, live job), R2 (warm, live job) and R4 (non-live job, the
stdin fallback) with stdin and stdout piped and no controlling terminal. A
required prompt exits 2 with the shared refusal; a defaulted prompt returns
its default labelled ``default``; the piped bytes are left unread.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.e2e._prompt_e2e import make_project, result_of, run_detached, set_boot

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX sessions"),
]

PIPE = b"PIPE-SENTINEL-ac2\n"
ROUTES = [
    ("live_ask", "cold"),
    ("live_ask", "warm"),
    ("plain_ask", "cold"),
    ("plain_ask", "warm"),
]


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_project(tmp_path_factory.mktemp("ac2"))


@pytest.mark.parametrize(("job", "boot"), ROUTES)
@pytest.mark.parametrize("case", ["select", "neutral", "text", "secret", "ack"])
def test_a_required_prompt_is_refused_without_reading(
    project: Path, job: str, boot: str, case: str
) -> None:
    set_boot(project, boot)
    code, out, err = run_detached(
        project, [job], stdin_bytes=PIPE, case=case, read_pipe="1"
    )
    text = out + err
    # Exit 1: an explicit in-job prompt refused off a terminal fails the job,
    # as at the base (`test_required_prompt_refuses_without_reading`). The
    # exit-2 refusal (P12) is the missing-config path's, which is unchanged.
    assert code == 1, text
    assert "InputNotAvailable" in text, text
    job_name = job.replace("_", "-")
    assert f"Job '{job_name}' cannot ask 'Q-{case}?'" in text, text
    assert "no terminal owner" in text, text
    assert f"PIPE:{PIPE!r}" in out, text
    assert "RESULT:" not in text


@pytest.mark.parametrize(("job", "boot"), ROUTES)
@pytest.mark.parametrize(
    ("case", "default", "value"),
    [("select", "us", "'us'"), ("neutral", "false", "False"), ("text", "d", "'d'")],
)
def test_a_defaulted_prompt_returns_its_default_without_reading(
    project: Path, job: str, boot: str, case: str, default: str, value: str
) -> None:
    set_boot(project, boot)
    code, out, err = run_detached(
        project, [job], stdin_bytes=PIPE, case=case, default=default, read_pipe="1"
    )
    assert code == 0, out + err
    assert result_of(out) == (value, "default")
    assert f"PIPE:{PIPE!r}" in out
    assert f"Q-{case}?" not in out  # nothing was drawn or echoed
