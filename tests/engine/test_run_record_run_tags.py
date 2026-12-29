"""The run record carries a run's tags, and nothing else does.

`_open_run_record` writes ``run_tags`` (the start tags that have a value), ``tags``
(those of the job and of the start, with their origins) and ``group``. The
document store keeps the dict as given, so what a run started with is what its
record carries, and nothing ever rewrites it.

The other half is what the key must *not* do. Tags are an observation about a
run, never an input to it: they are not in ``args_hash`` (so a tagged and an
untagged invocation share a cache entry), and they never reach the job's
``RunContext``, its kwargs, its return value or its exit code.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
from tests._support.engine_run import register

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize._engine.executor import JobExecutionEngine
from functualize._engine.middleware import ExecutionMiddlewareChain
from functualize._events.bus import EventBus
from functualize._events.hooks import HookRegistry
from functualize._primitives.di import DIRegistry
from functualize._primitives.run_store import RunStore
from functualize._primitives.scope_store import ScopeStore
from functualize._types.enums import RunStatus
from functualize._types.run_request import RunRequest
from functualize.app.config import JobSources
from functualize.job import Deps, Fingerprint, Invoke, RunContext, job
from functualize.workflow import END, Edge, Step, workflow

THREE_TAGS = {"harness": "claude", "model": "opus", "session-id": "abc"}


@pytest.fixture(autouse=True)
def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A throwaway project with a state directory, like any real one."""
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(project)
    AppState.reset()
    yield project
    AppState.reset()


@pytest.fixture
def substrate(_project: Path) -> Any:
    return ScopeStore.for_project(_project).substrate


@pytest.fixture
def engine(_project: Path, substrate: Any) -> JobExecutionEngine:
    from functualize._primitives.document_store import DocumentRuntimeStore

    return JobExecutionEngine(
        di_registry=DIRegistry(),
        event_bus=EventBus(),
        hook_registry=HookRegistry(),
        middleware_chain=ExecutionMiddlewareChain(),
        fresh_root=_project,
        runtime_store=DocumentRuntimeStore(substrate),
        substrate=substrate,
    )


@pytest.fixture
def runs(substrate: Any) -> RunStore:
    return RunStore(substrate)


def _only_record(runs: RunStore) -> dict[str, Any]:
    run_ids = runs.run_ids()
    assert len(run_ids) == 1, f"expected exactly one run record, got {run_ids}"
    record = runs.get_run(run_ids[0])
    assert record is not None
    return record


class TestTheRecordCarriesTheMap:
    def test_three_tags_are_exactly_the_three_stored(
        self, engine: JobExecutionEngine, runs: RunStore
    ) -> None:
        """AC13: the run entry carries exactly the merged map."""

        def build() -> str:
            return "built"

        register(engine, "build", build)
        engine.run(
            RunRequest(
                job_name="build",
                surface="func.job",
                run_tags=MappingProxyType(dict(THREE_TAGS)),
            )
        )

        assert _only_record(runs)["run_tags"] == THREE_TAGS

    def test_an_untagged_run_stores_an_empty_map(
        self, engine: JobExecutionEngine, runs: RunStore
    ) -> None:
        """The key is written for every new run, `{}` when no tag was given."""

        def build() -> str:
            return "built"

        register(engine, "build", build)
        engine.run(RunRequest(job_name="build", surface="func.job"))

        assert _only_record(runs)["run_tags"] == {}

    def test_the_stored_map_is_a_plain_copy(
        self, engine: JobExecutionEngine, runs: RunStore
    ) -> None:
        """A `MappingProxyType` is not JSON; the record holds a plain dict."""

        def build() -> str:
            return "built"

        register(engine, "build", build)
        engine.run(
            RunRequest(
                job_name="build",
                surface="func.job",
                run_tags=MappingProxyType({"harness": "claude"}),
            )
        )

        stored = _only_record(runs)["run_tags"]
        assert type(stored) is dict
        assert stored == {"harness": "claude"}

    def test_the_other_keys_are_untouched(
        self, engine: JobExecutionEngine, runs: RunStore
    ) -> None:
        """Adding tags changes one key; every other key reads as untagged."""

        def build() -> str:
            return "built"

        register(engine, "build", build)
        engine.run(RunRequest(job_name="build", surface="func.job"))
        engine.run(
            RunRequest(
                job_name="build",
                surface="func.job",
                run_tags=MappingProxyType(dict(THREE_TAGS)),
            )
        )

        untagged, tagged = (runs.get_run(rid) for rid in runs.run_ids())
        assert untagged is not None and tagged is not None
        varying = {
            "started_at",
            "ended_at",
            "duration_ms",
            "scope_id",
            "run_tags",
            "tags",
        }
        assert {k: v for k, v in untagged.items() if k not in varying} == {
            k: v for k, v in tagged.items() if k not in varying
        }
        assert set(untagged) == set(tagged)


