# Tasks: tags-during-a-run

Write each new test first and see it fail. Commit before breaking code on purpose.
`pytest` below means `uv run pytest -q`.

**Done for every task:** its gate passes, and `ruff check`, `ruff format --check` and
`mypy src/` are clean for the files it touches.

## Wave 0

- [x] **T1 One check for a tag.** Files: `src/functualize/_types/tags.py`,
  `src/functualize/_config/run_tags.py`, `src/functualize/types/__init__.py`,
  `tests/types/test_tags.py`, `tests/test_public_api_surface.py`.
  - Move `RunTagError`, `MAX_TAGS`, `MAX_VALUE_LEN` and the check of one tag. Write
    the split once. Add `LIVE`. Export `RunTagError` from `functualize.types`.
  - Covers the first four rules of B2; `RunTagError` in `contracts.md`.
  - Gate: `pytest tests/types/test_tags.py tests/test_public_api_surface.py
    tests/cli/test_run_tags.py tests/cli/test_run_tags_layers.py
    tests/cli/test_run_tags_pre_boot.py tests/spec/test_settings_ratchet.py`. No
    expected text in the three `test_run_tags` files changes.

## Wave 1

- [x] **T2 `live/` in a query.** Files: `src/functualize/_primitives/tag_query.py`,
  `tests/primitives/test_tag_query.py`.
  - Line 115 of the test uses `live` as its example of an unknown origin. It needs
    another word, and the new message.
  - Covers B6 (query).
  - Gate: `pytest tests/primitives/test_tag_query.py tests/app/test_job_search.py`
- [x] **T3 The run log keeps live tags.** Files:
  `src/functualize/_primitives/run_store.py`, `tests/primitives/test_run_store.py`.
  - `set_live_tags`: the same call twice changes nothing; job and start entries stay;
    a run that is not there gives `False` and creates nothing; two stores that write
    different runs both keep theirs.
  - Gate: `pytest tests/primitives/test_run_store.py
    tests/primitives/test_run_transitions.py`

## Wave 2

- [x] **T4 The rules.** Files: `src/functualize/_engine/recording/live_tags.py` (new),
  `tests/engine/test_live_tags.py` (new).
  - Covers B1, B2, B3 and B7; the object's half of AC-3, AC-5 and AC-9.
  - Tests, over a real `RunStore`: every message in `contracts.md`; a refused call
    saves nothing; 8 threads with 4 tags each; a save that fails, then one that works;
    one warning for each run; a warning handler that adds a tag does not hang; nothing
    is written for a tag that is there; `finish()`; no id.
  - Gate: `pytest tests/engine/test_live_tags.py`

## Wave 3

- [x] **T5 `rc.tag`.** Files: `src/functualize/_engine/executor.py`,
  `src/functualize/_engine/capabilities/runcontext.py`,
  `src/functualize/_types/run_request.py` (docstring),
  `tests/engine/test_rc_tag.py` (new), `tests/engine/test_run_record_run_tags.py`.
  - Covers B1, B3, B5 and B8; AC-3, AC-4, AC-8, AC-9, AC-11.
  - Tests, each through `engine.run` or the app: an `rc` parameter; a hook and a
    middleware of a job without one; `rc.wiring.with_plugin_config`; `Retry`; a skipped
    job; a workflow's step and its body; a run that raises; a thread that is still
    going after the end; a context built by hand.
  - `test_no_tag_reaches_the_job` changes as F6 in `plan.md` says.
  - Gate: `pytest tests/engine/test_rc_tag.py tests/engine/test_run_record_run_tags.py
    tests/engine/test_capability_registry.py tests/engine/test_lifecycle_order.py
    tests/execution/test_resolution_plan.py tests/test_resolution_plan_properties.py
    tests/test_facade_loc_limits.py tests/hooks/test_hook_capabilities_access.py`

## Wave 4

- [x] **T6 Children.** Files: `src/functualize/_engine/capabilities/invoke.py`,
  `src/functualize/_engine/capabilities/runcontext.py` (`_get_invoke`),
  `tests/engine/test_live_tags_children.py` (new).
  - Covers B4 and the second half of B7; AC-6, AC-7, AC-14.
  - Tests: the three ways to start a child; a call with a timeout; a grandchild and a
    child's dependency; the job's own dependencies and the next workflow steps do not
    get the tag; the same tag again with `children=True`; a batch gets the tags of the
    moment of the call.
  - Gate: `pytest tests/engine/test_live_tags_children.py tests/test_invoke_expanded.py
    tests/engine/test_nested_delivery_inputs.py tests/engine/test_invoke_capture.py`
