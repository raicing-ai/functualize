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
from functualize.job import PromptIfMissing, RunStatus
from functualize.types import RunRequest
from functualize.workflow import (
    END,
    ConditionalEdge,
    Edge,
    FromStep,
    Gate,
    Step,
    workflow,
)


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


class _RecordingCollector:
    def __init__(self, value: str = "secret-val") -> None:
        self._value = value
        self.requests: list[PromptRequest] = []

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.requests.append(request)
        return PromptResponse(value=self._value, source="prompt")


class TestStagedReachedChildWorkflowPreparation:
    """Task 6.2 (D30 / A9): internal run_prepared seam prepares reached work once."""

    def test_entry_refusal_stops_before_graph_and_only_reached_step_prepares_and_prompts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        project = tmp_path / "project"
        (project / ".functualize").mkdir(parents=True)
        monkeypatch.chdir(project)
        AppState.reset()

        executed: list[str] = []
        prepared_jobs: list[str] = []
        app = FunctualizeApp(name="staged-62")

        def pick() -> str:
            executed.append("pick")
            return "go"

        def take(tok: Annotated[str, PromptIfMissing()]) -> str:
            executed.append(f"take:{tok}")
            return f"took:{tok}"

        def skipped(secret: Annotated[str, PromptIfMissing()]) -> str:
            executed.append(f"skipped:{secret}")
            return "nope"

        @workflow(
            steps=[Step("pick"), Step("take"), Step("skipped")],
            edges=[
                ConditionalEdge(
                    source="pick",
                    condition=lambda val: "take" if val == "go" else "skipped",
                    targets={"take": "take", "skipped": "skipped"},
                ),
                Edge("take", END),
                Edge("skipped", END),
            ],
        )
        def release(
            entry: str,
            outcome: Annotated[str, FromStep("take")],
        ) -> str:
            executed.append(f"epilogue:{entry}:{outcome}")
            return f"{entry}:{outcome}"

        app.register_dynamic_job("pick", pick)
        app.register_dynamic_job("take", take)
        app.register_dynamic_job("skipped", skipped)
        app.register_dynamic_job("release", release)

        orig_prepare = app.execution_engine.prepare_request

        def _spy_prepare(req: RunRequest, **kwargs):
            prepared_jobs.append(req.job_name)
            return orig_prepare(req, **kwargs)

        monkeypatch.setattr(app.execution_engine, "prepare_request", _spy_prepare)
        collector = _RecordingCollector("granted-secret")
        try:
            # Missing entry-independent `entry` refuses BEFORE graph walks (0 steps run)
            missing_res = app.execution_engine.run_prepared(
                RunRequest(
                    job_name="release",
                    surface="app.execute",
                    workflow_scope_id="w62-miss",
                    input_collector=collector,
                )
            )
            assert missing_res.status is RunStatus.INVALID
            assert executed == []
            assert collector.requests == []
            assert prepared_jobs == ["release"]

            prepared_jobs.clear()
            ok_res = app.execution_engine.run_prepared(
                RunRequest(
                    job_name="release",
                    surface="app.execute",
                    kwargs={"entry": "v1"},
                    workflow_scope_id="w62-ok",
                    input_collector=collector,
                )
            )
            assert ok_res.status is RunStatus.SUCCESS
            assert ok_res.return_value == "v1:took:granted-secret"
            assert prepared_jobs == ["release", "pick", "take"]
            assert len(collector.requests) == 1
            assert "tok" in collector.requests[0].question
            assert executed == [
                "pick",
                "take:granted-secret",
                "epilogue:v1:took:granted-secret",
            ]
        finally:
            AppState.reset()

    def test_gate_resume_and_completed_replay_never_reprepare_or_reprompt(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Approval(BaseModel):
            approved: bool = True

        project = tmp_path / "project"
        (project / ".functualize").mkdir(parents=True)
        monkeypatch.chdir(project)
        AppState.reset()

        executed: list[str] = []
        prepared_jobs: list[str] = []
        app = FunctualizeApp(name="staged-replay")

        def collect_step(api_key: Annotated[str, PromptIfMissing()]) -> str:
            executed.append("collect_step")
            return f"k={api_key}"

        def finish() -> str:
            executed.append("finish")
            return "finished"

        @workflow(
            steps=[
                Step("collect_step"),
                Gate(name="approve", awaits=_Approval),
                Step("finish"),
            ],
            edges=[
                Edge("collect_step", "approve"),
                Edge("approve", "finish"),
                Edge("finish", END),
            ],
        )
        def pipeline(entry: str) -> str:
            executed.append(f"epilogue:{entry}")
            return f"{entry}:done"

        app.register_dynamic_job("collect_step", collect_step)
        app.register_dynamic_job("finish", finish)
        app.register_dynamic_job("pipeline", pipeline)

        orig_prepare = app.execution_engine.prepare_request

        def _spy_prepare(req: RunRequest, **kwargs):
            prepared_jobs.append(req.job_name)
            return orig_prepare(req, **kwargs)

        monkeypatch.setattr(app.execution_engine, "prepare_request", _spy_prepare)
        collector = _RecordingCollector("tok-123")
        try:
            blocked = app.execution_engine.run_prepared(
                RunRequest(
                    job_name="pipeline",
                    surface="app.execute",
                    kwargs={"entry": "r1"},
                    workflow_scope_id="w62-gate",
                    input_collector=collector,
                )
            )
            assert blocked.status is RunStatus.BLOCKED
            assert prepared_jobs == ["pipeline", "collect-step"]
            assert len(collector.requests) == 1
            assert "api_key" in collector.requests[0].question
            assert executed == ["collect_step"]

            from functualize.app.utils import answer_gate

            answer_gate(
                app,
                ScopeStore.for_project(project),
                "w62-gate",
                "approve",
                {"approved": True},
            )
            prepared_jobs.clear()

            resumed = app.execution_engine.run_prepared(
                RunRequest(
                    job_name="pipeline",
                    surface="app.execute",
                    kwargs={"entry": "r1"},
                    workflow_scope_id="w62-gate",
                    input_collector=collector,
                )
            )
            assert resumed.status is RunStatus.SUCCESS
            assert resumed.return_value == "r1:done"
            # Completed `collect-step` is never re-prepared or re-prompted
            assert "collect-step" not in prepared_jobs
            assert len(collector.requests) == 1
            assert executed == ["collect_step", "finish", "epilogue:r1"]

            # Replaying an already-completed workflow scope performs ZERO preparation/prompts
            prepared_jobs.clear()
            replayed = app.execution_engine.run_prepared(
                RunRequest(
                    job_name="pipeline",
                    surface="app.execute",
                    kwargs={"entry": "r1"},
                    workflow_scope_id="w62-gate",
                    input_collector=collector,
                )
            )
            assert replayed.status is RunStatus.SUCCESS
            assert replayed.return_value == "r1:done"
            assert prepared_jobs == []
            assert len(collector.requests) == 1
            assert executed == ["collect_step", "finish", "epilogue:r1"]
        finally:
            AppState.reset()

    def test_epilogue_missing_branch_from_step_refuses_after_walk_without_running_body(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        project = tmp_path / "project"
        (project / ".functualize").mkdir(parents=True)
        monkeypatch.chdir(project)
        AppState.reset()

        executed: list[str] = []
        app = FunctualizeApp(name="staged-epilogue")

        def pick() -> str:
            return "left"

        def left() -> str:
            executed.append("left")
            return "L"

        def right() -> str:
            executed.append("right")
            return "R"

        @workflow(
            steps=[Step("pick"), Step("left"), Step("right")],
            edges=[
                ConditionalEdge(
                    source="pick",
                    condition=lambda v: "left" if v == "left" else "right",
                    targets={"left": "left", "right": "right"},
                ),
                Edge("left", END),
                Edge("right", END),
            ],
        )
        def combine(right_val: Annotated[str, FromStep("right")]) -> str:
            executed.append("epilogue")
            return right_val

        app.register_dynamic_job("pick", pick)
        app.register_dynamic_job("left", left)
        app.register_dynamic_job("right", right)
        app.register_dynamic_job("combine", combine)
        try:
            res = app.execution_engine.run_prepared(
                RunRequest(
                    job_name="combine",
                    surface="app.execute",
                    workflow_scope_id="w62-branch",
                )
            )
            assert res.status is RunStatus.FAILURE
            assert executed == ["left"]
        finally:
            AppState.reset()
