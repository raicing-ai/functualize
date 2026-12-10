"""The run-scoped input collector never leaves the run that was granted it (D28).

`RunRequest.input_collector` is a live capability: it is attached to one
submission and must never be copied into a record, an event, a result, a
persisted file, or a child request that was not explicitly granted it. These
tests drive the real `FunctualizeApp.execute` door with a sentinel collector
and look for it everywhere the run leaves a trace.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import pytest

from functualize._types.from_job import FromJob
from functualize._types.run_request import RunRequest

if TYPE_CHECKING:
    from collections.abc import Iterator

SENTINEL = "SENTINEL_COLLECTOR_d28"


class _Collector:
    """A collector that announces itself if it is rendered and refuses copying."""

    def __init__(self) -> None:
        self.calls = 0

    def collect(self, request: object) -> object:
        self.calls += 1
        raise AssertionError("nothing in this run may collect")

    def __repr__(self) -> str:
        return SENTINEL

    __str__ = __repr__

    def __deepcopy__(self, memo: object) -> _Collector:
        raise AssertionError("a run capability must not be deep-copied")

    def __reduce__(self) -> Any:
        raise AssertionError("a run capability must not be pickled")


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    from functualize._app.state import AppState

    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(project)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key, suffix in (
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_DATA_HOME", ".local/share"),
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_STATE_HOME", ".local/state"),
    ):
        monkeypatch.setenv(key, str(home / suffix))
    monkeypatch.setattr(Path, "home", lambda: home)
    AppState.reset()
    try:
        yield tmp_path
    finally:
        AppState.reset()


def _app_with_children() -> Any:
    from functualize.app import FunctualizeApp
    from functualize.job import Invoke

    app = FunctualizeApp(name="ingress")

    def child() -> str:
        return "child-ran"

    def producer() -> str:
        return "produced"

    def consumer(value: Annotated[str, FromJob("producer")]) -> str:
        return value

    def parent(invoke: Invoke) -> str:
        return str(invoke("child").return_value)

    parent.__annotations__["invoke"] = Invoke
    for name, function in (
        ("child", child),
        ("producer", producer),
        ("consumer", consumer),
        ("parent", parent),
    ):
        app.register_dynamic_job(name, function)
    return app


def _spy_engine(app: Any, monkeypatch: pytest.MonkeyPatch) -> list[RunRequest]:
    """Every request that reaches the single execution path, in order."""
    engine = app.execution_engine
    seen: list[RunRequest] = []
    original = engine.run

    def run(request: RunRequest) -> Any:
        seen.append(request)
        return original(request)

    monkeypatch.setattr(engine, "run", run)
    return seen


@pytest.mark.parametrize(
    ("job", "children"),
    [("parent", {"child"}), ("consumer", {"producer"})],
    ids=["invoke-child", "fromjob-dependency"],
)
def test_collector_reaches_no_record_and_no_child(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, job: str, children: set[str]
) -> None:
    from functualize.job import RunStatus

    app = _app_with_children()
    events: list[str] = []
    app.event_bus.subscribe("*", lambda event: events.append(repr(event)))
    seen = _spy_engine(app, monkeypatch)
    collector = _Collector()

    result = app.execute(
        RunRequest(job_name=job, surface="app.execute", input_collector=collector)
    )

    assert result.status is RunStatus.SUCCESS, result
    assert collector.calls == 0
    # The granted run carried it, and Task 4.4 explicitly grants it to same-scope
    # sequential Invoke / Deps children without leaking through `nested_request` default.
    assert seen[0].job_name == job and seen[0].input_collector is collector
    child_requests = [r for r in seen[1:] if r.job_name in children]
    assert child_requests, [r.job_name for r in seen]
    assert all(r.input_collector is collector for r in child_requests)
    # Result, its metadata and every event render without the capability.
    assert SENTINEL not in repr(result)
    assert SENTINEL not in json.dumps(result.metadata, default=repr)
    assert events and not [e for e in events if SENTINEL in e]
    # Nothing the run persisted (records, state, cache) names it.
    leaked = [
        path
        for path in isolated.rglob("*")
        if path.is_file() and SENTINEL.encode() in path.read_bytes()
    ]
    assert leaked == []


def test_nested_request_default_resets_and_parallel_withholds_collector(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default `nested_request` resets the capability and parallel children refuse it."""
    from functualize._types.run_request import nested_request
    from functualize.job import RunContext, RunStatus

    collector = _Collector()
    parent_req = RunRequest(
        job_name="parent", surface="app.execute", input_collector=collector
    )
    assert (
        nested_request(
            parent_req, job_name="step", surface="engine.step"
        ).input_collector
        is None
    )

    app = _app_with_children()

    def batch(rc: RunContext) -> list[object]:
        return [
            r.return_value
            for r in rc.invoke_parallel([("child", {}), ("producer", {})])
        ]

    app.register_dynamic_job("batch", batch)
    seen = _spy_engine(app, monkeypatch)
    res = app.execute(
        RunRequest(job_name="batch", surface="app.execute", input_collector=collector)
    )
    assert res.status is RunStatus.SUCCESS
    parallel_reqs = [r for r in seen if r.surface == "invoke.parallel"]
    assert len(parallel_reqs) == 2
    assert all(r.input_collector is None for r in parallel_reqs)
    assert collector.calls == 0


