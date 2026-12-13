## Combined parent and registered file door proof

The combined checkout used the child as its first parent and the master-synced parent as its second. All source tests and mutations in this record refer to the committed integration source, except where an earlier attempt is explicitly identified. The final evidence commit changes only this record and the native task checklist.

| Input or checkpoint | Exact commit |
| --- | --- |
| Child input, `sdd/script-class-job-door` | `6feef513b8b77485e2e6f402e6bbfe26d84c1b4d` |
| Accepted child ancestor | `decf9d8119d82ccd8ab331e6263898993a6a2157` |
| Parent input, PR #167 / `sdd/single-file-job-identity` | `4ddbef7319de66764d0cc01b2c584362ae8f7ab7` |
| Integration source and primary mutation restore point | `565251da5957249ee95594182290e95874bdf1b0` |
| M10 terminal witness and restore point | `82219c4daf904f602a6d9c0f1a0b99b1e33f6c5d` |
| Plugin input, PR #154 / `test/secrets-bitwarden-tier1` | `6565840588504753d495483d3a9523ff1979751f` |
| Internal Wave 4 source / checkpoint record | `8a4747769a618e95eb0d300f06d09832ed983879` / `452348a72acab481a26cc1c80d5bc9924a351027` |

The parent PR entered integration with 24 passing checks and the expected `spec-artifacts-cleared` failure. Both sets of spec artifacts remain available for review. `git diff --exit-code 6feef513 HEAD -- .spec/features/single-file-job-identity` verifies that the historical parent artifacts match the child input byte for byte.

### Conflict resolution

| File | Resolution and witness |
| --- | --- |
| `_cli/inline_tui.py` | The handoff resolves its terminal grant and explicitly attaches its host collector before opening the stdout surface. The same request defines the surface and executes. The handoff tests check identity of the request and its lineage. |
| `_cli/tui/job_execution.py` | The worker keeps the child’s marshalled, run-scoped collector and sets the parent’s interaction grant before pushing its panel zone. The collector closes on worker exit. The live TUI submission and panel tests exercise the path. |
| `_engine/executor.py` | The parent’s interaction scope encloses the same lifecycle call that receives the child’s prepared values and workflow-step flag. The child’s preparation and structured refusal remain in place, including the retirement of ambient T45. The binding, workflow and effect suites exercise the combined path. |
| `_primitives/cache_format.py` | Retained one v29 definition and the fuller explanation of qualified injection metadata. Both implementations already agree on the codec fields. The child and parent descriptor fidelity suites run together. |
| `app/adapters/_request_builder.py` | One request resolves the parent grant, the child’s collector and format. The same lineage controls access to a pushed surface. A live surface opens only when the descriptor or an explicit preference warrants it. The adapter tests include foreign lineage refusal and cold/warm request identity. |
| `app/adapters/click_params.py` | Eager delivery retains reduced own and group values, workflow controls, and the parent’s request-bound stdout surface. A preparation-time missing config field preserves the parent job identity and env hint via the existing config hint renderer. |
| `app/adapters/lazy_command.py` | Warm delivery materializes the admitted job, resolves workflow flags inside the parent refusal mapping and opens the live surface from the same reduced request as eager delivery. |
| `tests/adapters/test_request_builder.py` | Retained both sides’ coverage for collector lifetime, terminal eligibility, stdout/stderr routing and request identity. The pushed-surface witness includes a different lineage as a negative control. |
| `tasks.md` | Retained the child’s current DAG, previous checkpoint records and approved 8.2 scope. Kept historical parent evidence intact. |
| Config and group missing-prompt tests | Reconciled two semantic conflicts from auto-merge. The parent’s headless and ambient-surface negatives now assert the approved structured bind refusal. The PTY test drives real request construction and checks that only the terminal door reads an answer. |

The parent already admits the approved `PromptIfMissing` export in `tests/test_public_api_surface.py`. The combined suite checks that single entry without another export change.

### Parent acceptance rows

