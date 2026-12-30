"""What the engine does when a host stops a run."""

from __future__ import annotations

import contextlib
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from tests._support.engine_run import register

from functualize._app.state import AppState
from functualize._engine.executor import JobExecutionEngine
from functualize._engine.middleware import ExecutionMiddlewareChain
from functualize._events.bus import EventBus
from functualize._events.hooks import HookEvent, HookRegistry
from functualize._primitives.di import DIRegistry
from functualize._primitives.document_store import DocumentRuntimeStore
from functualize._primitives.run_control import RunControl
from functualize._primitives.run_store import RunStore
from functualize._primitives.scope_store import ScopeStore
from functualize._types.enums import RunStatus
from functualize._types.exit_codes import exit_code_for_status
from functualize._types.run_request import RunRequest, nested_request
from functualize.job import Deps, Exec, Invoke, Log, Retry, State, job
from functualize.types import RunStopped


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(root)
    AppState.reset()
    yield root
    AppState.reset()


@pytest.fixture
def hooks() -> HookRegistry:
    return HookRegistry()


@pytest.fixture
def substrate(project: Path) -> Any:
    return ScopeStore.for_project(project).substrate


@pytest.fixture
def engine(project: Path, substrate: Any, hooks: HookRegistry) -> JobExecutionEngine:
    return JobExecutionEngine(
        di_registry=DIRegistry(),
        event_bus=EventBus(),
        hook_registry=hooks,
        middleware_chain=ExecutionMiddlewareChain(),
        fresh_root=project,
        runtime_store=DocumentRuntimeStore(substrate),
        substrate=substrate,
    )


@pytest.fixture
def control() -> RunControl:
    return RunControl()


@pytest.fixture
def run(engine: JobExecutionEngine, control: RunControl):
    def go(body: Any, **registered: Any) -> Any:
        register(engine, "work", body, **registered)
        return engine.run(
            RunRequest(
                job_name="work",
                surface="tui.inline",
                control=control,
                tree=control.tree,
            )
        )

    return go


@pytest.fixture
def saved(substrate: Any):
    def statuses() -> dict[str, str]:
        return {r["job"]: r["status"] for r in RunStore(substrate).recent_runs()}

    return statuses


