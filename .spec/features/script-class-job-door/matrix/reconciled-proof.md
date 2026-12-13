# Reconciled repair checkpoint

Repository-native Execute, Wave 8 continuation, under the Option D amendment in `tasks.md`. This is a partial implementation checkpoint. The historical parent and child evidence remains available at its original revisions.

| Input | Exact SHA |
| --- | --- |
| Parent input | `4ddbef7319de66764d0cc01b2c584362ae8f7ab7` |
| Child input | `760c59cfe95e8680f971d8801722e270939b1af5` |
| Parent-first unrepaired merge | `b0c7a71ff614f6d8fa407e8af0c9a33b5103a5cf` |
| Authorized implementation base | `eaccc5cc77a0602c3120b7a897d595c245436939` |
| Plugin reference for the pending disposable rerun | `6565840588504753d495483d3a9523ff1979751f` |

## Reference alignment

Resolved the current F1RB manifest live before implementation. Edition 12 at reference commit `74d6fd13c7186ae8a7b400c65e25097f2cfe9819` pins reading blob `d8350a15aa4f3340a410942b2e419d0c9157691a`, which matched the downloaded edition. Chapter 03 flexible placement and explicitly consumed group owners are aligned with 8.3 and R4. Chapter 05 catalog metadata, one preparation and stale-context validation are aligned with Q2. The app epoch is a derived implementation choice. Chapter 07 retains hard refusal and redaction for unreadable credentials, with the direct app envelope still under owner decision. Chapter 08 retains no attempts or inherited authority before successful preparation. Chapter 10 covers the terminal ownership model; host switching remains a separate 0.6.0 obligation. No reference revision is required for the implemented slice.

## Verified checkpoints

- **8.3** `b855617aee9cbc29d04c364df201644c1cb6f50e`. The pinned fixture failed step 6 with actual exit 0. The updated command checks `env      = prod` with exit 0. The sibling still refuses with exit 2 and its current `No such option: --region` diagnostic. The unrelated ungrouped control still passes. The focused shell scenario passed all eight steps. Restoring only the step 6 refusal expectation gave exit 1, and restoring the fix gave exit 0.
- **8.4** `fce978a5533d47ddc4641b8046127258f3b6a920` plus type-only `1be8e77db1bc5b75d367f438edece99ea99d13ce`. The new normal `app.execute(request_for(...))` witness initially returned success after registration. With an app-owned generation and a fresh read at token consumption, it returned `prepared_token_invalid`, emptied the token store, read and prompted once, evaluated the default once and left the body uncalled. A fresh call read the new source value exactly once. Stable, no-op refresh, failed refresh with the existing catalog installed, duplicate registration and cold/warm lazy controls passed. Single-site reuse of the preparation generation made the witness red, then restoration returned it to green. The binding, eager boot, workflow and effect recovery, facade and API selection returned 462 passes and one skip.
- **R1** `83daeb19fe31f277dc4d5f71f3bf1abc8dad8e5c`. Both duplicated-prefix cases, both absent enum-choice cases and the first narrow matrix case reproduced. Typed positional argument help shares the effective contract with Click-free projection. The slow help oracle checks actual rendered labels and metadata. The bounded command paths, parameter types and matrix rows 5 eager and 6 postponed-annotations returned 58 passes, eight skips and two R2 deselections. Duplicating the prefix and suppressing the argument rows independently made their selected witnesses red. The restored probes passed.
- **R2** `2cc3c01e943b1274205e0388b92ab37de1f515b9`. Reproduced the exact legacy wording and lost declaration findings, plus `PT1H` conversion and missing-input envelope cases. The CLI reports both the independently known declaration and argv errors for a refused job. Typed date diagnostics still identify the parameter and type, and TUI ISO duration conversion uses the same validation authority as binding. The bounded CLI and slow matrix selection returned 67 passes and two skips. Suppressing the declaration finding and bypassing ISO duration conversion independently failed and passed on restoration.
- **R3** `01daa6409918a92107b15522800252f819041f1b`. The AST hygiene rejection and real PTY Ctrl-C traceback both reproduced. Raw terminal diagnostics avoid reentering the broken log handler and omit user content. The entry point exits 130 on interruption. Six TUI/PTY tests passed. Removing the log diagnostic and re-raising the interrupt made their respective witnesses fail and pass after restoration.


