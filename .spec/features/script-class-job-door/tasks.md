## Tasks — registered file door and explicit input preparation

**Plan revision 3 (proposed, awaiting member review):** shape revision 9 and Specify revision 3a at `62d15088c9c981b4ffc3317f0704b6b2e2855db0` re-scope tasks 2.4, 4.2, 5.2–5.5, 6.1–6.4, 7.1, 7.3 and 8.1, add 2.0 and 5.6, move 6.1 to Wave 2 and 6.2/6.3 beside the Wave 5 grammar chain (plan `Requirement 7`). Tasks 0.1–1.3, their checkboxes, evidence and repair records below are unchanged; G1 acceptance still awaits its independent review and QA. Until the member approves this revision, the earlier approved graph governs and no task of this revision may start.

**Authority (revision 2):** approved shape `21e570c4f37d91585ac871334f38a5683bc6c47e`; reporter-confirmed Specify `10613cf75acc935044e06595d63b543a563dbd46`; architecture in `plan.md`. The reporter approved this Plan and DAG at `4d6ca7b64805f4225256324e9588ed23e82c7dc2` in comment `01a2501f-c720-7f37-b3c5-343aaedb90bb`, authorizing **Wave 0 only** in the initial Execute dispatch. `[F]` is the allowed repository file set for that task; a need outside it returns to Plan review. Each task's test file is a concrete witness target, even where it is new and therefore cannot be run at Plan time. Only Wave 0 is test-only and measures the unfixed base. Each later wave waits for the prior wave's gates. Tests in each wave use isolated HOME and all XDG roots, actual source/owner/value/status or explicit refusal/no effect, and a bounded pytest selection below 600 seconds. A new component is complete only when a named production path reaches it and removing that wire turns its test red. Each sabotage starts from a committed green state and restores only the deliberate break.

**Reporter Execute conditions (same comment):** every intermediate wave must prove both its intentional behavior change and preserved legacy compatibility, beyond new unit tests alone. A catalog generation change before prepared-value consumption disposes the token and refuses that submission without rereading or silent retry; a newly submitted invocation may prepare against the new generation. Wave 4 and final combined-head reviews must be independent and cross-model-family, with separate QA evidence and exact reviewed SHAs. These conditions do not authorize advancement beyond the dispatched wave, merge, publication or release.

**Wave 1 reviewed scope amendment:** the reporter authorized bounded Execute of 1.0–1.3 starting at `fda23c24e9fbcc31331d3f535b6c6aaa748250d1`. Tasks 1.0 and 1.2 may additionally edit `tests/engine/test_effective_input_preparation.py` solely to promote applicable strict xfails on actual proof; historical baseline logs stay intact. Task 1.1 may additionally edit `_types/cli_markers.py`, `_primitives/parameter_contract.py`, and `_types/parameter_contract.py` for internal marker ownership, declared metadata and invalid-pair classification, coordinated with 1.2. G1 is a pure-contract checkpoint; no live preparation/admission/collection cutover is authorized. Later-wave scope and gates are unchanged.

**Task 1.3 reviewed scope amendment:** the reporter approved adding `tests/types/test_flag_grammar_consumer_count.py` to 1.3's `[F]` (comment `01a25106-2430-7bd0-9aaa-12047ff569ed`), solely to register `_primitives/effective_inputs.py` as a reader of the flag-grammar authority in the pinned reader set and the import corridor. No other edit to that file and no second copy of the alias rules.

Within each wave, the listed task dependencies are binding; a wave is a review boundary, not a promise that all its tasks can run concurrently.

### Wave 0 — baseline and executable obligation ledger

- [x] **0.1 Characterize current route, grouping and parent evidence.** Inputs: parent G8 and its immutable baseline, shape §§11a–d. [F] `tests/surfaces/_script_door_project.py`, `tests/surfaces/test_script_class_job_door.py`, `.spec/features/script-class-job-door/matrix/baseline.md`. Build independent fixture expectations for root, nested module/decorator, class with real config, dual nodes, mixed files, collisions, symlink/copy, source-less provider and PEP 723. Run project/file cold and valid warm observations against `c75009a5`; record command/SHA/full output and every red/green/refusal without rewriting the parent. Record historical C-01 as strict xfail in the *new* ledger only. Gate: all 18 grouping declarations × 4 observations have an identified test cell or a justified negative, parent C-01/AC14/G9/Bitwarden historical rows mapped, and no new passing behavior is claimed. Dependencies: none.
- [x] **0.2 Characterize input, host and workflow baseline.** Inputs: existing T45, binder, effect recovery and headless tests. [F] `tests/engine/test_effective_input_preparation.py`, `tests/workflow/test_input_preparation_walk.py`, `.spec/features/script-class-job-door/matrix/input-baseline.md`. Write red/green source-backed tests for first-refusal, factory-on-metadata, null presence, ambient collector, pre-attempt missing/cancel, replay and current host output; run on the unfixed base. A pre-existing optional SQLite package missing from the environment is recorded as environment setup, not an xfail. Gate: F1–F7 have falsifying witnesses and explicit current verdicts; F8's unknown-FromStep precursor is explicitly partial because PromptIfMissing does not yet exist. The actual invalid-pair skipped-branch witness is required in 1.1 and 6.1. Record source SHA and full log. Dependencies: none.

