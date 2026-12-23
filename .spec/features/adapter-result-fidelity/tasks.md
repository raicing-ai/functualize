# Tasks — adapter-result-fidelity

Each task lists its file set `[F]` and the acceptance gate it must satisfy
against the code as it stands. Gates are run, not inferred (see spec.md AC-1
.. AC-9 for the command list).

### 1.1 — `json_safe` in the types layer `[F]` `src/functualize/_types/return_wire.py`, `src/functualize/types/__init__.py`, `tests/types/test_return_wire.py`

- New `functualize._types/return_wire.py`: `json_safe(value)` per contracts
  §1 (Enum before scalars; datetime/date/time → ISO; list/tuple → list;
  dict → `str(k)` keys; Pydantic-model duck-typing via callable
  `model_dump`; dataclass via `dataclasses.is_dataclass` + `__dict__`-free
  recursion; `str(value)` fallback). Stdlib only.
- Export from `functualize.types` + `__all__`.
- `tests/types/test_return_wire.py`: unit rows for every conversion-table
  row, recursion into list-in-dict-in-model, the `str` fallback for an
  arbitrary object, and plain values unchanged (identity, not equality of
  structure, for scalars).

- Acceptance: `uv run pytest tests/types/test_return_wire.py -q` green;
  `uv run ruff check src/functualize/_types/return_wire.py`,
  `uv run mypy src/` clean.

### 1.2 — MCP shared run-outcome rule `[F]` `plugins/adapters/functualize-mcp/src/functualize_mcp/_run_outcome.py`, `plugins/adapters/functualize-mcp/src/functualize_mcp/_tools.py`, `plugins/adapters/functualize-mcp/src/functualize_mcp/_server.py`

- New `_run_outcome.py`: `ERROR_STATUSES`, `wire_status`, `wire_metadata`,
  `outcome_envelope(result)` (adds `error: str(exception)` when the status
  is an error status and the result carries an exception),
  `is_failed_run(status)`.
- `_tools.py`: `_run_job` builds its reply with `outcome_envelope`; a failed
  run and an `execution_error` answer `ToolResult(is_error=True, ...)`
  (text = reason; structured reply unchanged from today's shape);
  `scope_cancelled`/door refusals unchanged plain dicts. `_run_async_worker`
  records `str(result.exception)` on the returned-result path when the
  status is an error status. `_get_execution_status` answers
  `ToolResult(is_error=True, ...)` when the polled run ended in an error
  status. `wire_status`/`wire_metadata` re-exported for `_server.py`.
- `_server.py`: `_ERROR_STATUSES` imported from `_run_outcome`;
  `_execute_job` builds its envelope with `outcome_envelope`;
  `_is_error` reads the shared status set (its `tool_not_permitted`
  carve-out unchanged).

- Acceptance: the module imports clean
  (`uv run python -c "import functualize_mcp._tools, functualize_mcp._server"`),
  existing suites still green:
  `uv run pytest tests/plugins/test_mcp_tools.py tests/plugins/test_mcp_server.py plugins/adapters/functualize-mcp/tests/test_server.py -q`
  (the per-job `_is_error` behaviour is covered by existing tests there and
  must not move).

### 2.1 — HTTP through the real adapter `[F]` `plugins/adapters/functualize-http/src/functualize_http/__init__.py`, `tests/adapters/test_http_adapter.py`, `tests/adapters/test_result_fidelity_cross_adapter.py`

- `_execute_job` calls `json_safe`; delete `_serialize_return_value`.
- Rewrite `tests/adapters/test_http_adapter.py`'s stand-in serializer tests
  (`test_serialize_*`) as real-adapter regressions: a real `FunctualizeApp`
  with dynamically registered model/dataclass/nested jobs, driven through
  `HttpServerCore.handle_request` (spec AC-1). Keep and adapt the plain-value
  rows and the arbitrary-object `str` fallback row.
- New `tests/adapters/test_result_fidelity_cross_adapter.py`: for the same
  job and arguments, HTTP `return_value` equals MCP `run_job`'s
  `return_value` (model, dataclass, nested model) — spec AC-2.

- Acceptance:
  `uv run pytest tests/adapters/test_http_adapter.py tests/adapters/test_result_fidelity_cross_adapter.py -q` green.

### 2.2 — Lambda body `[F]` `plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py`, `tests/adapters/test_lambda_adapter.py`

- `_response` sets `"body": json_safe(result.return_value)`.
- `tests/adapters/test_lambda_adapter.py`: a run returning a model yields a
  response that survives `json.dumps` with the fields as `body`; plain
  values unchanged (spec AC-3).

- Acceptance: `uv run pytest tests/adapters/test_lambda_adapter.py -q` green.

### 2.3 — MCP regression tests through the client `[F]` `plugins/adapters/functualize-mcp/tests/test_run_outcome.py`, `tests/plugins/test_mcp_tools.py`, `examples/standalone/return_wire/`

- New `plugins/adapters/functualize-mcp/tests/test_run_outcome.py`: a real
  `FunctualizeApp`, tools registered, in-memory FastMCP `Client` —
  `run_job` on a failing job / refused argument / timed-out run →
  `isError: true`, text = reason, structured `error` (AC-4); success
  unchanged; `execution_error` → `isError: true`; async failure reason in
  `get_execution_status` with `isError: true`, and `isError: false` while
  running / success / blocked / cancelled (AC-5); unchanged rows:
  `tool_not_permitted`, cancelled scope, blocked workflow, door refusals
  (AC-6).
- `tests/plugins/test_mcp_tools.py`: the async-failure test now drives the
  returned-result path (result with `status=failure` + `exception`), not
  only a raise.
- `examples/standalone/return_wire/`: a user-shaped caller for
  `json_safe` (public-API example rule, pytest-collected).

- Acceptance:
  `uv run pytest plugins/adapters/functualize-mcp/tests/test_run_outcome.py plugins/adapters/functualize-mcp/examples -q`
  green; `uv run pytest examples/standalone/return_wire -q` green.

### 3.1 — Changelog and docs `[F]` `CHANGELOG.md`, `docs/guides/mcp.md`

- Two caller-visible entries under `## [Unreleased]` (spec AC-8).
- `docs/guides/mcp.md`: one paragraph on `run_job` /
  `get_execution_status` failure reporting (isError + reason, and that the
  reason is never a traceback).

- Acceptance: prose review; no code claims beyond the tests above.

### 4.1 — Verification gate (checkpoint) `[F]` — none; read-only plus sabotage

- Gates: `uv run ruff check src/ tests/ plugins/`,
  `uv run ruff format --check src/ tests/ plugins/`, `uv run mypy src/`,
  `uv run lint-imports` (AC-9).
- Sabotage (AC-7), commit-first procedure of
  `contributor/guides/wiring-discipline.md` §3: restore `str(value)`
  fallback for models; drop the recursion; drop `result.exception` from
  `outcome_envelope`; let `run_job` bypass the shared rule; let the async
  worker bypass it; mark `tool_not_permitted` as an error — each must turn
  at least one test red, then `git checkout --` the sabotage.
- Wave-tier run of the touched directories.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["2.1", "2.2", "2.3"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["4.1"] }
  ]
}
```