| Row | Combined witness and expected outcome |
| --- | --- |
| AC-1 | G8 P-01/S-01. Both doors record `deploy` for the same site. |
| AC-2 | S-02 and I-01. The canonical multiword file command and the invoked child retain registered names. |
| AC-3 | S-07 runs the canonical spelling. S-08 refuses the retired camel selector and points to the canonical spelling. Project and API normalization witnesses are retained. |
| AC-4 | S-11–S-14 and S-20. Parent, subdirectory, unrelated CWD, symlink and dot-dot routes keep `ship-by-string` at the registered site. S-20 exercises a separate cold project. |
| AC-5 | S-04/S-10/S-15 and E-01–E-03. Trailing-underscore definitions and the loose file retain their canonical identity. PEP 723 entry selection and delegation still work. |
| AC-6 | S-05/S-06/S-16/S-17/S-21/S-22. Decorator, module and nested groups retain registered identities, including outside the project root. C-01 executes the class path on both boots and retains the bare refusal. |
| AC-7 | G8 O-01 sets `PUSH_RELEASE_API_KEY` and asserts actual value `k1`. O-04 asserts actual TOML value `k2`. O-02 retains the `push-release` diagnostic and `PUSH_RELEASE_<FIELD>` hint. O-03 checks structured stdout. |
| AC-8 | S-03/S-09/S-19. Collision and byte-copy runs keep their qualified identities. The focused collision suite asserts own code and site. |
| AC-9 | I-05/I-06/I-07 and `test_callable_peer_keeps_its_own_file_cold_and_warm`. Both files invoke their own child registration. Only the CLI selector spelling was migrated. |
| AC-10 | The G9 lazy materialization suite proves file site identity and source-less lookup without materialization, and ambiguity when two source-less registrations match. |
| AC-11 | G8 compares real run records, invocation and adapter doors, config/vault evidence, completion, history, hooks, events, and freshness against the independent identity table. Canonical C-01 is green without an xfail. |
| AC-12 | Retained the parent documentation and the child’s canonical CLI and input guidance. See the documentation verification command below. |
| AC-13 | Disposable exact-source PR #154 journey ran the strict-xfail body with `--runxfail`. It synced in project mode, read the matching digest from the file route and verified zero provider touches during that read. |
| AC-14 | Project P-07/P-08 keep the exact dotted/bare refusal messages. File listing and unknown/retired selectors now show canonical routes with no new run record. `test_file_listing_and_unknown_selector_publish_canonical_routes_only` and C-01 assert the replacements. |

### Review sequence

The named Wave 4 checkpoint is implementer evidence under the owner’s revised cadence. The consolidated review must be independent and cross model family. Its dedicated Wave 4 section covers the capability and no-leak matrix, current hosts, parent AC-4/7/11 and G8/G9, and the approved child replacement rows. Separate QA follows on the exact final combined head. The last independently gated head cited in the cadence record is `868f0e0cd2f35e7074f3fea1716ea24c646d35a7`.

The parent includes request lineage and terminal ownership at `de28f55a830f994dc695aa357cb35e70425a17a4`. PR #159, the separate terminal-host integration, is still open at `523ecaced25b4d445424d75f0c7c0ec337ce05ee`. Its cross-host switching and simultaneous-terminal cases remain later 0.6.0 obligations. The 0.5.0 host/input and parent prompt checks below use the code actually in this integration.

### Executed selections

The checkout used `uv sync --frozen --all-extras --all-packages` and Python 3.13, including the SQLite substrate. Terminal selections used `TERM=xterm-256color` and the test harnesses’ isolated scratch projects and terminals.

```sh
TERM=xterm-256color timeout 450 uv run --no-sync pytest -q -ra --no-header \
  tests/surfaces/test_job_identity_parity.py tests/execution/test_lazy_materialization.py
TERM=xterm-256color timeout 90 uv run --no-sync pytest -q -ra --no-header \
  tests/surfaces/test_job_identity_parity.py -k 'missing_config_keeps or class_method_script or file_listing'
TERM=xterm-256color timeout 300 uv run --no-sync pytest -q -ra --no-header \
  tests/cli/test_single_file_in_own_directory.py tests/cli/test_single_file_name_collision.py \
  tests/cli/test_cli_integration.py::TestSingleFileRouting \
  tests/cli/test_app_surface_output_format.py tests/cli/test_app_surface_prompt_gates.py \
  tests/config/test_env_name_rule_parity.py tests/surfaces/test_script_class_job_door.py \
  -k 'not test_grouping'
```

G8/G9 returned **49 passed, 1 intentional surface skip** (216.48 s). The final file diagnosis, listing and class controls returned **3 passed** (16.76 s). The targeted legacy plus child grouping selection returned **117 passed, 14 intentional surface skips** (243.49 s). The first combined G8 run found three legacy caller spellings and the missing validation identity hint; the canonical caller and hint corrections above made it green.