def test_app_child_run_copies_effective_defaults_and_override(_project: Path) -> None:
    config = _project / ".functualize.toml"
    config.write_text('[run]\ntags = ["team:file", "source:project"]\n')

    def child() -> str:
        return "child"

    def parent(invoke: Invoke) -> str:
        config.write_text('[run]\ntags = ["team:changed"]\n')
        invoke("child")
        return "parent"

    app = FunctualizeApp("tagged")
    app.register_dynamic_job("parent", parent)
    app.register_dynamic_job("child", child)
    result = app.execute(
        RunRequest(
            job_name="parent", surface="app.execute", run_tags={"team": "request"}
        )
    )

    assert result.status is RunStatus.SUCCESS, result.exception
    store = RunStore(app.execution_engine._state_store().substrate)
    records = [store.get_run(run_id) for run_id in store.run_ids()]
    by_job = {record["job"]: record for record in records if record}
    assert by_job["parent"]["run_tags"] == {"team": "request", "source": "project"}
    assert by_job["child"]["run_tags"] == by_job["parent"]["run_tags"]


class TestTagsAreNotAnInput:
    def test_args_hash_ignores_tags_and_the_cache_is_shared(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """AC27: a tagged and an untagged invocation are one cache entry.

        Tagged first, untagged second: the second is the fresh-skip it would be
        had neither been tagged, and both records carry the same `args_hash`.
        """
        project = tmp_path / "cached"
        (project / ".functualize").mkdir(parents=True)
        (project / "data.txt").write_text("input\n")
        monkeypatch.chdir(project)
        bodies: list[int] = []

        @job(cache=Fingerprint(sources=["data.txt"]))
        def build(n: int = 1) -> str:
            bodies.append(n)
            return "built"

        app = FunctualizeApp(name="cached")
        app.register_dynamic_job("build", build)
        first = app.execute(
            RunRequest(
                job_name="build",
                surface="func.job",
                run_tags=MappingProxyType({"x": "1"}),
            )
        )
        second = app.execute(RunRequest(job_name="build", surface="func.job"))

        assert first.status is RunStatus.SUCCESS
        assert second.status is RunStatus.SKIPPED, "the untagged run should be fresh"
        assert bodies == [1], "the body must run once across the two invocations"

        store = RunStore(app.execution_engine._state_store().substrate)
        records = [store.get_run(rid) for rid in store.run_ids()]
        assert [r["run_tags"] for r in records if r] == [{"x": "1"}, {}]
        hashes = {r["args_hash"] for r in records if r}
        assert len(hashes) == 1, f"tags leaked into args_hash: {hashes}"

    def test_no_tag_reaches_the_job(
        self, engine: JobExecutionEngine, runs: RunStore
    ) -> None:
        """AC28: not the kwargs, not `RunContext`, not the return value.

        ``rc.tag`` writes. It returns nothing, and nothing public reads.
        """
        seen: dict[str, Any] = {}

        def build(rc: RunContext, n: int = 7) -> str:
            seen["n"] = n
            seen["public"] = [name for name in dir(rc) if not name.startswith("_")]
            seen["returned"] = rc.tag("late")
            return "built"

        register(engine, "build", build)
        result = engine.run(
            RunRequest(
                job_name="build",
                surface="func.job",
                run_tags=MappingProxyType(dict(THREE_TAGS)),
            )
        )

        assert result.status is RunStatus.SUCCESS
        assert result.return_value == "built"
        assert seen["n"] == 7
        assert [name for name in seen["public"] if "tag" in name] == ["tag"]
        assert seen["returned"] is None
        assert "run_tags" not in (result.metadata or {})
        assert _only_record(runs)["run_tags"] == THREE_TAGS


def test_a_failing_store_still_does_not_fail_the_run(
    engine: JobExecutionEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `except Exception` swallow around `open_run` keeps its rule."""
    import functualize._primitives.run_store as run_store

    def _explode(*_a: Any, **_kw: Any) -> Any:
        raise OSError("disk on fire")

    monkeypatch.setattr(run_store.RunStore, "open_run", _explode)

    def build() -> str:
        return "built"

    register(engine, "build", build)
    result = engine.run(
        RunRequest(
            job_name="build",
            surface="func.job",
            run_tags=MappingProxyType(dict(THREE_TAGS)),
        )
    )

    assert result.status is RunStatus.SUCCESS
    assert result.return_value == "built"


_PARENT_JOB = """\
import subprocess
import sys
from pathlib import Path


def test():
    func = Path(sys.executable).parent / "func"
    subprocess.run([str(func), "coverage", "report"], check=True)
"""

_CHILD_JOB = """\
JOB_GROUP = "coverage"


def report():
    print("coverage reported")
"""


def test_a_shelled_out_func_is_tagged_and_has_no_parent(tmp_path: Path) -> None:
    """AC19: `FUNCTUALIZE_RUN_TAGS=harness:claude func test`, `test` running
    `func coverage report` in a subprocess.

    The variable is inherited by the child process, so both records carry the
    tag; the child is a separate top-level run, so it has no `parent_run_id`.
    """
    project = tmp_path / "proj"
    jobs = project / ".functualize" / "jobs"
    jobs.mkdir(parents=True)
    (jobs / "test.py").write_text(_PARENT_JOB)
    (jobs / "coverage.py").write_text(_CHILD_JOB)
    home = tmp_path / "home"
    home.mkdir()
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg" / "config"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg" / "cache"),
        "XDG_DATA_HOME": str(tmp_path / "xdg" / "data"),
        "FUNCTUALIZE_RUN_TAGS": "harness:claude",
    }
    func = Path(sys.executable).parent / "func"

    run = subprocess.run(
        [str(func), "test"],
        capture_output=True,
        text=True,
        cwd=str(project),
        env=env,
        timeout=120,
    )

    assert run.returncode == 0, f"stdout: {run.stdout}\nstderr: {run.stderr}"
    assert "coverage reported" in run.stdout
    records = [
        record
        for path in project.rglob("runs.json")
        for record in json.loads(path.read_text())["runs"].values()
    ]
    by_job = {record["job"]: record for record in records}
    assert set(by_job) == {"test", "coverage.report"}, records
    assert by_job["test"]["run_tags"] == {"harness": "claude"}
    assert by_job["coverage.report"]["run_tags"] == {"harness": "claude"}
    assert by_job["coverage.report"]["parent_run_id"] is None


# -- The job's own tags ------------------------------------------------------


def _by_job(app: FunctualizeApp) -> dict[str, dict[str, Any]]:
    store = RunStore(app.execution_engine._state_store().substrate)
    records = [store.get_run(run_id) for run_id in store.run_ids()]
    return {record["job"]: record for record in records if record}


def _start(name: str, value: str | None) -> dict[str, Any]:
    return {"name": name, "value": value, "from": "start"}


def _job(text: str, name: str | None, value: str | None) -> dict[str, Any]:
    return {"name": name, "value": value, "from": "job", "text": text}


@job(tags=["team:data", "Data Team", "nightly"], group="infra.db")
def tagged_child() -> str:
    return "child"


def test_a_run_keeps_job_tags_start_tags_and_their_origins(_project: Path) -> None:
    app = FunctualizeApp("tagged")
    app.register_dynamic_job("infra.db.load", tagged_child, group="infra.db")
    app.execute(
        RunRequest(
            job_name="infra.db.load",
            surface="app.execute",
            run_tags={"team": "ops", "nightly": None},
        )
    )

    record = _by_job(app)["infra.db.load"]
    assert record["group"] == "infra.db"
    assert record["run_tags"] == {"team": "ops"}
    assert record["tags"] == [
        _job("team:data", "team", "data"),
        _job("Data Team", None, None),
        _job("nightly", "nightly", None),
        _start("team", "ops"),
        _start("nightly", None),
    ]


def test_a_nested_run_has_its_own_job_and_the_same_start(_project: Path) -> None:
    @job(tags=["role=parent"], deps=Deps("before"))
    def parent(invoke: Invoke) -> str:
        invoke("child")
        invoke.parallel([("fan", {})])
        return "parent"

    @job(tags=["role=before"])
    def before() -> None: ...

    @job(tags=["role=fan"])
    def fan() -> None: ...

    app = FunctualizeApp("tagged")
    app.register_dynamic_job("child", tagged_child)
    app.register_dynamic_job("before", before)
    app.register_dynamic_job("fan", fan)
    app.register_dynamic_job("parent", parent)
    result = app.execute(
        RunRequest(
            job_name="parent",
            surface="app.execute",
            run_tags={"env": "prod", "x": None},
        )
    )
    assert result.status is RunStatus.SUCCESS, result.exception

    start = [_start("env", "prod"), _start("x", None)]
    records = _by_job(app)
    for name in ("parent", "before", "fan"):
        assert records[name]["tags"] == [
            _job(f"role={name}", "role", name),
            *start,
        ], name
    assert records["child"]["tags"][:2] == [
        _job("team:data", "team", "data"),
        _job("Data Team", None, None),
    ]
    assert records["child"]["tags"][-2:] == start


def test_a_workflow_step_has_its_own_job_and_the_same_start(_project: Path) -> None:
    @workflow(steps=[Step("child")], edges=[Edge(source="child", target=END)])
    @job(tags=["role=flow"])
    def flow() -> None: ...

    app = FunctualizeApp("tagged")
    app.register_dynamic_job("child", tagged_child)
    app.register_dynamic_job("flow", flow)
    result = app.execute(
        RunRequest(job_name="flow", surface="app.execute", run_tags={"env": "prod"})
    )
    assert result.status is RunStatus.SUCCESS, result.exception

    records = _by_job(app)
    assert records["flow"]["tags"][0] == _job("role=flow", "role", "flow")
    assert records["child"]["tags"][0] == _job("team:data", "team", "data")
    for name in ("flow", "child"):
        assert records[name]["tags"][-1] == _start("env", "prod")


def test_a_job_whose_description_cannot_be_read_is_still_recorded(
    _project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FunctualizeApp("tagged")
    app.register_dynamic_job("child", tagged_child)

    def fail(name: str) -> None:
        raise RuntimeError("no description")

    monkeypatch.setattr(app, "admitted_job", fail)
    result = app.execute(
        RunRequest(job_name="child", surface="app.execute", run_tags={"env": "prod"})
    )

    assert result.status is RunStatus.SUCCESS
    record = _by_job(app)["child"]
    assert record["tags"] == [_start("env", "prod")]
    assert record["group"] is None


def test_a_cached_run_gives_the_same_result_with_other_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-16: a tag in the file changes neither the cache nor the outcome."""
    project = tmp_path / "retagged"
    (project / "jobs").mkdir(parents=True)
    (project / "data.txt").write_text("input\n")
    monkeypatch.chdir(project)

    def run(tags: str, env: str) -> Any:
        AppState.reset()
        (project / "jobs" / "pipe.py").write_text(
            "from functualize.job import Fingerprint, job\n"
            f"JOB_TAGS = [{tags!r}]\n"
            '@job(cache=Fingerprint(sources=["data.txt"]))\n'
            "def build() -> str:\n    return 'built'\n"
        )
        app = FunctualizeApp(
            "retagged", job_sources=JobSources(directories=[str(project / "jobs")])
        )
        result = app.execute(
            RunRequest(job_name="build", surface="func.job", run_tags={"env": env})
        )
        store = RunStore(app.execution_engine._state_store().substrate)
        record = store.get_run(store.run_ids()[-1])
        assert record is not None
        return result, [tag["value"] for tag in record["tags"]]

    first, first_tags = run("team=data", "dev")
    second, second_tags = run("team=web", "prod")

    assert (first.status, second.status) == (RunStatus.SUCCESS, RunStatus.SKIPPED)
    assert first_tags == ["data", "dev"]
    assert second_tags == ["web", "prod"]
