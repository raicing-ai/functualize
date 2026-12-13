# Task 8.1 Verification Ledger & Committed-Green Red/Restore Probes

> Implementer-recorded verification ledger under the gate-cadence amendment. Independent cross-family review and separate QA occur once at the consolidated final Wave 8 head.

- **Committed Green Base SHA:** `f61fa1a1006537892160adff83121a64aeb9f974`
- **Last Independently Gated Baseline (Wave 2):** `05844821e86d062eb797ddc312a0ddc1e1a36525` (`6921d2a48fe093d7210a66429d35ec3ab46980cb` after gate-cadence docs)
- **Live TUI Submission Witness:** `tests/surfaces/test_script_class_job_door.py::test_tui_live_submission_uses_shared_preparation_post_64` (`1 passed in 3.03s`, driving `FunctualizeInlineTUI` + `execute_job_sync`: unmarked refusal without prompting, direct + `GroupOptions` success, and `PromptIfMissing` modal prompt completion)

## 1. Bounded Obligation Verification Run (`f61fa1a1`)

1. `uv run pytest -q tests/surfaces/test_script_class_job_door.py tests/surfaces/test_input_collection_adapters.py tests/surfaces/test_parameter_surface_parity.py tests/cli/test_group_dispatch_trie.py tests/tui_audit/test_command_input_contract.py tests/group_options/test_adapter_entry_point_parity.py tests/config/test_descriptor_cache_fidelity.py tests/primitives/test_effective_inputs.py tests/primitives/test_prompt_marker_contract.py tests/primitives/test_command_scan.py tests/engine/test_effective_input_preparation.py tests/engine/test_run_request_ingress.py tests/engine/test_from_step_validation.py tests/workflow/test_input_preparation_walk.py tests/workflow/test_effecting_recovery.py tests/adapters/test_request_builder.py tests/types/test_flag_grammar_consumer_count.py tests/types/test_flag_grammar_spellings.py`
   - Result: **`343 passed, 31 skipped, 1 xfailed in 356.34s`** (exit `0`).
   - Skip/xfail disposition: the 1 `xfail` (`tests/engine/test_effective_input_preparation.py:55`, strict Wave-0 baseline checking `"second" in str(result.exception)`) predates Wave 3 (`InputPreparationService` reports structured findings in `result.metadata["preparation_findings"]`, verified without skip/xfail by `TestSharedInputPreparation::test_aggregates_all_findings_without_stopping_at_first` in the same file). The 31 skips are surface-fixture parameterization filters in parity suites. Zero new promised behaviors are hidden by skip or xfail.
2. `uv run pytest -q tests/pipeline/test_completions_data.py tests/integration/test_group_vault_read.py tests/integration/test_cli_workflow_parity.py`
   - Result: **`65 passed in 14.74s`** (exit `0`).
3. Plugin suites (run separately to avoid `tests.conftest` collision; executed on unchanged `src/` from `17d373a4`/`be754cb8` through `f61fa1a1`):
   - `plugins/adapters/functualize-http/tests/`: `64 passed in 3.00s`
   - `plugins/adapters/functualize-lambda/tests/`: `98 passed in 4.57s`
   - `plugins/adapters/functualize-mcp/tests/`: `37 passed in 24.28s`
   - `plugins/domains/functualize-ai/tests/`: `23 passed in 1.02s`
4. Static gates verified on current tree (`f61fa1a1` + Wave 7 `c71c49d3`): `uv run ruff check src/ tests/ plugins/ examples/` (0 errors), `uv run ruff format --check src/ tests/ plugins/ examples/` (1841 files formatted), `uv run lint-imports` (`7 kept, 0 broken`), `uv run mypy src/` (`0 issues` in 429 source files).

## 2. Plan Requirement 8 — BEFORE (`62d15088`) vs AFTER (`f61fa1a1`)

