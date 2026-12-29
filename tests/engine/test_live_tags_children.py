"""``rc.tag(..., children=True)``: which jobs get the tag, and as what."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize._primitives.run_store import RunStore
from functualize._types.enums import RunStatus
from functualize._types.run_request import RunRequest
from functualize.job import Deps, Invoke, RunContext, job


@pytest.fixture(autouse=True)
def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(root)
    AppState.reset()
    yield
    AppState.reset()


def leaf() -> None: ...


def _tags_of(
    jobs: dict[str, Callable[..., Any]], *, start: dict[str, str | None] | None = None
) -> dict[str, list[list[str]]]:
    """Run ``top`` and return the tags of every run by job, oldest run first."""
    app = FunctualizeApp("family")
    for name, function in jobs.items():
        app.register_dynamic_job(name, function)
    result = app.execute(
        RunRequest(job_name="top", surface="app.execute", run_tags=start or {})
    )
    assert result.status is RunStatus.SUCCESS, result.exception
    store = RunStore(app.execution_engine._state_store().substrate)
    found: dict[str, list[list[str]]] = {}
    for run_id in store.run_ids():
        record = store.get_run(run_id)
        assert record is not None
        found.setdefault(record["job"], []).append(
            [f"{t['from']}/{t['name']}={t['value']}" for t in record["tags"]]
        )
    return found


def _by_context(rc: RunContext, inv: Invoke) -> None:
    rc.invoke("leaf")


def _by_context_with_timeout(rc: RunContext, inv: Invoke) -> None:
    rc.invoke("leaf", timeout=30)


def _by_context_in_parallel(rc: RunContext, inv: Invoke) -> None:
    rc.invoke_parallel([("leaf", {})])


def _by_capability(rc: RunContext, inv: Invoke) -> None:
    inv("leaf")


def _by_capability_in_parallel(rc: RunContext, inv: Invoke) -> None:
    inv.parallel([("leaf", {})])


@pytest.mark.parametrize(
    "start_leaf",
    [
        _by_context,
        _by_context_with_timeout,
        _by_context_in_parallel,
        _by_capability,
        _by_capability_in_parallel,
    ],
)
def test_only_children_that_start_later_get_the_tag(
    start_leaf: Callable[[RunContext, Invoke], None],
) -> None:
    def top(rc: RunContext, inv: Invoke) -> None:
        start_leaf(rc, inv)
        rc.tag("harness=codex", children=True)
        rc.tag("mine")
        start_leaf(rc, inv)

    assert _tags_of({"top": top, "leaf": leaf}) == {
        "top": [["live/harness=codex", "live/mine=None"]],
        "leaf": [[], ["start/harness=codex"]],
    }


def test_a_context_without_an_invoke_parameter_passes_tags_on_too() -> None:
    def top(rc: RunContext) -> None:
        rc.tag("a", children=True)
        rc.invoke("leaf")
        rc.invoke_parallel([("leaf", {})])

    assert _tags_of({"top": top, "leaf": leaf})["leaf"] == [["start/a=None"]] * 2


def test_grandchildren_and_a_childs_dependencies_get_it() -> None:
    @job(deps=Deps("dep"))
    def middle(inv: Invoke) -> None:
        inv("leaf")

    def top(rc: RunContext) -> None:
        rc.tag("harness=codex", children=True)
        rc.invoke("middle")

    found = _tags_of({"top": top, "middle": middle, "dep": lambda: None, "leaf": leaf})
    for name in ("middle", "dep", "leaf"):
        assert found[name] == [["start/harness=codex"]], name


def test_the_jobs_own_dependencies_ran_before_and_do_not() -> None:
    @job(deps=Deps("leaf"))
    def top(rc: RunContext) -> None:
        rc.tag("a", children=True)

    assert _tags_of({"top": top, "leaf": leaf})["leaf"] == [[]]


def test_it_replaces_a_start_tag_in_the_child_only() -> None:
    def top(rc: RunContext) -> None:
        rc.tag("harness=codex", children=True)
        rc.invoke("leaf")

    found = _tags_of(
        {"top": top, "leaf": leaf}, start={"harness": "claude", "env": "prod"}
    )
    assert found["top"] == [
        ["start/harness=claude", "start/env=prod", "live/harness=codex"]
    ]
    assert found["leaf"] == [["start/harness=codex", "start/env=prod"]]


def test_the_same_tag_again_starts_passing_it_on_and_never_stops() -> None:
    def top(rc: RunContext) -> None:
        rc.tag("a")
        rc.invoke("leaf")
        rc.tag("a", children=True)
        rc.tag("a")
        rc.invoke("leaf")

    assert _tags_of({"top": top, "leaf": leaf}) == {
        "top": [["live/a=None"]],
        "leaf": [[], ["start/a=None"]],
    }


def test_a_batch_gets_the_tags_of_the_moment_of_the_call() -> None:
    def tagging(rc: RunContext) -> None:
        held[0].tag("late", children=True)

    held: list[RunContext] = []

    def top(rc: RunContext) -> None:
        held.append(rc)
        rc.tag("early", children=True)
        # More jobs than threads would start at once; every one gets the same.
        rc.invoke_parallel([("tagging", {}), *[("leaf", {})] * 20])

    found = _tags_of({"top": top, "leaf": leaf, "tagging": tagging})
    assert found["leaf"] == [["start/early=None"]] * 20


def test_a_child_can_hold_more_than_its_own_limit() -> None:
    def child(rc: RunContext) -> None:
        rc.tag(*(f"own{n}" for n in range(32)))

    def top(rc: RunContext) -> None:
        rc.tag(*(f"t{n}" for n in range(32)), children=True)
        rc.invoke("child")

    found = _tags_of(
        {"top": top, "child": child}, start={f"s{n}": "1" for n in range(32)}
    )
    (tags,) = found["child"]
    assert len([tag for tag in tags if tag.startswith("start/")]) == 64
    assert len([tag for tag in tags if tag.startswith("live/")]) == 32