### Wave 1 — metadata and marker vocabulary

- [x] **1.0 Establish the closed run capability before preparation.** Inputs: all `RunRequest(` producers and `nested_request(` hit set. [F] `src/functualize/_types/run_request.py`, `tests/types/test_run_request.py`, `tests/engine/test_nested_delivery_inputs.py`, `tests/engine/test_effective_input_preparation.py` (applicable strict xfail promotion only, on proof). Add `input_collector` as an internal protocol type excluded from compare/hash/repr/persistence; audit dataclass generic serialization and replace call sites. `request_from_envelope` rejects or ignores a wire attempt under existing unknown-key policy; `nested_request` resets it and same-run replace remains explicit. No unauthorized child inherits a collector; no submission yet collects. Gate: serializer/repr/no-leak tests and all legacy request tests green. Dependencies: 0.1, 0.2.
- [x] **1.1 Add opt-in declaration and public example.** Inputs: C4/B9/B10, 16 marker combinations. [F] `src/functualize/job/markers.py`, `src/functualize/job/__init__.py`, `src/functualize/_types/cli_markers.py`, `src/functualize/_primitives/parameter_contract.py`, `src/functualize/_types/parameter_contract.py`, `tests/primitives/test_prompt_marker_contract.py`. Add zero-argument `PromptIfMissing` at the internal marker owner and re-export publicly; do not treat it as Arg/Option/Stdin or a default. Test metadata order, PEP 563 and invalid pairings, including the actual `FromStep` + `PromptIfMissing` pair. Prove `build_contracts` classifies this invalid pair before its current FromStep skip; coordinate shared contract edits with 1.2. One user-shaped example caller is completed in task 7.1 before this public API can ship. Gate: D23 declaration rows and no implicit prompt from unmarked declarations. Skipped-branch integration remains 6.1. Dependencies: 1.0.
- [x] **1.2 Preserve default metadata without executing it.** Inputs: `build_field_contract` hit set and default-factory baseline. [F] `src/functualize/_types/parameter_contract.py`, `src/functualize/_primitives/parameter_contract.py`, `tests/primitives/test_build_contract.py`, `tests/engine/test_effective_input_preparation.py` (applicable strict xfail promotion only, on proof). Represent required, literal default, default `None` and factory-present distinctly; keep existing scalar/secret/schema behavior. Gate: metadata queries call a counting factory zero times, accepted invocation later calls it once, bare unmarked bool remains false, and lint-imports keeps seven contracts. Dependencies: 1.1.
- [x] **1.3 Define one effective contract and collision findings.** Inputs: descriptors, GroupTrie, class owner, path/off-path GroupOptions, aliases. [F] `src/functualize/_types/effective_inputs.py`, `src/functualize/_primitives/effective_inputs.py`, `tests/primitives/test_effective_inputs.py`. Build frozen owner/site/address/placement metadata and aggregate independent admission conflicts without consulting live sources. Affected executable refuses; sibling reuse and group-only navigation remain. Gate: D05–D08, D18 and D22 ownership cases; no peer-layer import. Dependencies: 1.2.
  - **Superseded by the G1 repair below (independent review REPAIR REQUIRED at `144171810849a70bdb10946bf1170523bbfd7017`).** Previous record: `tests/primitives/test_effective_inputs.py` (21 tests) covers D05–D08/D18/D22 ownership, placement, unused-option, class-owner, cache-only and no-factory cases; five red/restore mutations turned named tests red. The builder imports only `_types`. Its pure-contract checkpoint has no production caller yet (`# TRANSITIONAL(2.3)` on `build_effective_contracts`): 2.3 routes the published schema through it and 5.2 routes CLI placement, and the red/restore of that production wire belongs to those tasks. The approved amendment registered it in the pinned flag-grammar reader set, so the bounded legacy selection is fully green.
  - **G1 repair — reporter decisions (approval `01a252a7-b5a6-77b1-b882-d4477f3437c0`, bounded Execute `01a252d8-4af5-78aa-89a4-e9c86a86dd3c`).** Pure-contract only: no production wiring, no Wave 2.
    - **A1-G (R2) declaration identity guard.** When a job injects a `GroupOptions` class name that more than one declaration carries, report a typed `ambiguous_group_declaration` finding naming every candidate; attribute none of them as consumed or off-path inputs (no guessed owner, no phantom conflict). Jobs that do not inject the ambiguous name stay admitted. Durable unique declaration identity (qualified class/module/file/mount as needed, cold/warm parity) is an obligation of task 2.1, not executed here.
    - **A2 (R3)** dedupe own inputs by declaration identity (`name`, `from_config_model`), not bare name: a class field and a method parameter of one name both reach admission and refuse; a function job's duplicated parameter/config record still collapses to one input.
    - **A3 (R4)** spellings are the exact CLI grammar the click renderer accepts: long (`stdin_flag` or `cli.long`), declared short, and `cli.negative` only for a single bool when `flag_grammar.negative_flag_for(name, siblings)` allows it; no name-synthesized long and no `--snake_name` variant. Collision detection still compares normalized forms, so `--dry_run` vs `--dry-run` is refused as look-alike, while `owner_of_spelling` resolves exact accepted spellings only.
    - **A4 (R5)** an input without a CLI spelling (invocation-only `dict`/fixed tuple, positional, contractless) contributes no flag spelling; its wire key and marker metadata are unchanged.
    - **A5 (R6, task 1.2 files)** a `PromptIfMissing` bool with no default is `required`, `DefaultKind.REQUIRED`, and stays a flag (`--x/--no-x`), not positional; explicit `False` default is ready; unmarked bare bool still `required=False`, default `False`. Live click rendering is unchanged (a required bool flag already renders optional with default `False`); readiness is task 3.2/6.4.
    - **R1 narrow hardening** the internal grammar reader binds only private aliases and its `__all__` carries no grammar name; the tripwire asserts that instead of treating the module as a re-export corridor.
    - **N1** `owner_of_spelling` returns no owner on a contract that carries findings.
    - **Tracked, not executed:** N2 (`EffectiveInput` is unhashable because it holds a `ParameterContract`; decide hash semantics before 2.3 groups inputs), N3 (`build_effective_contracts` keys by name, so duplicate descriptor names collapse; owned by Wave 2 with the 2.1 identity work).
    - **Repair scope [F]:** `src/functualize/_primitives/effective_inputs.py`, `src/functualize/_types/effective_inputs.py`, `tests/primitives/test_effective_inputs.py`, `tests/types/test_flag_grammar_consumer_count.py` (R1 only), and for A5 the task-1.2 files `src/functualize/_primitives/parameter_contract.py`, `tests/primitives/test_prompt_marker_contract.py`.
    - **Witnesses (failing first, then red/restore):** same-name declarations with disjoint fields and with an overlapping field; unaffected sibling admitted; repeated injection of one declaration is one owner; class field vs method parameter collision; renamed long, suppressed bool negative and underscore spelling parity with the real CLI; invocation-only mapping/fixed tuple without spellings; marked bool required and explicit `False` ready; refused-contract lookup returns no owner. Bounded legacy selection green (Q1); Q2 unchanged (3.2); Q3 independent cross-family re-review and separate QA at the repaired exact SHA.
    - **Repair result (pending independent re-review and QA; the tick is not acceptance).** Failing-first witnesses `fb182aac` (10 red on the pre-repair code), then one rule per commit: A3/A4 `276b5177`, A2 `62af88b0`, A1-G `747043e9`, N1 `302f6e29`, A5 `51be52d5`, R1 `86e595e4`. Spelling parity is asserted against the real click renderer for renamed, suppressed-negative, underscore, invocation-only and marked-bool jobs. Red/restore: R1 public re-export, R2 class-name guess, R3 bare-name dedupe, R4a grammar-free negative, R4b synthesized long, R4c snake variant, R4d raw-spelling compare, R5 invocation-only flag, R6 optional marked bool, N1 owner on refused contract — each turned named tests red and was restored. Bounded legacy selection (`tests/primitives tests/types tests/group_options tests/adapters tests/surfaces/test_parameter_surface_parity.py tests/engine/test_nested_delivery_inputs.py tests/engine/test_effective_input_preparation.py tests/_cli/test_dispatch_flags.py`): 2955 passed, 49 skipped, 2 xfailed. Still open for later tasks: durable declaration identity (2.1, retires the `TRANSITIONAL(2.1)` guard), N2 hash semantics (before 2.3), N3 duplicate descriptor names (Wave 2), production wiring (2.3/5.2).

