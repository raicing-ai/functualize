# ADR-046: Lambda Events Refuse Unknown Keys

**Status**: accepted
**Date**: 2026-11-29
**Deciders**: maintainer (approved Lambda event shape)

## Context

The Lambda adapter passed an entire event to the shared
`request_from_envelope` parser, which reads only four envelope fields. A legacy
`{"job": "greet", "kwargs": {"name": "Old"}}` event therefore ran `greet` with
its defaults and answered `200 Success`: the caller's arguments disappeared.
Typos and unrelated keys such as `run_tags` had the same silent result on both
the fat and thin handlers. Truthy wrong-typed fields raised a parser error that
the adapter reported as `500`; falsey wrong-typed object fields were treated as
absent and could also run the job with defaults.

This decision implements the shape approved at
`28f811360471df304b25ba77651659fe5a0f734e`. The branch's `contracts.md`
at `39c8cbc807e16d4259c781498708e81da44c229f` was the clause-level
working contract; this ADR preserves its decisions after the feature artifacts
leave the branch.

## Decision

1. **The Lambda event has one accepted key set on both handler shapes.**
   The keys and their intended wire types and readers are:

   | Key | Wire type | Read by |
   |---|---|---|
   | `job` | string | Fat handler routing (`event["job"]`); accepted and ignored by a thin handler |
   | `arguments` | object | `request_from_envelope` → `RunRequest.kwargs` |
   | `group_option_values` | object | `request_from_envelope` → `RunRequest.group_option_values` |
   | `scope_id` | string | `request_from_envelope` → `RunRequest.workflow_scope_id` |
   | `force` | bool | `request_from_envelope` → `RunRequest.force` |

   The allow-list is the private module constant
   `functualize_lambda._EVENT_KEYS`; no public symbol or new dependency is
   introduced. This change does not add type validation for `job` or `force`:
   the shared parser currently coerces `force` with `bool(...)`.

2. **An unknown key is a caller error and the job never starts.** `kwargs` is
   not an alias for `arguments`; `run_tags` and every other unknown top-level
   key are refused. A plain event still records the project's default run
   tags. No run record is written for a refusal. Both handler shapes use
   `_deliver` and the existing `_response` renderer to answer a `JobResult`
   with `status=RunStatus.INVALID`, `return_value=None` and
   `exception=ValueError(<message>)`:

   ```json
   {"statusCode": 400, "status": "Invalid", "body": null, "error": "<message>"}
   ```

   The `400` comes from the WIRE `http_status_for_status` table, not a
   literal at the refusal site. This is the same shape the engine uses for an
   unknown job argument.

3. **The message identifies the error and the remedy.** Every rejected key
   is rendered with `repr` and sorted by its string form. The message names
   `arguments`, includes a `{"job": <job name as JSON>, "arguments": {...}}`
   example, and lists accepted keys in sorted order. The example uses the
   event's job name for the fat handler and the bound name for the thin one.
   Those elements are binding; the exact wording is provisional. The current
   grammar is:

   ```text
   Unknown event key[s] <'k1'>[, <'k2'>…]. Job arguments go under 'arguments', for example {"job": <job name as JSON>, "arguments": {...}}. Accepted keys: arguments, force, group_option_values, job, scope_id.
   ```

4. **Wrong-typed fields use the same refusal shape.** The messages are
   `'arguments' must be a JSON object`,
   `'group_option_values' must be a JSON object`, and
   `'scope_id' must be a string`. The adapter's private
   `_refuse_non_object_fields` checks a present, non-null `arguments` or
   `group_option_values` **before** the shared parser. The parser's
   `payload.get(field) or {}` / `or None` would otherwise treat falsey wrong
   types (`[]`, `0`, `False`, `""`) as absent. It already checks `scope_id`
   with `is not None`. JSON `null` for these three fields still means "not
   given". The shared parser and the HTTP adapter are unchanged.

5. **Existing response boundaries remain.**

   | Condition | Response |
   |---|---|
   | Fat event without `job` | `{"statusCode": 400, "body": "Missing required field 'job' in event: …"}` |
   | `app.execute` raises | `{"statusCode": 500, "body": str(exc)}` |
   | A run finishes | `_response(result)` using the WIRE status table |
   | Thin event that is not a JSON object | `{"statusCode": 500, "body": str(exc)}` |

6. **The published Lambda event uses `arguments`.** The examples and docs
   teach that envelope; the adapter README retains a migration note explaining
   the refusal. Library signatures, command line, configuration, UI and HTTP
   behavior are unchanged. This decision deliberately differs from ADR-042's
   warning for unknown *settings* keys: a settings file is read on every run,
   while a Lambda event is one call, like an unknown argument refused by the
   engine.

## Consequences

### Positive

- A malformed event cannot produce a successful run with silently substituted
  defaults. Both handler shapes share one refusal path and one status renderer.
- The accepted set is tested against the fields the parser reads, so adding a
  parser field without updating Lambda causes a visible refusal.

### Negative

- A thin handler wired directly to an AWS trigger may now refuse its native
  event. The caller must configure constant input `{}` or
  `{"arguments": {...}}` until real trigger shapes are supported.
- `_EVENT_KEYS` repeats the four parser fields plus `job`; moving that fact
  into a shared grammar belongs to the HTTP adapter's later envelope work.

### Neutral

- Real AWS event shapes, a Runtime Interface Emulator container test, and a
  cold-start budget are later Lambda work. The current decision does not
  imply durable resume across recycled Lambda containers.

## Alternatives Considered

| Alternative | Pros | Cons | Why rejected |
|---|---|---|---|
| Refuse unknown keys in the shared parser | One key check for every adapter | HTTP has a different key set (`job` is in its URL) and would change in this Lambda-scoped fix | HTTP grammar has its own work |
| Warn and keep running | No immediate wire break | Caller still receives a successful answer for the wrong call | Silent data loss remains |
| Accept `kwargs` as an alias | Legacy calls keep working | Two spellings persist and typos remain silent | Retired wire key stays retired |
| Render a literal `400` response at the check | Short local implementation | Duplicates `_response` and the WIRE table | One status renderer is authoritative |
