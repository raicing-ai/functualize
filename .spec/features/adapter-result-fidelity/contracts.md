# Contracts — adapter-result-fidelity

External interfaces only. Internal types live in `plan.md`.

## 1. New public export — `functualize.types.json_safe`

```python
from functualize.types import json_safe

def json_safe(value: Any) -> Any: ...
```

The one conversion rule (spec R1). Implemented in
`functualize._types/return_wire.py`; `functualize/types/__init__.py`
re-exports it and adds it to `__all__`. Public-API rule:
`contributor/guides/adding-public-api.md` step 8 — exercised by an example
under `examples/standalone/` and by the adapters' regression tests.

Conversion table:

| In | Out |
|---|---|
| `None`, `str`, `int`, `float`, `bool` | itself |
| `Enum` | its `value`, converted by the same rule |
| `datetime`, `date`, `time` | `value.isoformat()` |
| `list`, `tuple` | list of converted items |
| `dict` | dict with `str(key)` keys and converted values |
| Pydantic v2 model (anything with a callable `model_dump`) | its `model_dump()`, converted |
| dataclass instance | its field dict, converted |
| anything else | `str(value)` |

## 2. HTTP — `POST /jobs/<name>/execute`

Response body `return_value` is now `json_safe(result.return_value)`
instead of `HttpServerCore._serialize_return_value`'s output. The two
disagree exactly on: Pydantic models, dataclasses, dates/times/datetimes,
enums (previously `str(value)`; now fields / ISO string / value, recursive).
Everything else — plain values, dicts with `str(k)` keys, `str` fallback for
unconvertible objects — is byte-identical. `status`, `duration_ms`,
`error`, and the WIRE status code table are unchanged.

## 3. Lambda — `_response`

`body` is `json_safe(result.return_value)` instead of the raw
`result.return_value`, so a returned model makes the proxy response
`json`-encodable. `statusCode`, `status`, `error` unchanged.

## 4. MCP — `run_job`

Reply for a finished run, per the one shared rule in
`functualize_mcp/_run_outcome.py`:

- status in `{invalid, failure, timeout}`: the tool answers
  `isError: true`; structured reply is the shared envelope
  `{status, return_value, duration_ms, metadata}` plus
  `error: str(exception)`; text content is the reason.
- other statuses (`success`, `blocked`, …): `isError: false`, envelope
  unchanged from today.
- `execution_error` (exception escaping the engine): `isError: true`,
  structured reply unchanged (nested `error.code: "execution_error"`),
  text content is the message.
- Unchanged, `isError: false`: `job_not_found`, `job_not_accessible`,
  `job_not_runnable`, `tool_not_permitted`, `scope_cancelled`
  (nested `error` shape as today), blocked workflows.

## 5. MCP — `get_execution_status`

When the polled run has ended with status in `{invalid, failure, timeout}`:
`isError: true`, text content is the recorded reason, structured reply
unchanged from today's body (including `error` once R2's async recording
fills it). While running, and for success, blocked and cancelled:
`isError: false`, body unchanged.

## 6. MCP — async recording

`_run_async_worker` records `str(result.exception)` into the execution's
`error` when the run ended in an error status and carries an exception.
`execution_not_found` unchanged.

## 7. Changelog

Two entries under `## [Unreleased]`: delivery-adapters return values
(HTTP + Lambda), and MCP `run_job`/`get_execution_status` failure
reporting.