- **R4 checkpoint** `eb7391643a36870d741e12e0646f1b98f9c68c2b`. The ordered integration and completion reproduction recorded an injected class's `_group.py` from the preceding project's directory while the current group's metadata named its own `_group.py`. The discovery import scopes the conflicting sibling group module while it extracts descriptors. Qualified ownership and ambiguity matching did not change. The four focused project/app and cold/warm projection cases passed. Disabling the scoping caused the three reproduced ownership failures and gave four passes after restoration. Dependency execution and both freshness lookups now pass only shared owner/field values to upstreams. The force and freshness composition witness passed for both app and `func`, and the separately bounded broad composition selection reached its limit. An additional mixed-project runtime control returned `first` for the first cold app, `second` for the second cold app, then incorrectly returned `first` for the warm second app. The warm loader in `_discovery/lazy_wrapper.py::_import_real_function` switches the job module but leaves the sibling alias shared. That file is outside R4’s allowlist. R4 remains open for the scope decision and a green warm runtime witness.

## Reproduction commands

Commands ran from the reconciled checkout with `TERM=xterm-256color`, the frozen all-extras/all-packages environment, and isolated test scratch paths. The original matrix records remain the source for the outstanding complete selections.

```sh
uv run --no-sync python .agents/skills/doc-verify/scripts/run-scenario examples/docs/scenarios/k-group-options.toml --engine shell --allow-skips
uv run --no-sync pytest -q --no-header tests/engine/test_binding_door.py tests/app/test_eager_boot_provider.py tests/workflow/test_input_preparation_walk.py tests/workflow/test_effecting_recovery.py tests/test_facade_loc_limits.py tests/test_public_api_surface.py
uv run --no-sync pytest -q --no-header --run-slow tests/cli/test_command_path_surface.py tests/cli/test_parameter_types.py 'tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows5-eager]' 'tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows6-pep563]' -k 'not test_it_names_the_parameter_and_the_expected_form'
uv run --no-sync pytest -q --no-header --run-slow tests/cli/test_invalid_call_rendering.py tests/cli/test_handle_group_integration.py tests/cli/test_parameter_types.py 'tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows1-eager]'
uv run --no-sync pytest -q --no-header --run-slow tests/_cli/test_exception_hygiene_regression.py tests/_cli/test_job_execution_thread_worker.py tests/e2e/test_interactive.py::TestSignalHandling::test_ctrl_c_exits_cleanly tests/surfaces/test_script_class_job_door.py::test_tui_live_submission_uses_shared_preparation_post_64
uv run --no-sync pytest -q --no-header tests/integration/test_surface_feature_matrix.py tests/pipeline/test_completions_data.py -k 'test_the_flag_reaches_the_job or test_cold_and_warm_projection_parity_without_click_imports_or_eval or test_extract_completion_data_cold_and_warm_zero_click'
uv run --no-sync pytest -q --no-header examples/standalone/composition_lab/tests/test_composition_lab_e2e.py -k test_force_overrides_freshness
```

## Remaining gates

R5 CLI and direct app baselines reproduced. The direct app envelope stays held for owner disposition. R6 reproduced 15 failures, including the old in-memory scope assertion. Strict MkDocs reproduced three broken relative ADR links in R7. The graph probe reported source content changed since the recorded build. R8's frozen skill-router gate stays held for owner disposition. No historical baseline was overwritten.

Task 8.2 remains unchecked. The full combined AC-1–14, G8/G9, disposable pinned Bitwarden, all child obligations, 21 historical probes and exact-head CI acceptance remain part of the final gate. The consolidated independent author-aware cross-family review still needs its dedicated Wave 4 section, followed by separate QA on the same final head.
