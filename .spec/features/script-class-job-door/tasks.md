## Tasks — registered file door and explicit input preparation

**Authority:** approved shape `21e570c4f37d91585ac871334f38a5683bc6c47e`; reporter-confirmed Specify `10613cf75acc935044e06595d63b543a563dbd46`; architecture in `plan.md`. This graph is **proposed for member review**. No checkbox authorizes Execute until the member approves the Plan, DAG and surviving smells. `[F]` is the allowed repository file set for that task; a need outside it returns to Plan review. Each task's test file is a concrete witness target, even where it is new and therefore cannot be run at Plan time. Only Wave 0 is test-only and measures the unfixed base. Each later wave waits for the prior wave's gates. Tests in each wave use isolated HOME and all XDG roots, actual source/owner/value/status or explicit refusal/no effect, and a bounded pytest selection below 600 seconds. A new component is complete only when a named production path reaches it and removing that wire turns its test red. Each sabotage starts from a committed green state and restores only the deliberate break.

Within each wave, the listed task dependencies are binding; a wave is a review boundary, not a promise that all its tasks can run concurrently.

### Wave 0 — baseline and executable obligation ledger

- [ ] **0.1 Characterize current route, grouping and parent evidence.** Inputs: parent G8 and its immutable baseline, shape §§11a–d. [F] `tests/surfaces/_script_door_project.py`, `tests/surfaces/test_script_class_job_door.py`, `.spec/features/script-class-job-door/matrix/baseline.md`. Build independent fixture expectations for root, nested module/decorator, class with real config, dual nodes, mixed files, collisions, symlink/copy, source-less provider and PEP 723. Run project/file cold and valid warm observations against `c75009a5`; record command/SHA/full output and every red/green/refusal without rewriting the parent. Record historical C-01 as strict xfail in the *new* ledger only. Gate: all 18 grouping declarations × 4 observations have an identified test cell or a justified negative, parent C-01/AC14/G9/Bitwarden historical rows mapped, and no new passing behavior is claimed. Dependencies: none.
- [ ] **0.2 Characterize input, host and workflow baseline.** Inputs: existing T45, binder, effect recovery and headless tests. [F] `tests/engine/test_effective_input_preparation.py`, `tests/workflow/test_input_preparation_walk.py`, `.spec/features/script-class-job-door/matrix/input-baseline.md`. Write red/green source-backed tests for first-refusal, factory-on-metadata, null presence, ambient collector, pre-attempt missing/cancel, replay and current host output; run on the unfixed base. A pre-existing optional SQLite package missing from the environment is recorded as environment setup, not an xfail. Gate: every F1–F8 risk has a falsifying witness and an explicit current verdict, with source SHA and full log. Dependencies: none.

### Wave 1 — metadata and marker vocabulary

- [ ] **1.1 Add opt-in declaration and public example.** Inputs: C4/B9/B10, 16 marker combinations. [F] `src/functualize/job/markers.py`, `src/functualize/job/__init__.py`, `tests/primitives/test_prompt_marker_contract.py`. Add zero-argument `PromptIfMissing` beside existing marker vocabulary, without treating it as Arg/Option/Stdin or a default. Test metadata order, PEP 563 and invalid pairings; one user-shaped example caller is completed in task 7.1 before this public API can ship. Gate: D23 declaration rows and no implicit prompt from unmarked declarations. Dependencies: 0.1, 0.2.
- [ ] **1.2 Preserve default metadata without executing it.** Inputs: `build_field_contract` hit set and default-factory baseline. [F] `src/functualize/_types/parameter_contract.py`, `src/functualize/_primitives/parameter_contract.py`, `tests/primitives/test_build_contract.py`. Represent required, literal default, default `None` and factory-present distinctly; keep existing scalar/secret/schema behavior. Gate: metadata queries call a counting factory zero times, accepted invocation later calls it once, bare unmarked bool remains false, and lint-imports keeps seven contracts. Dependencies: 1.1.
- [ ] **1.3 Define one effective contract and collision findings.** Inputs: descriptors, GroupTrie, class owner, path/off-path GroupOptions, aliases. [F] `src/functualize/_types/effective_inputs.py`, `src/functualize/_primitives/effective_inputs.py`, `tests/primitives/test_effective_inputs.py`. Build frozen owner/site/address/placement metadata and aggregate independent admission conflicts without consulting live sources. Affected executable refuses; sibling reuse and group-only navigation remain. Gate: D05–D08, D18 and D22 ownership cases; no peer-layer import. Dependencies: 1.2.

