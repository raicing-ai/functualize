"""HTTP and MCP agree on a job's return value — spec AC-2, shape §3.1.4.

For the same job and arguments, HTTP's ``return_value`` must equal the
``return_value`` in MCP ``run_job``'s structured reply. They did not: HTTP
answered with ``str(value)`` where MCP answered with the value's fields —
the defect adapter-result-fidelity closes. Both doors run here through
their real adapters against one real ``FunctualizeApp``, so the comparison
is between the forms a caller actually receives.
"""

from __future__ import annotations

import asyncio
import datetime
import enum
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client, FastMCP
from functualize_http import HttpServerCore
from functualize_mcp._config import MCPConfig
from functualize_mcp._tools import MCPToolRegistry
from pydantic import BaseModel

from functualize.app.core import FunctualizeApp


class HostReport(BaseModel):
    host: str
    free_gb: int


class Colour(enum.Enum):
    RED = "red"


@dataclass(frozen=True)
class MachineStatus:
    host: str
    when: datetime.date
    colour: Colour


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FunctualizeApp:
    project = tmp_path / "fidelity"
    project.mkdir()
    (project / ".functualize.toml").write_text("[run]\n")
    monkeypatch.chdir(project)
    app = FunctualizeApp("fidelity")

    def model_report(host: str) -> HostReport:
        return HostReport(host=host, free_gb=42)

    def dataclass_report(host: str) -> MachineStatus:
        return MachineStatus(
            host=host, when=datetime.date(2026, 12, 23), colour=Colour.RED
        )

    def nested_report(host: str) -> dict:
        return {"reports": [HostReport(host=host, free_gb=42)]}

    for name, fn in [
        ("model_report", model_report),
        ("dataclass_report", dataclass_report),
        ("nested_report", nested_report),
    ]:
        app.register_dynamic_job(name, fn)
    return app


def _http_return_value(app: FunctualizeApp, job: str) -> Any:
    status, body = asyncio.run(
        HttpServerCore(app).handle_request(
            "POST",
            f"/jobs/{job}/execute",
            json.dumps({"arguments": {"host": "db1"}}).encode(),
        )
    )
    assert status == 200
    return body["return_value"]


def _mcp_return_value(app: FunctualizeApp, job: str) -> Any:
    registry = MCPToolRegistry(app, config=MCPConfig())
    mcp = FastMCP("fidelity")
    registry.register_tools(mcp)

    async def call() -> Any:
        async with Client(mcp) as client:
            result = await client.call_tool(
                "run_job",
                {"name": job, "arguments": {"host": "db1"}},
                raise_on_error=False,
            )
        assert result.is_error is False
        return result.structured_content["return_value"]

    return asyncio.run(call())


@pytest.mark.parametrize(
    "job",
    ["model_report", "dataclass_report", "nested_report"],
)
def test_http_return_value_equals_mcp_return_value(
    app: FunctualizeApp, job: str
) -> None:
    """Same job, same arguments: both doors hand over the same fields."""
    assert _http_return_value(app, job) == _mcp_return_value(app, job)
