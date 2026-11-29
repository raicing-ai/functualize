# Lambda events refuse unknown keys: plan

## Alignment

- **Approved shape:** `.spec/features/lambda-envelope-keys/shape.md` at commit
  `28f811360471df304b25ba77651659fe5a0f734e` (`28f8113`).
- **Approval:** recorded by the reporter's comment `01a22694-2feb-73fc-bdff-9c7a31e0ebe9`
  (2026-11-29T09:12:55Z): *"Shape approved at 28f811360471df304b25ba77651659fe5a0f734e."*
- **Shape state:** `approved`.
- **Recommendations approved with the shape:** §12 Q1 (the thin handler is strict too),
  §12 Q2 (a wrong-typed field moves 500 → 400 `Invalid`), and the `run_tags` test
  changing meaning.

In the shape's own words, the changed surface is the **Wire (Lambda event / response)**
and its **Errors and refusals**. For **generated or observable artifacts**, *a refused
event writes **no** run record (the job never starts)*.

The **Authoring / library API**, **Command line**, **Configuration** and **UI** are
*not touched*. Outside the boundary (§8): **HTTP is not touched**. Real AWS event
shapes, an RIE container test and the cold-start budget are **not in scope**. `kwargs`
is **not** accepted as a synonym for `arguments`. The missing-`job` message and
response shape are not changed.

## Architecture before

```text
caller event
  │
  ▼
plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py      [plugin: delivery adapter]
  LambdaAdapter.run ─► _handle_event ─┐   (event["job"] or 400)
  make_handler(job) ─► handler ───────┤
                                      │  try { _envelope ; app.execute ; _response }   ← two copies
                                      │  except Exception → 500
                                      ▼
  _envelope(event, job) ──────────────► functualize.types.request_from_envelope       [public types → src/functualize/_types/run_request.py, stdlib-only]
                                          reads 4 keys; ignores every other key
                                          wrong type → ValueError (caught above → 500)
  _response(result) ──────────────────► functualize.types.http_status_for_status      [public types → _types/http_status.py]
```

- Dependencies point from the plugin to core's public `functualize.types` only.
- The plugin imports no `_`-prefixed core package. `request_from_envelope` is shared
  with `plugins/adapters/functualize-http` (graphify: `_envelope` is called by
  `_handle_event` and `handler`; serena `find_referencing_symbols` returns the same
  two production callers).

Smells the BEFORE carries:

- **Duplicate code / divergent change.** The thin `handler` and `_handle_event` each
  hold their own `try: _envelope; execute; _response / except → 500` block
  (`__init__.py:197-202` and `:234-239`). A rule about how an event is answered has to
  be written twice. That is how a parse fault and an execution fault came to share one
  `500` branch.
- **The silent drop.** The parser reads four keys and discards the rest, so the adapter
  turns a caller's mistake into a successful wrong run. This is the defect itself. It
  is not a catalogue smell.

## Architecture after

```text
caller event
  │
  ▼
functualize_lambda/__init__.py                                              [plugin: delivery adapter]
  LambdaAdapter.run ─► _handle_event ─(event["job"] or 400)─┐
  make_handler(job) ─► handler ─────────────────────────────┤
                                                            ▼
  _deliver(app, event, job)                                   ← the one copy
    ├─ _envelope(event, job)
    │    ├─ keys ∉ _EVENT_KEYS → ValueError(unknown-key message)     [NEW]
    │    └─ request_from_envelope(...) (unchanged core)  wrong type → ValueError
    │  ValueError → _response(JobResult(INVALID, exception=…))  → 400 Invalid   [NEW path, same renderer]
    ├─ app.execute(request) → _response(result)                         (unchanged)
    └─ any other Exception → 500 body=str(exc)                          (unchanged)
```

- No new dependency edge: `JobResult` and `RunStatus` come from the same public
  `functualize.types` module the plugin already imports. `lint-imports` contracts are
  untouched.
- No core file changes. HTTP keeps calling `request_from_envelope` exactly as before.
- The two handler bodies collapse into `_deliver`, which removes the duplicated block.
  The refusal goes through `_response`, so a refusal and a finished `Invalid` run cannot
  drift apart.

Candidate AFTERs checked for the smells they would introduce:

- **Refusing in core (`request_from_envelope`, shape candidate B).** This would
  introduce a **boolean/flag parameter** per door, because `job` belongs in the Lambda
  event but in the HTTP URL. It would also cause **shotgun surgery** across HTTP and
  MCP inside a Lambda-scoped row. The shape rejected it for this row.
