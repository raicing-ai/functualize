"""An async function is refused, never recorded as a run that succeeded.

The kernel is synchronous: calling an `async def` function only creates a
coroutine. That used to read as a job that returned normally.
"""

from __future__ import annotations

import asyncio
import functools
import warnings
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import pytest

from functualize._primitives.async_functions import is_async_function
from functualize._types.enums import RunStatus
from functualize._types.errors import AsyncJobError
from functualize.app import FunctualizeApp, JobSources
from functualize.job import job
from functualize.plugin import HookEvent
from functualize.types import RunRequest
from functualize.workflow import END, Edge, Step, workflow


@pytest.fixture(autouse=True)
def _own_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Scopes and run records are stored per project directory."""
    monkeypatch.chdir(tmp_path)


def _run(app: FunctualizeApp, name: str) -> Any:
    return app.execute(RunRequest(job_name=name, surface="app.execute"))


def _assert_refused(result: Any, name: str) -> None:
    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, AsyncJobError)
    assert f"'{name}'" in str(result.exception)
    assert "asyncio.run(" in str(result.exception)


@pytest.fixture
def app() -> FunctualizeApp:
    return FunctualizeApp("async-refusal")


async def _coroutine() -> str:
    raise AssertionError("the body must not run")


async def _generator() -> AsyncGenerator[int]:
    raise AssertionError("the body must not run")
    yield 1


class _AsyncCallable:
    async def __call__(self) -> None: ...


@pytest.mark.parametrize("function", [_coroutine, _generator])
def test_an_async_job_fails_without_firing_its_start_hooks(
    app: FunctualizeApp, function: Callable[..., Any]
) -> None:
    fired: list[str] = []
    for event in (HookEvent.PRE_EXECUTE, HookEvent.BEFORE_JOB):
        app.hook_registry.register_global(event, lambda *_a, e=event: fired.append(e))
    app.hook_registry.register_global(
        HookEvent.AFTER_FAILURE, lambda _rc, exc: fired.append(type(exc).__name__)
    )
    app.register_dynamic_job("load", function)

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = _run(app, "load")

    _assert_refused(result, "load")
    assert fired == ["AsyncJobError"]


def test_a_forwarding_decorator_does_not_hide_an_async_job(
    app: FunctualizeApp, recwarn: pytest.WarningsRecorder
) -> None:
    @functools.wraps(_coroutine)
    def forwards() -> Any:
        return _coroutine()

    app.register_dynamic_job("load", forwards)

    _assert_refused(_run(app, "load"), "load")
    assert not [w for w in recwarn if "never awaited" in str(w.message)]


def test_a_wrapper_that_runs_the_coroutine_is_an_ordinary_job(
    app: FunctualizeApp,
) -> None:
    async def fetch() -> str:
        await asyncio.sleep(0)
        return "fetched"

    @functools.wraps(fetch)
    def runs() -> str:
        return asyncio.run(fetch())

    app.register_dynamic_job("load", runs)

    result = _run(app, "load")
    assert (result.status, result.return_value) == (RunStatus.SUCCESS, "fetched")


@pytest.mark.parametrize("by_name", [False, True])
def test_an_async_step_refuses_the_workflow_before_its_first_step(
    app: FunctualizeApp, by_name: bool
) -> None:
    ran: list[str] = []

    @job
    def first() -> None:
        ran.append("first")

    @job
    async def second() -> None:
        ran.append("second")

    @workflow(
        steps=[Step(first), Step("second" if by_name else second)],
        edges=[Edge("first", "second"), Edge("second", END)],
    )
    def pipeline() -> None:
        ran.append("body")

    app.register_dynamic_job("first", first)
    app.register_dynamic_job("second", second)
    app.register_dynamic_job("pipeline", pipeline)

    _assert_refused(_run(app, "pipeline"), "second")
    assert ran == []


def test_an_async_workflow_body_is_refused_before_the_walk(
    app: FunctualizeApp,
) -> None:
    ran: list[str] = []

    @job
    def first() -> None:
        ran.append("first")

    @workflow(steps=[Step(first)], edges=[Edge("first", END)])
    async def pipeline() -> None:
        ran.append("body")

    app.register_dynamic_job("first", first)
    app.register_dynamic_job("pipeline", pipeline)

    _assert_refused(_run(app, "pipeline"), "pipeline")
    assert ran == []


def test_an_async_helper_leaves_the_other_jobs_of_its_file_runnable(
    tmp_path: Path,
) -> None:
    """Twice, because the second boot reads the jobs from the discovery cache."""
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "fetching.py").write_text(
        "import asyncio\n\n"
        "async def fetch_all():\n    return 'fetched'\n\n"
        "def fetch():\n    return asyncio.run(fetch_all())\n"
    )

    for _boot in range(2):
        app = FunctualizeApp("mixed", job_sources=JobSources(directories=[str(jobs)]))
        assert _run(app, "fetch").return_value == "fetched"
        _assert_refused(_run(app, "fetch-all"), "fetch-all")


def test_async_callbacks_are_refused_where_they_are_registered(
    app: FunctualizeApp,
) -> None:
    async def callback(*_args: Any) -> None: ...

    async def middleware(_ctx: Any) -> AsyncGenerator[None]:
        yield

    registrations: list[Callable[[], Any]] = [
        lambda: app.hook_registry.register_global(HookEvent.BEFORE_JOB, callback),
        lambda: app.hook_registry.register_for_job(
            "load", HookEvent.AFTER_SUCCESS, callback
        ),
        lambda: app.hooks.on_ready(callback),
        lambda: app.hooks.on_event("job.execute.end")(callback),
        lambda: app.event_bus.subscribe("*", callback),
        lambda: app.hooks.register_run_middleware(middleware),  # type: ignore[arg-type]
        lambda: app.middleware.register("job.execute", middleware),  # type: ignore[arg-type]
    ]
    for register in registrations:
        with pytest.raises(TypeError, match="is an async function"):
            register()


def test_the_predicate_sees_through_partials_and_instances() -> None:
    assert is_async_function(functools.partial(_coroutine))
    assert is_async_function(_AsyncCallable())
    assert not is_async_function(lambda: None)
    assert not is_async_function(_AsyncCallable)


@pytest.mark.parametrize("hidden", [False, True])
def test_the_command_line_prints_the_reason_without_a_traceback(
    app: FunctualizeApp, capsys: pytest.CaptureFixture[str], hidden: bool
) -> None:
    from functualize.app.adapters.click_params import deliver_job_result

    app.register_dynamic_job("load", (lambda: _coroutine()) if hidden else _coroutine)

    with pytest.raises(SystemExit) as exit_info:
        deliver_job_result(_run(app, "load"), "load", app)

    assert exit_info.value.code == 1
    assert capsys.readouterr().err.startswith("Error: Job 'load' is an async function")