### Wave 2 — discovery, cache and one schema projection

- [ ] **2.1 Preserve marker/owner metadata on cold and warm descriptors.** Inputs: `build_field_contract` callers in both discovery extractors. [F] `src/functualize/_discovery/schema_extractor.py`, `src/functualize/_discovery/group_options_extractor.py`, `tests/config/test_descriptor_cache_fidelity.py`. Keep class/default/factory/prompt metadata and source owner through discovery; no factory run during scan. Gate: cold/warm descriptor fields agree with an independent declared fixture, including secret masking. Dependencies: 1.3.
- [ ] **2.2 Invalidate the persisted projection when meaning changes.** Inputs: `CACHE_VERSION`, provider/discovery fingerprint and source/declaration changes. [F] `src/functualize/_primitives/cache_format.py`, `src/functualize/_discovery/cached_provider.py`, `tests/config/test_descriptor_cache_fidelity.py`. Bump codec only if new serialized fields require it; otherwise document why existing fields suffice. Invalidate changed group, alias, marker, owner or filter without reusing stale command/schema metadata. Gate: D12 cold/warm mutation, no live values/secrets/capability in cache. Dependencies: 2.1.
- [ ] **2.3 Make published schema consume admitted ownership.** Inputs: ADR-010, `job_input_schema` hit set and silent own-field shadow. [F] `src/functualize/_primitives/job_schema.py`, `src/functualize/app/utils.py`, `tests/surfaces/test_parameter_surface_parity.py`. Route schema through the one effective contract; remove silent clash winner. Existing `_cli/info.py`, MCP translator and AI tool-scope callers remain unchanged unless their tests prove a gap. Gate: D09/D15/D22 schema and owner parity, including a real off-path injected group; one production caller and red/restore wire. Dependencies: 2.2.

### Wave 3 — one preparation service and ephemeral values

- [ ] **3.1 Fix source presence and provenance.** Inputs: `resolve_job_fields` hit set. [F] `src/functualize/_config/resolved_field.py`, `tests/config/test_descriptor_cache_fidelity.py`, `tests/config/test_override_layer_visibility.py`. Distinguish key absence from explicit `None`, false, zero and empty; preserve precedence and secret scope. Gate: D04/D24 source matrix with one source read per field where feasible; invalid explicit values never become promptable omissions. Dependencies: 2.3.
- [ ] **3.2 Implement shared preparation, not a second binder.** Inputs: `ArgumentBinder.bind` first-refusal, config resolver callback, C6 findings. [F] `src/functualize/_engine/input_preparation.py`, `src/functualize/_primitives/argument_binding.py`, `tests/engine/test_effective_input_preparation.py`. Accumulate independent typed findings; defer dependent checks, reuse TypeAdapter and actual model resolver, collect only when all blockers are marked eligible and a run collector exists. Return ephemeral single-use prepared values. Gate: D13–D19/D23–D29; no model/default/secret read on metadata preview; invalid answer/cancel stops before effects. Dependencies: 3.1.
- [ ] **3.3 Wire the one service into all engine submissions.** Inputs: `JobExecutionEngine.run`, `_execute_lifecycle`, boot resolver callbacks. [F] `src/functualize/_engine/executor.py`, `src/functualize/_app/boot.py`, `tests/engine/test_binding_door.py`. Prepare before normal lifecycle/graph-independent workflow entry; consume already prepared models/values once. Replace `_resolve_with_prompt` automatic T45 branch without changing explicit Prompt/Gate/sudo fallback. Gate: production `RunRequest → engine.run → input_preparation → existing lifecycle` is reached by actual app and hostless engine tests; deleting that call turns the named test red. Dependencies: 3.2.

### Wave 4 — request capability and explicit child policy

