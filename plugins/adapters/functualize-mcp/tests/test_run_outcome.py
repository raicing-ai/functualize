"""``run_job`` and the async pair through a real FastMCP client.

The rows the per-job tools already satisfy (``test_server.py``) applied to
the generic doors — the two that dropped the reason. Every test here calls
tools registered through ``MCPToolRegistry.register_tools`` on a ``FastMCP``
instance and an in-memory ``Client`` (with ``WorkflowToolProvider`` also
registered when a test cancels a scope), so ``isError`` and structured
replies reflect what a caller actually receives, not private registry
methods (feature: adapter-result-fidelity, spec AC-4..AC-6).

All rows run a real ``FunctualizeApp`` end to end except the two
engine-boundary cases (``timeout`` and ``execution_error``): top-level
``FunctualizeApp.execute`` catches job exceptions internally, and only
``Invoke`` paths construct ``RunStatus.TIMEOUT``. Those two rows use a real
``FunctualizeApp`` with real registered descriptors and monkeypatch
``app.execute`` to raise or return a real ``JobResult(status=RunStatus.TIMEOUT,
...)`` while still driving ``run_job`` through the registered FastMCP
``Client``.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client, FastMCP
from functualize_mcp._config import MCPConfig
from functualize_mcp._tools import MCPToolRegistry
from functualize_mcp._workflow_tools import GateToolPolicy, WorkflowToolProvider
from pydantic import BaseModel

from functualize._app.state import AppState
from functualize._types.descriptors import JobResult
from functualize._types.enums import RunStatus
from functualize.app.core import FunctualizeApp
from functualize.app.utils import ScopeStore
from functualize.workflow import END, Edge, Gate, Step, workflow


@pytest.fixture(autouse=True)
def _reset_app_state() -> Generator[None]:
    AppState.reset()
    yield
    AppState.reset()


@pytest.fixture
def failure_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FunctualizeApp:
    project = tmp_path / "run-outcome"
    (project / ".functualize").mkdir(parents=True)
    (project / ".functualize.toml").write_text("[run]\n")
    monkeypatch.chdir(project)
    app = FunctualizeApp("run-outcome")

    def failing(host: str) -> dict[str, Any]:
        raise ValueError(f"host not found: {host}")

    def counted(count: int) -> int:
        return count

    def quick() -> str:
        return "done"

    def slow() -> str:
        time.sleep(2)
        return "slow"

    for name, fn in (
        ("failing", failing),
        ("counted", counted),
        ("quick", quick),
        ("slow", slow),
    ):
        app.register_dynamic_job(name, fn)

    return app


@pytest.fixture
def gated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FunctualizeApp:
    project = tmp_path / "gated-outcome"
    (project / ".functualize").mkdir(parents=True)
    (project / ".functualize.toml").write_text("[run]\n")
    monkeypatch.chdir(project)
    app = FunctualizeApp("gated-outcome")

    class Decision(BaseModel):
        approve: bool

    def load_ticket() -> str:
        return "ticket-1"

    def permitted_job() -> str:
        return "allowed"

    def forbidden_job() -> str:
        return "forbidden"

    def close_ticket() -> str:
        return "closed"

    @workflow(
        steps=[
            Step("load_ticket"),
            Gate(name="approval", awaits=Decision, tools=["permitted_job"]),
            Step("close_ticket"),
        ],
        edges=[
            Edge(source="load_ticket", target="approval"),
            Edge(source="approval", target="close_ticket"),
            Edge(source="close_ticket", target=END),
        ],
    )
    def gated_flow() -> str:
        return "done"

    for name, fn in (
        ("load_ticket", load_ticket),
        ("permitted_job", permitted_job),
        ("forbidden_job", forbidden_job),
        ("close_ticket", close_ticket),
        ("gated_flow", gated_flow),
    ):
        app.register_dynamic_job(name, fn)

    return app


def _served(
    app: FunctualizeApp,
    *,
    gate_policy: Any = None,
    workflow_tools: bool = False,
) -> FastMCP:
    mcp = FastMCP("run-outcome")
    MCPToolRegistry(app, config=MCPConfig(), gate_policy=gate_policy).register_tools(
        mcp
    )
    if workflow_tools:
        WorkflowToolProvider(
            app, store=ScopeStore.for_project(Path.cwd())
        ).register_tools(mcp)
    return mcp


def _call(mcp: FastMCP, tool: str, arguments: dict[str, Any] | None = None) -> Any:
    async def call() -> Any:
        async with Client(mcp) as client:
            return await client.call_tool(tool, arguments or {}, raise_on_error=False)

    return asyncio.run(call())


def _poll_until_done(mcp: FastMCP, execution_id: str, timeout: float = 10.0) -> Any:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = _call(mcp, "get_execution_status", {"execution_id": execution_id})
        if status.structured_content["status"] != "running":
            return status
        time.sleep(0.05)
    pytest.fail(f"Async execution '{execution_id}' did not finish within {timeout}s.")


# ── Synchronous run_job rows (AC-4) ─────────────────────────────────────


def test_a_failed_run_is_an_error_with_its_reason(failure_app: FunctualizeApp) -> None:
    result = _call(
        _served(failure_app),
        "run_job",
        {"name": "failing", "arguments": {"host": "db1"}},
    )
    assert result.is_error is True
    assert result.content[0].text == "host not found: db1"
    reply = result.structured_content
    assert reply["status"] == "failure"
    assert reply["error"] == "host not found: db1"
    assert "duration_ms" in reply and "metadata" in reply


def test_a_refused_argument_is_an_error_with_its_reason(
    failure_app: FunctualizeApp,
) -> None:
    result = _call(
        _served(failure_app),
        "run_job",
        {"name": "counted", "arguments": {"count": "not-a-number"}},
    )
    assert result.is_error is True
    assert result.structured_content["status"] == "invalid"
    assert "Invalid value for 'count'" in result.structured_content["error"]
    assert "Invalid value for 'count'" in result.content[0].text


def test_a_successful_run_is_not_an_error(failure_app: FunctualizeApp) -> None:
    result = _call(_served(failure_app), "run_job", {"name": "quick", "arguments": {}})
    assert result.is_error is False
    assert result.structured_content["status"] == "success"
    assert "error" not in result.structured_content


def test_an_execution_error_is_an_error(
    failure_app: FunctualizeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exception escaping the engine is a failed run too (D2).

    ``FunctualizeApp.execute`` catches job exceptions internally, so this row
    monkeypatches ``app.execute`` on a real app to raise while calling
    ``run_job`` through the registered FastMCP client.
    """

    def _boom(request: Any) -> Any:
        raise RuntimeError("outside the engine")

    monkeypatch.setattr(failure_app, "execute", _boom)

    result = _call(_served(failure_app), "run_job", {"name": "quick", "arguments": {}})
    assert result.is_error is True
    assert result.structured_content["error"]["code"] == "execution_error"
    assert "outside the engine" in result.content[0].text


