# Lambda events refuse unknown keys: tasks

## Wave 1

### [x] 1.1 Refuse unknown event keys and wrong-typed fields with 400 Invalid

Scope: `plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py`,
`plugins/adapters/functualize-lambda/tests/test_request_envelope.py`,
`plugins/adapters/functualize-lambda/tests/test_plugin.py`.

Acceptance gate:

- `uv run pytest plugins/adapters/functualize-lambda/tests -q --no-header` is green.
  It includes the new AC-1 to AC-5 and AC-7 tests.
- The only assertions changed are:
  - the two `kwargs` events in `test_plugin.py`, now `arguments`, with assertions
    unchanged;
  - the `run_tags` test, which changes meaning as approved.
- The root tests that drive the adapter are green: `tests/adapters/test_lambda_adapter.py`,
  `tests/adapters/test_property_lambda_adapter.py`, `tests/types/` and `tests/spec/`.
  The surface parity suite (`tests/surfaces/`) is also green.
- `ruff check`, `ruff format --check`, `mypy src/` and `lint-imports` pass.

Production path: `LambdaAdapter.run → _handle_event → _deliver → _envelope` (fat) and
`make_handler → handler → _deliver → _envelope` (thin). After the commit, removing the
unknown-key raise must turn the AC-1 and AC-2 tests red. Then restore.

Result (commit `57c3dab9`):

- `uv run pytest plugins/adapters/functualize-lambda/tests -q --no-header`: 69 passed, which is the 59 pre-existing plus 10 new.
- Root selection (`tests/adapters/test_lambda_adapter.py`, `tests/adapters/test_property_lambda_adapter.py`, `tests/types/`, `tests/spec/`, `tests/surfaces/`, `tests/test_adapter_extraction_completeness.py`, `-n auto`): 751 passed, 25 skipped.
- `ruff check`, `ruff format --check` (1810 files), `mypy src/` (422 files), `mypy` on the plugin source, and `lint-imports` (7 kept, 0 broken) all passed.
- Sabotage 1: replacing the unknown-key `raise` with `pass` failed 4 tests (AC-1, AC-2, AC-3 and the `run_tags` test).
- Sabotage 2: narrowing `except ValueError` to `KeyError` in `_deliver` failed the 3 AC-5 cases.
- Both were restored with `git checkout --`, and `git status --short` was clean.

### [x] 1.2 Publish only the `arguments` envelope in Lambda docs and examples

Scope: `plugins/adapters/functualize-lambda/examples/lambda_handler/README.md`,
`plugins/adapters/functualize-lambda/examples/lambda_handler/src/lambda_service/app.py`,
`docs/examples/project/lambda-handler.md`, `plugins/adapters/functualize-lambda/README.md`.

Acceptance gate:

- `grep -rn kwargs docs/examples/project/lambda-handler.md plugins/adapters/functualize-lambda/examples/`
  prints nothing. At authoring on `d58500f7` it printed 5 lines across these three
  files.
- `grep -rnE "['\"]kwargs['\"] *:" docs/` prints nothing.
- The plugin README's migration note says that the old key is now refused.
- `uv run pytest plugins/adapters/functualize-lambda/examples -q --no-header` is green
  (6 tests).

Result (commit `c3b0814c`):

- Both greps printed nothing (exit 1).
- The example suite passed (6 tests).
- The documented `fat_handler({'job': 'process_order', 'arguments': {...}}, None)` returned `200` with the processed order on the example app. The same event with `kwargs` returned the `400 Invalid` refusal.

### [x] 1.3 Record the behaviour change

Scope: `CHANGELOG.md`, `.spec/STATUS.md`.

Acceptance gate:

- `CHANGELOG.md` `[Unreleased]` has a `Fixed` entry saying that the legacy `kwargs`
  event used to answer `200` and run with defaults, and is now refused with `400
  Invalid`. It also notes that wrong-typed fields moved 500 → 400.
- `.spec/STATUS.md` *Open Features* carries the feature's row.

Result: the `CHANGELOG.md` *Fixed* entry and the STATUS row *Lambda events refuse unknown keys — implemented, review pending* landed together in one commit.

### [x] 1.4 Refuse falsey non-object envelope fields (review finding)

The 1(d) review at `6ea59256` measured that AC-5 did not hold for falsey wrong types.
`{"job": "greet", "arguments": []}` and `"group_option_values": 0` answered
`200 Success` with the job's defaults, because the shared parser reads
`payload.get(field) or {}` / `or None` before it checks the type. Task 1.1's `[x]`
claimed AC-5 on the strength of truthy cases only, and that claim was wrong for these
values. This task corrects it.

Scope: `plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py`,
`plugins/adapters/functualize-lambda/tests/test_request_envelope.py`.

Acceptance gate:

- The wrong-type test runs through a real app on both handler shapes. It covers
  `arguments` ∈ {`"not-an-object"`, `[1, 2, 3]`, `[]`, `0`, `False`, `""`},
  `group_option_values` ∈ {`7`, `[]`, `0`, `False`, `""`} and
  `scope_id` ∈ {`42`, `0`, `False`}. Each case answers `400`, `Invalid`,
  `body None`, with the field named, and the job does not run.
- `null` for each field is still read as absent, and the job runs with its defaults.
- The shared parser `src/functualize/_types/run_request.py` is unchanged.

Result (commit `e6413c1a`):

- Before the fix, with the test written first, the run at `6ea59256` gave 16 failed
  and 15 passed: exactly the 8 falsey `arguments`/`group_option_values` values on both
  shapes.
- After the fix, `uv run pytest plugins/adapters/functualize-lambda/tests plugins/adapters/functualize-lambda/examples -q`
  gave 103 passed: 97 plugin tests and 6 examples.
- Root selection: `tests/adapters/test_*lambda*`, `tests/types/`, `tests/spec/` and the
  extraction-completeness test gave 706 passed, 9 skipped. `tests/surfaces/` gave
  45 passed, 16 skipped.
- `mypy` (src and plugin), `lint-imports` (7 kept), `ruff check` and
  `ruff format --check` passed.
- Sabotage: removing the `_refuse_non_object_fields(payload)` call failed the same 16
  rows. It was restored with `git checkout --`, and the tree was clean.

## Task Dependency Graph

```json
{"waves": [{"id": 1, "tasks": ["1.1", "1.2", "1.3", "1.4"]}]}
```