- [ ] **4.1 Add the live run capability with closed wire boundary.** Inputs: all `RunRequest(` producers and `nested_request(` hit set. [F] `src/functualize/_types/run_request.py`, `tests/types/test_run_request.py`, `tests/engine/test_nested_delivery_inputs.py`. Add `input_collector` excluded from compare/hash/repr/persistence; `request_from_envelope` rejects or ignores a wire attempt according to existing unknown-key policy; `nested_request` resets it and same-run replace remains explicit. Gate: D28 serializer/repr/no-leak tests and every existing nested delivery input unchanged. Dependencies: 3.3.
- [ ] **4.2 Authorize actual CLI and embedded submissions at the host seam.** Inputs: current `surface_gate`, request builder and Click callback. [F] `src/functualize/app/adapters/_request_builder.py`, `src/functualize/app/adapters/click_params.py`, `tests/adapters/test_request_builder.py`. Attach only a collector returned by the owning interactive host for the submitted run; preserve direct CLI, STDOUT zone, headless and machine stderr behavior, with no second terminal selector. `app/adapters/surface_gate.py` is an unchanged seam unless integration reveals a concrete required edit, which returns to Plan scope review. Gate: D27/D28 actual Click/request tests, no help/preview collector, no headless stdin/getpass read. Dependencies: 4.1.
- [ ] **4.3 Bind TUI and handoff to their own run.** Inputs: `RunRequest(` producers in inline TUI and worker. [F] `src/functualize/_cli/inline_tui.py`, `src/functualize/_cli/tui/job_execution.py`, `tests/integration/test_cli_workflow_parity.py`. Attach the submitting UI endpoint only during the run, preserve worker thread marshalling and single-flight contention. Gate: D28 interactive and cancellation witness; another run cannot answer this prompt. Dependencies: 4.2.
- [ ] **4.4 Authorize sequential Invoke and Deps children deliberately.** Inputs: two `nested_request` producers. [F] `src/functualize/_engine/capabilities/invoke.py`, `src/functualize/_engine/dependency_runner.py`, `tests/engine/test_nested_delivery_inputs.py`. Explicitly pass collector only for same authorized interaction/scope; no group-option override inheritance. Parallel Invoke refuses collection without coordination and preserves all result/lineage records. Gate: D28/D30 sequential positive, parallel refusal, unrelated-run no leakage and red/restore of child grant. Dependencies: 4.3.
- [ ] **4.5 Audit event, wire, workflow-control and agent producers.** Inputs: complete producer inventory in `plan.md`. [F] `tests/engine/test_run_request_ingress.py`, `tests/workflow/test_agent_step_refusals.py`, `tests/adapters/test_request_builder.py`. Exercise `app/core.py`, `_app/impl.py` event submit, `app/_workflow_control.py`, HTTP/Lambda envelope and MCP per-job/generic/async request sites without changing production producers unless a failing test proves they pass a collector; any such required edit returns to Plan scope review. Gate: each listed producer has explicit collector/no-collector assertion and noninteractive structured result, no incidental server TTY read. Dependencies: 4.4.

### Wave 5 — canonical route and display projections

- [ ] **5.1 Select file-owned admitted descriptors and retire legacy CLI selector.** Inputs: `_handle_single_file`, `import_job`, parent identity helper and C-01. [F] `src/functualize/_cli/main.py`, `src/functualize/app/utils.py`, `tests/surfaces/test_script_class_job_door.py`. File is a source filter over the registered tree; select nested function/class/group command tokens and preserve exact identity/config/env/vault. Leave public `import_job` semantics and PEP entry argv intact. Retired raw/dotted selectors refuse with canonical guidance. Gate: A1–A4, new canonical C-01 green, bare `start_up` refusal, cold/warm; break selector wire and observe red. Dependencies: 4.5.
- [ ] **5.2 Share navigation, placement and repetition semantics.** Inputs: `walk_group_path`, GroupTrie, owner-aware contract. [F] `src/functualize/_cli/dispatch.py`, `src/functualize/_cli/main.py`, `tests/cli/test_group_dispatch_trie.py`. Child wins before positional; `--` stops navigation; option arity protects values; path/off-path group flags appear only after owner, own flags only after job; typed-equal scalar repeats accepted and conflicts refused; collections accumulate. Gate: D01–D08/D18/D20–D22 project and file cases with no execution on refusal; red/restore wrong boundary. Dependencies: 5.1.
- [ ] **5.3 Make embedded Click use the same contract.** Inputs: `app/adapters/cli.py`, `click_params.py`, `lazy_command.py` eager/warm paths. [F] `src/functualize/app/adapters/cli.py`, `src/functualize/app/adapters/click_params.py`, `tests/group_options/test_adapter_entry_point_parity.py`. Route callback/help/flags via the admitted owner contract; warm lazy command must reach the same callback. If `lazy_command.py` must change after baseline proof, split a follow-up task with that exact file before Execute edits it. Gate: D09–D12, D18, N07 embedded and cold/warm parity; break eager and lazy wires separately. Dependencies: 5.2.
- [ ] **5.4 Keep TUI typing advisory and completion canonical.** Inputs: SmartBar and completion callers from hit set. [F] `src/functualize/_cli/tui/bar.py`, `src/functualize/_cli/tui/smart_bar_autocomplete.py`, `tests/tui_audit/test_command_input_contract.py`. Candidate/flag completion and readiness indicator read metadata, not resolved secrets/default factories; TUI submit still uses shared preparation. Gate: D09–D12/D26 candidate plus actual execution witness, including hidden/wrong-file child refusal; no prompt/effect on preview. Dependencies: 5.3.