- **A literal `{"statusCode": 400, …}` dict at the refusal site.** This would
  introduce **duplicate code** against `_response` and a magic `400` beside the WIRE
  table. Rejected in favour of rendering a `JobResult`.
- **Selected: the allow-list beside `_envelope`, plus one `_deliver`.** It introduces
  one duplicated fact: the accepted-key set is written in the plugin while the parser
  reads its four fields in core. See *Surviving smells*.

Prior art:

- `contributor/adr/042-an-unknown-settings-key-is-reported-never-fatal.md` decides
  *"An unknown key is a finding, never an error"* for **settings documents**. This plan
  refuses unknown keys, so it departs from that decision for a different kind of input.
  ADR-042's reason is that a settings file is read on every run. A fatal unknown key
  there breaks every job, and a CI job could break on a key a newer release
  understands. A Lambda event is **one call**, and a refusal affects only that call.
  The engine already refuses a single call with an unknown *argument* as `Invalid`
  (`Unknown argument 'nme'. This job accepts: name`, measured on `d58500f7`). An
  unknown *envelope* key is the same class of fault, one level up. ADR-042's rule for
  settings files stands unchanged.
- `docs/api/types.md` § `request_from_envelope` documents the core parser. It does not
  change, so that page needs no edit.
- `contributor/architecture/codemaps/entry-points.md:100` ("AWS Lambda event →
  `app.execute()`") is still true.

## Surviving smells

- **Duplicate code (a duplicated fact): `_EVENT_KEYS`** in
  `functualize_lambda/__init__.py` restates the four keys that
  `request_from_envelope` reads (`run_request.py:343-358`), plus `job`. It is accepted:
  moving the set into core is candidate B, out of scope here. The drift is loud, not
  silent. A field added to the parser but not to the allow-list is refused with 400,
  and AC-4's test fails because it sends every parser field through both handlers.
  Maintainer review: not required. Moving the set into core is the natural follow-up
  for the HTTP envelope-grammar work.
- **Speculative generality: none.** No new parameters, flags or public symbols.

Consulted:

- `design-patterns-refactoring`, a user-level Refactoring.Guru catalogue: duplicate
  code, divergent change, shotgun surgery, flag argument.
- `.agents/skills/python-design-patterns` (KISS, single responsibility).
- The codemaps `entry-points.md`, `modules.md`, `overview.md` and `data-flow.md`.

## Files and proof

Each file is the hit set of the query that found it:

- `plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py`: add
  `_EVENT_KEYS`, the unknown-key check in `_envelope` and `_deliver`. Both handlers call
  `_deliver`.
- `plugins/adapters/functualize-lambda/tests/test_request_envelope.py`: add the refusal
  tests (AC-1 to AC-5). The `run_tags` test changes meaning (AC-7).
- `plugins/adapters/functualize-lambda/tests/test_plugin.py`: two tests send `kwargs`
  and assert `200` (`:19`, `:62`). They pin the defect (shape §3). Their events move to
  `arguments`, and the assertions are unchanged.
- The docs and examples are the hit set of
  `rg -n kwargs docs/examples/project/lambda-handler.md plugins/adapters/functualize-lambda/`
  on `d58500f7`:
  - `plugins/adapters/functualize-lambda/examples/lambda_handler/README.md:26,48`
  - `.../examples/lambda_handler/src/lambda_service/app.py:34`
  - `docs/examples/project/lambda-handler.md:29,56`
  - `plugins/adapters/functualize-lambda/README.md:37,41`, the migration note. It stays
    a note and says the old key is now refused.
- `CHANGELOG.md` `[Unreleased]` and `.spec/STATUS.md` (*Open Features*).

Root tests that drive the adapter were checked for events with other keys:

- `rg -l "functualize_lambda|LambdaAdapter" tests` returns 10 files.
- Their events carry only `job`, `arguments` and `group_option_values`
  (`tests/surfaces/_parity_probe.py:155-179`, `tests/adapters/test_lambda_adapter.py`,
  `tests/adapters/test_property_lambda_adapter.py`).
- `test_missing_job_field_returns_400` generates events with arbitrary keys but no
  `job`. It still gets the unchanged missing-`job` 400, because `job` is checked before
  `_deliver`.

Production call paths:

- **Fat:** `LambdaAdapter.run → _handle_event → _deliver → _envelope → ValueError →
  _response`.
- **Thin:** `make_handler(job) → handler → _deliver → _envelope → …`.

Reachability: after the implementation is committed, remove the unknown-key raise in
`_envelope`, require the AC-1 and AC-2 tests to fail, and restore with
`git checkout --`.
