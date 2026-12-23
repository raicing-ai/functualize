"""`json_safe` — what a job's return value reads on the wire.

A symbol in a public package's `__all__` must have a caller under
`examples/` (`contributor/guides/adding-public-api.md` step 8; examples are
pytest-collected: the example **is** the end-to-end caller). This is that
caller for `functualize.types.json_safe` — the one conversion a job's
return value goes through before a delivery surface answers over HTTP or
Lambda.

The shape is the one a job author reads: your job returns anything — a
Pydantic model, a dataclass, a date, an enum — and the engine carries it
whole. `json_safe` is the rule the adapters apply to put it on the wire in
the JSON form MCP already returns for the same value, so HTTP, Lambda and
MCP cannot disagree. Call it directly when you build your own delivery
surface; the built-in adapters call it for you.

Run as a suite from the repository root:

    uv run pytest examples/standalone/return_wire/
"""

from __future__ import annotations

import asyncio
import datetime
import enum
import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import BaseModel

from functualize.app import FunctualizeApp
from functualize.types import json_safe


class HostReport(BaseModel):
    """A model a job returns."""

    host: str
    free_gb: int


class Colour(enum.Enum):
    RED = "red"


@dataclass(frozen=True)
class MachineStatus:
    """A dataclass a job returns, with scalars JSON cannot carry."""

    host: str
    when: datetime.date
    colour: Colour


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FunctualizeApp:
    project = tmp_path / "return-wire"
    project.mkdir()
    (project / ".functualize.toml").write_text("[run]\n")
    monkeypatch.chdir(project)
    wire_app = FunctualizeApp("return-wire")

    def machine_report(host: str) -> MachineStatus:
        return MachineStatus(
            host=host, when=datetime.date(2026, 12, 23), colour=Colour.RED
        )

    def nested_report(host: str) -> dict:
        return {"reports": [HostReport(host=host, free_gb=42)]}

    wire_app.register_dynamic_job("machine_report", machine_report)
    wire_app.register_dynamic_job("nested_report", nested_report)
    return wire_app


def test_the_rule_itself() -> None:
    """A model, a dataclass, a date and an enum each have a JSON form."""
    assert json_safe(HostReport(host="db1", free_gb=42)) == {
        "host": "db1",
        "free_gb": 42,
    }
    assert json_safe(
        MachineStatus(host="db1", when=datetime.date(2026, 12, 23), colour=Colour.RED)
    ) == {
        "host": "db1",
        "when": "2026-12-23",
        "colour": "red",
    }
    assert json_safe(datetime.date(2026, 12, 23)) == "2026-12-23"
    assert json_safe(Colour.RED) == "red"
    assert json_safe({"reports": [HostReport(host="db1", free_gb=42)]}) == {
        "reports": [{"host": "db1", "free_gb": 42}]
    }
    assert json_safe(None) is None
    assert json_safe(42) == 42  # noqa: PLR0124 — plain values pass through untouched


def test_the_http_door_applies_the_rule(app: FunctualizeApp) -> None:
    """`return_value` on the HTTP wire is the JSON-safe form."""
    from functualize_http import HttpServerCore

    status, body = asyncio.run(
        HttpServerCore(app).handle_request(
            "POST",
            "/jobs/nested_report/execute",
            json.dumps({"arguments": {"host": "db1"}}).encode(),
        )
    )
    assert status == 200
    assert body["return_value"] == {"reports": [{"host": "db1", "free_gb": 42}]}
    json.dumps(body)  # the whole response is JSON-encodable
