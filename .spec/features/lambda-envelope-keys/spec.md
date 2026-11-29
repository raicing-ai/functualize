# Lambda events refuse unknown keys

## Status

Implemented on this branch (wave 1 complete); review pending.

## Behavior

A Lambda event carries exactly five top-level keys the adapter reads: `job`,
`arguments`, `group_option_values`, `scope_id` and `force`. An event that carries
any other key is **refused**. The job does not start, and the handler answers:

```json
{"statusCode": 400, "status": "Invalid", "body": null, "error": "<message>"}
```

The message names every rejected key, points at `arguments`, and lists the accepted
set:

```text
Unknown event key 'kwargs'. Job arguments go under 'arguments', for example {"job": "greet", "arguments": {...}}. Accepted keys: arguments, force, group_option_values, job, scope_id.
```

With more than one rejected key the message says `Unknown event keys`, followed by
every key quoted, sorted and comma-separated. The example uses the job's own name: the
event's `job` on the fat handler, and the bound job on the thin handler.

The rule holds on both handler shapes:

- **Fat**: `LambdaAdapter.run(event, context)`.
- **Thin**: `LambdaAdapter.make_handler(job)(event, context)`. It still accepts `job`
  and still ignores it.

A wrong-typed envelope field is a fault in the caller's event, the same class of fault.
Examples are `arguments` that is not an object, `group_option_values` that is not an
object, and `scope_id` that is not a string. Such an event is answered with the same
`400 Invalid` shape and the parser's existing message. Before this change a truthy
wrong type got `500` with `body: <message>`. A falsey one (`[]`, `0`, `False`, `""`
for `arguments` or `group_option_values`) was read as "not given" and the job ran
with its defaults, `200 Success`. JSON `null` for any of the three fields still
means "not given".

Unchanged:

- An event without `job` on the fat handler (`400`, `body: "Missing required field 'job' in event: …"`).
- An exception raised while running the job (`500`, `body: <message>`).
- Every finished-run response (`_response`, the WIRE status table).
- An event that is not a JSON object at all, on the thin handler (`500`, as today).

Before this change, the legacy event `{"job": "greet", "kwargs": {"name": "Old"}}`
answered `200 Success` and ran `greet` with its default arguments. After it, the
same event answers `400 Invalid` and `greet` does not run.

The published Lambda docs and examples show only the `arguments` envelope. The
plugin README keeps its before/after migration note and says that the old key is
now refused.

## Acceptance

- **AC-1.** `{"job": "greet", "kwargs": {"name": "Old"}}` through the fat handler of a real
  `FunctualizeApp` answers `statusCode 400`, `status "Invalid"`, `body None`, and an
  `error` naming `'kwargs'` and `'arguments'`. The job function is not called.
- **AC-2.** The same legacy event through a thin handler gets the same refusal. A thin
  event carrying `job` and `arguments` still runs the bound job.
- **AC-3.** Several unknown keys are all named, sorted, under `Unknown event keys`.
- **AC-4.** An event carrying all five accepted keys is not refused on either handler,
  and each envelope field reaches the request.
- **AC-5.** A wrong-typed `arguments`, `group_option_values` or `scope_id` answers
  `400 Invalid` with the field named in `error`, on both handler shapes, and the job
  does not run. This includes the falsey wrong types `[]`, `0`, `False` and `""`.
  `null` is read as absent.
- **AC-6.** The unchanged rows above keep their current responses. The existing suite
  pins them.
- **AC-7.** `run_tags` sent on the wire is refused. A plain event still records the
  project's default run tags.
- **AC-8.** `grep -rn kwargs docs/examples/project/lambda-handler.md plugins/adapters/functualize-lambda/examples/`
  prints nothing.
- **AC-9.** The documented envelope keeps working:
  `{"job": "greet", "arguments": {"name": "New"}}` answers `200 Success`, `Hello, New!`.

## Boundary

In the shape's own words (§8): **HTTP is not touched.** It shares
`request_from_envelope`, so a flat or legacy HTTP body is still silently ignored in the
same way. That is the HTTP plugin's own envelope-grammar work. Also **not in scope**: real
AWS event shapes (direct invoke versus API Gateway proxy), an RIE container test, and the
cold-start budget. No alias: `kwargs` is **not** accepted as a synonym for `arguments`.
The missing-`job` message and response shape are not changed.
