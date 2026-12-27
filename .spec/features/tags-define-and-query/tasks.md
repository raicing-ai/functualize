# Tasks: tags-define-and-query

Write each new test first and see it fail. Commit before breaking code on purpose.
`pytest` below means `uv run pytest -q`. New test files do not exist yet, so their
gates fail today. The existing suites named here were run when this was written:
294 passed, 48 skipped, 1 failed. The failure is explained under *Known before
starting*.

**Done for every task:** its gate passes, and `ruff check`, `ruff format --check`
and `mypy src/` are clean for the files it touches.

## Wave 0

- [x] **T1 One tag.** Files: `src/functualize/_types/tags.py` (new),
  `src/functualize/types/__init__.py`, `tests/types/test_tags.py` (new).
  `Tag`, `split_tag`, `is_reserved`, `provided_job_tags`, `quote_tag`; export
  `quote_tag`.
  - Covers B1 and the job half of B5.
  - Gate: `pytest tests/types/test_tags.py`, with every example of B1, labels, and
    the groups `infra`, `infra.db`, `infrared`.

## Wave 1

- [x] **T2 The query.** Files: `src/functualize/_primitives/tag_query.py` (new),
  `src/functualize/types/__init__.py`, `tests/primitives/test_tag_query.py` (new).
  - Covers B7; AC-3, AC-15 and the parser half of AC-12.
  - Gate: `pytest tests/primitives/test_tag_query.py`: every line of the B7 table,
    every listed error with its position, and Hypothesis tests for "a query and its
    `not` split everything in two" and "a quoted value finds itself".
- [x] **T3 Start tags.** Files: `src/functualize/_config/run_tags.py`,
  `src/functualize/_types/run_request.py`, `src/functualize/_app/impl.py`,
  `src/functualize/app/config.py`, `src/functualize/app/core.py` (annotation),
  `src/functualize/app/adapters/_request_builder.py`,
  `src/functualize/app/adapters/click_params.py`, `src/functualize/_cli/main.py`,
  `src/functualize/_cli/dispatch.py` (help text),
  `tests/cli/test_run_tags.py`, `tests/cli/test_run_tags_layers.py`,
  `tests/cli/test_run_tags_pre_boot.py`, `tests/app/test_facade_request.py`.
  - Covers B2, the start half of B1 and B10; AC-4.
  - Tests that change meaning: `test_run_tags_layers.py:45` and `:63`,
    `test_run_tags_pre_boot.py:167`, `:202`, `:342`, `:372` and `:440` (the last three
    were found while building: they used a name alone, or a comma, as their example
    of a refused tag). Each now states the new rule. No other expected text changes.
  - Gate: those four files, with a Hypothesis test that compares the new reader
    with a copy of the 0.5.1 reader kept in the test.
- [x] **T4 File tags.** Files: `src/functualize/_discovery/module_tags.py` (new),
  `src/functualize/_discovery/sync.py`, `src/functualize/_discovery/providers.py`,
  `src/functualize/_discovery/registry.py`, `src/functualize/job/decorators.py`,
  `src/functualize/_primitives/cache_format.py`,
  `tests/discovery/test_module_job_tags.py` (new),
  `tests/discovery/test_job_declaration_discovery.py`,
  `tests/types/test_descriptor_owner_class.py` (both pin the cache version).
  - Covers B3 and refusal of `func.` names in code; AC-9.
  - Gate: `pytest tests/discovery/test_module_job_tags.py
    tests/discovery/test_job_declaration_discovery.py
    tests/types/test_descriptor_owner_class.py tests/discovery/test_class_jobs.py
    tests/discovery/test_entry_point_jobs.py
    tests/discovery/test_warm_boot_zero_imports_property.py`

## Wave 2

- [x] **T5 The admitted job.** Files: `src/functualize/_app/job_tags.py` (new),
  `src/functualize/_app/boot.py`, `src/functualize/_app/impl.py`,
  `src/functualize/_app/extensions_facade.py`, `src/functualize/app/core.py`,
  `src/functualize/app/utils.py`, `src/functualize/_types/protocols.py`,
  `tests/app/test_transform_tags.py` (new).
  - `apply_transform_tags` for folder jobs, single files, jobs registered from code
    and late transforms; `admitted_job` on the host port; `JOB_TAGS` for
    `register_dynamic_job`. Move the body of `get_jobs` out of `core.py`.
  - Covers B4.
  - Gate: `pytest tests/app/test_transform_tags.py tests/test_facade_loc_limits.py
    tests/engine/test_engine_is_sealed.py
    tests/execution/test_lazy_materialization.py`

## Wave 3

- [x] **T6 The run remembers.** Files:
  `src/functualize/_engine/recording/run_tags.py` (new),
  `src/functualize/_engine/executor.py`,
  `tests/engine/test_run_record_run_tags.py`.
  - Covers B6 and B11; AC-16, AC-18.
  - Tests: the job's tags, a file tag, a plugin tag and an installed job's tags;
    child, dependency, step and parallel runs; a name alone; the SQLite copy
    keeps its old content; a failed save does not stop the job.
  - Gate: `pytest tests/engine/test_run_record_run_tags.py`, and
    `pytest plugins/substrates/functualize-substrate-sqlite/tests/test_run_sql.py`
    as its own command (two `conftest.py` files collide in one).