def test_identity_and_wire_ignore_the_collector() -> None:
    """Equality, hash, repr and the wire codec never see the capability."""
    from functualize._types.run_request import request_from_envelope

    granted = RunRequest(
        job_name="parent", surface="app.execute", input_collector=_Collector()
    )
    bare = RunRequest(job_name="parent", surface="app.execute")
    assert granted == bare and hash(granted) == hash(bare)
    assert SENTINEL not in repr(granted)
    parsed = request_from_envelope(
        {"arguments": {}, "input_collector": SENTINEL},
        job_name="parent",
        surface="http",
    )
    assert parsed.input_collector is None


def test_producer_inventory_matches_audited_set() -> None:
    """Every RunRequest / nested_request / request_from_envelope call site is audited."""
    import re

    repo_root = Path(__file__).resolve().parents[2]
    pattern = re.compile(r"\b(?:RunRequest|nested_request|request_from_envelope)\(")
    discovered: set[str] = set()
    for base in (
        repo_root / "src" / "functualize",
        *(repo_root / "plugins" / "adapters").glob("*/src"),
    ):
        for py_file in base.rglob("*.py"):
            if pattern.search(py_file.read_text(encoding="utf-8")):
                discovered.add(py_file.relative_to(repo_root).as_posix())

    expected = {
        "plugins/adapters/functualize-http/src/functualize_http/__init__.py",
        "plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py",
        "plugins/adapters/functualize-mcp/src/functualize_mcp/_server.py",
        "plugins/adapters/functualize-mcp/src/functualize_mcp/_tools.py",
        "src/functualize/_app/impl.py",
        "src/functualize/_cli/inline_tui.py",
        "src/functualize/_cli/tui/job_execution.py",
        "src/functualize/_engine/capabilities/invoke.py",
        "src/functualize/_engine/dependency_runner.py",
        "src/functualize/_engine/workflow_orchestrator.py",
        "src/functualize/_types/run_request.py",
        "src/functualize/app/_workflow_control.py",
        "src/functualize/app/adapters/_request_builder.py",
        "src/functualize/app/core.py",
    }
    assert discovered == expected


def _forbid_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    import getpass
    import io

    monkeypatch.setattr(
        "functualize.app.utils.terminal_available",
        lambda: (_ for _ in ()).throw(AssertionError("headless surface probed TTY")),
    )
    monkeypatch.setattr(
        getpass,
        "getpass",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            AssertionError("headless called getpass")
        ),
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(""))


def test_app_event_and_workflow_control_producers_carry_no_collector_or_tty(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """request_for, event.job-submit, guarded_execute, and headless workflows have no collector."""
    from types import SimpleNamespace

    from functualize._app.impl import on_job_submit_event
    from functualize.app._workflow_control import guarded_execute
    from functualize.app.core import request_for
    from functualize.job import RunStatus

    _forbid_tty(monkeypatch)
    app = _app_with_children()
    seen = _spy_engine(app, monkeypatch)

    built = request_for("child")
    assert built.input_collector is None
    assert app.execute(built).status is RunStatus.SUCCESS

    on_job_submit_event(
        app, SimpleNamespace(payload={"job_name": "child", "kwargs": {}})
    )
    guarded = guarded_execute(
        app, None, "child", scope_id="wf-scope-1", surface="app.execute"
    )
    assert guarded.status is RunStatus.SUCCESS

    assert [(req.surface, req.input_collector) for req in seen] == [
        ("app.execute", None),
        ("event.job-submit", None),
        ("app.execute", None),
    ]


def test_mcp_producers_carry_no_collector_or_tty(
    isolated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MCP per-job tool, generic run_job, and async worker never attach a collector or probe TTY."""
    import asyncio

    functualize_mcp = pytest.importorskip("functualize_mcp")
    from functualize_mcp._config import MCPConfig
    from functualize_mcp._server import _execute_job
    from functualize_mcp._tools import MCPToolRegistry

    _forbid_tty(monkeypatch)
    app = _app_with_children()
    seen = _spy_engine(app, monkeypatch)

    per_tool = _execute_job(app, "child", {})
    assert per_tool["status"] == "success"

    registry = MCPToolRegistry(app, config=MCPConfig())

    async def _run_sync_and_async() -> tuple[dict[str, Any], dict[str, Any]]:
        sync_res = await registry._run_job("child")
        started = await registry._run_job_async("child")
        exec_id = started["execution_id"]
        for _ in range(100):
            status = await registry._get_execution_status(exec_id)
            if status["status"] not in {"pending", "running"}:
                return sync_res, status
            await asyncio.sleep(0.01)
        raise AssertionError("async MCP execution did not finish")

    sync_res, async_res = asyncio.run(_run_sync_and_async())
    assert sync_res["status"] == "success"
    assert async_res["status"] == "success"

    assert [(req.surface, req.input_collector) for req in seen] == [
        ("mcp.tool", None),
        ("mcp.run-job", None),
        ("mcp.async", None),
    ]
    assert functualize_mcp is not None
