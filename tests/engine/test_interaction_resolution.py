"""``engine.run`` resolves a run's interaction grant once and scopes it (T5.2).

Every run — root, step, dependency, ``rc.invoke`` child, parallel item, a
re-entrant ``app.execute`` — sees its resolved grant on its request and as the
ambient interaction while its body runs. Nesting never gains eligibility, a
whole tree shares one lineage, an unrecorded run keeps its own, and re-entry
from inside a run intersects with the parent (S3-C).
"""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from functualize._app.state import AppState
from functualize._types.run_request import RunRequest, current_interaction
from functualize.app.core import FunctualizeApp
from functualize.job import Deps, RunContext, job
from functualize.workflow import END, Edge, Step, workflow


@pytest.fixture(autouse=True)
def _in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    yield
    AppState.reset()


Seen = dict[str, tuple[bool, object, object]]


def _record(seen: Seen, name: str, rc: RunContext) -> None:
    """What this run carries: eligibility, lineage, and the ambient grant."""
    grant = rc._parent_request.interaction
    assert grant is not None, name
    seen[name] = (grant.terminal, grant.lineage, current_interaction())


def _run(app: FunctualizeApp, name: str, surface: str = "func.job") -> Any:
    result = app._execution_engine.run(RunRequest(job_name=name, surface=surface))  # type: ignore[arg-type]
    assert result.status.value == "Success", result.exception
    return result


def test_a_wire_door_tree_is_non_eligible_at_every_level() -> None:
    seen: Seen = {}
    app = FunctualizeApp(name="wire")

    def leaf(rc: RunContext) -> str:
        _record(seen, f"leaf-{rc._parent_request.surface}", rc)
        return "leaf"

    def child(rc: RunContext) -> str:
        _record(seen, "child", rc)
        rc.invoke_parallel([("leaf", {}), ("leaf", {})])
        return "child"

    def root(rc: RunContext) -> str:
        _record(seen, "root", rc)
        rc.invoke("child")
        return "root"

    for name, fn in {"root": root, "child": child, "leaf": leaf}.items():
        app.register_dynamic_job(name, fn)
    _run(app, "root", surface="http")
    assert set(seen) == {"root", "child", "leaf-invoke.parallel"}
    lineages = {lineage for _, lineage, _ in seen.values()}
    assert len(lineages) == 1
    for terminal, lineage, ambient in seen.values():
        assert terminal is False
        assert ambient is not None and ambient.lineage is lineage


def test_job_step_and_dependency_share_one_lineage() -> None:
    seen: Seen = {}
    app = FunctualizeApp(name="tree")

    @job
    def upstream(rc: RunContext) -> str:
        _record(seen, "dependency", rc)
        return "up"

    @job(deps=Deps("upstream"))
    def work(rc: RunContext) -> str:
        _record(seen, "step", rc)
        return "work"

    @workflow(steps=[Step("work")], edges=[Edge("work", END)])
    def release(rc: RunContext) -> str:
        _record(seen, "root", rc)
        return "released"

    app.register_dynamic_job("upstream", upstream)
    app.register_dynamic_job("work", work)
    app.register_dynamic_job("release", release)
    _run(app, "release")
    assert {"step", "dependency"} <= set(seen)
    lineages = {lineage for _, lineage, _ in seen.values()}
    assert len(lineages) == 1
    assert all(terminal for terminal, _, _ in seen.values())


def test_the_scope_is_reset_after_the_run() -> None:
    app = FunctualizeApp(name="reset")
    app.register_dynamic_job("noop", lambda: None)
    _run(app, "noop")
    assert current_interaction() is None


def test_a_failing_run_store_write_keeps_the_lineage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-15 (h): an unrecorded run (``run_id is None``) is still isolated."""
    seen: Seen = {}
    app = FunctualizeApp(name="unrecorded")
    engine = app._execution_engine
    monkeypatch.setattr(engine, "_open_run_record", lambda request, kwargs: None)

    def child(rc: RunContext) -> None:
        _record(seen, "child", rc)

    def root(rc: RunContext) -> None:
        assert rc._run_id is None
        _record(seen, "root", rc)
        rc.invoke("child")

    app.register_dynamic_job("root", root)
    app.register_dynamic_job("child", child)
    _run(app, "root")
    _run(app, "child")
    assert seen["root"][1] is not None
    # The second root run minted its own lineage: the record was not the key.
    assert seen["child"][1] is not seen["root"][1]


# ── re-entry (S3-C) ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("door", ["http", "func.job"])
def test_re_entry_intersects_with_the_parent(door: str) -> None:
    seen: Seen = {}
    app_a = FunctualizeApp(name="a")
    app_b = FunctualizeApp(name="b")

    def inner(rc: RunContext) -> None:
        _record(seen, f"inner-{rc._parent_request.surface}-{len(seen)}", rc)

    def outer(rc: RunContext) -> None:
        _record(seen, "outer", rc)
        same = RunRequest(job_name="inner", surface="app.execute")
        assert app_a.execute(same).status.value == "Success"
        assert app_b.execute(same).status.value == "Success"

        async def threaded() -> Any:
            return await asyncio.to_thread(app_a.execute, same)

        assert asyncio.run(threaded()).status.value == "Success"

    app_a.register_dynamic_job("outer", outer)
    app_a.register_dynamic_job("inner", inner)
    app_b.register_dynamic_job("inner", inner)
    _run(app_a, "outer", surface=door)
    parent_terminal, parent_lineage, _ = seen.pop("outer")
    assert len(seen) == 3
    for terminal, lineage, _ in seen.values():
        assert terminal is parent_terminal  # never more, and kept from a terminal
        assert lineage is parent_lineage


def test_a_thread_pool_worker_gets_its_grant_from_the_request() -> None:
    """``invoke_parallel`` workers do not copy context; the request carries it."""
    seen: Seen = {}
    app = FunctualizeApp(name="pool")

    def item(rc: RunContext) -> None:
        _record(seen, "item", rc)

    def root(rc: RunContext) -> None:
        _record(seen, "root", rc)
        rc.invoke_parallel([("item", {})])

    app.register_dynamic_job("root", root)
    app.register_dynamic_job("item", item)
    _run(app, "root")
    assert seen["item"][0] is True
    assert seen["item"][1] is seen["root"][1]
