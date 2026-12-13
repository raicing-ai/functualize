# Reconciliation baseline

The Option D baseline is `b0c7a71ff614f6d8fa407e8af0c9a33b5103a5cf` on `sdd/script-class-job-door-reconciled`, with first parent `4ddbef7319de66764d0cc01b2c584362ae8f7ab7` and second parent `760c59cfe95e8680f971d8801722e270939b1af5`. Master at preflight was `de28f55a830f994dc695aa357cb35e70425a17a4`. Preflight confirmed the parent was already an ancestor of the child. `git merge --no-ff` from the parent completed with **zero new conflicts**. Both the merge and the pinned child have tree `e544319ef1bec933af0dd6d0093c5c2f9756710f`, independently confirmed by `git diff --exit-code 760c59cf b0c7a71f`. The two input branches remain at their original SHAs. Changing the first-parent order cannot make the source baseline green.

## What the earlier integration resolved

`git merge-tree --write-tree 4ddbef73 6feef513` (where `6feef513` is the child before its earlier integration) reports nine conflicts. They are already resolved in `565251da`, which is reachable from the pinned child. This merge inherits those decisions. The following rules and the corresponding oracles are recorded in [the earlier combined proof](combined-proof.md). Both sets of spec artifacts and earlier evidence remain in the tree.

| Historical conflict | Rule inherited at the reconciled head |
| --- | --- |
| `src/functualize/_cli/inline_tui.py` | Parent interaction grant and lineage own access to the pushed surface. Child attaches its explicit collector to the same request before opening that surface. |
| `src/functualize/_cli/tui/job_execution.py` | Parent interaction grant precedes panel creation. Child collector remains per run and marshals to the owning UI, and closes on worker exit. |
| `src/functualize/_engine/executor.py` | Parent interaction scope wraps the child prepared lifecycle call. Child controls preparation, structured findings and the removal of ambient auto prompting. |
| `src/functualize/_primitives/cache_format.py` | One cache v29 definition with the same serialized fields and complete qualified declaration metadata rationale. |
| `src/functualize/app/adapters/_request_builder.py` | Parent grant and child collector, format and routing eligibility share one request lineage. A live surface opens only for a descriptor or explicit preference that warrants it. |
| `src/functualize/app/adapters/click_params.py` | Child reduced own/group inputs and workflow controls with the parent's request-owned stdout surface, identity and missing config hints. |
| `src/functualize/app/adapters/lazy_command.py` | Same as eager, with parent refusal mapping and one request for materialization and the live surface. |
| `tests/adapters/test_request_builder.py` | Keep both coverage sets for collector lifetime, terminal eligibility, machine output and different-lineage denial. |
| `tasks.md` | Preserve the child task graph and recorded decisions along with the historical parent evidence. |
| Semantic auto-merge cases in `tests/config/test_missing_config_prompt.py` and `tests/group_options/test_group_options_missing_prompt.py` | Keep parent's headless/no-read requirements. Match the child's approved explicit collector and structured bind refusal. |

`git diff --exit-code 6feef513 b0c7a71f -- .spec/features/single-file-job-identity` returned zero.

## Reference and scope

F1RB `main` was fetched before this Plan. Manifest revision 12 at `74d6fd13c7186ae8a7b400c65e25097f2cfe9819` pins HTML blob `d8350a15aa4f3340a410942b2e419d0c9157691a`. Chapter 03 flexible placement and consumed group ownership are **ALIGNED** for AC-12 and R4. Chapter 05 catalog metadata, invocation preparation and one-resolution lifecycle are **ALIGNED** with Q2 and R5. The app epoch mechanism is **DERIVED**, and the production gap is **IMPLEMENTATION-GAP**. The earlier red fixture is **DOC-DRIFT**. Chapters 08 and 10 keep workflow attempt/replay and authorized hosts within the parent/child contract. Later terminal switching/session work stays **OUT-OF-SCOPE**. The frozen skill evaluation is **OUT-OF-SCOPE** pending a separate owner disposition. This reconciliation needs no reference edit.

## Baseline commands and outcomes

