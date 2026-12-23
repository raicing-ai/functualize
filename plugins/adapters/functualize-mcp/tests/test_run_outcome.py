"""``run_job`` and the async pair through a real FastMCP client.

The rows the per-job tools already satisfy (``test_server.py``) applied to
the generic doors — the two that dropped the reason. Every call here goes
through ``MCPToolRegistry.register_tools`` on a FastMCP instance and an
in-memory ``Client``, so ``isError`` is what a caller actually reads, not
what an envelope looks like in a unit test (feature:
adapter-result-fidelity, spec AC-4..AC-6).
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastmcp import Client, FastMCP
from functualize_mcp._config import MCPConfig
from functualize_mcp._tools import MCPToolRegistry
from functualize._types.errors import ScopeCancelledError
from functualize._types.enums import RunStatus
from functualize.app.core import FunctualizeApp

# ── Real app: the failure paths the engine returns, never raises ────────


class _FailureApp:
    """Real ``FunctualizeApp`` with the run outcomes injected."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        project = tmp_path / "run-outcome"
        project.mkdir()
        (project / ".functualize.toml").write_text("[run]\n")
        monkeypatch.chdir(project)
        self._app = FunctualizeApp("run-outcome")

        def failing(host: str) -> dict:
            raise ValueError("host not found: db1")

        def counted(count: int) -> int:
            return count

        def quick() -> str:
            return "done"

        def slow() -> str:
            time.sleep(2)
            return "slow"

        for name, fn in [
            ("failing", failing),
            ("counted", counted),
            ("quick", quick),
            ("slow", slow),
        ]:
            self._app.register_dynamic_job(name, fn)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._app, name)


@pytest.fixture
def failure_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _FailureApp:
    return _FailureApp(tmp_path, monkeypatch)


def _served(app: Any) -> FastMCP:
    mcp = FastMCP("run-outcome")
    MCPToolRegistry(app, config=MCPConfig()).register_tools(mcp)
    return mcp


def _call(
    mcp: FastMCP, tool: str, arguments: dict[str, Any] | None = None
) -> Any:
    async def call() -> Any:
        async with Client(mcp) as client:
            return await client.call_tool(
                tool, arguments or {}, raise_on_error=False
            )

    return asyncio.run(call())


def test_a_failed_run_is_an_error_with_its_reason(failure_app: Any) -> None:
    result = _call(
        _served(failure_app), "run_job", {"name": "failing", "arguments": {"host": "db1"}}
    )
    assert result.is_error is True
    assert result.content[0].text == "host not found: db1"
    reply = result.structured_content
    assert reply["status"] == "failure"
    assert reply["error"] == "host not found: db1"
    assert "duration_ms" in reply and "metadata" in reply


def test_a_refused_argument_is_an_error_with_its_reason(
    failure_app: Any,
) -> None:
    result = _call(
        _served(failure_app),
        "run_job",
        {"name": "counted", "arguments": {"count": "not-a-number"}},
    )
    assert result.is_error is True
    assert result.structured_content["status"] == "invalid"
    assert "Invalid value for 'count'" in result.structured_content["error"]


def test_a_successful_run_is_not_an_error(failure_app: Any) -> None:
    result = _call(
        _served(failure_app), "run_job", {"name": "quick", "arguments": {}}
    )
    assert result.is_error is False
    assert result.structured_content["status"] == "success"
    assert "error" not in result.structured_content


def test_an_execution_error_is_an_error() -> None:
    """An exception escaping the engine is a failed run too (D2).

    The engine never lets a job's own exception escape — a failing job is a
    returned failure result, the row above. This row pins the reply for the
    path that does escape: ``app.execute`` itself raising.
    """

    def _descriptor() -> SimpleNamespace:
        return SimpleNamespace(
            name="outside",
            docstring="Fails.",
            requires_tty=False,
            declaration=SimpleNamespace(
                tags=[],
                visibility=None,
                extra_description=None,
                examples=None,
                category=None,
            ),
        )

    class _App:
        def get_jobs(self) -> list[SimpleNamespace]:
            return [_descriptor()]

        def get_job(self, name: str) -> SimpleNamespace:
            return _descriptor()

        def execute(self, request: Any) -> Any:
            raise RuntimeError("outside the engine")

    result = asyncio.run(
        MCPToolRegistry(_App(), config=MCPConfig())._run_job("outside")
    )
    assert result.is_error is True
    assert result.structured_content["error"]["code"] == "execution_error"
    assert "outside the engine" in result.content[0].text


def test_a_timed_out_run_is_an_error_with_its_reason() -> None:
    """A returned ``timeout`` result carries its exception as the reason.

    The engine's timeout path is exercised end to end elsewhere; this row
    pins the door's rendering of it — the shape that was lost when the door
    never read ``result.exception`` — on a result shaped like the engine's.
    """
    descriptor = SimpleNamespace(
        name="anything",
        docstring="Times out.",
        requires_tty=False,
        declaration=SimpleNamespace(
            tags=[],
            visibility=None,
            extra_description=None,
            examples=None,
            category=None,
        ),
    )

    class _Result:
        status = RunStatus.TIMEOUT
        return_value: Any = None
        duration_ms = 1200.0
        metadata: dict[str, Any] = {}
        exception = RuntimeError("timed out after 1.2s")

    class _App:
        def get_jobs(self) -> list[SimpleNamespace]:
            return [descriptor]

        def get_job(self, name: str) -> SimpleNamespace:
            return descriptor

        def execute(self, request: Any) -> _Result:
            return _Result()

    registry = MCPToolRegistry(_App(), config=MCPConfig())
    result = asyncio.run(registry._run_job("anything"))

    assert result.is_error is True
    assert result.content[0].text == "timed out after 1.2s"
    assert result.structured_content["status"] == "timeout"
    assert result.structured_content["error"] == "timed out after 1.2s"


