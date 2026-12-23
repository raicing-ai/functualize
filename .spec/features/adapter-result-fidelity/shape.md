| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Proposed (revision 1) |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Base | `a01b4a33` (head of `master`; defects first measured at `c66b0e38`, re-measured here) |

## 1. Shape at a glance

A job's result reaches the caller whole, on every delivery adapter. Two adapters drop part of it
today; this shape fixes both and changes nothing else a caller can see.

1. **HTTP carries a returned model or dataclass as its fields**, at any depth, in the same JSON-safe
   form MCP already returns for the same value.
2. **MCP `run_job` and the async tools say that a run failed, and why**, with the reply and error
   rule the per-job tools already use: a failed, refused or timed-out run is `isError: true` and
   carries its reason.

```text
job returns  M(host="db1", free_gb=42)

  HTTP  return_value   now: "host='db1' free_gb=42"       after: {"host": "db1", "free_gb": 42}
  MCP   return_value   now: {"host": "db1", "free_gb": 42} after: unchanged

job raises  ValueError("host not found: db1")

  MCP run_job           now: isError false, status "failure", no error
                        after: isError true,  status "failure", error "host not found: db1"
  MCP <job's own tool>  now and after: isError true, status "failure", error "host not found: db1"
```

## 2. Problem and current reality (at `a01b4a33`)

Measured through the real adapters on a real `FunctualizeApp` with dynamically registered jobs —
HTTP through `HttpServerCore._execute_job`, MCP through a FastMCP in-memory client against the
registered tools, Lambda through `LambdaAdapter.make_handler`:

| Call | Now | Expected |
| --- | --- | --- |
| HTTP, job returns `M(host="db1", free_gb=42)` | `return_value: "host='db1' free_gb=42"` | `{"host": "db1", "free_gb": 42}` |
| HTTP, job returns `{"reports": [M(...)]}` | `{"reports": ["host='db1' free_gb=42"]}` | `{"reports": [{"host": "db1", "free_gb": 42}]}` |
| HTTP, job returns dataclass `D(host, when: date, colour: Enum)` | `"D(host='db1', when=datetime.date(2026, 12, 23), colour=<Colour.RED: 'red'>)"` | `{"host": "db1", "when": "2026-12-23", "colour": "red"}` |
| MCP `run_job`, same model / dataclass | fields, as in the right-hand column | unchanged |
| MCP `run_job`, job raises | `isError: false`, `status: "failure"`, no `error` | `isError: true`, `error: "host not found: db1"` |
| MCP `run_job`, argument refused (`count="not-a-number"` for `int`) | `isError: false`, `status: "invalid"`, no `error` | `isError: true`, `error: "Invalid value for 'count': …"` |
| MCP per-job tool, both cases above | `isError: true` with the reason | unchanged |
| MCP `get_execution_status`, failed async run | `isError: false`, `status: "failure"`, no `error` | the reason in `error` (see D3 for `isError`) |
| Lambda, job returns a model | `body` is the model object; `json.dumps(response)` raises `TypeError: Object of type M is not JSON serializable` | `body` is the fields (see D4) |

Causes:

- **HTTP.** `HttpServerCore._serialize_return_value`
  (`plugins/adapters/functualize-http/src/functualize_http/__init__.py`) handles `None`, scalars,
  lists, tuples and dicts, and turns everything else into text with `str(value)`.
- **MCP sync.** `MCPToolRegistry._run_job`
  (`plugins/adapters/functualize-mcp/src/functualize_mcp/_tools.py`) builds its reply from
  `status`, `return_value`, `duration_ms` and `metadata` and never reads `result.exception`. The
  engine reports a failed run by *returning* a result, not by raising, so its `except` branch does
  not run. It returns a plain `dict`, so FastMCP always answers `isError: false`.
- **MCP async.** `_run_async_worker` copies the status, return value and metadata but not the
  exception, so `get_execution_status` shows a failure with no reason.
- **The rule that is right.** `_execute_job` and `_is_error` in
  `plugins/adapters/functualize-mcp/src/functualize_mcp/_server.py`: a run whose status is
  `invalid`, `failure` or `timeout` carries `error: str(exception)`, and the tool answers
  `isError: true` with the reason as its text content; a gate's `tool_not_permitted` is not an error.
- **Lambda.** `_response` (`plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py`)
  puts the raw `result.return_value` into `body`.

## 3. Normative behaviour

### 3.1 Return values (HTTP, Lambda)

1. **One conversion rule.** The `return_value` an adapter puts on the wire is the JSON-safe form of
   the job's return value that MCP already returns for it: a Pydantic model or a dataclass becomes
   an object of its fields; a date, time or datetime becomes its ISO string; an enum becomes its
   value; a tuple becomes a list. The rule recurses, so a model inside a list inside a dict converts
   too.
2. **Plain values do not move.** `None`, strings, numbers, booleans, and lists and dicts of them
   arrive exactly as today, including the string form of non-string dict keys.
3. **No field form, same text as today.** A value the rule cannot convert (an arbitrary object)
   still arrives as `str(value)`, rather than failing the response.
4. **HTTP and MCP agree.** For the same job and arguments, HTTP `return_value` equals the
   `return_value` in MCP's structured reply.
5. **Lambda** applies the same rule to `body` (D4).

### 3.2 Failed runs (MCP generic tools)

6. **One rule, shared.** `run_job`, `run_job_async`/`get_execution_status` and the per-job tools
   decide "is this an error, and what is its reason" in one place, so they cannot drift apart again.
