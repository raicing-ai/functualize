"""``rc.tag``: a job adds tags to its own run, by every way it can reach the run."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize._engine.recording.live_tags import LiveTags
from functualize._events import HookDecision
from functualize._primitives.run_store import RunStore
from functualize._types.enums import RunStatus
from functualize._types.run_request import RunRequest
from functualize.job import Exec, Fingerprint, Retry, RunContext, job
from functualize.types import JobResult, RunTagError
from functualize.workflow import END, Edge, Step, workflow


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(root)
    AppState.reset()
    yield root
    AppState.reset()


def _app(**jobs: Callable[..., Any]) -> FunctualizeApp:
    app = FunctualizeApp("tagging")
    for name, function in jobs.items():
        app.register_dynamic_job(name, function)
    return app


def _run(app: FunctualizeApp, name: str, **request: Any) -> JobResult:
    return app.execute(RunRequest(job_name=name, surface="app.execute", **request))


def _records(app: FunctualizeApp, name: str) -> list[dict[str, Any]]:
    store = RunStore(app.execution_engine._state_store().substrate)
    found = (store.get_run(run_id) for run_id in store.run_ids())
    return [record for record in found if record and record["job"] == name]


def _live(app: FunctualizeApp, name: str) -> list[str]:
    (record,) = _records(app, name)
    return [
        tag["name"] if tag["value"] is None else f"{tag['name']}={tag['value']}"
        for tag in record["tags"]
        if tag["from"] == "live"
    ]


def test_a_tag_is_in_the_log_while_the_job_still_runs() -> None:
    seen: list[list[str]] = []

    def check(rc: RunContext) -> None:
        rc.tag("quality=suspect", "degraded")
        seen.append(_live(app, "check"))

    app = _app(check=check)
    result = _run(app, "check")

    assert result.status is RunStatus.SUCCESS, result.exception
    assert seen == [["quality=suspect", "degraded"]]
    assert _live(app, "check") == seen[0]


def test_an_uncaught_refusal_fails_the_job_and_keeps_the_earlier_tags() -> None:
    def check(rc: RunContext) -> None:
        rc.tag("quality=suspect")
        rc.tag("quality=good")

    app = _app(check=check)
    result = _run(app, "check")

    assert result.status is RunStatus.FAILURE
    assert isinstance(result.exception, RunTagError)
    assert _live(app, "check") == ["quality=suspect"]


def test_other_origins_never_cause_an_error_or_show_their_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    messages: list[str] = []

    @job(tags=["quality=good"])
    def check(rc: RunContext) -> None:
        rc.tag("env=x", "quality=suspect")
        try:
            rc.tag("env=y")
        except RunTagError as error:
            messages.append(str(error))

    app = _app(check=check)
    result = _run(app, "check", run_tags={"env": "prod"})

    assert result.status is RunStatus.SUCCESS, result.exception
    (record,) = _records(app, "check")
    assert [(t["name"], t["value"], t["from"]) for t in record["tags"]] == [
        ("quality", "good", "job"),
        ("env", "prod", "start"),
        ("env", "x", "live"),
        ("quality", "suspect", "live"),
    ]
    assert record["run_tags"] == {"env": "prod"}
    assert "prod" not in messages[0] + caplog.text


def test_a_derived_context_marks_the_same_run() -> None:
    def check(rc: RunContext) -> None:
        rc.tag("a")
        rc._derive().tag("b")

    app = _app(check=check)
    assert _run(app, "check").status is RunStatus.SUCCESS
    assert _live(app, "check") == ["a", "b"]


def test_hooks_and_middleware_mark_the_run_of_a_job_without_a_context() -> None:
    def plain() -> None: ...

    app = _app(plain=plain)

    @app.hooks.before_job
    def before(rc: RunContext) -> None:
        rc.tag("by=hook")

    @app.hooks.run_middleware
    def around(rc: RunContext) -> Iterator[None]:
        rc.tag("before")
        yield
        rc.tag("after")

    @app.hooks.on_job_teardown
    def teardown(rc: RunContext) -> None:
        rc.tag("teardown")

    result = _run(app, "plain")
    assert result.status is RunStatus.SUCCESS, result.exception
    assert sorted(_live(app, "plain")) == ["after", "before", "by=hook", "teardown"]


@pytest.mark.parametrize("blocked", [False, True])
def test_a_pre_execute_hook_marks_the_run_also_when_it_blocks_it(
    blocked: bool,
) -> None:
    def plain() -> None: ...

    app = _app(plain=plain)

    @app.hooks.pre_execute
    def gate(context: Any, kwargs: dict[str, Any]) -> HookDecision:
        context.tag("by=gate")
        return HookDecision.BLOCK("no") if blocked else HookDecision.PROCEED()

    @app.hooks.on_job_teardown
    def teardown(context: Any) -> None:
        context.tag("teardown")

    result = _run(app, "plain")
    assert result.status is (RunStatus.FAILURE if blocked else RunStatus.SUCCESS)
    assert _live(app, "plain") == ["by=gate", "teardown"]


def test_a_tag_of_a_failed_attempt_stays_and_can_be_added_again() -> None:
    attempts: list[int] = []

    @job(exec=Exec(retry=Retry(attempts=2, backoff="constant")))
    def flaky(rc: RunContext) -> None:
        attempts.append(1)
        rc.tag("source=backup", f"attempt.{len(attempts)}")
        if len(attempts) == 1:
            raise RuntimeError("first")

    app = _app(flaky=flaky)
    result = _run(app, "flaky")

    assert result.status is RunStatus.SUCCESS, result.exception
    assert _live(app, "flaky") == ["source=backup", "attempt.1", "attempt.2"]


def test_a_skipped_run_has_no_live_tags_and_the_cache_does_not_notice(
    project: Path,
) -> None:
    (project / "data.txt").write_text("input\n")

    @job(cache=Fingerprint(sources=["data.txt"]))
    def build(rc: RunContext) -> str:
        rc.tag("built")
        return "built"

    app = _app(build=build)
    first, second = _run(app, "build"), _run(app, "build")

    assert (first.status, second.status) == (RunStatus.SUCCESS, RunStatus.SKIPPED)
    assert first.return_value == "built"
    by_run = [
        [t["name"] for t in r["tags"] if t["from"] == "live"]
        for r in _records(app, "build")
    ]
    assert by_run == [["built"], []]
    assert len({r["args_hash"] for r in _records(app, "build")}) == 1


def test_a_step_marks_the_step_and_the_body_marks_the_workflow() -> None:
    def one(rc: RunContext) -> None:
        rc.tag("in=step", children=True)

    def two() -> None: ...

    @workflow(
        steps=[Step("one"), Step("two")],
        edges=[Edge(source="one", target="two"), Edge(source="two", target=END)],
    )
    def flow(rc: RunContext) -> None:
        rc.tag("in=body")

    app = _app(one=one, two=two, flow=flow)
    result = _run(app, "flow")

    assert result.status is RunStatus.SUCCESS, result.exception
    assert _live(app, "one") == ["in=step"]
    assert _live(app, "flow") == ["in=body"]
    (after,) = _records(app, "two")
    assert after["tags"] == [], "a step does not tag the steps after it"


def test_a_run_that_ends_by_raising_keeps_its_tags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The record is closed on another path when the lifecycle itself raises."""
    contexts: list[RunContext] = []
    save = RunStore.set_live_tags

    def broken(*args: Any) -> bool:
        raise OSError("disk full")

    def check(rc: RunContext) -> None:
        contexts.append(rc)
        monkeypatch.setattr(RunStore, "set_live_tags", broken)
        rc.tag("a")
        monkeypatch.setattr(RunStore, "set_live_tags", save)

    app = _app(check=check)
    engine = app.execution_engine
    lifecycle = engine._execute_lifecycle

    def raising(*args: Any, **kwargs: Any) -> None:
        lifecycle(*args, **kwargs)
        raise SystemError("after the body")

    monkeypatch.setattr(engine, "_execute_lifecycle", raising)
    with pytest.raises(SystemError):
        _run(app, "check")

    assert _live(app, "check") == ["a"]
    with pytest.raises(RunTagError, match="this run has ended"):
        contexts[0].tag("late")


