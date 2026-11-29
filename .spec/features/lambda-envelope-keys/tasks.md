# Lambda events refuse unknown keys: tasks

## Wave 1

### [ ] 1.1 Refuse unknown event keys and wrong-typed fields with 400 Invalid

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

### [ ] 1.2 Publish only the `arguments` envelope in Lambda docs and examples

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

### [ ] 1.3 Record the behaviour change

Scope: `CHANGELOG.md`, `.spec/STATUS.md`.

Acceptance gate:

- `CHANGELOG.md` `[Unreleased]` has a `Fixed` entry saying that the legacy `kwargs`
  event used to answer `200` and run with defaults, and is now refused with `400
  Invalid`. It also notes that wrong-typed fields moved 500 → 400.
- `.spec/STATUS.md` *Open Features* carries the feature's row.

## Task Dependency Graph

```json
{"waves": [{"id": 1, "tasks": ["1.1", "1.2", "1.3"]}]}
```
