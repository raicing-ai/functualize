"""A job served over MCP runs on a worker thread, not on the server's loop.

On the loop, a job that calls `asyncio.run()` fails and any job stalls every
other request until it ends.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from functualize_mcp._config import MCPConfig
from functualize_mcp._server import JobTool
from functualize_mcp._tools import MCPToolRegistry
from functualize_mcp._translator import MCPToolDef
from functualize_mcp._workflow_tools import WorkflowToolProvider
from pydantic import BaseModel

from functualize.app.core import FunctualizeApp
from functualize.workflow import END, Edge, Gate, Step, workflow

Call = Callable[[FunctualizeApp, str], Awaitable[Any]]


@pytest.fixture(autouse=True)
def _own_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Workflow scopes are stored per project directory."""
    monkeypatch.chdir(tmp_path)


async def _per_job_tool(app: FunctualizeApp, name: str) -> Any:
    tool = JobTool.for_job(
        MCPToolDef(
            name=name,
            description="",
            input_schema={"type": "object", "properties": {}},
        ),
        app,
    )
    return (await tool.run({})).structured_content


async def _run_job(app: FunctualizeApp, name: str) -> Any:
    return await MCPToolRegistry(app, config=MCPConfig())._run_job(name)


@pytest.mark.parametrize("call", [_per_job_tool, _run_job])
def test_a_job_may_call_asyncio_run(call: Call) -> None:
    async def fetch() -> str:
        await asyncio.sleep(0)
        return "fetched"

    app = FunctualizeApp("mcp-async")
    app.register_dynamic_job("load", lambda: asyncio.run(fetch()))

    outcome = asyncio.run(call(app, "load"))  # type: ignore[arg-type]
    assert (outcome["status"], outcome["return_value"]) == ("success", "fetched")


@pytest.mark.parametrize("call", [_per_job_tool, _run_job])
def test_the_server_answers_while_a_job_runs(call: Call) -> None:
    """The job ends only when the loop releases it, so a blocked loop fails here."""
    release = threading.Event()
    app = FunctualizeApp("mcp-live")
    app.register_dynamic_job("wait", lambda: release.wait(timeout=5))

    async def session() -> Any:
        running = asyncio.ensure_future(call(app, "wait"))
        await asyncio.sleep(0)
        release.set()
        return await running

    assert asyncio.run(session())["return_value"] is True


class _Approval(BaseModel):
    ok: bool


def test_resuming_a_workflow_runs_it_off_the_event_loop() -> None:
    async def fetch() -> str:
        return "fetched"

    def publish() -> str:
        return asyncio.run(fetch())

    @workflow(
        steps=[Gate("approve", awaits=_Approval), Step(publish)],
        edges=[Edge("approve", "publish"), Edge("publish", END)],
    )
    def release() -> str:
        return "released"

    app = FunctualizeApp("mcp-resume")
    app.register_dynamic_job("publish", publish)
    app.register_dynamic_job("release", release)
    provider = WorkflowToolProvider(app)

    async def session() -> Any:
        await _run_job(app, "release")
        return await provider._resume_workflow(input={"ok": True})

    outcome = asyncio.run(session())
    assert "error" not in outcome, outcome
    assert outcome["status"].lower() in {"success", "completed"}, outcome