### Wave 6 — workflow and effect boundary

- [ ] **6.1 Validate invalid dataflow marker before skip.** Inputs: existing workflow admission and `FromStep` classifier. [F] `src/functualize/_engine/workflow_validation.py`, `src/functualize/_primitives/parameter_contract.py`, `tests/engine/test_from_step_validation.py`. Reject `FromStep` + `PromptIfMissing` at declaration/admission, including a skipped branch; leave injected-field `Field` validation semantics unchanged. Gate: D23/D30 no graph effect on invalid declaration. Dependencies: 5.4.
- [ ] **6.2 Prepare reached children and workflow entry at the correct time.** Inputs: `nested_request` producer and existing graph-independent prelude. [F] `src/functualize/_engine/workflow_orchestrator.py`, `src/functualize/_engine/executor.py`, `tests/workflow/test_input_preparation_walk.py`. Prepare entry-independent inputs before graph, reached Step only, and epilogue graph-dependent inputs only after result; explicitly authorize child collector, never replay completed or skipped work. Gate: D30 and A9 nested/retry/resume/FromStep/Deps/Gate cases with actual step/run counts. Dependencies: 6.1.
- [ ] **6.3 Move effect preparation before attempt and preserve recovery.** Inputs: `EffectRecovery.service` and walker cancellation arm. [F] `src/functualize/_engine/effect_recovery.py`, `src/functualize/_engine/workflow_walker.py`, `tests/workflow/test_effecting_recovery.py`. Replay/recovery first, prepare new attempt, then commit `ATTEMPTING`; map preparation cancellation to existing cancellation arm before `OnFailure`. Pass one-use prepared token into run. Gate: D31 missing/cancel attempt=0, actual post-attempt interruption still in doubt on document and SQLite stores; Gate answer/resume unchanged. Red/restore early attempt and cancellation arm. Dependencies: 6.2.

### Wave 7 — adapters, docs and durable public decision

- [ ] **7.1 Prove adapters and publish the public contract decision.** Inputs: ADR-010, public marker/request field, existing MCP schema and wire producers. [F] `contributor/adr/047-explicit-input-collection.md`, `examples/standalone/input_collection/input_collection.py`, `tests/surfaces/test_input_collection_adapters.py`. Author ADR-047 (next available number at this base; recheck for concurrent allocation before writing), executable public example, and representative real MCP/HTTP/Lambda app submissions; adapter production files stay unchanged unless a concrete failing witness requires a reviewed scope amendment. Gate: D13–D17/D28, actual response/status and target marker, no collector on wire, no new file-selector wire key. Dependencies: 6.3.
- [ ] **7.2 Migrate user-facing prose and retired behavior.** Inputs: canonical syntax, prompt opt-in and historical docs drift. [F] `docs/api/discovery.md`, `docs/cli/modes.md`, `CHANGELOG.md`. Replace stale “prompting open” and legacy selector examples; explain bare dual migration, explicit marker, group ownership and old vault key re-sync where identity changes. Gate: exact documented commands/refusals have corresponding executable test IDs; no old success claim remains in changed passages. Dependencies: 7.1.
- [ ] **7.3 Update group/class and shipped API examples.** Inputs: accepted behavior and ADR. [F] `docs/guides/job-classes.md`, `docs/guides/group-options.md`, `skills/functualize/SKILL.md`. Update the actual shipped skill guidance. Gate: documented class/group commands and marker import run through public API example; `tests/skills/` passes if the shipped skill changes. Dependencies: 7.2.

### Wave 8 — combined proof and handoff

