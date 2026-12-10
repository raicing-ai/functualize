"""``TTY.run`` pushes and ``Live`` binds to the run's own lineage (T7.6, C11).

A job-owned app pushed by one run answers that run's prompts and hosts its
constructs; another run never sees it.
"""

from __future__ import annotations

import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from functualize._app.impl import pushed_surfaces
from functualize._app.state import AppState
from functualize._engine.capabilities.live import Live  # noqa: TC001 - DI
from functualize._engine.capabilities.tty import TTY  # noqa: TC001 - DI
from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize._types.run_request import RunRequest
from functualize.app.core import FunctualizeApp
from functualize.job import RunContext  # noqa: TC001 - resolved at runtime for DI


@pytest.fixture(autouse=True)
def _in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    yield
    AppState.reset()


class _JobApp:
    """A job-owned app: a headless surface that collects and hosts constructs."""

    needs_terminal = False

    def __init__(self, during: Any) -> None:
        self._during = during
        self.added: list[object] = []

    def handle_event(self, event: object) -> None:
        pass

    def collect(self, request: PromptRequest) -> PromptResponse:
        return PromptResponse("from-job-app", "user")

    def add(self, construct: object) -> None:
        self.added.append(construct)

    def panel(self, construct: object) -> None:
        self.added.append(construct)

    def run(self) -> Any:
        return self._during()


@pytest.fixture
def terminal_granted(monkeypatch: pytest.MonkeyPatch) -> None:
    """TTY admission's floor (stdin+stdout TTYs) stands in as granted."""
    from functualize._engine.capabilities import tty as tty_module

    monkeypatch.setattr(tty_module, "terminal_available", lambda: True)


@pytest.mark.usefixtures("terminal_granted")
def test_tty_run_pushes_bound_to_the_runs_lineage() -> None:
    app = FunctualizeApp(name="tty")
    seen: dict[str, Any] = {}

    def owner(tty: TTY, rc: RunContext) -> Any:
        def during() -> Any:
            seen["pushed"] = pushed_surfaces(app)[-1]
            seen["lineage"] = rc._parent_request.interaction.lineage
            return rc.prompts.ask(PromptRequest("Q?"))

        return tty.run(_JobApp(during))

    app.register_dynamic_job("owner", owner)
    result = app._execution_engine.run(RunRequest(job_name="owner", surface="func.job"))
    assert result.return_value == PromptResponse("from-job-app", "user")
    surface, lineage = seen["pushed"]
    assert lineage is seen["lineage"]
    assert pushed_surfaces(app) == []


@pytest.mark.usefixtures("terminal_granted")
def test_another_run_neither_asks_through_nor_draws_into_the_pushed_app() -> None:
    app = FunctualizeApp(name="tty")
    holding, released = threading.Event(), threading.Event()
    other: dict[str, Any] = {}

    def owner(tty: TTY) -> None:
        def during() -> None:
            holding.set()
            assert released.wait(10)

        tty.run(_JobApp(during))

    def bystander(live: Live, rc: RunContext) -> None:
        other["zone"] = live._zone
        other["answer"] = rc.prompts.ask(PromptRequest("Q?", default="d"))

    app.register_dynamic_job("owner", owner)
    app.register_dynamic_job("bystander", bystander)
    t = threading.Thread(
        target=lambda: app._execution_engine.run(
            RunRequest(job_name="owner", surface="func.job")
        )
    )
    t.start()
    try:
        assert holding.wait(10)
        app._execution_engine.run(RunRequest(job_name="bystander", surface="func.job"))
    finally:
        released.set()
        t.join(10)
    assert other["zone"] is None
    assert other["answer"] != PromptResponse("from-job-app", "user")


def test_live_binds_to_a_zone_pushed_for_the_same_run() -> None:
    from functualize.app.utils import with_interaction

    app = FunctualizeApp(name="live")
    zone = _JobApp(lambda: None)
    construct = object()

    def job(live: Live) -> None:
        live.add(construct)

    app.register_dynamic_job("job", job)
    mine = with_interaction(RunRequest(job_name="job", surface="func.job"))
    app.push_surface(zone, lineage=mine.interaction.lineage)
    try:
        app._execution_engine.run(RunRequest(job_name="job", surface="func.job"))
        assert zone.added == []  # another lineage
        app._execution_engine.run(mine)
        assert zone.added == [construct]
    finally:
        app.pop_surface(zone)
