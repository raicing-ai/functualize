"""Wave-0 workflow preparation witnesses; legacy recovery tests remain binding."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import pytest
from pydantic import BaseModel

from functualize._app.state import AppState
from functualize._engine.effect_recovery import EffectRecovery
from functualize._engine.frontier import step_key
from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize.app import FunctualizeApp
from functualize.app.utils import ScopeStore
from functualize.job import RunStatus
from functualize.types import RunRequest
from functualize.workflow import END, Edge, FromStep, Step, workflow


class NeedsToken(BaseModel):
    token: str


class PrematureAttemptError(Exception):
    """The unfixed walker records an effecting attempt before input refusal."""


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name, suffix in (
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_DATA_HOME", ".local/share"),
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_STATE_HOME", ".local/state"),
    ):
        monkeypatch.setenv(name, str(home / suffix))
    monkeypatch.setattr(Path, "home", lambda: home)


@pytest.fixture
def attempt_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    original = EffectRecovery.begin

    def recorded_begin(self: EffectRecovery, name: str, previous) -> None:
        calls.append(name)
        original(self, name, previous)

    monkeypatch.setattr(EffectRecovery, "begin", recorded_begin)
    return calls


def assert_no_attempt(calls: list[str], step: dict | None) -> None:
    if calls:
        assert step is not None, (calls, step)
        assert step["attempt"] == len(calls), (calls, step)
        raise PrematureAttemptError(f"begin called {len(calls)} time(s); record={step}")
    assert step is None or step["attempt"] == 0, step


@pytest.mark.xfail(
    strict=True,
    raises=PrematureAttemptError,
    reason="unfixed effect path begins before bind",
)
def test_missing_effecting_step_does_not_execute_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attempt_calls: list[str]
) -> None:
    """Check the concrete pre-attempt guard, independent of recovery prompts."""
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(project)
    AppState.reset()
    calls: list[str] = []
    app = FunctualizeApp(name="wave-zero")

    def charge(token: str) -> str:
        calls.append(token)
        return "receipt"

    @workflow(steps=[Step("charge", effecting=True)], edges=[Edge("charge", END)])
    def release() -> str:
        return "done"

    app.register_dynamic_job("charge", charge)
    app.register_dynamic_job("release", release)
    try:
        result = app.execute(
            RunRequest(
                job_name="release", surface="app.execute", workflow_scope_id="w0"
            )
        )
        step = ScopeStore.for_project(project).get_step("w0", step_key("charge", ""))
        assert result.status in {RunStatus.FAILURE, RunStatus.INVALID}
        assert calls == []
        assert_no_attempt(attempt_calls, step)
    finally:
        AppState.reset()


@pytest.mark.xfail(
    strict=True,
    raises=PrematureAttemptError,
    reason="unfixed effect path begins before bind",
)
def test_cancelled_collection_never_starts_effecting_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attempt_calls: list[str]
) -> None:
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(project)
    AppState.reset()
    calls: list[str] = []
    questions: list[PromptRequest] = []
    app = FunctualizeApp(name="wave-zero")

    def charge(config: NeedsToken) -> str:
        calls.append(config.token)
        return "receipt"

    @workflow(steps=[Step("charge", effecting=True)], edges=[Edge("charge", END)])
    def release() -> str:
        return "done"

    class Canceller:
        needs_terminal = False

        def collect(self, request: PromptRequest) -> PromptResponse:
            questions.append(request)
            return PromptResponse(value=None, source="cancelled")

    app.register_dynamic_job("charge", charge, config_class=NeedsToken)
    app.register_dynamic_job("release", release)
    app.extensions.register_surface(Canceller())
    try:
        result = app.execute(
            RunRequest(
                job_name="release", surface="app.execute", workflow_scope_id="cancel"
            )
        )
        step = ScopeStore.for_project(project).get_step(
            "cancel", step_key("charge", "")
        )
        assert questions
        assert result.status in {RunStatus.FAILURE, RunStatus.INVALID}
        assert calls == []
        assert_no_attempt(attempt_calls, step)
    finally:
        AppState.reset()


@pytest.mark.xfail(
    reason="unfixed graph does not reject unknown FromStep marker early", strict=True
)
def test_unknown_from_step_precursor_is_refused_before_any_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(project)
    AppState.reset()
    calls: list[str] = []
    app = FunctualizeApp(name="wave-zero")

    def action(value: Annotated[str, FromStep("absent")]) -> str:
        calls.append(value)
        return value

    @workflow(steps=[Step("action")], edges=[Edge("action", END)])
    def release() -> str:
        return "done"

    app.register_dynamic_job("action", action)
    app.register_dynamic_job("release", release)
    try:
        result = app.execute(
            RunRequest(
                job_name="release", surface="app.execute", workflow_scope_id="w0"
            )
        )
        step = ScopeStore.for_project(project).get_step("w0", step_key("action", ""))
        assert result.status is RunStatus.INVALID
        assert calls == []
        assert step is None
    finally:
        AppState.reset()