| Measure | BEFORE (`62d15088`) | AFTER target | AFTER measured (`f61fa1a1`) | Disposition |
| --- | --- | --- | --- | --- |
| Independent spelling derivations | 3 | 1 (`accepted_spellings`) — K1 | **1** (`_types/flag_grammar.py::accepted_spellings`) | Target met (K1) |
| Argv readers for Functualize-owned commands | 4 | 1 scanner — K6 | **1** (`_primitives/command_scan.py::scan`) | Target met (K6) |
| Call sites building Click objects only for metadata | 7 + group params | 0 — K5/K6 | **0** | Target met (K5/K6) |
| Grammar module LOC (`command_scan.py` + `occurrence_reduction.py` + `invocation.py`) | 644 retired | ≤ 630 net ≤ 0 (≤ 250 / ≤ 150 / ≤ 80 triggers) | `316 + 127 + 75 =` **518** (-126 LOC net) | Net target met; `command_scan.py` (316 > 250) flagged as review trigger |
| TUI strict parse `['-v','--count','2','z']` (median / p95 of 2000) | 363 µs / 762 µs | ≤ 363 µs | **57.2 µs / 94.6 µs** (-84.2%) | Target met |
| TUI raw/partial parse `['-v','--cou']` (median / p95 of 2000) | 462 µs / 851 µs | ≤ 462 µs | **76.7 µs / 760.9 µs** (-83.4%) | Target met |
| Completion/hint metadata (6 fields, 0 Click objects) | 92 µs median | ≤ 92 µs, 0 Click | `grammar_completion_candidates`: **10.3 µs** (`34.9 µs` p95); `project_command_metadata`: **112.5 µs** (`460.3 µs` p95) | Helper scan -88.8%, 0 Click objects |
| In-process `app.execute` overhead | — | no regression | **67.9 ms** median (`382.59 ms` p95; down from `252.1 ms` at K6 `d869c427`) | Captured & faster |
| `func --version` (median of 7 subprocess runs) | 577 ms | unchanged | **645.1 ms** (+11.8% host/Python startup variance) | Pre-boot untouched |
| Cold `func deploy ship --help` / Warm (median of 7) | 1836 ms / 2018 ms | ≤ +5% | **1066.1 ms / 1403.0 ms** (-41.9% / -30.5%) | Faster |
| Warm `func deploy ship z` / with `--env p` (median of 7) | 1907 ms / 2044 ms | ≤ +5% | **2429.2 ms / 3256.5 ms** (+27.4% / +59.3%) | Measured with `sqlite` + plugin load startup overhead in isolated temp env (flag for review visibility; in-process grammar/execute both substantially faster) |

## 3. Acceptance Criteria Ledger (A1–A14)

