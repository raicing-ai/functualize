# Plan

## Architecture

```
BEFORE
 _events/hooks, bus, middleware_stack ── register(any callable)      call -> coroutine dropped
 _engine/executor ─ _execute_lifecycle ─ body() -> coroutine ─────── SUCCESS
 functualize_mcp ── async tool ── app.execute() on the event loop

AFTER
 _primitives/async_functions   (foundation; stdlib only)
     ▲            ▲
     │            └── _engine/executor, _engine/middleware, _engine/workflow_validation
     └── _events/hooks, bus, middleware_stack
 functualize_mcp ── async tool ── asyncio.to_thread(app.execute)     (as functualize_http does)
```

Every arrow points from a peer layer to the foundation, so all import contracts hold.

Smells BEFORE: none structural; the defect is a missing check. Skill consulted:
`python-design-patterns`. No refactoring catalogue was available.

## Approach

- One predicate and one message per kind of callable, in `_primitives/async_functions.py`.
- Jobs are refused at run time, not at discovery or decoration: refusing either of those would
  take down the other jobs of the file (AC-6). The check sits right after materialization, and
  uses the existing `_failure_before_execution`.
- The result check sits in `_call_recording_escape`, the one place a body runs.
- Hooks, subscribers and middleware are refused at registration, where the traceback points at
  the author's line.

## Surviving smells

None. The registration check is one call in five `register` methods; a shared base class for
unrelated registries would cost more than the repetition. No maintainer review needed.

## Risks

- Jobs over MCP can now overlap. Independent runs already overlap over HTTP.
- `asyncio.to_thread` copies context variables, so a run keeps its interaction grant (ADR-048).
