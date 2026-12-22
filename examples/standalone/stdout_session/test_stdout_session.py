"""Open the CLI's stdout surface for one run, from that run's own request.

An embedder that renders a ``live: Live`` job itself resolves the run's request
with ``with_interaction`` first, opens the surface from it, and hands the same
request to ``app.execute``. The request's output format picks the surface's
stream (stderr under ``json``, so stdout stays the document), and its grant binds
the surface to this run: another run never draws into it or answers through it.
"""

import sys

import pytest

from functualize.app import FunctualizeApp
from functualize.app.utils import with_interaction
from functualize.job import Live
from functualize.types import RunRequest

pytest.importorskip("rich")

from functualize.ui import stdout_live_session  # noqa: E402


class Progress:
    """A construct the job mounts in the live zone (any Rich renderable)."""

    def __init__(self) -> None:
        self.done = 0

    def __rich__(self) -> str:
        return f"done: {self.done}"


def report(live: Live) -> str:
    progress = Progress()
    handle = live.add(progress)
    progress.done = 3
    handle.update()
    return "reported"


@pytest.mark.parametrize(("fmt", "stream"), [("json", "stderr"), ("auto", "stdout")])
def test_the_surface_follows_the_runs_own_request(tmp_path, monkeypatch, fmt, stream):
    monkeypatch.chdir(tmp_path)
    app = FunctualizeApp("embedder")
    app.register_dynamic_job("report", report)

    request = with_interaction(
        RunRequest(job_name="report", surface="app.execute", output_format=fmt)
    )
    with stdout_live_session(app, request=request) as surface:
        assert surface.prompt_output is getattr(sys, stream)
        result = app.execute(request)

    assert result.return_value == "reported"