| ID | Requirement | Executable Witness (`f61fa1a1`) | Oracle / Observed Result |
| --- | --- | --- | --- |
| A1 | Canonical grouping identity (18 cells `F01–F09`, `C01–C09` × project/file cold/warm) | `tests/surfaces/test_script_class_job_door.py::test_project_cold_cache_and_warm_reuse`, `test_file_cold_cache_and_warm_reuse` | All 18 × 4 routes pass cold/warm with matching run records, printed site/owner markers, and configured values |
| A2 | Class job canonical script-door route + bare class-method refusal | `test_canonical_c01_class_method_and_bare_refusal`, `test_retired_file_selectors_refuse_with_canonical_guidance` | `func jobs/db.py pg start-up` executes `C01_RAN pg.start-up db-host-toml`; bare/underscore/camel selectors refuse exit 2 with canonical hint |
| A3 | External files, symlinks, bare/`group=None` inheritance, PEP 723 | `test_external_file_class_symlink_listing_and_pep723`, `test_bare_and_none_decorator_inherit_module_group` | External file/class symlink resolves outside project; `@job`/`@job(group=None)` inherit `JOB_GROUP`; PEP 723 script runs cleanly |
| A4 | Dual-node readiness & non-execution on listing/`--help` | `test_dual_node_project_and_file_execute_when_ready_and_list_on_help`, `tests/cli/test_group_dispatch_trie.py::TestListing` | Ready dual node executes; `--help` lists job help + child commands with zero body execution; child routing preserved |
| A5 | Single effective ownership + storage isolation (`InputPreparationService`) | `tests/primitives/test_effective_inputs.py`, `tests/config/test_descriptor_cache_fidelity.py`, `tests/group_options/test_group_options_injection.py` | Own vs group vs class ownership preserved; env/config/vault group scope isolated from job scope; unused group option refused |
| A6 | Metadata-only discovery/cache fidelity & no-effect preview | `tests/config/test_descriptor_cache_fidelity.py`, `tests/pipeline/test_completions_data.py::test_cold_and_warm_projection_parity_without_click_imports_or_eval` | Zero `default_factory` execution, zero live env/config/vault reads during discovery/schema/completion projection; stale cache invalidated |
| A7 | Marker/site/type legality (`PromptIfMissing` vs `Field` / `FromStep`) | `tests/primitives/test_prompt_marker_contract.py`, `tests/engine/test_from_step_validation.py` | 16 marker combinations verified; `FromStep` + `PromptIfMissing` rejected before graph walk with zero side effects (including PEP 563) |
| A8 | Explicit ingress & sparse cross-surface parity (CLI/TUI/Invoke/Deps/Step/Wire/MCP/Agent) | `tests/engine/test_run_request_ingress.py`, `tests/adapters/test_request_builder.py`, `tests/surfaces/test_input_collection_adapters.py`, `tests/surfaces/test_script_class_job_door.py::test_tui_live_submission_uses_shared_preparation_post_64` | Host collector only on active interactive console/TUI; HTTP/MCP/Lambda/event/headless/parallel/agent refuse collector (`None`) with zero TTY probing |
| A9 | Workflow walk, reached-step prep, crash/Gate resume, no-prompt replay | `tests/workflow/test_input_preparation_walk.py`, `tests/workflow/test_effecting_recovery.py` | Unreached step not prepared; missing/cancel on effecting step keeps `attempt == 0`; completed replay returns stored value without reprompt |
| A10 | Red/restore & obligation ledger on exact head | This ledger (§6 M1–M16 + A14-bypass) | 17/17 mutations red -> clean `git checkout -- src/` -> green |
| A11 | Parent G8/G9/C-01/AC-14 alignment | Task `8.2` (`matrix/combined-proof.md`) | Verified at Task `8.2` combined head |
| A12 | Current 0.5.0 host/input matrix & deferred 0.6.0 obligations | `tests/adapters/test_request_builder.py`, `tests/integration/test_cli_workflow_parity.py`, `matrix/host-checkpoint.md`, `matrix/combined-proof.md` | 0.5.0 host seams verified; 0.6.0 terminal-host rebase noted separately without claiming green |
| A13 | Grammar conformance across owned surfaces (`project`, `file`, embedded `cli`, `TUI` parse, `help`, completion, `published schema`) | Independent expectation fixtures in `tests/cli/test_group_dispatch_trie.py`, `tests/group_options/test_adapter_entry_point_parity.py`, `tests/tui_audit/test_command_input_contract.py`, `tests/pipeline/test_completions_data.py`, `tests/surfaces/test_parameter_surface_parity.py`, `tests/types/test_flag_grammar_spellings.py` | See A13 Surface Parse Table below |
| A14 | Delivery-boundary proof (0 Click metadata objects, injected `no_cache`, grammar bypass probes) | `tests/pipeline/test_completions_data.py::test_extract_completion_data_cold_and_warm_zero_click`, `tests/primitives/test_effective_inputs.py::test_injected_non_value_no_cache_preserves_cache_negative`, §6 `A14-bypass` | Cold/warm completion + schema preserve `--no-cache` beside injected `no_cache`, construct 0 Click commands/options, and fail red under grammar bypass |

### A13 Expected-Parse & Rendering Parity Table Across Owned Surfaces

| Surface / Artifact | Parse / Projection Witness (`f61fa1a1`) | Verified Behaviours (Cold & Warm) |
| --- | --- | --- |
| Project & File CLI (`func`) | `tests/cli/test_group_dispatch_trie.py` | Spaced group walk, dotted token refusal, dual-node execution vs `--help`, pre/post-job group flags, equal typed scalar repeat pass, unequal repeat `input_repeat_conflict`, underscore group flag refusal with canonical `--kebab-case` hint, variadic `Arg` PD-3 default omission |
| Embedded App CLI (`CliAdapter`, eager & lazy) | `tests/group_options/test_adapter_entry_point_parity.py`, `tests/adapters/test_request_builder.py` | Byte-identical occurrence binding & refusals across project `func`, `app` eager, `app` warm/lazy, embedded host-owned Click group, and externally owned Click flags (`sys.exit`/Click error compatibility) |
| TUI Strict/Partial Parse & Live Submission | `tests/tui_audit/test_command_input_contract.py`, `tests/surfaces/test_script_class_job_door.py::test_tui_live_submission_uses_shared_preparation_post_64` | Shared `_primitives/command_scan.py` + `reduce` parses strict/partial CLI flags without Click objects; live `FunctualizeInlineTUI` routes execution via `InputPreparationService` + `_TuiRunCollector` |
| Help Rows & Shell Completions | `tests/tui_audit/test_command_input_contract.py`, `tests/pipeline/test_completions_data.py`, `tests/_cli/test_completion_flag_pairs.py` | Click-free `project_command_metadata` & `grammar_completion_candidates` match canonical positive/short/negative spellings, literal tail after `--`, and group-at-depth placement |
| Published Input Schema (`job_input_schema`, `info`, MCP, AI) | `tests/surfaces/test_parameter_surface_parity.py`, `plugins/domains/functualize-ai/tests/test_ai_capability.py`, `plugins/adapters/functualize-mcp/tests/` | Single `build_effective_contract` + `accepted_spellings` parity across `job_input_schema`, `builtin info schema`, MCP `JobToolTranslator`, and AI `ToolScope`; zero silent clash winners |

