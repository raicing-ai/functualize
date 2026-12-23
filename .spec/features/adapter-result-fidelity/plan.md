# Plan — adapter-result-fidelity

## Alignment

- Shape: `.spec/features/adapter-result-fidelity/shape.md`, approved at
  `43dcf14c7fd698e25ac8549f1b5098568178250e` (branch
  `sdd/adapter-result-fidelity`, base `a01b4a33` on `master`).
- Approval: the issue's reporter approved that SHA in comment
  `01a2a29d-cf72-7851-9d5b-68c52703b3c3` ("approved at
  43dcf14c7fd698e25ac8549f1b5098568178250e.",
  2026-12-23T11:16:20Z); `Shape state = approved` and the issue's
  `Shape intent` permalink point at the same SHA.
- The shape's open decisions D1–D4 are approved with their recommendations:
  D1 flat `error: "<reason>"`; D2 only run-reporting replies become errors,
  `job_not_found`/`job_not_accessible`/`job_not_runnable`/`scope_cancelled`
  keep `isError: false`; D3 `isError: true` on `get_execution_status` when
  the polled run ended in an error status; D4 Lambda fixed here.

## Retrieval

- P1–P4 in `research.md`: MCP's serialization (measured through a real
  FastMCP client), the `ToolResult` mechanism for the core tools, the
  returned-result failure path, and the import surface the shared converter
  needs.
- Blast radius (`rg` over the touched symbols):
  - `HttpServerCore._serialize_return_value` — called once, in
    `_execute_job` (plugins/adapters/functualize-http/src/functualize_http/__init__.py:216).
    Its direct unit tests in `tests/adapters/test_http_adapter.py`
    (`test_serialize_*`) test the implementation being replaced and are
    rewritten as real-adapter regressions (spec AC-1), not re-pinned.
  - `wire_status` / `wire_metadata` — defined in `functualize_mcp/_tools.py`,
    imported by `_server.py`. They move to the shared module
    `functualize_mcp/_run_outcome.py` with re-exports in `_tools.py` so
    `_server.py`'s import keeps working and the shared rule sits in one file.
  - `_ERROR_STATUSES` — defined in `_server.py`, read by `_is_error` and
    `_execute_job`. Moves to `_run_outcome.py` as the single home of the
    error-status vocabulary.
  - Lambda `body` — set once in `_response`
    (plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py:203).

## Design skills consulted

`python-design-patterns` (repo skill): the change is *duplicated code* removal
by extraction — three copies of "how a run reads on the wire" become one
`_run_outcome` module consumed by all MCP doors, and two copies of "make a
return value JSON-safe" become one `json_safe`. No new pattern introduced;
Adapter stays as-is (the adapters keep their own reply envelopes).

## BEFORE

```text
  [boundaries: adapters import public functualize.types only]

functualize_http/__init__.py          functualize_lambda/__init__.py
  HttpServerCore._execute_job           _response(result)
    "return_value": _serialize_return_value(    "body": result.return_value   # RAW
        result.return_value)  # str(v) fallback for models, dataclasses,
                               # dates, enums — and no recursion into them
                               # (duplicate of MCP's conversion, drifted)

functualize_mcp/_tools.py             functualize_mcp/_server.py
  MCPToolRegistry._run_job              _ERROR_STATUSES (private copy)
    envelope: status/return_value/        JobTool.run ─► _execute_job
      duration_ms/metadata                        + _is_error ─► isError true
      NEVER reads result.exception                + error: str(exception)  (right)
    ─► FastMCP answers isError: false
  _run_async_worker
    copies status/return_value/metadata,
    NEVER reads result.exception
    ─► get_execution_status: failure, no reason
  (wire_status / wire_metadata live here; _server imports them)
```

Smells the BEFORE carries: **duplicated code** (the JSON-safe conversion
exists in MCP's serializer and is faked by `str()` in HTTP; the run-error
rule exists in `_server.py` and is absent in `_tools.py`); **shotgun surgery
waiting to happen** (a new error status must be added to two files, and one
of them will be forgotten — that is the defect).

## AFTER