# ── The async pair ──────────────────────────────────────────────────────


def test_a_failed_async_run_reports_its_reason(failure_app: Any) -> None:
    mcp = _served(failure_app)
    started = _call(mcp, "run_job_async", {"name": "failing", "arguments": {"host": "db1"}})
    execution_id = started.structured_content["execution_id"]
    deadline = time.time() + 10
    while time.time() < deadline:
        status = _call(mcp, "get_execution_status", {"execution_id": execution_id})
        if status.structured_content["status"] != "running":
            break
        time.sleep(0.05)
    assert status.is_error is True
    assert status.content[0].text == "host not found: db1"
    reply = status.structured_content
    assert reply["status"] == "failure"
    assert reply["error"] == "host not found: db1"


def test_a_running_poll_is_not_an_error(failure_app: Any) -> None:
    mcp = _served(failure_app)
    started = _call(mcp, "run_job_async", {"name": "slow"})
    status = _call(
        mcp, "get_execution_status", {"execution_id": started.structured_content["execution_id"]}
    )
    assert status.is_error is False
    assert status.structured_content["status"] == "running"


def test_a_successful_poll_is_not_an_error(failure_app: Any) -> None:
    mcp = _served(failure_app)
    started = _call(mcp, "run_job_async", {"name": "quick"})
    execution_id = started.structured_content["execution_id"]
    deadline = time.time() + 10
    while time.time() < deadline:
        status = _call(mcp, "get_execution_status", {"execution_id": execution_id})
        if status.structured_content["status"] != "running":
            break
        time.sleep(0.05)
    assert status.is_error is False
    assert status.structured_content["status"] == "success"
    assert "error" not in status.structured_content


# ── Unchanged rows (AC-6) ───────────────────────────────────────────────


def _descriptor(name: str) -> SimpleNamespace:
    """A visible descriptor for the door-level stubs below."""
    return SimpleNamespace(
        name=name,
        docstring="Stub.",
        requires_tty=False,
        declaration=SimpleNamespace(
            tags=[],
            visibility=None,
            extra_description=None,
            examples=None,
            category=None,
        ),
    )


class _RefusingGate:
    """A gate policy that refuses everything, in the policy's flat shape."""

    def permitted(self, job_name: str) -> bool:
        return False

    def refusal(self, job_name: str) -> dict[str, Any]:
        return {
            "error": "tool_not_permitted",
            "message": f"Job '{job_name}' is not permitted while a gate waits.",
            "allowed_tools": [],
        }


class _CancelledApp:
    """An app whose run answers with a cancelled scope."""

    def __init__(self) -> None:
        self.executed = 0

    def get_jobs(self) -> list[SimpleNamespace]:
        return [_descriptor("cancelled")]

    def get_job(self, name: str) -> SimpleNamespace:
        return _descriptor(name)

    def execute(self, request: Any) -> Any:
        self.executed += 1
        raise ScopeCancelledError("scope was cancelled")


class _BlockedApp:
    """An app whose run pauses at a gate — status blocked, never an error."""

    class _Result:
        status = RunStatus.BLOCKED
        return_value: Any = None
        duration_ms = 3.0
        metadata = {"workflow_scope": "scope-1", "blocked_on": "gate"}

    def get_jobs(self) -> list[SimpleNamespace]:
        return [_descriptor("blocked")]

    def get_job(self, name: str) -> SimpleNamespace:
        return _descriptor(name)

    def execute(self, request: Any) -> _BlockedApp._Result:
        return _BlockedApp._Result()


def _registry(app: Any, gate_policy: Any = None) -> MCPToolRegistry:
    return MCPToolRegistry(app, config=MCPConfig(), gate_policy=gate_policy)


def test_a_gate_refusal_is_not_an_error() -> None:
    result = asyncio.run(_registry(_BlockedApp(), _RefusingGate())._run_job("blocked"))
    assert isinstance(result, dict)
    assert result["error"]["code"] == "tool_not_permitted"


def test_a_cancelled_scope_is_not_an_error() -> None:
    app = _CancelledApp()
    result = asyncio.run(_registry(app)._run_job("cancelled"))
    assert isinstance(result, dict)
    assert result["error"]["code"] == "scope_cancelled"
    assert app.executed == 1


def test_a_blocked_workflow_is_not_an_error() -> None:
    result = asyncio.run(_registry(_BlockedApp())._run_job("blocked"))
    assert isinstance(result, dict)
    assert result["status"] == "blocked"
    assert result["metadata"]["workflow_scope"] == "scope-1"


def test_an_async_cancelled_scope_is_not_an_error() -> None:
    app = _CancelledApp()
    registry = _registry(app)
    started = asyncio.run(registry._run_job_async("cancelled"))
    execution_id = started["execution_id"]
    time.sleep(0.3)
    result = asyncio.run(registry._get_execution_status(execution_id))
    assert isinstance(result, dict)
    assert result["status"] == "cancelled"