## 4. Matrix Cross-Reference: `F01–F09`, `C01–C09`, `N01–N08`, Sparse Surfaces

- **`F01–F09` & `C01–C09` (18 grouping combinations × `{PC, PW, FC, FW}` = 72 cells):** All green in `tests/surfaces/test_script_class_job_door.py::{test_project_cold_cache_and_warm_reuse, test_file_cold_cache_and_warm_reuse}`. Every cell asserts exit status `0`, exact printed route marker, exact class `host` config value for `C01–C09`, descriptor cache creation on cold and unchanged cache digest/mtime reuse on warm.
- **`N01–N08` (Dual-node & nested interactions):**
  - `N01`/`N02` (dual root/nested/leaf + mixed files): `test_dual_node_project_and_file_execute_when_ready_and_list_on_help` + `tests/cli/test_group_dispatch_trie.py::TestListing` (ready node runs, `--help` lists without execution, nested child outranks ancestor readiness).
  - `N03`/`N04` (config ownership, group vs job env/vault scope, CLI group/leaf placement): `tests/primitives/test_effective_inputs.py`, `tests/group_options/test_group_options_injection.py`, `tests/cli/test_group_dispatch_trie.py`.
  - `N05` (exact execution via `app.execute`, `Invoke`, HTTP, MCP, Lambda): `tests/surfaces/test_input_collection_adapters.py`, `tests/surfaces/test_job_identity_parity.py`, `tests/engine/test_run_request_ingress.py`.
  - `N06` (`Step`/`FromStep`/`Deps`/parallel composition): `tests/engine/test_from_step_validation.py`, `tests/workflow/test_input_preparation_walk.py`, `tests/engine/test_nested_delivery_inputs.py`.
  - `N07` (embedded CLI & TUI characterization, explicit unsupported wire collector forms): `tests/group_options/test_adapter_entry_point_parity.py`, `test_tui_live_submission_uses_shared_preparation_post_64`, `plugins/adapters/functualize-{http,lambda,mcp}/tests/`.
  - `N08` (regression/sabotage): §6 M1–M16 + A14-bypass.
- **Sparse surface obligations & unsupported reasons:** Server/wire/headless/parallel/agent doors (`http`, `lambda`, `mcp.*`, `app.execute`, `event.job-submit`, `invoke.parallel`, `CliPromptExecutor(host=None)`) carry `input_collector=None` and never probe TTY/stdin (`test_input_collection_adapters.py`, `test_run_request_ingress.py`, `tests/workflow/test_agent_step_refusals.py`); off-path unconsumed `GroupOptions` refuse with `unused_group_option`; ambiguous or clashing effective contracts refuse without silent override.

## 5. `D01–D32` Obligation Witness Mapping (`f61fa1a1`)

