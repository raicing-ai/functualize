# Research — adapter-result-fidelity

Findings from authoring-time probes on this branch (`functualize` root
venv, `uv sync --all-packages`, fastmcp 3.x). Findings, not gates.

## P1 — MCP already converts return values to fields

A real `FunctualizeApp` with dynamically registered jobs, served through
`MCPToolRegistry.register_tools` on a FastMCP instance and called with an
in-memory `Client`:

- `run_job("model_report")` returning `M(host="db1", free_gb=42)` →
  structured `return_value: {"host": "db1", "free_gb": 42}`.
- nested `{"reports": [M(...)]}` →
  `{"reports": [{"host": "db1", "free_gb": 42}]}`.
- dataclass with `date` and `Enum` →
  `{"host": "db1", "when": "2026-12-23", "colour": "red"}`.

Confirms the shape's premise: the conversion HTTP must produce is exactly
MCP's form for models, dataclasses, ISO dates and enum values.

## P2 — `ToolResult` from a registered core tool carries isError

A plain `async def` registered with `mcp.add_tool(...)` may return
`fastmcp.tools.ToolResult(content=..., structured_content=..., is_error=True)`.
Through an in-memory `Client.call_tool(..., raise_on_error=False)` the caller
sees `isError: True`, the text content, and the structured reply. A client
that leaves `raise_on_error=True` sees the reason as a raised
`ToolError`. This is the mechanism `run_job` and `get_execution_status` will
use; the per-job `JobTool.run` already answers this way.

## P3 — the `except` branch is not the failure path

`MCPToolRegistry._run_job` reads `app.execute()`'s *returned* result; the
engine reports a failed run by returning a result with `status=failure` and
`exception` set, not by raising. Its `except Exception` branch
(`execution_error`) only covers exceptions escaping the engine. Same for
`_run_async_worker`, whose existing `error` recording only runs on a raise —
its `AsyncExecution.error` field is already present and
`_get_execution_status` already includes it when set. The fix is reading
`result.exception` on the returned-result path.

## P4 — HTTP/Lambda share an import surface

`functualize_http` and `functualize_lambda` both import only the public
`functualize.types` folder (verified by `grep`), and neither depends on the
other. The shared conversion therefore lands in
`functualize._types/return_wire.py` behind a `functualize.types` export —
the same pattern as `wire_value` and `http_status_for_status`, which both
adapters already import. `functualize_mcp` keeps its own serialization
(FastMCP's) and imports nothing from the new module.