The completed GitHub jobs at the pinned child, [run 49112257999](https://github.com/raicing-ai/functualize/actions/runs/49112257999), are cited as **same-tree CI** evidence and kept distinct from the local tests at the merge SHA. Local environments used `uv sync --frozen --all-extras --all-packages --group docs --python 3.11`, plus the pinned Floci image on a dedicated loopback port and isolated Python 3.12 and 3.13 environments for the AWS legs.

| Job or probe | Local merged-head result | Completed same-tree CI at child |
| --- | --- | --- |
| Fast tier | Both configured shards reached their 590 s bounds, with no final totals. The 39 exact CI red nodes reran in 59.33 s, with 36 reproduced failures and 3 passes. | 39 failed, 18,272 passed, 1,863 skipped, 1 xfailed. |
| Examples | 5 failed, 288 passed in 504.62 s. Same five node IDs. | 5 failed, 288 passed. |
| AWS credentials / Python 3.11, 3.12, 3.13 | Full legs reached 500 s limits. Exact wrong-key journey reproduced 1 failure in each version (33.11 s, 32.03 s, 28.31 s). Real pinned emulator, zero AWS account credentials. | Each leg: 1 failed, 259 passed. Plugin actions after the failing test step did not run. |
| Shell doc-verify | All-scenario command reached 540 s. Focused shell scenarios reproduced two failed steps, k-group-options/6 and n-composition/30. The standalone AC-12 command exited 0 with `env      = prod`. | k-group-options/6, n-composition/30, j-dev-contrib/1 red. |
| Strict MkDocs | Exit 1, three broken ADR links. | Same three warnings and strict-build failure. |
| Index freshness | Exit 1, graph source content changed since the build at `6fc2240eda62`. | Same graph failure. |
| Full suite | Outside the bounded local fast rerun; full suites are final-head verification. | 3.13 reported 55 failed, 19,784 passed, 331 skipped, 1 xfailed. 3.11/3.12 cancelled. Additional known nodes are below. |
| Q2 normal ingress | Red assertion: catalog mutation goes unobserved, one body call and success. | Earlier combined proof ran the service-only generation witness. |
| Retained specs | Intentionally retained through proof and review. | `spec-artifacts-cleared` red for that reason. |

Exact merge-head CI was triggered separately as [run 49138276301](https://github.com/raicing-ai/functualize/actions/runs/49138276301). Its remaining results are asynchronous. The completed same-tree CI fills in the capped local runs without presenting them as finished locally.

Reproduction selectors for the fast tier use standard pytest options (no `--run-slow`). Shard A: `tests/cli tests/_cli tests/tui tests/tui_audit tests/tui_group_options tests/surfaces tests/group_options tests/adapters tests/pipeline tests/integration tests/standalone tests/plugins tests/plugin tests/e2e`. Shard B: `tests` with these same directories excluded. Both use `TERM=xterm-256color`, `uv run --no-sync pytest -q --no-header --tb=short`, bounded by 590 seconds each, with 5 and 4 workers. Examples use `uv run --no-sync pytest examples/ -n 2 -q --no-header --tb=short`. The AWS commands use `FUNCTUALIZE_REQUIRE_EMULATOR=1`, the ephemeral Floci endpoint and `uv run --no-sync pytest plugins/credentials/functualize-secrets-aws/tests -q -rs --tb=short` in each Python environment. Doc jobs use the shell scenario runner as in CI, `uv run --no-sync mkdocs build --strict` and `python3 scripts/index-preflight.py . --checks graph --mode gate`.

Q2 diagnostic at the merged head used an ordinary `app.execute(request_for("work"))` with a wrapper around the existing preparation service. The wrapper first obtained the ready token, then registered a different definition through `app.register_dynamic_job`, then returned the token. Preparation received `[None]`, the app host generation was `None`, and the assertion for stale refusal with zero body calls failed (`RunStatus.SUCCESS`, one body call, no preparation finding). `executor.py:861–878,916–929,968–972` shows why a provider alone is insufficient: the normal submission takes one value before preparation and reuses it at consumption. The planned witness must catch the reread of the generation counter, with no reread of inputs.

## Red node ledger

(i) stale expectation superseded by approved behavior, (ii) defect against retained or approved behavior, (iii) requires owner contract/scope decision. A node can show more than one symptom. R1–R8 refer to the bounded regression rows in [tasks.md](../tasks.md). For same-tree CI, job labels name the original completed jobs, not newly issued CI on the merge commit. The input job logs hold full framework assertions and surface differences. Local-only observations are recorded separately.

| Exact pytest node ID | Prior same-tree CI job | Class / plan row | Failed assertion or observed error |
| --- | --- | --- | --- |
| `tests/_cli/test_exception_hygiene_regression.py::test_no_unjustified_silent_exception_swallows` | fast, full313 | ii / R3 | AST found silent broad `except Exception: pass` in TUI `job_execution.py:130`. |
| `tests/cli/test_command_path_surface.py::test_app_door_grouped_literal_dot_leaf_runs_under_printed_path` | fast, full313 | ii / R1 | Expected one app prefix, got two in the printed usage path. |
| `tests/cli/test_command_path_surface.py::test_app_door_suggests_and_uses_full_grouped_path` | fast, full313 | ii / R1 | Expected one app prefix, got two in the printed usage path. |
| `tests/cli/test_handle_group_integration.py::TestGlobalFlagPlacement::test_unknown_flag_after_group_errors` | fast, full313 | i / R2 | Expected 'unknown option', got 'No such option: --bogus-flag'. |
| `tests/cli/test_invalid_call_rendering.py::test_missing_argument_refuses_cleanly` | fast, full313 | i / R2 | Expected 'Missing' with capital M, got a field-specific 'Required input p is missing' diagnostic. |
| `tests/cli/test_invalid_call_rendering.py::test_refused_job_refuses_whatever_its_arguments[flag]` | fast, full313 | ii / R2 | Expected the rejected-declaration finding even with invalid argv, got No such option --p alone. |
| `tests/cli/test_invalid_call_rendering.py::test_refused_job_refuses_whatever_its_arguments[extra-positional]` | fast, full313 | ii / R2 | Expected the rejected-declaration finding even with invalid argv, got Got unexpected extra argument (x) alone. |
| `tests/cli/test_parameter_types.py::TestEnumParameters::test_an_enum_member_is_offered_as_a_choice[func]` | fast, full313 | ii / R1 | Positional enum choices red/blue absent from help. |
| `tests/cli/test_parameter_types.py::TestEnumParameters::test_an_enum_member_is_offered_as_a_choice[app]` | fast, full313 | ii / R1 | Positional enum choices red/blue absent from help. |
| `tests/cli/test_parameter_types.py::TestAMalformedValueIsAUsageError::test_it_names_the_parameter_and_the_expected_form[func]` | fast, full313 | i / R2 | Expected literal 'ISO-8601', got a typed invalid-date diagnostic naming field d. |
| `tests/cli/test_parameter_types.py::TestAMalformedValueIsAUsageError::test_it_names_the_parameter_and_the_expected_form[app]` | fast, full313 | i / R2 | Expected literal 'ISO-8601', got a typed invalid-date diagnostic naming field d. |
| `tests/cli/test_vault_commands.py::TestSync::test_job_run_refuses_inline_secret_below_environment` | fast, full313 | ii + iii / R5 | Expected ValueError identifying the inline credential declaration even with an env override. No raise. Preserve the refusal; owner decides the public app delivery form. |
| `tests/integration/test_local_vault_e2e.py::TestScopedAcceptance::test_shared_v2_ciphertext_decrypts_and_wrong_key_stops_fallback` | fast, full313 | ii + iii / R5 | Wrong key should stop before plaintext fallback. Expected VaultEntryUnreadableError, no raise. |
| `tests/integration/test_local_vault_e2e.py::TestTheRefusalReachesTheUserAsALine::test_it_exits_refused_not_job_raised` | fast, full313 | ii / R5 | Expected CLI REFUSED (3), got missing api_token usage refusal (2). |
| `tests/integration/test_local_vault_e2e.py::TestTheRefusalReachesTheUserAsALine::test_it_is_a_message_not_a_traceback` | fast, full313 | ii / R5 | Expected the redacted 'vault remove' remediation, got missing api_token. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[pipe-pipe-core]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[pipe-pipe-inline]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[closed-pipe-core]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[closed-pipe-inline]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[pipe-tty-core]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[pipe-tty-inline]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[tty-pipe-core]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_missing_secret_keeps_validation_panel[tty-pipe-inline]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_unexpected_isatty_error_preserves_validation_and_pipe[stdin-core]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_unexpected_isatty_error_preserves_validation_and_pipe[stdin-inline]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_unexpected_isatty_error_preserves_validation_and_pipe[stdout-core]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_unexpected_isatty_error_preserves_validation_and_pipe[stdout-inline]` | fast, full313 | i / R6 | Expected old 'token  Field required' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_second_isatty_error_preserves_validation_and_pipe[stdin]` | fast, full313 | i / R6 | Expected old 'Missing required value 'token'' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_noninteractive_prompt_refusal.py::test_second_isatty_error_preserves_validation_and_pipe[stdout]` | fast, full313 | i / R6 | Expected old 'Missing required value 'token'' wording, got 'Required input token is missing'. Preserve exit 2, no read/body/warnings and the env hint. |
| `tests/integration/test_surface_feature_matrix.py::TestGroupOptions::test_the_flag_reaches_the_job[func]` | fast | ii / R4 | Expected exit 0 and ENV=prod for a declared injected mid-path --env. The command refused. |
| `tests/integration/test_surface_feature_matrix.py::TestGroupOptions::test_the_flag_reaches_the_job[app]` | fast, full313 | ii / R4 | Expected exit 0 and ENV=prod for a declared injected mid-path --env. The command refused. |
| `tests/integration/test_vault_keyring_unlock_e2e.py::TestALockedKeyringRefusesAtOnce::test_a4_a_locked_keyring_refuses_a_piped_run_without_a_prompt` | fast, full313 | ii / R5 | Expected hard keyring REFUSED (3) without prompt. Got missing api_token / exit 2. |
| `tests/integration/test_vault_keyring_unlock_e2e.py::TestALockedKeyringRefusesAtOnce::test_a5_no_keyring_is_refused_without_waiting` | fast, full313 | ii / R5 | Expected hard keyring REFUSED (3) without prompt. Got missing api_token / exit 2. |
| `tests/integration/test_vault_keyring_unlock_e2e.py::TestParallelRunsOnALockedKeyring::test_two_parallel_piped_runs_both_refuse_at_once_without_a_prompt` | fast, full313 | ii / R5 | Expected hard keyring REFUSED (3) without prompt. Got missing api_token / exit 2. |
| `tests/integration/test_vault_keyring_unlock_e2e.py::TestUnlockElsewhereThenRun::test_a_cancelled_unlock_leaves_the_run_refused` | fast, full313 | ii / R5 | Expected hard keyring REFUSED (3) without prompt. Got missing api_token / exit 2. |
| `tests/pipeline/test_completions_data.py::TestAdmittedCommandProjection::test_cold_and_warm_projection_parity_without_click_imports_or_eval` | fast, full313 | ii / R4 | Projection has no (GROUP, deploy, env) entry where the job really injects the group. |
| `tests/pipeline/test_completions_data.py::TestGrammarCompletionCandidates::test_extract_completion_data_cold_and_warm_zero_click` | fast, full313 | ii / R4 | Expected --env in published options, got cache/image/region options only. |
| `tests/skill_router_eval/test_corpus.py::test_v2_lock_matches_corpus_catalog_and_comparators` | fast, full313 | iii / R8 | Frozen v2 catalog digest differs from the current skill catalog. The exact values are in the linked CI log. |
| `tests/workflow/test_launch_validation.py::TestTheInMemoryScopeRegistry::test_a_refused_launch_still_mints_an_in_memory_scope` | fast, full313 | i / R6 | Expected rk5 in the in-memory scope registry; preparation refused before scope creation. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows0-eager]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows0-pep563]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows1-eager]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels, old required-argument/status oracle, and TUI refuses admitted ISO duration PT1H. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows1-pep563]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels, old required-argument/status oracle, and TUI refuses admitted ISO duration PT1H. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows2-eager]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels, old required-argument/status oracle, and TUI refuses admitted ISO duration PT1H. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows2-pep563]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels, old required-argument/status oracle, and TUI refuses admitted ISO duration PT1H. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows3-eager]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows3-pep563]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows4-eager]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows4-pep563]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows5-eager]` | full313 | ii / R1 | Assert no cold/warm parity mismatches. Missing positional label p (rows5) or f (rows6). |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows5-pep563]` | full313 | ii / R1 | Assert no cold/warm parity mismatches. Missing positional label p (rows5) or f (rows6). |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows6-eager]` | full313 | ii / R1 | Assert no cold/warm parity mismatches. Missing positional label p (rows5) or f (rows6). |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows6-pep563]` | full313 | ii / R1 | Assert no cold/warm parity mismatches. Missing positional label p (rows5) or f (rows6). |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows7-eager]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows7-pep563]` | full313 | i + ii / R1–R2 | Assert no cold/warm parity mismatches. Missing positional labels and required-argument oracle expects old wording/status for TUI/MCP/HTTP/Lambda. |
| `tests/e2e/test_interactive.py::TestSignalHandling::test_ctrl_c_exits_cleanly` | full313 | ii / R3 | Expected no traceback on Ctrl-C. The prior 3.13 full run printed KeyboardInterrupt traceback. Reproduce in isolation before any edit. |
| `examples/standalone/composition_lab/tests/test_composition_lab_e2e.py::TestGroupOptionsAndForce::test_force_overrides_freshness_and_the_group_flag_reaches_the_body[app]` | examples | ii / R4 | Expected exit 0 and strict=True on forced lab.bundle, got exit 1: dependencies failed for 'lab.bundle': lab.parse. |
| `examples/standalone/composition_lab/tests/test_composition_lab_e2e.py::TestGroupOptionsAndForce::test_force_overrides_freshness_and_the_group_flag_reaches_the_body[func]` | examples | ii / R4 | Expected exit 0 and strict=True on forced lab.bundle, got exit 1: dependencies failed for 'lab.bundle': lab.parse. |
| `examples/standalone/secrets_lab/tests/test_keyring_states.py::test_a_closed_keyring_refuses_and_never_asks_to_unlock[locked-keyring is locked]` | examples | ii + iii / R5 | Expected VaultEntryUnreadableError for locked/absent keyring; no raise. |
| `examples/standalone/secrets_lab/tests/test_keyring_states.py::test_a_closed_keyring_refuses_and_never_asks_to_unlock[absent-no OS keyring is reachable]` | examples | ii + iii / R5 | Expected VaultEntryUnreadableError for locked/absent keyring; no raise. |
| `examples/standalone/secrets_lab/tests/test_keyring_states.py::test_the_same_refusal_from_a_func_process` | examples | ii / R5 | Expected 'keyring is locked', got generic missing token. |


