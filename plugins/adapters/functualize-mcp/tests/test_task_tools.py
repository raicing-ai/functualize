"""Coverage for `MCPTaskToolRegistry`, which had none.

The registry once probed the host for a `resolve` method and then for a
private tasks attribute, inside a bare `except Exception: pass`. Neither
attribute exists on `FunctualizeApp`, so the probe could only ever fall
through to the in-memory `Tasks()` below it — and no test noticed, because no
test reached `_get_tasks` at all. Breaking that constructor left the whole
suite green (plugin-host-protocol/T1 sabotage, 2026-09-17).

These tests close that hole. The first is the regression guard for the
deletion itself: the registry must serve tasks without touching the host.
"""

from __future__ import annotations

from typing import Annotated, Any

import pytest

pytest.importorskip("functualize_tasks")

from functualize_mcp._task_tools import MCPTaskToolRegistry  # noqa: E402

from functualize._discovery.group_options_extractor import (  # noqa: E402
    extract_group_options_fields,
)
from functualize.job import GroupOptions, PromptIfMissing, Stdout  # noqa: E402


class _OffPathOpts(GroupOptions, group="offpath"):
    env: Annotated[str, PromptIfMissing()] = "staging"


class HostileApp:
    """An app that raises on *any* attribute access.

    The registry reads nothing from its app, so it must survive this. Before
    the probe was deleted, `hasattr` swallowed the raise and the DI branch was
    skipped — the same observable outcome by accident rather than by design.
    """

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the task registry must not read app.{name}")


class RecordingMCP:
    """Captures what `register_tools` hands to FastMCP."""

    def __init__(self) -> None:
        self.tools: list[Any] = []

    def add_tool(self, fn: Any) -> None:
        self.tools.append(fn)


def test_registry_serves_tasks_without_reading_the_app() -> None:
    registry = MCPTaskToolRegistry(HostileApp())

    tasks = registry._get_tasks()

    assert tasks is not None
    assert registry._get_tasks() is tasks, "the capability is built once"


def test_register_tools_registers_the_four_task_tools() -> None:
    mcp = RecordingMCP()

    MCPTaskToolRegistry(HostileApp()).register_tools(mcp)

    assert [fn.__name__ for fn in mcp.tools] == [
        "add_task",
        "list_tasks",
        "update_task",
        "plan_tasks",
    ]


@pytest.mark.asyncio
async def test_add_then_list_round_trips_through_the_tools() -> None:
    registry = MCPTaskToolRegistry(HostileApp())

    added = await registry._add_task("write the missing test")
    listed = await registry._list_tasks()

    assert "task_id" in added, added
    titles = [t["title"] for t in listed["tasks"]]
    assert "write the missing test" in titles


@pytest.mark.asyncio
async def test_update_reports_a_missing_task_rather_than_raising() -> None:
    registry = MCPTaskToolRegistry(HostileApp())

    result = await registry._update_task("no-such-task", status="done")

    assert result.get("error") is not None, result


def test_mcp_schema_and_execution_enforce_explicit_input_collection(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D13-D17: MCP schema reflects admitted contract and tool execution never prompts."""
    import asyncio

    from functualize_mcp._server import JobTool
    from functualize_mcp._translator import JobToolTranslator

    from functualize._app.state import AppState
    from functualize.app.core import FunctualizeApp
    from functualize.app.utils import GroupOptionsSpec

    project = tmp_path / "mcp-proj"
    (project / ".functualize").mkdir(parents=True)
    home = tmp_path / "mcp-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    AppState.reset()
    try:
        ran: list[str] = []
        app = FunctualizeApp(name="mcp-door")

        def ship(
            out: Stdout,
            no_cache: Stdout,
            target: Annotated[str, PromptIfMissing()],
            cache: bool = False,
            opts: _OffPathOpts = None,  # type: ignore[assignment]
        ) -> str:
            ran.append(target)
            return f"{target}:{cache}:{opts.env}"

        app.register_dynamic_job("ship", ship)
        descriptor = app.job_registry.get_descriptor("ship")
        assert descriptor is not None

        group_spec = GroupOptionsSpec(
            group="offpath",
            class_name="_OffPathOpts",
            fields=extract_group_options_fields(_OffPathOpts),
            module_path=_OffPathOpts.__module__,
        )
        translator = JobToolTranslator(group_options={"offpath": group_spec})
        tool_def = translator.translate(descriptor)

        props = tool_def.input_schema["properties"]
        assert "target" in props
        assert "cache" in props
        assert "env" in props
        assert "no_cache" not in props
        assert "out" not in props
        assert "target" in tool_def.input_schema.get("required", [])
        assert "env" in tool_def.group_option_names

        tool = JobTool.for_job(tool_def, app)
        missing_res = asyncio.run(tool.run({}))
        assert missing_res.is_error is True
        assert missing_res.structured_content["status"] == "invalid"
        assert ran == []

        rejected_wire_key = asyncio.run(
            tool.run({"target": "eu-1", "input_collector": "bad"})
        )
        assert rejected_wire_key.is_error is True
        assert rejected_wire_key.structured_content["status"] == "invalid"
        assert ran == []

        ok_res = asyncio.run(tool.run({"target": "eu-1", "cache": True, "env": "prod"}))
        assert ok_res.is_error is False
        assert ok_res.structured_content["status"] == "success"
        assert ok_res.structured_content["return_value"] == "eu-1:True:prod"
        assert ran == ["eu-1"]
    finally:
        AppState.reset()
