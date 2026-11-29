# Lambda event key contract

## Event (wire in)

The accepted top-level keys, for both handler shapes:

| Key | Type | Read by |
|---|---|---|
| `job` | string | fat handler routing (`event["job"]`). Accepted and ignored by a thin handler |
| `arguments` | object | `functualize.types.request_from_envelope` → `RunRequest.kwargs` |
| `group_option_values` | object | `request_from_envelope` → `RunRequest.group_option_values` |
| `scope_id` | string | `request_from_envelope` → `RunRequest.workflow_scope_id` |
| `force` | bool | `request_from_envelope` → `RunRequest.force` |

Any other key gets the refusal below. The allow-list is the module constant
`functualize_lambda._EVENT_KEYS`, which is private. No public symbol is added.

## Refusal (wire out)

```json
{"statusCode": 400, "status": "Invalid", "body": null, "error": "<message>"}
```

Rendered by the adapter's existing `_response` from a `JobResult` with
`status=RunStatus.INVALID`, `return_value=None` and `exception=ValueError(<message>)`.
The status code therefore comes from the WIRE table (`http_status_for_status`), not from
a literal. The shape is the one the engine already returns for an unknown *argument*:
`{"statusCode": 400, "status": "Invalid", "body": None, "error": "Unknown argument 'nme'. This job accepts: name"}`.

Message grammar. The wording is **provisional** (shape §7); every listed part is
**binding**:

```text
Unknown event key[s] <'k1'>[, <'k2'>…]. Job arguments go under 'arguments', for example {"job": <job name as JSON>, "arguments": {...}}. Accepted keys: arguments, force, group_option_values, job, scope_id.
```

- Rejected keys are rendered with `repr` and sorted by their string form.
- A wrong-typed field keeps the parser's message (`'arguments' must be a JSON object`,
  `'group_option_values' must be a JSON object`, `'scope_id' must be a string`).
- A present `arguments` or `group_option_values` that is not a JSON object is refused
  by the adapter (`functualize_lambda._refuse_non_object_fields`) **before** the
  shared parser runs. The parser reads `payload.get(field) or {}` / `or None` first,
  so it would take a falsey wrong type for "not given". `null` stays "not given".
  The parser itself, and so HTTP, is unchanged.

## Unchanged responses

| Condition | Response |
|---|---|
| fat event without `job` | `{"statusCode": 400, "body": "Missing required field 'job' in event: …"}` |
| `app.execute` raises | `{"statusCode": 500, "body": str(exc)}` |
| a run finished | `_response(result)` (WIRE table) |
| thin event that is not a JSON object | `{"statusCode": 500, "body": str(exc)}` |

## Reference

Approved Shape Intent: `.spec/features/lambda-envelope-keys/shape.md` at
`28f811360471df304b25ba77651659fe5a0f734e`.