def test_a_thread_that_outlives_the_run_cannot_tag_it() -> None:
    ended, errors = threading.Event(), []
    threads: list[threading.Thread] = []

    def check(rc: RunContext) -> None:
        def late() -> None:
            ended.wait(10)
            try:
                rc.tag("late")
            except RunTagError as error:
                errors.append(str(error))

        threads.append(threading.Thread(target=late))
        threads[0].start()

    app = _app(check=check)
    _run(app, "check")
    ended.set()
    threads[0].join(10)

    assert errors == ["this run has ended; a tag cannot be added any more"]
    assert _live(app, "check") == []


def test_a_log_that_recovers_gets_the_tag_at_the_end(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    save = RunStore.set_live_tags

    def broken(*args: Any) -> bool:
        raise OSError("disk full")

    def check(rc: RunContext) -> str:
        monkeypatch.setattr(RunStore, "set_live_tags", broken)
        rc.tag("a")
        rc.tag("b")
        monkeypatch.setattr(RunStore, "set_live_tags", save)
        return "done"

    app = _app(check=check)
    with caplog.at_level(logging.WARNING, logger="functualize.job.check"):
        result = _run(app, "check")

    assert (result.status, result.return_value) == (RunStatus.SUCCESS, "done")
    assert _live(app, "check") == ["a", "b"]
    assert [r.getMessage() for r in caplog.records if "tags" in r.getMessage()] == [
        "could not save the tags of this run yet; "
        "trying again with the next tag and at its end"
    ]


def test_a_run_without_a_record_works_and_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> str:
        raise OSError("read-only")

    def check(rc: RunContext) -> str:
        rc.tag("a", children=True)
        return "done"

    app = _app(check=check)
    monkeypatch.setattr(RunStore, "open_run", refuse)
    result = _run(app, "check")
    assert (result.status, result.return_value) == (RunStatus.SUCCESS, "done")
    warnings = [r for r in caplog.records if "save the tags" in r.getMessage()]
    assert len(warnings) == 1


def test_a_context_built_by_hand_says_so() -> None:
    rc = RunContext(
        name="alone", config=MagicMock(), logger=logging.getLogger("functualize.test")
    )
    with pytest.raises(RuntimeError) as caught:
        rc.tag("a")
    assert str(caught.value) == (
        "Cannot add tags: RunContext was not created by JobExecutionEngine"
    )


def test_two_runs_never_share_their_tags() -> None:
    held: list[LiveTags] = []

    def check(rc: RunContext) -> None:
        held.append(rc[LiveTags])
        rc.tag("a")

    app = _app(check=check)
    _run(app, "check")
    _run(app, "check")
    assert held[0] is not held[1]