def test_a_timed_out_run_is_an_error_with_its_reason(
    failure_app: FunctualizeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A returned ``timeout`` result carries its exception as the reason.

    Only ``Invoke`` paths construct ``RunStatus.TIMEOUT`` in the engine, so
    this row monkeypatches ``app.execute`` on a real app to return a real
    ``JobResult(status=RunStatus.TIMEOUT, ...)`` while calling ``run_job``
    through the registered FastMCP client.
    """

    def _timeout(request: Any) -> JobResult:
        return JobResult(
            status=RunStatus.TIMEOUT,
            return_value=None,
            duration_ms=1200.0,
            exception=RuntimeError("timed out after 1.2s"),
            job_name="quick",
        )

    monkeypatch.setattr(failure_app, "execute", _timeout)

    result = _call(_served(failure_app), "run_job", {"name": "quick", "arguments": {}})
    assert result.is_error is True
    assert result.content[0].text == "timed out after 1.2s"
    assert result.structured_content["status"] == "timeout"
    assert result.structured_content["error"] == "timed out after 1.2s"


# ── The async pair (AC-5) ───────────────────────────────────────────────


def test_a_failed_async_run_reports_its_reason(failure_app: FunctualizeApp) -> None:
    mcp = _served(failure_app)
    started = _call(
        mcp, "run_job_async", {"name": "failing", "arguments": {"host": "db1"}}
    )
    status = _poll_until_done(mcp, started.structured_content["execution_id"])
    assert status.is_error is True
    assert status.content[0].text == "host not found: db1"
    reply = status.structured_content
    assert reply["status"] == "failure"
    assert reply["error"] == "host not found: db1"


def test_a_running_poll_is_not_an_error(failure_app: FunctualizeApp) -> None:
    mcp = _served(failure_app)
    started = _call(mcp, "run_job_async", {"name": "slow"})
    status = _call(
        mcp,
        "get_execution_status",
        {"execution_id": started.structured_content["execution_id"]},
    )
    assert status.is_error is False
    assert status.structured_content["status"] == "running"


def test_a_successful_poll_is_not_an_error(failure_app: FunctualizeApp) -> None:
    mcp = _served(failure_app)
    started = _call(mcp, "run_job_async", {"name": "quick"})
    status = _poll_until_done(mcp, started.structured_content["execution_id"])
    assert status.is_error is False
    assert status.structured_content["status"] == "success"
    assert "error" not in status.structured_content


# ── Unchanged rows (AC-5 / AC-6) ────────────────────────────────────────


def test_a_blocked_workflow_is_not_an_error(gated_app: FunctualizeApp) -> None:
    mcp = _served(
        gated_app,
        gate_policy=GateToolPolicy(gated_app, store=ScopeStore.for_project(Path.cwd())),
    )
    result = _call(mcp, "run_job", {"name": "gated_flow", "scope_id": "scope-1"})
    assert result.is_error is False
    assert result.structured_content["status"] == "blocked"
    assert result.structured_content["metadata"]["workflow_scope"] == "scope-1"


def test_a_blocked_async_poll_is_not_an_error(gated_app: FunctualizeApp) -> None:
    mcp = _served(
        gated_app,
        gate_policy=GateToolPolicy(gated_app, store=ScopeStore.for_project(Path.cwd())),
    )
    started = _call(
        mcp,
        "run_job_async",
        {"name": "gated_flow", "scope_id": "scope-async-blocked"},
    )
    status = _poll_until_done(mcp, started.structured_content["execution_id"])
    assert status.is_error is False
    assert status.structured_content["status"] == "blocked"
    assert (
        status.structured_content["metadata"]["workflow_scope"] == "scope-async-blocked"
    )


def test_a_gate_refusal_is_not_an_error(gated_app: FunctualizeApp) -> None:
    mcp = _served(
        gated_app,
        gate_policy=GateToolPolicy(gated_app, store=ScopeStore.for_project(Path.cwd())),
    )
    blocked = _call(mcp, "run_job", {"name": "gated_flow", "scope_id": "scope-gate"})
    assert blocked.structured_content["status"] == "blocked"

    result = _call(mcp, "run_job", {"name": "forbidden_job"})
    assert result.is_error is False
    assert result.structured_content["error"]["code"] == "tool_not_permitted"


def test_a_cancelled_scope_is_not_an_error(gated_app: FunctualizeApp) -> None:
    mcp = _served(
        gated_app,
        gate_policy=GateToolPolicy(gated_app, store=ScopeStore.for_project(Path.cwd())),
        workflow_tools=True,
    )
    blocked = _call(mcp, "run_job", {"name": "gated_flow", "scope_id": "scope-cancel"})
    assert blocked.structured_content["status"] == "blocked"

    cancelled = _call(mcp, "cancel_workflow", {"workflow_id": "scope-cancel"})
    assert cancelled.is_error is False
    assert cancelled.structured_content["status"] == "cancelled"

    result = _call(mcp, "run_job", {"name": "gated_flow", "scope_id": "scope-cancel"})
    assert result.is_error is False
    assert result.structured_content["error"]["code"] == "scope_cancelled"


def test_an_async_cancelled_scope_is_not_an_error(gated_app: FunctualizeApp) -> None:
    mcp = _served(
        gated_app,
        gate_policy=GateToolPolicy(gated_app, store=ScopeStore.for_project(Path.cwd())),
        workflow_tools=True,
    )
    blocked = _call(
        mcp, "run_job", {"name": "gated_flow", "scope_id": "scope-async-cancel"}
    )
    assert blocked.structured_content["status"] == "blocked"

    cancelled = _call(mcp, "cancel_workflow", {"workflow_id": "scope-async-cancel"})
    assert cancelled.is_error is False
    assert cancelled.structured_content["status"] == "cancelled"

    started = _call(
        mcp,
        "run_job_async",
        {"name": "gated_flow", "scope_id": "scope-async-cancel"},
    )
    status = _poll_until_done(mcp, started.structured_content["execution_id"])
    assert status.is_error is False
    assert status.structured_content["status"] == "cancelled"


def test_door_refusal_job_not_found_is_not_an_error(
    failure_app: FunctualizeApp,
) -> None:
    result = _call(_served(failure_app), "run_job", {"name": "missing_job"})
    assert result.is_error is False
    assert result.structured_content["error"]["code"] == "job_not_found"
