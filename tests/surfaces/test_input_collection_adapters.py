"""D13-D17/D28 adapter & wire-envelope witnesses for explicit input collection."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Annotated

import pytest
from examples.standalone.input_collection.input_collection import main as run_example
from functualize_http import HttpServerCore
from functualize_lambda import LambdaAdapter
from pydantic import BaseModel

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize.job import GroupOptions, PromptIfMissing, RunStatus
from functualize.types import request_from_envelope


class _WireGroup(GroupOptions, group="ops"):
    token: Annotated[str, PromptIfMissing()]
    dry_run: bool = False


class _WireCfg(BaseModel):
    region: Annotated[str, PromptIfMissing()]


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    project = tmp_path / "proj"
    (project / ".functualize").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    AppState.reset()
    yield
    AppState.reset()


def _wire_app(executed: list[str]) -> FunctualizeApp:
    app = FunctualizeApp(name="wire-adapters")

    def marked_job(
        target: Annotated[str, PromptIfMissing()],
        cfg: _WireCfg,
        opts: _WireGroup = None,  # type: ignore[assignment]
    ) -> str:
        executed.append(target)
        return f"{target}:{cfg.region}:{opts.dry_run}"

    def plain_job(count: int = 1) -> int:
        executed.append(f"plain:{count}")
        return count

    app.register_dynamic_job("marked-job", marked_job, config_class=_WireCfg)
    app.register_dynamic_job("plain-job", plain_job)
    return app


def test_standalone_input_collection_example_runs_cleanly() -> None:
    run_example()


def test_http_adapter_refuses_missing_marked_inputs_and_accepts_explicit_payload() -> (
    None
):
    executed: list[str] = []
    app = _wire_app(executed)
    server = HttpServerCore(app)

    status_missing, body_missing = asyncio.run(
        server.handle_request("POST", "/jobs/marked-job/execute", b"{}")
    )
    assert status_missing == 400
    assert body_missing["status"] == RunStatus.INVALID.value
    assert executed == []

    payload = json.dumps(
        {
            "arguments": {"target": "eu-1", "region": "frankfurt"},
            "group_option_values": {"token": "sec-1", "dry_run": True},
        }
    ).encode()
    status_ok, body_ok = asyncio.run(
        server.handle_request("POST", "/jobs/marked-job/execute", payload)
    )
    assert status_ok == 200
    assert body_ok["status"] == RunStatus.SUCCESS.value
    assert body_ok["return_value"] == "eu-1:frankfurt:True"
    assert executed == ["eu-1"]


def test_lambda_adapter_refuses_missing_marked_and_unused_group_options() -> None:
    executed: list[str] = []
    app = _wire_app(executed)
    adapter = LambdaAdapter()
    adapter(app)

    missing = adapter.run({"job": "marked-job"}, None)
    assert missing["statusCode"] == 400
    assert missing["status"] == RunStatus.INVALID.value
    assert executed == []

    unused_grp = adapter.run(
        {
            "job": "plain-job",
            "arguments": {"count": 2},
            "group_option_values": {"token": "extra"},
        },
        None,
    )
    assert unused_grp["statusCode"] == 400
    assert unused_grp["status"] == RunStatus.INVALID.value
    assert "Unused or unconsumed group option" in unused_grp["error"]
    assert executed == []

    ok = adapter.run(
        {
            "job": "marked-job",
            "arguments": {"target": "us-2", "region": "oregon"},
            "group_option_values": {"token": "sec-2"},
        },
        None,
    )
    assert ok["statusCode"] == 200
    assert ok["body"] == "us-2:oregon:False"
    assert executed == ["us-2"]


def test_wire_envelope_never_accepts_input_collector_or_file_selector_keys(
    tmp_path: Path,
) -> None:
    req = request_from_envelope(
        {"arguments": {}, "input_collector": {"type": "prompt"}},
        job_name="plain-job",
        surface="http",
    )
    assert req.input_collector is None

    app = _wire_app([])
    adapter = LambdaAdapter()
    adapter(app)
    for bad_key in ("input_collector", "selector_file"):
        rejected = adapter.run(
            {"job": "plain-job", "arguments": {}, bad_key: "x"},
            None,
        )
        assert rejected["statusCode"] == 400
        assert rejected["status"] == RunStatus.INVALID.value
        assert bad_key in rejected["error"]