**G1 acceptance (checkpoint record).** G1 accepted at `6c7c45637bed8f17fa81e9585df4b125350f8903` (member comment `01a255bf-c9d8-7222-8ad7-18d6db5b157b`, 2026-12-08T13:02:42Z). Evidence of record: cross-family Code Reviewer (MiMo) `01a254c9-067f-7d49-8d79-6566dbe71e1c` APPROVE on the Claude-authored 1.3 + repair (A1-G/A2/A3/A4/A5/R1/N1 pass; red/restore A1-G, A3, A5; 79 passed; `NEW_DEAD: 0`); Code Reviewer (Claude) `01a2530a` on the Codex-authored 1.0–1.2; Verification QA `01a252fd` 2955 passed / 49 skipped / 2 xfailed (implementer's model family; disclosed). Later commits up to `8a304f48` touch `.spec/features/script-class-job-door/**` only. Acceptance does not authorize Wave 2; that needs its own member dispatch. Non-blocking review follow-ups are carried into tasks 2.0 and 5.6 below.

### Wave 2 — one spelling rule, discovery, cache, schema projection and workflow declaration check

- [ ] **2.0 Make one spelling rule the only spelling source (K1).** Inputs: plan Revision 3 G-AFTER, B13, C9 spellings, G-1, the three derivations listed in plan Requirement 8. [F] `src/functualize/_types/flag_grammar.py`, `src/functualize/_primitives/effective_inputs.py`, `src/functualize/app/adapters/click_params.py` (`render_click_params` spelling lines only), `src/functualize/types/__init__.py` (per PD-2), `tests/types/test_flag_grammar_spellings.py`, `tests/primitives/test_effective_inputs.py`. Add `accepted_spellings(contract, value_siblings, *, from_config)`: declared long (default hyphenated), declared short, single-bool negative unless a same-declaration **value** input is named `no_<name>`, granted stdin flag; nothing for positional, stdin-only, invocation-only or contractless inputs. `_spellings` is deleted; `render_click_params` and `match_group_flag` call it; underscore aliases stop (G-1) with a refusal naming the canonical spelling. Gate: independent expectation table for renamed long, declared short, own `cache`/`no_cache` siblings, injected non-value `no_cache` parameter, cross-owner equal spelling (conflict), underscore field name, invocation-only dict/tuple, stdin-only vs stdin flag; cold and warm command render equal to the table; Q1 legacy proof (`--dry-run` still works; `--dry_run` refused only for group flags); red/restore: reintroduce the underscore alias and the all-contract sibling set, each turns a named test red. G1 review follow-ups owned here: (a) the normative renderer for spellings is `accepted_spellings`, not either framework renderer — today cold `render_click_params` (sibling set = every contract name) suppresses `--no-cache` beside an injected `no_cache` parameter while warm `build_click_params_from_fields` keeps it; after 2.0 both render the independent table, so the injected-name case is a cold **and** warm witness; (b) the R1 re-export tripwire moves to the new single owner (`_types/flag_grammar.py`) and is extended per internal reader that imports it; (c) record the per-reach sibling-scoping observation from QA as a fixture row (siblings in unrelated groups stay valid). Dependencies: 1.3.
- [ ] **2.1 Preserve marker/owner metadata on cold and warm descriptors.** Inputs: `build_field_contract` callers in both discovery extractors. [F] `src/functualize/_discovery/schema_extractor.py`, `src/functualize/_discovery/group_options_extractor.py`, `tests/config/test_descriptor_cache_fidelity.py`. Keep class/default/factory/prompt metadata and source owner through discovery; no factory run during scan. Gate: cold/warm descriptor fields agree with an independent declared fixture, including secret masking. Dependencies: 1.3.
- [ ] **2.2 Invalidate the persisted projection when meaning changes.** Inputs: `CACHE_VERSION`, provider/discovery fingerprint and source/declaration changes. [F] `src/functualize/_primitives/cache_format.py`, `src/functualize/_discovery/cached_provider.py`, `tests/config/test_descriptor_cache_fidelity.py`. Bump codec only if new serialized fields require it; otherwise document why existing fields suffice. Invalidate changed group, alias, marker, owner or filter without reusing stale command/schema metadata. Gate: D12 cold/warm mutation, no live values/secrets/capability in cache. Dependencies: 2.1.
- [ ] **2.3 Make published schema consume admitted ownership.** Inputs: ADR-010, `job_input_schema` hit set and silent own-field shadow. [F] `src/functualize/_primitives/job_schema.py`, `src/functualize/app/utils.py`, `tests/surfaces/test_parameter_surface_parity.py`. Route schema through the one effective contract; remove silent clash winner. Existing `_cli/info.py`, MCP translator and AI tool-scope callers remain unchanged unless their tests prove a gap. Gate: D09/D15/D22 schema and owner parity, including a real off-path injected group; one production caller and red/restore wire. Dependencies: 2.2.
- [ ] **6.1 Validate invalid dataflow marker before skip (moved to Wave 2).** Inputs: existing workflow admission and `FromStep` classifier; marker classification from 1.1. [F] `src/functualize/_engine/workflow_validation.py`, `src/functualize/_primitives/parameter_contract.py`, `tests/engine/test_from_step_validation.py`. Reject the actual `FromStep` + `PromptIfMissing` pair at declaration/admission, with a falsifying skipped-branch witness that proves refusal before any graph effect; leave injected-field `Field` validation semantics unchanged. Needs neither grammar nor preparation (plan Requirement 7). Gate: D23/D30 no graph effect on invalid declaration; legacy workflow admission suite green. Dependencies: 1.3.
- [ ] **2.4 Align cache readers and shell command projection.** Inputs: exact cache path in `plan.md`, `accepted_spellings` from 2.0. [F] `src/functualize/app/utils.py`, `tests/pipeline/test_completions_data.py`. Make pre-boot rows and group-option cache reject stale generation and emit only admitted owner/spelling metadata from 2.0, never Click objects. [R] `_primitives/cache_format.py`, `_discovery/cached_provider.py`, `_cli/completions/engine.py` (filesystem/PATH only), `_cli/completions/data.py` (edited only in 5.5). Gate: D09–D12 cold/warm rows, no source/default read on preview, old cache rejected; removing generation check turns named test red. Dependencies: 2.0, 2.3.

### Wave 3 — one preparation service and ephemeral values

- [ ] **3.1 Fix source presence and provenance.** Inputs: `resolve_job_fields` hit set. [F] `src/functualize/_config/resolved_field.py`, `tests/config/test_descriptor_cache_fidelity.py`, `tests/config/test_override_layer_visibility.py`. Distinguish key absence from explicit `None`, false, zero and empty; preserve precedence and secret scope. Gate: D04/D24 source matrix with one source read per field where feasible; invalid explicit values never become promptable omissions. Dependencies: 2.4.
- [ ] **3.2 Implement shared preparation with a private one-use token.** Inputs: `ArgumentBinder.bind` first-refusal, config resolver callback, C6 findings and 1.0 request capability. [F] `src/functualize/_engine/input_preparation.py`, `src/functualize/_primitives/argument_binding.py`, `tests/engine/test_effective_input_preparation.py`. Aggregate independent typed findings; reuse TypeAdapter/model resolver once; privately own converted values, models, source provenance and request/site/generation snapshot. Consume once or dispose in `finally` on every exit. A stale token refuses this submission without a second source read; invalid answer stops rather than re-prompts, while a newly submitted invocation may retry. Gate: D13–D19/D23–D29 and private-token zero-leak/one-read/one-use/stale/cancel/exception tests. This is unit-level only, not a live-route claim. Dependencies: 3.1.
- [ ] **3.3 Stage the engine seam without changing production submission.** Inputs: `JobExecutionEngine.run`, `_execute_lifecycle`, boot resolver callbacks. [F] `src/functualize/_engine/executor.py`, `src/functualize/_app/boot.py`, `tests/engine/test_binding_door.py`. Inject the shared service and exercise an explicit internal test entry point, while ordinary app/hostless requests still use the legacy path. Do not claim production reachability or retire T45 here. Gate: service integration unit tests and all legacy binding/Prompt/Gate/sudo regression tests green; checkpoint G3 recorded. Dependencies: 3.2.

### Wave 4 — request capability and explicit child policy

- [ ] **4.1 Audit the already-declared run capability against every boundary.** Inputs: 1.0, complete producer inventory in `plan.md`. [F] `tests/engine/test_run_request_ingress.py`, `tests/types/test_run_request.py`. Verify no collector in envelope/repr/hash/equality/trace/result/scope records and no accidental child copy; the request field is already implemented in Wave 1. [R] `src/functualize/_types/run_request.py`, `src/functualize/app/core.py`, `src/functualize/_app/impl.py`. Gate: D28 no-leak matrix and legacy execution green. Dependencies: 3.3.
- [ ] **4.2 Authorize CLI and embedded submissions at the host seam.** Inputs: current `surface_gate`, the one request seam `build_request`, plan merge-order rule. [F] `src/functualize/_cli/main.py` (host call only), `src/functualize/app/adapters/_request_builder.py`, `tests/adapters/test_request_builder.py`. Attach only a collector returned by the owning interactive host for the submitted run, at `build_request` and the host call — not inside the Click callback body that 5.3 replaces; preserve direct CLI, STDOUT zone, headless and machine stderr behavior, with no second terminal selector. If the terminal-host branch has exact-head approval before this task starts, bind through its `terminal_host`/`PromptDock`/`inline_prompt_session`/`prompt_answers` seam; otherwise bind to today's host (fallback order). [R] `src/functualize/app/adapters/surface_gate.py`, `src/functualize/app/adapters/click_params.py`. Gate: D27/D28 actual request tests, no help/preview collector, no ambient `active_collector` or off-TTY STDOUT-host inference, no headless stdin/getpass read, current legacy submission green. Dependencies: 4.1.
- [ ] **4.3 Bind TUI and handoff to their own run.** Inputs: `RunRequest(` producers in inline TUI and worker. [F] `src/functualize/_cli/inline_tui.py`, `src/functualize/_cli/tui/job_execution.py`, `tests/integration/test_cli_workflow_parity.py`. Attach the submitting UI endpoint only during the run, preserve worker thread marshalling and single-flight contention. Gate: D28 interactive and cancellation witness; another run cannot answer this prompt. Dependencies: 4.2.
- [ ] **4.4 Authorize sequential Invoke and Deps children deliberately.** Inputs: two `nested_request` producers. [F] `src/functualize/_engine/capabilities/invoke.py`, `src/functualize/_engine/dependency_runner.py`, `tests/engine/test_nested_delivery_inputs.py`. Explicitly pass collector only for same authorized interaction/scope; no group-option override inheritance. Parallel Invoke refuses collection without coordination and preserves all result/lineage records. Gate: D28/D30 sequential positive, parallel refusal, unrelated-run no leakage and red/restore of child grant. Dependencies: 4.3.
- [ ] **4.5 Audit event, wire, workflow-control and agent producers.** Inputs: complete producer inventory in `plan.md`. [F] `tests/engine/test_run_request_ingress.py`, `tests/workflow/test_agent_step_refusals.py`, `plugins/adapters/functualize-http/tests/test_request_envelope.py`, `plugins/adapters/functualize-lambda/tests/test_request_envelope.py`. [R] `src/functualize/app/{core,_workflow_control}.py`, `src/functualize/_app/impl.py`, HTTP/Lambda `__init__.py`, MCP `_server.py`/`_tools.py`, `_engine/agent_step.py`. Assert explicit/no-collector policy at each producer and no incidental server TTY read; needed producer edit requires reviewed scope amendment. Gate: D28 wire/headless matrix and structured results. Dependencies: 4.4.
- [ ] **4.6 Independent Wave-4 checkpoint.** Inputs: 4.1–4.5 and parent Wave-4 identity/peer checkpoint. [F] `.spec/features/script-class-job-door/matrix/host-checkpoint.md`, `tests/engine/test_run_request_ingress.py`. A reviewer other than the implementer checks the capability/no-leak and current-host matrix, parent G8/G9/AC-4/7/11 baseline and planned replacement rows before normal submission cutover. Gate: named reviewer, exact SHA, green legacy CLI/TUI/headless/binding tests, documented open discrepancies and explicit go/no-go for Wave 5; no self-approval. Dependencies: 4.5.

### Wave 5 — canonical route, one grammar and its consumers; staged workflow/effect preparation alongside

- [ ] **5.1 Select file-owned admitted descriptors and retire legacy CLI selector.** Inputs: `_handle_single_file`, `import_job`, parent identity helper and C-01. [F] `src/functualize/_cli/main.py`, `src/functualize/app/utils.py`, `tests/surfaces/test_script_class_job_door.py`. File is a source filter over the registered tree; select nested function/class/group command tokens and preserve exact identity/config/env/vault. Leave public `import_job` semantics and PEP entry argv intact. Retired raw/dotted selectors refuse with canonical guidance. Gate: A1–A4, new canonical C-01 green, bare `start_up` refusal, cold/warm; break selector wire and observe red. Dependencies: 4.6.
- [ ] **5.2 Build the one grammar scanner and switch the `func` doors (K2).** Inputs: plan Requirements 2–5, C9, `walk_group_path`, GroupTrie, effective contract, `accepted_spellings`, the measured syntax table. [F] `src/functualize/_types/invocation.py` (new), `src/functualize/_primitives/command_scan.py` (new), `src/functualize/_primitives/occurrence_reduction.py` (new), `src/functualize/_cli/dispatch.py`, `src/functualize/_cli/main.py`, `src/functualize/app/utils.py`, `src/functualize/app/adapters/_request_builder.py`, `tests/primitives/test_command_scan.py`, `tests/cli/test_group_dispatch_trie.py`. `scan` reads route/option/positional/literal occurrences with owner, order and presence (strict and `partial` modes); `reduce` collapses equal typed scalar repeats, refuses unequal ones, accumulates collections, keeps absent keys absent and — `TRANSITIONAL(6.4)` — fills today's framework defaults for the legacy engine path. Both `func` doors scan the whole argv and call `build_request`; Click no longer parses job-own options there. `walk_group_path` becomes a `TRANSITIONAL(5.6)` projection over `scan` for remaining callers. Size bounds per plan Requirement 5. Preflight: measure in-process `app.execute` and the plan's timing set. Gate: D01–D08/D18/D20–D22 and A13 rows for both doors, cold/warm; every preserved row of the plan's syntax table; approved changes (repeat conflict, group flag after job, underscore refusal) with Q1 legacy proof; no execution on refusal; red/restore: last-wins, child consumed as positional, default injected before reduction. Dependencies: 2.0, 5.1.
- [ ] **5.3 Make embedded Click a thin shell over the grammar (K3).** Inputs: plan Requirement 1, `app/adapters/cli.py`, `click_params.py`, `lazy_command.py` eager/warm paths. [F] `src/functualize/app/adapters/cli.py`, `src/functualize/app/adapters/click_params.py`, `src/functualize/app/adapters/lazy_command.py`, `tests/group_options/test_adapter_entry_point_parity.py`, `tests/adapters/test_external_click_group.py` (new). Add `GrammarCommand`/`GrammarGroup` (argv passed through untouched, help and completion from grammar), mount them eager and warm, compose builtins/plugin Click commands beside; retire `make_duality_group`, `_explicit_multiple`, the group-param deposit callback and `build_click_params_from_descriptor`. Carry the terminal-host call into the shared run step unchanged. Gate: D09–D12, D18, N07 and A13 embedded rows cold/warm; external group with its own option and callback (plan witness) runs its callback and keeps public signatures; builtins/plugin commands unchanged; exit 2 and `Error:` framing on usage refusal; red/restore eager and lazy wires separately. Dependencies: 5.2.
- [ ] **5.4 Make TUI typing a partial scan (K4).** Inputs: plan Requirement 4, SmartBar, `parse_job_args`. [F] `src/functualize/_cli/tui/bar.py`, `src/functualize/_cli/tui/smart_bar_autocomplete.py`, `src/functualize/_cli/tui/cli_arg_parser.py`, `src/functualize/_cli/tui/app.py`, `tests/tui_audit/test_command_input_contract.py`. Bar parsing, hints and candidates use `scan(partial=True)` and grammar metadata; strict submit uses `scan`+`reduce`+`build_request`; no Click objects, readiness, source reads or collection while typing. Gate: D09–D12/D26 and A13 TUI rows; partial cases (`--cou`, value pending, after `--`) never execute or prompt; latency ≤ plan baseline; `uv run pytest tests/tui_audit/` green; red/restore: build a Click command in the hint path. Dependencies: 5.2.
- [ ] **6.2 Stage reached-child workflow preparation.** Inputs: `nested_request` producer and graph-independent prelude. [F] `src/functualize/_engine/workflow_orchestrator.py`, `src/functualize/_engine/executor.py`, `tests/workflow/test_input_preparation_walk.py`. Through the explicit internal test seam, prepare entry-independent inputs before graph, reached Step only, epilogue unresolved graph-dependent inputs after result; explicitly grant a child collector, never replay completed or skipped work. Ordinary production submissions retain legacy behavior until 6.4. Runs beside the grammar chain (plan Requirement 7). Gate: D30/A9 internal-path counts and legacy workflow suite green. Dependencies: 3.3, 4.4.
- [ ] **6.3 Stage effect preparation before attempt and preserve recovery.** Inputs: `EffectRecovery.service` and walker cancellation arm. [F] `src/functualize/_engine/effect_recovery.py`, `src/functualize/_engine/workflow_walker.py`, `tests/workflow/test_effecting_recovery.py`. Keep replay/recovery first; internal prepared path prepares new attempt before `ATTEMPTING` and maps preparation cancellation to the existing cancellation arm before `OnFailure`. Pass one-use token into run. Default production path stays legacy until 6.4. Gate: D31 internal missing/cancel attempt=0, document+SQLite post-attempt recovery and legacy Gate answer/resume green; red/restore early attempt and cancellation arm. Dependencies: 6.2.
- [ ] **5.5 Prove shell completion on the grammar (K5).** Inputs: completion `data.py`, `flag_filtering.py`, cached rows from 2.4. [F] `src/functualize/_cli/completions/data.py`, `src/functualize/_cli/completions/flag_filtering.py`, `tests/_cli/test_completion_flag_pairs.py`, `tests/pipeline/test_completions_data.py`. Candidates from the scanner's partial mode and 2.4 rows; keep repeatable collections visible, hide a used scalar, honor owner placement and canonical file paths; never resolve source values. Gate: D09–D12 and actual generated completion candidates cold/warm; zero Click objects; disabling owner filter turns one named test red. Dependencies: 2.4, 5.2.
- [ ] **5.6 Retirement sweep and grammar checkpoint (K6).** Inputs: K1–K5 outcomes, dead-code delta, PD-2 decision. [F] `src/functualize/_cli/dispatch.py`, `src/functualize/app/adapters/click_params.py`, `src/functualize/app/utils.py`, `src/functualize/types/__init__.py`, `.spec/features/script-class-job-door/matrix/grammar-checkpoint.md`. Delete the `walk_group_path` shim, `GroupWalk`, `render_click_params`, `build_click_params*`, `_make_argument`, `_shape_click_type` where no consumer remains, and grammar exports per PD-2. Record the plan Requirement 8 measurements after K6. Gate: `rg` counts in the K6 row are 0; the R1 tripwire covers every internal importer of `accepted_spellings`; dead-code delta `NEW_DEAD: 0` with every finding classified; A13 table green on every surface; independent reviewer (not an implementer of 5.2–5.5) signs the checkpoint with exact SHA. Dependencies: 5.3, 5.4, 5.5.

### Wave 6 — single production preparation cutover

- [ ] **6.4 Switch normal submissions once, after host and workflow gates.** Inputs: G4 independent review and G5 workflow/effect green checkpoint. [F] `src/functualize/_engine/executor.py`, `src/functualize/_app/boot.py`, `src/functualize/_primitives/occurrence_reduction.py` (remove `TRANSITIONAL(6.4)` default fill, K7), `tests/engine/test_binding_door.py`, `tests/workflow/test_input_preparation_walk.py`. Make every real `RunRequest → engine.run` use the shared service and one-use prepared token; retire automatic ambient T45 prompting while preserving explicit Prompt/Gate/sudo. No alternate live preparation path. Gate: mandatory 0.5.0 host/input matrix, end-to-end entry/child/replay/effect tests, current adapter status, legacy suite, and red/restore of the actual production wire; G6 exact SHA recorded. Dependencies: 4.6, 5.6, 6.3.

### Wave 7 — adapters, docs and durable public decision

- [ ] **7.1 Prove adapters and publish the public contract decision.** Inputs: ADR-010, public marker/request field, existing MCP schema and wire producers. [F] `contributor/adr/048-explicit-input-collection.md`, `examples/standalone/input_collection/input_collection.py`, `tests/surfaces/test_input_collection_adapters.py`, `plugins/adapters/functualize-mcp/tests/test_task_tools.py`. ADR-047 is already used on current `origin/master` (`047-a-fake-keyring-is-public-test-api.md`), while the parent has 046; reserve 048 and recheck master/parent before writing. Prove real MCP/HTTP/Lambda app submissions and generated schema; [R] HTTP/Lambda `__init__.py`, MCP `_server.py`/`_tools.py`/`_translator.py`, `_cli/info.py`, `app/_workflow_view.py`. Needed production edit outside [F] requires reviewed scope amendment. The ADR also records grammar authority (B13/C9/C10) and supersedes ADR-009 §11's group-param deposit mechanism. Gate: D13–D17/D28, response/status and target marker, no collector on wire, no new file-selector key. Dependencies: 6.4.
- [ ] **7.2 Audit AI schema consumer on the shared contract.** Inputs: `job_input_schema(` exact hit set. [F] `plugins/domains/functualize-ai/tests/test_ai_capability.py`, `tests/surfaces/test_parameter_surface_parity.py`. [R] `plugins/domains/functualize-ai/src/functualize_ai/_tool_scope.py`, `plugins/adapters/functualize-mcp/src/functualize_mcp/_translator.py`, `src/functualize/app/_workflow_view.py`, `src/functualize/_cli/info.py`. Prove generated tool parameters and off-path group ownership from actual app context, with descriptor-only library path preserved; a required consumer edit returns to Plan review. Gate: D15/D22 AI/MCP/info schema parity and no live source read. Dependencies: 7.1.
- [ ] **7.3 Migrate user-facing prose and retired behavior.** Inputs: canonical syntax, prompt opt-in and historical docs drift. [F] `docs/api/discovery.md`, `docs/cli/modes.md`, `CHANGELOG.md`. Replace stale “prompting open” and legacy selector examples; explain bare dual migration, explicit marker, group ownership, old vault key re-sync where identity changes, retired underscore group flags (G-1), repeated-scalar refusal, group flags after the job token and changed usage-error wording (G-3). Gate: exact documented commands/refusals have corresponding executable test IDs; no old success claim remains in changed passages. Dependencies: 7.2.
- [ ] **7.4 Update group/class and shipped API examples.** Inputs: accepted behavior and ADR. [F] `docs/guides/job-classes.md`, `docs/guides/group-options.md`, `skills/functualize/SKILL.md`. Update the actual shipped skill guidance. Gate: documented class/group commands and marker import run through public API example; `tests/skills/` passes if the shipped skill changes. Dependencies: 7.3.

### Wave 8 — combined proof and handoff

- [ ] **8.1 Run obligation ledger and red/restore probes.** Inputs: every prior green gate, shape §§11a–e and parent baseline. [F] `.spec/features/script-class-job-door/matrix/verification.md`, `tests/surfaces/test_script_class_job_door.py`, `tests/engine/test_effective_input_preparation.py`. Record every A1–A14 (A13 expected-parse table per surface; A14 metadata-only projection and grammar-bypass mutations), the plan Requirement 8 AFTER measurements against their BEFORE values, F01–F09/C01–C09, N01–N08, D01–D32 and sparse surface obligation with fixture/test ID, exact head, command, status/value/site/lineage oracle and unsupported reason. Include actual TUI submission after 6.4, not candidate-only proof. Commit green wiring before sabotage, make each listed mutation turn a named test red, restore and re-run. Gate: no new promised success hidden by skip/xfail; all in-scope rows green; dead-code delta/retirement inventory reviewed. Dependencies: 7.4.
- [ ] **8.2 Prove full parent combined head and delivery overlap.** Inputs: 8.1, parent AC-1–14/G8/G9 and plugin disposable journey. [F] `.spec/features/script-class-job-door/matrix/combined-proof.md`, `tests/surfaces/test_job_identity_parity.py`, `tests/execution/test_lazy_materialization.py`. In an isolated combined checkout record every parent AC row, especially AC-4 CWD/site, AC-7 actual env value and AC-11 G8; promote canonical C-01, retain bare refusal, replace only approved AC-14 file listing/retired selector expectations, and keep G9 source-less lazy ambiguity. Run the disposable Bitwarden journey from its plugin branch. Record exact parent, child, plugin and integration SHAs separately. Reconfirm independent Wave-4 review evidence. Mandatory 0.5.0 host/input matrix passes at the current base; if terminal-host code has integrated, the shared host matrix also passes, otherwise record later 0.6.0 obligations without calling them green or blocking this release. Trigger tip CI and report URL without polling. Gate: historical parent evidence untouched and independently reviewable combined proof. Dependencies: 8.1.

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
| D29 | `tests/engine/test_effective_input_preparation.py` mixed blockers, invalid answer ends this submission, new-invocation retry, cancellation, no effect/leak, 3.2 |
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
    {
      "id": 0,
      "tasks": [
        "0.1",
        "0.2"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.0",
        "1.1",
        "1.2",
        "1.3"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "2.0",
        "2.1",
        "2.2",
        "2.3",
        "6.1",
        "2.4"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "3.1",
        "3.2",
        "3.3"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "4.1",
        "4.2",
        "4.3",
        "4.4",
        "4.5",
        "4.6"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "5.1",
        "5.2",
        "5.3",
        "5.4",
        "5.5",
        "6.2",
        "6.3",
        "5.6"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "6.4"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "7.1",
        "7.2",
        "7.3",
        "7.4"
      ]
    },
    {
      "id": 8,
      "tasks": [
        "8.1",
        "8.2"
      ]
    }
  ]
}
```