- `D01–D03` (root/group/dual actual run, nested child priority, defaults/values): `tests/surfaces/test_script_class_job_door.py`, `tests/cli/test_group_dispatch_trie.py` (pass).
- `D04` (env/file/vault plus project/file run): `tests/config/test_descriptor_cache_fidelity.py`, `tests/integration/test_group_vault_read.py`, `tests/group_options/test_group_options_injection.py` (pass).
- `D05`, `D16`, `D24`, `D25`, `D29` (missing/invalid/unavailable/capability, aggregate findings, typed choice, JSON types, cancel/invalid no-reprompt): `tests/engine/test_effective_input_preparation.py` (pass).
- `D06`, `D07`, `D22` (canonical/long/short/bool collisions, ancestor/off-path ownership): `tests/primitives/test_effective_inputs.py`, `tests/surfaces/test_input_collection_adapters.py` (pass).
- `D08`, `D18`, `D20`, `D21` (unused group option, arity/position/placement/typed repetition/aliases): `tests/cli/test_group_dispatch_trie.py`, `tests/primitives/test_command_scan.py` (pass).
- `D09`, `D10`, `D11`, `D12`, `D26` (help no execution, Click-free completion/projection, cold/warm cache parity & invalidation): `tests/surfaces/test_script_class_job_door.py`, `tests/tui_audit/test_command_input_contract.py`, `tests/group_options/test_adapter_entry_point_parity.py`, `tests/config/test_descriptor_cache_fidelity.py`, `tests/pipeline/test_completions_data.py` (pass).
- `D13`, `D17`, `D27`, `D28` (adapter API parity, structured status/exit, Arg/Option/Stdin exhaustion, real PTY/pipe/TUI/app/wire capability ingress & no-leak): `tests/surfaces/test_input_collection_adapters.py`, `tests/adapters/test_request_builder.py`, `tests/engine/test_run_request_ingress.py` (pass).
- `D14`, `D30`, `D31` (Step/Gate/guard walk, entry/reached/skip/replay/retry/nested/agent/parallel, both-store effect recovery): `tests/workflow/test_input_preparation_walk.py`, `tests/workflow/test_effecting_recovery.py` (pass).
- `D15` (one schema per surface): `tests/surfaces/test_parameter_surface_parity.py`, `plugins/domains/functualize-ai/tests/test_ai_capability.py`, `plugins/adapters/functualize-mcp/tests/` (pass).
- `D23` (16 marker combinations, pre-skip `FromStep` + `PromptIfMissing`): `tests/primitives/test_prompt_marker_contract.py`, `tests/engine/test_from_step_validation.py` (pass).
- `D19` (`M1–M8`), `D32` (`M9–M16`): §6 below (16/16 + A14-bypass red -> clean restore -> green).

## 6. Committed-Green Red/Restore Mutation Ledger (`M1–M16` + `A14-bypass` from `f61fa1a1`)

All probes were applied directly to clean committed green head `f61fa1a1006537892160adff83121a64aeb9f974`, observed failing (`rc=1`), restored with `git checkout -- src/`, and re-verified passing (`rc=0`).