7. **`run_job` on a run that ended `failure`, `invalid` or `timeout`** answers `isError: true`. Its
   structured reply keeps `status`, `return_value`, `duration_ms` and `metadata`, and adds `error`
   with the reason (D1). Its text content is the reason.
8. **The reason is the message, never a traceback**: `str(exception)`, the same text the per-job tool
   and HTTP already send.
9. **A successful run is unchanged**: `isError: false` and the same structured reply as today.
10. **Async.** A failed async run records its reason; `get_execution_status` returns it in `error`
    once the run has ended (and `isError` per D3).

### 3.3 Unchanged

11. `tool_not_permitted` from a waiting gate: same reply, `isError: false`, on every door.
12. Cancelled scopes: `run_job` answers `error.code: "scope_cancelled"` exactly as today; an async run
    whose scope is cancelled still reports `status: "cancelled"` with its message.
13. Blocked workflows: `status: "blocked"`, `isError: false`, `metadata` carrying `workflow_scope`,
    as today.
14. HTTP status codes and the HTTP/Lambda `status` and `error` fields.
15. The per-job MCP tools' replies.
16. `run_job`'s replies for a job it never starts — `job_not_found`, `job_not_accessible`,
    `job_not_runnable` (D2).

## 4. Integration boundary

```text
BEFORE
  HTTP    _execute_job ─► _serialize_return_value ─► str(value) for anything not plain
  Lambda  _response    ─► body = raw return_value
  MCP     JobTool.run ─► _execute_job + _is_error ─► isError true + reason      (right)
          run_job     ─► own dict, no exception   ─► isError false, no reason   (wrong)
          async worker─► own copy, no exception   ─► status only                (wrong)

AFTER
  HTTP, Lambda ─► one shared JSON-safe conversion (the form MCP already returns)
  MCP JobTool.run, run_job, async worker ─► one shared "envelope + is it an error" rule
```

- Code stays inside the two adapter packages plus, if the conversion is shared between the HTTP and
  Lambda adapters, one place both may import under the existing import-linter contracts. Where it
  lives is a plan decision; this shape does not add a core output interface.
- No engine change: the engine already reports `status` and `exception` correctly.

## 5. Non-goals

- A general output interface for every surface.
- The terminal emitter writing a nested dataclass as text — the same kind of defect on another
  surface, handled separately.
- Changing what any surface does with a blocked workflow, a gate refusal or a cancelled scope.
- Which release carries this change; the changelog entry goes under the unreleased heading.

## 6. Acceptance and sabotage expectations

- **Real adapters, real app.** Regression tests run a real `FunctualizeApp` through the real HTTP
  handler, real MCP tools (through a FastMCP client, so `isError` is what a client sees) and the real
  Lambda handler — not the HTTP tests' plain-value stand-in result.
- **Return values.** A model, a dataclass, a model nested in a list in a dict, and a dataclass with a
  date and an enum give the same JSON over HTTP as MCP's structured reply. Plain values and dicts are
  unchanged. A Lambda response with a returned model survives `json.dumps`.
- **Failed runs.** `run_job` on a failing job, a refused argument and a timed-out run gives
  `isError: true` and the reason; a successful job is unchanged; a failed async job shows its reason
  in `get_execution_status`.
- **Unchanged rows.** Tests pin `tool_not_permitted`, a cancelled scope and a blocked workflow on
  `run_job` and the async path to today's replies.
- **Sabotage.** Each, applied alone, turns at least one test red: restoring the `str(value)`
  fallback for models; dropping the recursion (convert only the top level); dropping
  `result.exception` from the shared rule; letting `run_job` bypass the shared rule; letting the
  async worker bypass it; marking `tool_not_permitted` as an error.
- **Changelog.** Two caller-visible entries: HTTP (and Lambda, per D4) return values; MCP `run_job`
  and async failure reporting.

## 7. Open decisions

Each has a recommended answer; approving this shape at its SHA approves the recommendations unless
the approval says otherwise.

- **D1 — `error` shape on a failed `run_job`.** *Recommended:* a flat string,
  `error: "<reason>"`, beside the usual fields — byte-for-byte the per-job tool's reply, which is
  what "one shared rule" means. *Alternative:* `run_job`'s nested `error: {code, message}` shape
  (with a new code such as `job_failed`), consistent with `run_job`'s door refusals but different
  from the per-job tool.
- **D2 — `isError` on `run_job`'s other error replies.** *Recommended:* only results that report a
  run are changed (`failure`, `invalid`, `timeout`, plus `execution_error`, an exception escaping the
  engine, which is a failed run). `job_not_found`, `job_not_accessible`, `job_not_runnable` and
  `scope_cancelled` keep `isError: false` here and are left to the adapter's `isError` mapping table.
  *Alternative:* apply the per-job rule literally — every `error` reply except `tool_not_permitted`
  is `isError: true` — which also changes the cancelled-scope reply this shape keeps unchanged.
- **D3 — `isError` on `get_execution_status`.** *Recommended:* `isError: true` when the polled run
  ended `failure`, `invalid` or `timeout` (same rule as `run_job`), `false` while running and for
  success, blocked or cancelled. *Alternative:* always `isError: false` — the poll itself succeeded —
  with the reason only in `error`.
- **D4 — Lambda.** *Recommended:* fix it here with the same conversion, so `body` carries a returned
  model's fields and the response is JSON-encodable; plain values unchanged. *Alternative:* leave
  Lambda as is and file it separately.