def spin(seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        pass


def stop_later(control: RunControl, after: float = 0.1, reason: Any = "cancelled"):
    threading.Timer(after, control.stop, [reason]).start()


class TestResults:
    def test_a_job_that_lets_it_through_is_cancelled(self, run, control, saved):
        cleaned = []

        def work() -> None:
            try:
                spin()
            finally:
                cleaned.append(1)

        stop_later(control)
        result = run(work)
        assert result.status is RunStatus.CANCELLED
        assert isinstance(result.exception, RunStopped)
        assert int(exit_code_for_status(result.status)) == 1
        assert saved() == {"work": "cancelled"}
        assert control.saved == "cancelled"
        assert control.run_id
        assert cleaned == [1]

    def test_a_job_that_catches_it_has_its_own_result(self, run, control, saved):
        def work() -> str:
            with contextlib.suppress(RunStopped):
                spin()
            return "done"

        stop_later(control)
        result = run(work)
        assert (result.status, result.return_value) == (RunStatus.SUCCESS, "done")
        assert saved() == {"work": "success"}

    def test_another_failure_after_it_is_a_failure(self, run, control, saved):
        def work() -> None:
            try:
                spin()
            except RunStopped:
                raise ValueError("cleanup broke") from None

        stop_later(control)
        assert isinstance(run(work).exception, ValueError)
        assert saved() == {"work": "failure"}

    @pytest.mark.parametrize("catches", [False, True])
    def test_a_missing_answer_is_never_a_success(self, run, control, saved, catches):
        def work() -> str:
            try:
                spin()
            except RunStopped as stopped:
                assert stopped.reason == "not_answered"
                if not catches:
                    raise
            return "done"

        stop_later(control, reason="not_answered")
        result = run(work)
        assert result.status is RunStatus.FAILURE
        assert isinstance(result.exception, RunStopped)
        assert saved() == {"work": "failure"}

    def test_a_job_that_ended_first_keeps_its_result(self, run, control, saved):
        assert run(lambda: "done").status is RunStatus.SUCCESS
        control.stop("cancelled")
        assert saved() == {"work": "success"}

    def test_the_hooks_of_a_failure_run(self, run, control, hooks):
        seen: list[str] = []
        for event in (
            HookEvent.AFTER_FAILURE,
            HookEvent.AFTER_SUCCESS,
            HookEvent.ON_TEARDOWN,
        ):
            hooks.register_global(event, lambda *_, e=event, **__: seen.append(str(e)))
        stop_later(control)
        run(spin)
        assert seen == [HookEvent.AFTER_FAILURE, HookEvent.ON_TEARDOWN]


class TestRetry:
    @pytest.mark.parametrize("ending", ["through", "another error"])
    def test_never_starts_it_again(self, run, control, ending):
        starts = []

        @job(exec=Exec(retry=Retry(attempts=3, backoff="constant")))
        def work() -> None:
            starts.append(1)
            try:
                spin()
            except RunStopped:
                if ending == "through":
                    raise
                raise ValueError from None

        stop_later(control)
        run(work)
        assert starts == [1]

    def test_works_as_before_without_a_stop(self, run):
        starts = []

        @job(exec=Exec(retry=Retry(attempts=3, backoff="constant")))
        def work() -> None:
            starts.append(1)
            raise ValueError

        run(work)
        assert starts == [1, 1, 1]


class TestInsideFunctualize:
    def test_a_job_that_only_writes_state_stops(self, run, control, saved, project):
        written = []

        def work(state: State) -> None:
            for n in range(10**9):
                state.set("n", n)
                written.append(n)

        stop_later(control, 0.3)
        started = time.monotonic()
        assert run(work).status is RunStatus.CANCELLED
        assert time.monotonic() - started < 3
        assert written
        assert saved() == {"work": "cancelled"}

    def test_a_job_that_only_logs_stops(self, run, control):
        def work(log: Log) -> None:
            while True:
                log.info("x")

        stop_later(control)
        assert run(work).status is RunStatus.CANCELLED

    def test_a_child_finishes_and_its_parent_stops(self, engine, run, control, saved):
        after = []
        register(engine, "child", lambda: spin(0.4))

        def work(invoke: Invoke) -> None:
            invoke("child")
            time.sleep(0.05)
            after.append(1)

        stop_later(control)
        run(work)
        assert saved() == {"child": "success", "work": "cancelled"}
        assert after in ([], [1])

    def test_a_stop_during_a_dependency_keeps_the_body_from_starting(
        self, engine, run, control
    ):
        started = []
        register(engine, "first", lambda: time.sleep(0.3))

        @job(deps=Deps("first"))
        def work() -> None:
            started.append(1)

        stop_later(control)
        assert run(work, dependencies=("first",)).status is RunStatus.CANCELLED
        assert started == []


class TestFrozen:
    def test_nothing_is_saved(self, run, control, saved):
        def work() -> None:
            control.tree.freeze()

        run(work)
        assert saved() == {"work": "running"}
        assert control.saved is None

    def test_nor_for_a_child(self, engine, run, control, saved):
        register(engine, "child", control.tree.freeze)

        def work(invoke: Invoke) -> None:
            invoke("child")

        run(work)
        assert saved() == {"child": "running", "work": "running"}


def test_a_child_gets_the_tree_but_not_the_control(control):
    request = RunRequest(
        job_name="a", surface="tui.inline", control=control, tree=control.tree
    )
    child = nested_request(request, job_name="b", surface="invoke")
    assert child.control is None
    assert child.tree is control.tree