- [ ] **8.1 Run obligation ledger and red/restore probes.** Inputs: every prior green gate, shape §§11a–e and parent baseline. [F] `.spec/features/script-class-job-door/matrix/verification.md`, `tests/surfaces/test_script_class_job_door.py`, `tests/engine/test_effective_input_preparation.py`. Record every A1–A12, F01–F09/C01–C09, N01–N08, D01–D32 and sparse surface obligation with fixture/test ID, exact head, command, status/value/site/lineage oracle and unsupported reason. Commit green wiring before sabotage, make each listed mutation turn a named test red, restore and re-run. Gate: no new promised success hidden by skip/xfail; all in-scope rows green; dead-code delta/retirement inventory reviewed. Dependencies: 7.3.
- [ ] **8.2 Prove parent combined head and delivery overlap.** Inputs: 8.1 and parent head, plugin disposable journey. [F] `.spec/features/script-class-job-door/matrix/combined-proof.md`, `tests/surfaces/test_job_identity_parity.py`, `tests/execution/test_lazy_materialization.py`. In an isolated combined checkout rerun canonical C-01 promotion, retired selector refusals, revised AC14, G9 source-less lazy ambiguity, grouped/class composition, and the disposable Bitwarden journey from its plugin branch. Record exact combined SHA and old baseline SHA separately. Run mandatory 0.5.0 host/input matrix; if terminal-host changes are integrated, run the shared later host matrix as well, otherwise record the future compatibility obligation. Trigger tip CI and report URL without polling. Gate: parent evidence remains historical; combined proof is independently reviewable; no production change is silently made to parent or plugin branches. Dependencies: 8.1.

### Obligation → executable witness map

The named files are real existing tests or explicit new files in `[F]` above. New test files are planned, not claimed green. The 0.5.0 matrix is mandatory on this child; host switching and simultaneous terminal jobs are later combined obligations unless their branch is already integrated.

| Obligation | Real witness and owning task |
| --- | --- |
| D01 | `tests/surfaces/test_script_class_job_door.py` root/group/dual actual run, 5.1/5.2 |
| D02 | same file nested child outranks ancestor readiness, 5.2 |
| D03 | same file default/explicit values from actual return, 5.1/5.2 |
| D04 | `tests/config/test_descriptor_cache_fidelity.py` env/file/vault plus project/file run, 3.1/5.1 |
| D05 | `tests/engine/test_effective_input_preparation.py` missing/invalid/unavailable/capability, 3.2 |
| D06 | `tests/primitives/test_effective_inputs.py` canonical/long/short/bool collision, 1.3 |
| D07 | same file ancestor conflict and sibling reuse, 1.3 |
| D08 | `tests/cli/test_group_dispatch_trie.py` unused option, arity/position refusal, 5.2 |
| D09 | `tests/surfaces/test_script_class_job_door.py` help/list no execution, 5.1/8.1 |
| D10 | `tests/tui_audit/test_command_input_contract.py` completion and combined help, 5.4 |
| D11 | `tests/group_options/test_adapter_entry_point_parity.py` embedded/project/file cold/warm, 5.3 |
| D12 | `tests/config/test_descriptor_cache_fidelity.py` changed marker/group/alias invalidation, 2.2 |
| D13 | `tests/surfaces/test_input_collection_adapters.py` exact-name HTTP/MCP/Lambda/Invoke, 7.1 |
| D14 | `tests/workflow/test_input_preparation_walk.py` Step/Gate/guard distinction, 6.2 |
| D15 | `tests/surfaces/test_parameter_surface_parity.py` one schema per surface, 2.3 |
| D16 | `tests/engine/test_effective_input_preparation.py` aggregate findings without effects, 3.2 |
| D17 | `tests/surfaces/test_input_collection_adapters.py` structured status/exit, 7.1 |
| D18 | `tests/cli/test_group_dispatch_trie.py` legal/illegal placements, typed repetition and collection order, 5.2 |
| D19 | `.spec/features/script-class-job-door/matrix/verification.md` mutations M1–M8, 8.1 |
| D20 | `tests/cli/test_group_dispatch_trie.py` child/`--`/literal/arity, 5.2 |
| D21 | same file aliases/positive-negative/equal typed/conflict, 5.2 |
| D22 | `tests/primitives/test_effective_inputs.py` plus `tests/surfaces/test_input_collection_adapters.py` off-path ownership, 1.3/7.1 |
| D23 | `tests/primitives/test_prompt_marker_contract.py` 16 combinations and invalid pairs; `tests/engine/test_from_step_validation.py` pre-skip, 1.1/6.1 |
| D24 | `tests/engine/test_effective_input_preparation.py` scalar/secret/source/typed choice, 3.2 |
| D25 | same file list/tuple/dict JSON, empty/invalid/cancel and no eval, 3.2 |
| D26 | `tests/surfaces/test_script_class_job_door.py` path/off-path/class/dual leaf project/file cold/warm, 5.1/8.1 |
| D27 | `tests/adapters/test_request_builder.py` Arg/Option/Stdin omission/presence and stream exhaustion, 4.2 |
| D28 | `tests/engine/test_run_request_ingress.py` plus `tests/surfaces/test_input_collection_adapters.py` real PTY/pipe/TUI/app/wire and no TTY inference, 4.5/7.1 |
| D29 | `tests/engine/test_effective_input_preparation.py` mixed blockers, one retry, cancellation, no effect/leak, 3.2 |
| D30 | `tests/workflow/test_input_preparation_walk.py` entry/reached/skip/replay/retry/nested/agent/parallel, 6.2 |
| D31 | `tests/workflow/test_effecting_recovery.py` both stores and Gate resume, 6.3 |
| D32 | `.spec/features/script-class-job-door/matrix/verification.md` mutations M9–M16, 8.1 |