```sh
TERM=xterm-256color timeout 300 uv run --no-sync pytest -q -ra --no-header --run-slow \
  tests/adapters/test_request_builder.py tests/surfaces/test_input_collection_adapters.py \
  tests/engine/test_run_request_ingress.py tests/engine/test_effective_input_preparation.py \
  tests/engine/test_binding_door.py tests/engine/test_nested_delivery_inputs.py \
  tests/config/test_missing_config_prompt.py tests/group_options/test_group_options_missing_prompt.py \
  tests/workflow/test_input_preparation_walk.py tests/workflow/test_effecting_recovery.py \
  tests/group_options/test_adapter_entry_point_parity.py tests/config/test_descriptor_cache_fidelity.py \
  tests/discovery/test_config_field_contracts.py tests/test_public_api_surface.py \
  tests/_cli/test_orchestrator_handoff.py \
  tests/surfaces/test_script_class_job_door.py::test_tui_live_submission_uses_shared_preparation_post_64
```

Mandatory host/input and cache/public-surface controls returned **622 passed, 1 skipped, 1 historical xfail** (45.80 s). The skip is eager `FromJob[...]`, which refuses at import. The xfail is a Wave 0 exception-string witness. The structured aggregate-finding and Q2 one-use and stale-token service witnesses passed in the same suite. The service test supplies different generation values explicitly. `JobExecutionEngine.run_prepared` currently snapshots its default generation before preparation and reuses that value at consumption. The application host has no `catalog_generation` provider. The service proof leaves normal-ingress generation changes between preparation and consumption unproven.

```sh
TERM=xterm-256color timeout 360 uv run --no-sync pytest -q -ra --no-header --run-slow \
  tests/execution/test_prompt_eligibility.py tests/execution/test_prompt_authority_concurrency.py \
  tests/execution/test_surface_routing.py tests/execution/test_tty_live_lineage.py \
  tests/ui/test_stdout_surface_ownership.py tests/ui/test_stdout_surface.py \
  tests/engine/test_interaction_resolution.py tests/types/test_interaction_grant.py \
  tests/app/test_with_interaction.py tests/_cli/test_panel_live_zone.py \
  tests/_cli/test_job_execution_thread_worker.py tests/e2e/test_prompt_eligibility_plugin.py
TERM=xterm-256color timeout 180 uv run --no-sync pytest -q -ra --no-header --run-slow \
  tests/e2e/test_prompt_eligibility_plugin.py::test_a_non_live_normal_format_run_is_still_answered_by_the_plugin
```

The larger parent-host probe returned 188 passed and two failures for non-live plugin prompts (cold and warm). Direct reduced submissions were opening stdout for all jobs. After using the same actual live preference as the eager and lazy paths, both red cases passed. The earlier `TERM=dumb` terminal rendering failure also passed under the terminal profile above.

The Bitwarden proof used a separate virtualenv with the same combined core and the plugin extracted at its pinned SHA. `git archive <plugin-sha> plugins/credentials/functualize-secrets-bitwarden` supplied the disposable workspace. `uv pip install --no-deps --no-sources -e <plugin-source>` installed that source into the isolated virtualenv. With a private HOME and all four XDG roots and with real Bitwarden credentials and endpoints unset, `<isolated-venv>/bin/python -m pytest --rootdir=<plugin-source> -q --runxfail <plugin-source>/tests/test_journey_pairs.py -k single_file_mode` returned **1 passed, 9 deselected** (10.77 s). The fake provider and offline tripwires are part of the plugin’s unchanged test body.

Ruff check and formatting, mypy (434 files), seven import contracts, and `git diff --check` passed. The dispatch-range advisory `uv run --no-sync python .github/scripts/dead_code_delta.py 6feef513 565251da` returned eight `NEW_DEAD`, zero `TESTS_ONLY`: two parent HTTP stub callbacks and six parent prompt fixture jobs loaded by the real CLI. The probe reported no added production symbol.

### Committed source mutation evidence

Each mutation ran one bounded pytest selection from the combined checkout with `TERM=xterm-256color`. The runner compiled the edited source, required a named failure, restored the changed file to its exact committed bytes in `finally`, and ran the identical command again. Each row exited 1 with the mutation and 0 after restoration. The source returned to a clean tracked tree. The first M10 selector stayed green because it did not send an eligible omission through a real terminal. The test-only checkpoint above adds PTY project and file cases that wait for an explicit prompt, submit `eu-test`, and check the job’s actual output. Both cases failed under M10 and both passed on restoration.