```text
functualize._types/return_wire.py      (new; stdlib only, zero deps)
  json_safe(value) ── the one JSON-safe rule: models/dataclasses → fields,
  date/time/datetime → ISO string, Enum → value, tuple → list, recursive;
  plain values unchanged; str(value) fallback. _types imports stdlib only ✓

functualize.types/__init__.py          (public export + __all__)
  json_safe ── imported by both adapters (they already import this folder)

functualize_http/__init__.py           functualize_lambda/__init__.py
  _execute_job: "return_value": json_safe(result.return_value)
                                        _response: "body": json_safe(...)

functualize_mcp/_run_outcome.py        (new; the one run-outcome rule)
  ERROR_STATUSES = {invalid, failure, timeout}
  wire_status / wire_metadata           (moved here; _tools re-exports)
  outcome_envelope(result) ── shared reply: status/return_value/duration_ms/
      metadata + error: str(exception) when status is an error status
  is_failed_run(status) ── the "is this a failed run" decision

functualize_mcp/_tools.py              functualize_mcp/_server.py
  _run_job: outcome_envelope(result);     _ERROR_STATUSES re-imported from
    failed run ─► ToolResult(is_error)     _run_outcome (one home)
    execution_error ─► ToolResult(is_error) _execute_job: outcome_envelope(...)
  _run_async_worker: records error         _is_error: same decision, reads
    from result.exception on the            the same ERROR_STATUSES
    returned-result path
  _get_execution_status: failed run ─► ToolResult(is_error)
```

Dependency direction: `_run_outcome` imports `_tools`' old helpers' logic —
no. Direction is one-way: `_tools` and `_server` import `_run_outcome`;
`_run_outcome` imports `functualize._types` vocabulary only. No peer-layer
cross-import inside the plugin package (same package, no linter contract
between its modules). Adapters → `functualize.types` (public folder) —
already legal, `lint-imports` clean at authoring time.

Boundary crossings: adapters read `functualize.types.json_safe` (public —
legal); nothing internal imports public; `_types` stays stdlib-only.

## Surviving smells

- **Primitive obsession / flat `error` string (D1)** — `run_job`'s failed-run
  reply carries `error: "<reason>"` as a flat string while its door refusals
  carry nested `error: {code, message}`. Accepted: the shape's D1
  recommends the flat form so the three doors answer identically; a second
  shape would reintroduce drift. No maintainer review needed.
- **`str(value)` fallback remains** for unconvertible objects (shape §3.1.3).
  Accepted: refusing the response would trade one defect for another. The
  saboteur test pins that models no longer hit it. No maintainer review
  needed.

## Files to change

- `src/functualize/_types/return_wire.py` (new) — `json_safe`.
- `src/functualize/types/__init__.py` — export + `__all__`.
- `plugins/adapters/functualize-http/src/functualize_http/__init__.py` —
  use `json_safe`; delete `_serialize_return_value`.
- `plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py` —
  `body` uses `json_safe`.
- `plugins/adapters/functualize-mcp/src/functualize_mcp/_run_outcome.py`
  (new) — the shared rule.
- `plugins/adapters/functualize-mcp/src/functualize_mcp/_tools.py` —
  `run_job`/async/`get_execution_status` through the shared rule;
  `wire_status`/`wire_metadata` re-exported.
- `plugins/adapters/functualize-mcp/src/functualize_mcp/_server.py` —
  `_execute_job` uses `outcome_envelope`; `_ERROR_STATUSES` moves.
- `tests/types/test_return_wire.py` (new); `tests/adapters/test_http_adapter.py`
  (rewrite the stand-in serializer tests as real-adapter regressions);
  `tests/adapters/test_result_fidelity_cross_adapter.py` (new, AC-2);
  `tests/adapters/test_lambda_adapter.py`; `tests/plugins/test_mcp_tools.py`
  (async failure reason via returned result; unchanged rows);
  `plugins/adapters/functualize-mcp/tests/test_run_outcome.py` (new, AC-4/5/6
  through a FastMCP in-memory client).
- `examples/standalone/return_wire/` (new) — public-API example caller for
  `json_safe`.
- `CHANGELOG.md`, `docs/guides/mcp.md` (failure semantics of `run_job` /
  `get_execution_status`).

## Risks

- **HTTP/MCP agreement on exotic values.** FastMCP's serializer and
  `json_safe` could disagree on a value outside the measured set (AC-2 pins
  the measured ones). Mitigation: AC-2's comparison test is the contract;
  anything outside it is not claimed.
- **`ToolResult` from `mcp.add_tool`** — verified by probe P2 against the
  installed fastmcp; the range is `>=3.4,<5`. If a future bump drops the
  special case, AC-4's client test fails loudly.
- **Lambda `json.dumps` now succeeds where it used to raise** — the handler
  previously raised `TypeError` for a model body; nothing pinned that
  behaviour (`tests/adapters/test_lambda_adapter.py` has no such test), so
  the change is caller-visible-only in the good direction (shape D4).

## Reachability (wiring discipline)

Every changed path is reached through a production entrypoint exercised by
the new tests: HTTP — `HttpServerCore.handle_request` is the adapter's
serving path (cli `func serve`-style HTTP); MCP — the tools are registered
on the FastMCP server that `func mcp serve` runs; Lambda — `_response` is
both handler shapes' return path. The sabotage step (AC-7) proves each test
watches its path by breaking the code and watching the test fail.
