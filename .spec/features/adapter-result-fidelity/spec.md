# Feature: adapter-result-fidelity

Parent: `.spec/features/adapter-result-fidelity/shape.md` (approved at
`43dcf14c7fd698e25ac8549f1b5098568178250e`). This spec atomizes the shape's
normative behaviour (§3) into testable requirements. Jira mirror: the two
defects and their measurements live there; keep both in step.

## Problem

Two delivery adapters drop part of a job's result on the way to the caller.
The job behaves correctly; the adapter loses information.

1. **HTTP** turns a returned Pydantic model or dataclass into `str(value)`,
   at the top level and at every nesting level, while MCP returns the same
   value as its fields.
2. **MCP `run_job` and the async tools** never read `result.exception`, so a
   run that ended `failure`, `invalid` or `timeout` is answered with
   `isError: false`, `status: "failure"` and no reason anywhere.

## User stories

- As an HTTP caller, I read a returned model's fields out of
  `return_value`, at any depth, exactly as an MCP caller does for the same
  job.
- As an MCP agent, I read `isError` to decide whether my `run_job` call
  worked, and read the reason from the reply when it did not — the same
  way the per-job tools already answer.
- As an async MCP caller, `get_execution_status` tells me why a run failed,
  not merely that it failed.

## Behaviour

### R1 — One JSON-safe conversion (HTTP, Lambda)

The `return_value` an HTTP or Lambda response carries is the JSON-safe form
MCP already returns for the same value:

- a Pydantic model or a dataclass becomes an object of its fields;
- a `date`, `time` or `datetime` becomes its ISO string;
- an `Enum` becomes its value;
- a tuple becomes a list;
- the rule recurses (a model inside a list inside a dict converts);
- `None`, strings, numbers, booleans, and lists/dicts of plain values
  arrive unchanged, including `str(key)` for non-string dict keys;
- a value the rule cannot convert still arrives as `str(value)`, never a
  failed response.

Applies to HTTP `_execute_job`'s `return_value` and Lambda `_response`'s
`body`.

### R2 — One run-outcome rule (MCP)

`run_job`, `run_job_async`/`get_execution_status` and the per-job tools
decide "is this an error, and what is its reason" from one shared rule:

- a finished run whose status is `invalid`, `failure` or `timeout` is
  `isError: true`; its structured reply keeps `status`, `return_value`,
  `duration_ms`, `metadata` and adds `error: str(exception)`; its text
  content is the reason;
- `run_job`'s `execution_error` reply (an exception escaping the engine)
  is also `isError: true`, with its existing nested `error` reply as
  structured content;
- a successful run is unchanged (`isError: false`, same reply);
- the reason is `str(exception)`, never a traceback.

Async: a failed async run records its reason;
`get_execution_status` returns it in `error` once the run has ended, and
answers `isError: true` when the polled run ended `invalid`, `failure` or
`timeout` (false while running, and for success, blocked or cancelled).

### R3 — Unchanged rows

These keep today's reply and `isError: false` on every door they appear on:

- `tool_not_permitted` from a waiting gate;
- cancelled scopes (`error.code: "scope_cancelled"`);
- blocked workflows (`status: "blocked"`, `metadata` carrying
  `workflow_scope`);
- `run_job`'s refusals for a job it never starts: `job_not_found`,
  `job_not_accessible`, `job_not_runnable`;
- HTTP status codes and the HTTP/Lambda `status`/`error` fields;
- the per-job MCP tools' replies;
- MCP `return_value` for a model — already fields today.

## Acceptance criteria

Each is executable; the command is run at authoring time or during Execute,
and the task's `[F]` matches its hit set.

- **AC-1** Real-adapter HTTP regression: through `HttpServerCore._execute_job`
  driven by a real `FunctualizeApp` with dynamically registered jobs, a
  model, a dataclass (with a `date` and an `Enum` field), a model nested in
  a list in a dict, and plain values give the fields/dates/enums/scalars in
  the JSON-safe form. Not the test file's stand-in result.
  `uv run pytest tests/adapters/test_http_adapter.py -q`
- **AC-2** HTTP and MCP agree: for the same job and arguments, HTTP
  `return_value` equals MCP `run_job`'s `return_value` for a model, a
  dataclass, and a nested model.
  `uv run pytest tests/adapters/test_result_fidelity_cross_adapter.py -q`
- **AC-3** Lambda: a `_response` for a run returning a model survives
  `json.dumps`, with the fields as `body`; plain values unchanged.
  `uv run pytest tests/adapters/test_lambda_adapter.py -q`
- **AC-4** MCP failure rows: through a FastMCP in-memory client against the
  registered tools, `run_job` on a failing job, a refused argument and a
  timed-out run answers `isError: true` with the reason as its text content
  and `error` in the structured reply; a successful job is unchanged
  (`isError: false`, no `error`); an `execution_error` is `isError: true`.
  `uv run pytest plugins/adapters/functualize-mcp/tests/test_run_outcome.py -q`
- **AC-5** Async: a failed async run's reason appears in
  `get_execution_status` with `isError: true`; a running, successful,
  blocked and cancelled poll keep `isError: false`.
  same command as AC-4.
- **AC-6** Unchanged rows: `tool_not_permitted`, a cancelled scope and a
  blocked workflow on `run_job` and the async path answer as today.
  same command as AC-4, plus `uv run pytest tests/plugins/test_mcp_tools.py -q`
- **AC-7** Sabotage: each applied alone turns at least one test red —
  restoring the `str(value)` fallback for models; dropping the recursion
  (top level only); dropping `result.exception` from the shared rule; letting
  `run_job` bypass the shared rule; letting the async worker bypass it;
  marking `tool_not_permitted` as an error. Procedure:
  `contributor/guides/wiring-discipline.md` §3 — commit first, sabotage,
  restore.
- **AC-8** Changelog: two caller-visible entries under Unreleased — HTTP
  (and Lambda) return values; MCP `run_job` and async failure reporting.
- **AC-9** Gates: `uv run ruff check src/ tests/ plugins/`,
  `uv run ruff format --check src/ tests/ plugins/`, `uv run mypy src/`,
  `uv run lint-imports` all pass.

## Non-goals

- A general output interface for all surfaces (funccloud gap G-19).
- The terminal emitter's nested-dataclass-as-text defect (tracked separately).
- Gate refusals, cancelled scopes and blocked workflows' semantics.
- Which release carries the change; the changelog entry goes under
  Unreleased.