| Probe | Deliberate change | Witness arguments to `.venv/bin/pytest -q --no-header` |
| --- | --- | --- |
| M1 | Suppress duplicate-key findings | `tests/primitives/test_effective_inputs.py -k test_conflict_names_every_claimant` |
| M2 | Drop group occurrences | `tests/primitives/test_command_scan.py -k test_syntax_table_preserved_rows` |
| M3 | Read group vault keys from job scope | `tests/group_options/test_group_options_injection.py -k test_a_vault_entry_outranks_the_group_environment` |
| M4 | Accept the wrong descriptor cache version | `tests/pipeline/test_completions_data.py -k test_readers_reject_mutated_version_runtime_and_discovery_hash` |
| M5 | Continue to job dispatch on `--help` | `tests/cli/test_group_dispatch_trie.py -k test_a_duality_node_runs_its_job_when_ready_and_lists_on_help` |
| M6 | Prefer the ancestor job over its child | `tests/primitives/test_command_scan.py -k test_approved_refusals_and_dual_node_child_outrank` |
| M7 | Keep only the first blocker | `tests/engine/test_effective_input_preparation.py -k test_aggregates_all_findings_without_stopping_at_first` |
| M8 | Treat false, zero and empty string as absent | `tests/engine/test_effective_input_preparation.py -k test_explicit_null_falsy_and_invalid_values_never_prompt` |
| M9 | Allow collection without the opt-in marker | `tests/engine/test_effective_input_preparation.py -k test_opt_in_collection_eligibility_cancel_invalid_and_json_types` |
| M10 | Refuse an eligible omitted argument in CLI occurrence reduction | `tests/surfaces/test_job_identity_parity.py -k test_marked_omission_reaches_the_terminal_collector` |
| M11 | Return a Gate status for a missing input | `tests/workflow/test_input_preparation_walk.py -k test_entry_refusal_stops_before_graph_and_only_reached_step_prepares_and_prompts` |
| M12 | Skip string conversion for collected answers | `tests/engine/test_effective_input_preparation.py -k test_opt_in_collection_eligibility_cancel_invalid_and_json_types` |
| M13 | Walk and reprepare a recorded step | `tests/workflow/test_input_preparation_walk.py -k test_gate_resume_and_completed_replay_never_reprepare_or_reprompt` |
| M14 | Accept a private collector from the wire | `tests/surfaces/test_input_collection_adapters.py -k test_wire_envelope_never_accepts_input_collector_or_file_selector_keys` |
| M15 | Skip effecting-step preparation | `tests/workflow/test_effecting_recovery.py -k test_missing_effecting_input_refuses_with_attempt_zero` |
| M16 | Leave the prepared token in the store after use | `tests/engine/test_effective_input_preparation.py -k test_private_token_one_use_dispose_and_q2_stale_generation_no_reread` |
| A14 | Add a synthesized underscore spelling | `tests/types/test_flag_grammar_spellings.py` |
| host-lineage | Grant a pushed collector to a foreign lineage | `tests/adapters/test_request_builder.py -k test_tty_prefers_pushed_terminal_stdout_surface_and_ignores_ambient` |
| host-request | Open the surface with a different request | `tests/adapters/test_request_builder.py -k test_one_request_opens_the_surface_and_runs` |
| file-class | Remove class owners from the file route | `tests/surfaces/test_job_identity_parity.py -k test_class_method_script_cell` |
| config-hint | Suppress the missing-config source hint | `tests/surfaces/test_job_identity_parity.py -k test_missing_config_keeps_its_identity_and_source_hint` |

### Open validation

The shell documentation pass (`timeout 320 uv run --no-sync python .agents/skills/doc-verify/scripts/run-scenario examples/docs/scenarios/ --engine shell --allow-skips`) reached two failed scenarios before the outer timeout (exit 124). The fast-tier command in `j-dev-contrib` returned 1. `k-group-options.toml` still expects `func deploy web run v1 --env prod` to exit 2, although the approved group-flag placement now makes it exit 0. The documentation scenario file is outside the 8.2 file allowlist. AC-12 remains open.

The focused `TERM=xterm-256color timeout 100 uv run --no-sync python .agents/skills/doc-verify/scripts/run-scenario examples/docs/scenarios/k-group-options.toml --engine shell --allow-skips` reproduced the same mismatch. A direct `TERM=xterm-256color timeout 75 uv run --no-sync pytest -q --no-header tests/_cli/test_exception_hygiene_regression.py` reproduced the previously recorded fast-tier failure in `_TuiRunCollector.collect`. That function’s flagged catch and suppression are already present in the child input. This task resolved the worker request conflict without changing the collector’s exception handling.