| Acceptance family | Witness owner |
| --- | --- |
| A1/A2, 18 grouping cells × 4, same-site and collision | `tests/surfaces/test_script_class_job_door.py`, 0.1/5.1/8.1 |
| A3/A4 selector migration, legacy helper, PEP, tree/help/completion | same file plus `tests/cli/test_group_dispatch_trie.py`, 5.1/5.2/8.1 |
| A5/A6 ownership, placement, readiness, no-effect preview/cache | `tests/primitives/test_effective_inputs.py`, `tests/engine/test_effective_input_preparation.py`, `tests/tui_audit/test_command_input_contract.py`, 1.3/3.2/5.4 |
| A7/A8 marker/site/type, all ingress and sparse cross-surface | marker, ingress and adapter witnesses above, 1.1/4.5/7.1 |
| A9 workflow/agent/effect | `tests/workflow/test_input_preparation_walk.py`, `tests/workflow/test_effecting_recovery.py`, 6.2/6.3 |
| A10 red/restore and exact-head ledger | `matrix/verification.md`, 8.1 |
| A11 parent C-01/AC14/G9/vault combined | `matrix/combined-proof.md`, 8.2 |
| A12 current host/input matrix and later shared matrix | `tests/surfaces/test_input_collection_adapters.py`, `matrix/combined-proof.md`, 7.1/8.2 |
| N01–N04 dual/mixed/config/options | `tests/surfaces/test_script_class_job_door.py`, 5.1/5.2/8.1 |
| N05–N07 exact API/composition/embedded TUI | `tests/surfaces/test_input_collection_adapters.py`, `tests/workflow/test_input_preparation_walk.py`, 6.2/7.1 |
| N08 wrong owner/route/scope/graph sabotage | `matrix/verification.md`, 8.1 |

**Mutation ledger required in 8.1:** M1 duplicate key admitted; M2 group input dropped; M3 wrong group vault scope; M4 stale descriptor used; M5 help executes; M6 ancestor job wins over child; M7 blocker omitted; M8 falsey as missing; M9 unmarked implicit prompt; M10 parser refuses eligible omission early; M11 missing creates Gate; M12 wrong type coercion; M13 replay prompts; M14 server TTY grants collector; M15 effect attempt before preparation; M16 one run consumes another's answer. For each, record the exact committed-green SHA, one deliberate change, named red test, restore command and green rerun. Additional route/source/graph/adapter mutants from shape §11a–c remain in the same ledger.

**Plan-time evidence:** `uv run lint-imports` kept 7/7. A bounded existing baseline selection across binder, config prompt, nested request and effect recovery produced 1579 passed, 5 skipped, 2 failures solely because optional `functualize_substrate_sqlite` was not installed in this checkout; its full log is retained outside the branch. This does not certify the new behavior. Wave 0 must install the optional test package for both-store proof and rerun rather than xfail it. The source hit sets and the existing file paths in this graph were checked before authoring; future new test files and red/restore commands become executable in their owning wave.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["0.1", "0.2"]},
    {"id": 1, "tasks": ["1.1", "1.2", "1.3"]},
    {"id": 2, "tasks": ["2.1", "2.2", "2.3"]},
    {"id": 3, "tasks": ["3.1", "3.2", "3.3"]},
    {"id": 4, "tasks": ["4.1", "4.2", "4.3", "4.4", "4.5"]},
    {"id": 5, "tasks": ["5.1", "5.2", "5.3", "5.4"]},
    {"id": 6, "tasks": ["6.1", "6.2", "6.3"]},
    {"id": 7, "tasks": ["7.1", "7.2", "7.3"]},
    {"id": 8, "tasks": ["8.1", "8.2"]}
  ]
}
```