- [x] **T7 Testing a job.** Files: `src/functualize/testing/builder.py`,
  `tests/test_testing_doubles.py`.
  - Covers B10. Also: a wrong tag raises in a test as it does in a run.
  - Gate: `pytest tests/test_testing_doubles.py tests/test_testing_properties.py
    tests/context/test_runcontext.py`

## Wave 5

- [x] **T8 The whole feature.** Files: `tests/surfaces/test_tag_query_parity.py`,
  `tests/cli/test_run_where.py`, `tests/integration/test_run_view.py`,
  `tests/integration/test_live_tags_process.py` (new),
  `plugins/substrates/functualize-substrate-sqlite/tests/test_run_tags_search.py`,
  `examples/standalone/tags_lab/jobs/ingest.py`,
  `examples/standalone/tags_lab/README.md`,
  `examples/standalone/tags_lab/tests/test_tags_lab.py`.
  - AC-1 and AC-2 with a real second process, on files and on SQLite; AC-5 on SQLite;
    AC-10; AC-12.
  - No product file, except a comment in `src/functualize/app/_run_view.py`.
  - Gate: each file as its own command. The plugin suite and the main suite collide in
    one command (two `conftest.py` files).

## Wave 6

- [x] **T9 Documentation.** Files: `docs/guides/tags.md`, `docs/guides/run-context.md`,
  `docs/api/context.md`, `docs/api/types.md`, `docs/api/testing.md`, `docs/cli/run.md`,
  `contributor/reference/runtime-persistence-data-model.md`,
  `contributor/architecture/codemaps/data-flow.md`,
  `contributor/adr/040-run-tags-are-an-observation-fixed-when-the-run-opens.md` (a
  dated amendment with the table of the spec), `examples/standalone/tags_lab/README.md`,
  `changelog.d/+live-tags.added.md` (new).
  - `docs/cli/run.md:173` says that a child has an exact copy. That changes.
  - The guide says: one call for several tags, no secrets, and what a retry may do.
  - Gate: run each documented command in `examples/standalone/tags_lab/` and compare.

## Wave 7

- [x] **T10 Verify.** No product files.
  - `uv run ruff check src/ tests/ plugins/`, `uv run ruff format --check`,
    `uv run mypy src/`, `uv run lint-imports`, then the test tier that `test-tiers`
    selects.
  - AC-13: write runs with live tags, then `run list` and `run show` with 0.5.1 from
    PyPI in its own environment.
  - Measure `rc.tag` with a full log, on files and on SQLite. The second number is
    missing in the spec (P4). If it is over 0.2 seconds, tell the maintainer before the
    pull request.
  - Break each of these and see a test fail: the start map in `_resolve_di_parameters`;
    the map passed in `_get_invoke`; the child tags in the single call, and in the
    batch; `finish()` when the run returns, and when it raises; the save under the
    lock; `live/` refused for jobs.
  - Walk `contracts.md` line by line. Rebuild the code graph with
    `python3 scripts/index-finalize.py . --targets graph --commit`.

## Results of T10 (2026-12-28)

- 6,075 of the selected tests pass, with the SQLite and MCP plugin suites. 12 fail,
  and the same 12 fail on `master` on this machine: they need another version of
  `textual`, or a user that is not root.
- 0.5.1 from PyPI lists, shows and filters runs with live tags, on files and on SQLite.
- One call with a full log (500 runs, 20 events each): 74 ms on files, 43 ms on SQLite.
- Each of the eight breaks makes a test fail. The save under the lock had no test at
  first; `test_a_slow_save_cannot_undo_a_later_one` was added for it.

## Known before starting

`rc.invoke_parallel` with a function instead of a name can fail with `JobNotFoundError`
on a warm cache. That is an older bug with its own fix. The tests here use names.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["T1"]},
    {"id": 1, "tasks": ["T2", "T3"]},
    {"id": 2, "tasks": ["T4"]},
    {"id": 3, "tasks": ["T5"]},
    {"id": 4, "tasks": ["T6", "T7"]},
    {"id": 5, "tasks": ["T8"]},
    {"id": 6, "tasks": ["T9"]},
    {"id": 7, "tasks": ["T10"]}
  ]
}
```