### Local recheck dispositions

All fast nodes marked `fast` reproduced locally except the following, which passed in the narrowed test order. Preserve the running result and reproduce the whole-suite context before making a product edit for these observations.

- `tests/integration/test_surface_feature_matrix.py::TestGroupOptions::test_the_flag_reaches_the_job[app]`
- `tests/integration/test_surface_feature_matrix.py::TestGroupOptions::test_the_flag_reaches_the_job[func]`
- `tests/pipeline/test_completions_data.py::TestGrammarCompletionCandidates::test_extract_completion_data_cold_and_warm_zero_click`

The composition and one projection defect did reproduce locally. The two GroupOptions symptoms therefore have separate witnesses. Avoid treating the three isolated passes as a blanket repair or assuming that fixture order alone explains all of R4.

### Plugin and documentation assertions

| Exact node or CI step | Observed assertion | Class / plan row |
| --- | --- | --- |
| `plugins/credentials/functualize-secrets-aws/tests/test_journey_edges.py::test_a_wrong_key_refuses_sync_before_any_aws_call_and_the_run_too` (3.11 / 3.12 / 3.13) | `assert run.returncode == REFUSED` got 2 instead of 3 after wrong-key sync. All three local witnesses reproduced. Existing zero-provider-contact assertion stays. | ii / R5 |
| `examples/docs/scenarios/k-group-options.toml`, step 6 | Expected exit 2 and `No such option '--env'.` Real route exits 0 and prints `env      = prod`. | i / 8.3 |
| `examples/docs/scenarios/n-composition.toml`, step 30 | Expected exit 0 and stdout `BUNDLED lab-0.1.0.tar.gz strict=True`; observed exit 1, missing output. Local reproducer and examples point to the `lab.parse` failure. | ii / R4 |
| `examples/docs/scenarios/j-dev-contrib.toml`, step 1 | Same-tree CI expected exit 0 and `PYTEST_OK`; observed exit 1 and missing sentinel. It is the red fast suite reflected by the scenario. | ii / fast regressions, no scenario edit |
| `docs/api/discovery.md:209` and `:468`, `docs/guides/job-classes.md:276` | MkDocs cannot resolve the three relative links into `contributor/adr/049-explicit-input-collection.md` from its docs tree. Strict build aborts. | ii / R7 |
| `index-freshness` | Graph content differs from the recorded fingerprint, built at `6fc2240eda62`. | ii / R8 |
| `spec-artifacts-cleared` | Artifact tree present during required proof and review. | Intentional later cleanup, no repair |

### Owner dispositions to record before final acceptance

1. **Direct app vault refusal envelope (R5).** The existing app-call witnesses assert raised `ValueError` or `VaultEntryUnreadableError`. C6 uses typed findings in a `JobResult` and existing surface envelopes. Both imply a hard refusal here, with no fallthrough or read. The CLI exit 3 and redacted remediation are retained either way. Recommend preserving the existing typed exception for direct callers unless the owner explicitly adopts a structured result and its migration. Limit this answer to the app boundary. Rows outside this decision can proceed.
2. **Frozen skill-router evidence (R8).** The test deliberately re-derives the catalog identity and detects the approved skill prose change. The hash may not be edited to make the earlier experiment look current. Recommend preserving the record and handling the new catalog in a separately authorized version/fixture decision. Approval is needed before changing any corpus, lock, pilot, evaluation gate, or the conditions for combined acceptance. Until disposition, keep the red gate visible.