- [ ] **T7 Search jobs.** Files: `src/functualize/_app/job_search.py` (new),
  `src/functualize/_discovery/pipeline.py`,
  `src/functualize/_discovery/providers.py`, `src/functualize/app/core.py`,
  `src/functualize/app/utils.py`, `src/functualize/_types/host.py`,
  `tests/app/test_job_search.py` (new).
  - `load_job` raises instead of falling back; `search_jobs` returns jobs and
    unreadable names.
  - Covers the job half of B8; AC-10, AC-11.
  - Gate: `pytest tests/app/test_job_search.py tests/test_facade_loc_limits.py
    tests/discovery/test_entry_point_jobs.py`

## Wave 4

- [ ] **T8 Search runs.** Files: `src/functualize/app/_run_view.py`,
  `tests/integration/test_run_view.py`,
  `tests/fixtures/runs_written_by_0_5_1.json` (new, written by the released 0.5.1).
  - Covers the run half of B8, old runs in B6; AC-5, AC-6, AC-7.
  - Gate: `pytest tests/integration/test_run_view.py`
- [ ] **T9 `info jobs --where`.** Files: `src/functualize/_cli/info.py`,
  `src/functualize/_cli/builtins/_info.py`, `tests/cli/test_info_subcommands.py`.
  - Covers B9 for jobs; AC-14.
  - Gate: `pytest tests/cli/test_info_subcommands.py
    tests/tui_audit/test_command_input_contract.py`

## Wave 5

- [ ] **T10 `run list --where` and `run show`.** Files:
  `src/functualize/_cli/builtins/_run.py`, `tests/cli/test_run_where.py` (new).
  - Covers B9 for runs; AC-1 on files, AC-12, AC-14.
  - Gate: `pytest tests/cli/test_run_where.py tests/cli/test_run_tags.py`
- [ ] **T11 MCP.** Files:
  `plugins/adapters/functualize-mcp/src/functualize_mcp/_tools.py`,
  `plugins/adapters/functualize-mcp/src/functualize_mcp/_workflow_tools.py`,
  `tests/plugins/test_mcp_tools.py`, `tests/plugins/test_mcp_workflow_tools.py`,
  `tests/plugins/test_mcp_visibility_properties.py`.
  - AC-13. Hidden jobs appear neither in the result nor in `unreadable`.
  - Gate: those three test files.

## Wave 6

- [ ] **T12 The whole feature.** Files:
  `tests/surfaces/test_tag_query_parity.py` (new),
  `plugins/substrates/functualize-substrate-sqlite/tests/test_run_tags_search.py`
  (new), `tests/perf/test_run_search.py` (new),
  `examples/standalone/tags_lab/` (new, a small project with its own test).
  - AC-1 on SQLite, AC-2, AC-8, AC-17.
  - Gate: each file as its own command.

## Wave 7

- [ ] **T13 Documentation.** Files: `docs/cli/run.md`, `docs/cli/config.md`,
  `docs/cli/index.md`, `docs/api/types.md`, `docs/api/discovery.md`,
  `docs/guides/mcp.md`, `docs/guides/jobs-discovery.md`,
  `docs/guides/job-classes.md`, `contributor/reference/job-declaration.md`,
  `contributor/reference/runtime-persistence-data-model.md`,
  `contributor/architecture/codemaps/data-flow.md`,
  `contributor/adr/040-run-tags-are-an-observation-fixed-when-the-run-opens.md`
  (a dated amendment), `changelog.d/+tags.breaking.md`, `changelog.d/+tags.added.md`,
  `changelog.d/+tags.fixed.md`.
  - The breaking fragment names all three items of *Compatibility*. The docs say
    that tags are plain text and must not hold secrets, and quote every query for
    the shell.
  - Gate: run each documented command in `examples/standalone/tags_lab/` and compare.

## Wave 8

- [ ] **T14 Verify.** No product files.
  - `uv run ruff check src/ tests/ plugins/`, `uv run ruff format --check`,
    `uv run mypy src/`, `uv run lint-imports`, then the test tier that `test-tiers`
    selects.
  - Break each of these and see a test fail: the transform tags in boot; the late
    transform; `admitted_job` in the run record; `with_module_tags` in each
    provider; loading installed jobs; `where` in each of the four surfaces; the MCP
    visibility check on `unreadable`.
  - Walk `contracts.md` line by line. Rebuild the code graph with
    `python3 scripts/index-finalize.py . --targets graph --commit`.

## Known before starting

`tests/cli/test_run_tags_layers.py::TestTheConfigLayerIsReadQuietly::test_a_stray_key_beside_the_tags_stays_off_the_run_path[func]`
failed in the mixed parallel run above (`functualize_ai` "is not a package") and
passed when its file ran without the plugin suites. It depends on what ran before it
in the same worker. Run the CLI suites and the plugin suites as separate commands.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["T1"]},
    {"id": 1, "tasks": ["T2", "T3", "T4"]},
    {"id": 2, "tasks": ["T5"]},
    {"id": 3, "tasks": ["T6", "T7"]},
    {"id": 4, "tasks": ["T8", "T9"]},
    {"id": 5, "tasks": ["T10", "T11"]},
    {"id": 6, "tasks": ["T12"]},
    {"id": 7, "tasks": ["T13"]},
    {"id": 8, "tasks": ["T14"]}
  ]
}
```