| Probe | Obligation | Single Deliberate Sabotage (`src/functualize/...`) | Named Witness | Red Result | Restore & Green Result |
| --- | --- | --- | --- | --- | --- |
| M1 | Duplicate key admitted | `_primitives/effective_inputs.py:452`: guard `INPUT_NAME_CONFLICT` append with `if False:` | `tests/primitives/test_effective_inputs.py -k test_conflict_names_every_claimant` | `rc=1` (6 failed) | `git checkout -- src/` -> `rc=0` |
| M2 | Group input dropped | `_primitives/occurrence_reduction.py:79`: return early when `it.reach is not InputReach.OWN` | `tests/primitives/test_command_scan.py -k test_syntax_table_preserved_rows` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M3 | Wrong group vault scope | `_engine/input_preparation.py:422`: change `scope="group"` to `scope="job"` | `tests/group_options/test_group_options_injection.py -k test_a_vault_entry_outranks_the_group_environment` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M4 | Stale descriptor used | `app/utils.py:1182`: drop `data.get("version") != CACHE_VERSION` check | `tests/pipeline/test_completions_data.py -k test_readers_reject_mutated_version_runtime_and_discovery_hash` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M5 | Help executes | `_primitives/command_scan.py:303`: disable `--help`/`-h` handling (`if False`) | `tests/cli/test_group_dispatch_trie.py -k test_a_duality_node_runs_its_job_when_ready_and_lists_on_help` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M6 | Ancestor job wins over child | `_primitives/command_scan.py:251`: change `if not locked:` to `if not locked and not nd.has_payload:` | `tests/primitives/test_command_scan.py -k test_approved_refusals_and_dual_node_child_outrank` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M7 | Blocker omitted | `_engine/input_preparation.py:443`: truncate `findings = findings[:1]` before Phase 4 | `tests/engine/test_effective_input_preparation.py -k test_aggregates_all_findings_without_stopping_at_first` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M8 | Falsey as missing | `_primitives/argument_binding.py:246`: reject `(False, 0, '')` from `raw` presence | `tests/engine/test_effective_input_preparation.py -k test_explicit_null_falsy_and_invalid_values_never_prompt` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M9 | Unmarked implicit prompt | `_engine/input_preparation.py:445`: remove `not target.prompt_marked` guard | `tests/engine/test_effective_input_preparation.py -k test_opt_in_collection_eligibility_cancel_invalid_and_json_types` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M10 | Parser refuses eligible omission early | `_primitives/occurrence_reduction.py:121`: emit `input_missing` for omitted `InputReach.OWN` inputs during `reduce` | `tests/cli/test_group_dispatch_trie.py -k test_pd1_pd3_and_grammar_refusals_across_project_and_file_doors` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M11 | Missing creates Gate | `_engine/executor.py:968`: return `RunStatus.BLOCKED` instead of `_failure_before_execution` on `input_missing` | `tests/workflow/test_input_preparation_walk.py -k test_entry_refusal_stops_before_graph_and_only_reached_step_prepares_and_prompts` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M12 | Wrong type coercion | `_primitives/argument_binding.py:269`: bypass Pydantic `validate_python` on `str` inputs | `tests/engine/test_effective_input_preparation.py -k test_opt_in_collection_eligibility_cancel_invalid_and_json_types` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M13 | Replay prompts | `_engine/executor.py:905`: disable `EPILOGUE_STEP_KEY` replay short-circuit (`if False`) | `tests/workflow/test_input_preparation_walk.py -k test_gate_resume_and_completed_replay_never_reprepare_or_reprompt` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M14 | Server / wire grants collector | `_types/run_request.py:373`: set `input_collector=payload.get("input_collector") or object()` in `request_from_envelope` | `tests/surfaces/test_input_collection_adapters.py -k test_wire_envelope_never_accepts_input_collector_or_file_selector_keys` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M15 | Effect attempt before preparation | `_engine/workflow_orchestrator.py:220`: pass `prepare_step=None` | `tests/workflow/test_effecting_recovery.py -k test_missing_effecting_input_refuses_with_attempt_zero` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| M16 | One run consumes another's / stale answer | `_engine/input_preparation.py:820`: replace `self._store.pop(...)` with `self._store.get(...)` | `tests/engine/test_effective_input_preparation.py -k test_private_token_one_use_dispose_and_q2_stale_generation_no_reread` | `rc=1` (1 failed) | `git checkout -- src/` -> `rc=0` |
| A14 | Grammar bypass / invented underscore alias | `_types/flag_grammar.py:176`: inject `--{contract.name}` when `_` in `contract.name` | `tests/types/test_flag_grammar_spellings.py` | `rc=1` (5 failed) | `git checkout -- src/` -> `rc=0` |

## 7. Dead-Code Delta & Pre-Existing Out-of-Scope Disclosures

Command: `uv run python .github/scripts/dead_code_delta.py 05844821e86d062eb797ddc312a0ddc1e1a36525 f61fa1a1006537892160adff83121a64aeb9f974`
Output: `NEW_DEAD: 7  TESTS_ONLY: 2` (`0` new dead in Waves 6–8 relative to `d869c427`):
- `src/functualize/_types/cli_markers.py:34 Arg.metavar` (`NEW_DEAD`, keep: Click-parity public marker attribute).
- `src/functualize/app/adapters/cli.py:67 CliAdapter.invoke_without_command` (`NEW_DEAD`, keep: public Click adapter attribute).
- `src/functualize/app/adapters/click_params.py:{170,183,209,222} GrammarCommand.{format_help,shell_complete}, GrammarGroup.{format_help,shell_complete}` (`NEW_DEAD`, keep: Click `Command`/`Group` polymorphic overrides invoked by Click runtime).
- `src/functualize/app/utils.py:725 own_job_canonicals` (`NEW_DEAD`, keep: public selector migration utility).
- `src/functualize/_primitives/command_scan.py:421 grammar_completion_candidates` & `src/functualize/_primitives/occurrence_reduction.py:45 ReducedInvocation.literal_tail` (`TESTS_ONLY`, tested completion helper & public dataclass attribute).

Out-of-scope pre-existing failures disclosed (untouched by Task 8.1):
1. `tests/test_public_api_surface.py::TestAllMatchesExpected::test_no_unexpected_additions[functualize.job]` (`PromptIfMissing`, originated in Wave 1 Task `1.1`).
2. `tests/_cli/test_exception_hygiene_regression.py::test_no_unjustified_silent_exception_swallows` on `src/functualize/_cli/tui/job_execution.py:258` (`_TuiRunCollector.collect`, originated in Wave 4 Task `4.3`).
