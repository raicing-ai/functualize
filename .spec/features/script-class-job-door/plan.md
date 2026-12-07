## Plan — one registered file door and one input preparation lifecycle

**Phase:** native Plan, proposed for member review. **Base:** `c75009a5e644d44666f257e6e0cffce2ad7124bd` on `sdd/single-file-job-identity`; this branch is the child head, not the merge target. No Execute approval is inferred. `tasks.md` is the proposed graph. The private alignment worksheet pins the current product reference and accepted delivery evidence; this public file contains no private tracker URL or identifier.

## Alignment

Approved `shape.md` at `21e570c4f37d91585ac871334f38a5683bc6c47e` and reporter approval comment `01a24e54-7dbf-77c2-9ffe-99ec0581ec3f`; confirmed `spec.md` and `contracts.md` at `10613cf75acc935044e06595d63b543a563dbd46`, reporter confirmation comment `01a24ec2-3b1d-7d7e-9b8b-a7902d7d673b`. In scope, using the shape's terms: “file-scoped registered job paths,” “File/group listing, help, completion and ancestor GroupOptions,” “Class configuration and vault,” and “Approved input collection policy” including reached workflow Steps and cross-surface coverage. Out of scope in the shape's terms: “No file argument in HTTP/MCP/Lambda/TUI/programmatic APIs,” “no new wire protocol,” no “--job-path escape,” and no unrelated project routing changes. The Plan keeps those boundaries.

### Architecture decision before file allocation

Keep the current layer graph. A metadata contract is a frozen projection of an admitted descriptor and its consumed group declarations. One engine-owned input preparation service uses that contract, the existing `ArgumentBinder`, the configured model resolver and a field-provenance callback supplied at boot. It returns independently accumulated findings and an ephemeral prepared value set. Delivery chooses a registered target and renders the contract or result; it never implements its own readiness rules. This is a bounded vertical slice, not a new catalog/runtime package migration or a generic rule-plugin framework.

The service lives in the engine peer layer because every real execution, including nested work, enters `JobExecutionEngine.run`. It receives configuration operations as callbacks from `_app/boot.py`; the engine does not import `_config`. The pure metadata builder lives in `_primitives` and depends only on `_types`. The public `app/utils.py` corridor exposes the query used by `_cli` while the composition root wires the same query into adapters. Neither CLI nor discovery imports the engine. A direct, hostless engine uses the same service with its existing config callback or a model-only fallback; it does not gain a separate binder. No application-wide mutable prepared-value cache is added.

#### BEFORE — current dependencies and divided decisions

```text
PUBLIC delivery: _cli/main.py, _cli/dispatch.py, _cli/tui/{bar,job_execution,smart_bar_autocomplete}.py
  -> app/{commands,utils,core}.py and app/adapters/{cli,click_params,lazy_command,_request_builder,surface_gate}.py
  -> _app/{boot,impl}.py [composition root]
       -> _discovery/{schema_extractor,group_options_extractor,cached_provider}.py [peer]
       -> _config/{job_config,resolved_field}.py [peer]
       -> _engine/{executor,workflow_orchestrator,workflow_walker,effect_recovery,
                   dependency_runner,surface_routing}.py [peer]
            -> _primitives/{argument_binding,parameter_contract,job_schema}.py [foundation]
            -> _types/{run_request,descriptors,parameter_contract,naming}.py [foundation]
PLUGIN delivery: http/lambda/mcp -> public app/core.py or _types.run_request envelope
  -> same _app / _engine; MCP translator -> public app/utils.py -> _primitives/job_schema.py
```

`_cli/main.py::_handle_single_file` calls public `import_job`, whose module-function lookup cannot select a class method; `_cli/main.py::_dispatch_group` and `_cli/dispatch.py::walk_group_path` make separate group/option decisions. `app/adapters/click_params.py` and `_cli/tui/bar.py` interpret readiness independently. `_primitives/job_schema.py::job_input_schema` silently lets an own field win over a group field. `_primitives/argument_binding.py::ArgumentBinder.bind` returns the first refusal. `_primitives/parameter_contract.py::build_field_contract` evaluates a default factory while building metadata. `_config/resolved_field.py::resolve_job_fields` uses `cli_values.get(name)` and thus loses explicit null. `_engine/executor.py::_resolve_with_prompt` implicitly prompts scalar config/group fields using an ambient Prompt capability; `_engine/effect_recovery.py::service` records `ATTEMPTING` before `_run_step`. These are measured source facts at the base, not observed new-feature outcomes.

#### AFTER — exact modules, ownership and legal directions

```text
PUBLIC authoring: job/{__init__,markers}.py -> _types/parameter_contract.py (re-export only)
PUBLIC delivery:
  _cli/{main,dispatch}.py + _cli/completions/engine.py + _cli/tui/{bar,job_execution,smart_bar_autocomplete}.py
    -> app/{commands,utils,core}.py and app/adapters/{cli,click_params,lazy_command,
       _request_builder,surface_gate}.py [supported public corridor]
  http/lambda/mcp plugins -> public app/core.py / app/utils.py / RunRequest wire parser
  app/utils.py -> _primitives/{effective_inputs,job_schema}.py [metadata query]
INTERNAL composition: _app/{boot,impl}.py
  -> _discovery/{schema_extractor,group_options_extractor,cached_provider}.py [metadata producer]
  -> _config/{job_config,resolved_field}.py [resolver callbacks]
  -> _engine/{executor,input_preparation,workflow_orchestrator,workflow_walker,
              effect_recovery,dependency_runner}.py [single execution/preparation path]
INTERNAL engine peer: _engine/input_preparation.py
  -> _primitives/{effective_inputs,argument_binding,parameter_contract}.py
  -> _types/{effective_inputs,run_request,descriptors,parameter_contract}.py
INTERNAL discovery peer: _discovery/{schema_extractor,group_options_extractor,cached_provider}.py
  -> _primitives/{effective_inputs,parameter_contract,cache_format}.py -> _types/**
INTERNAL foundation: _primitives/effective_inputs.py -> _types/{effective_inputs,descriptors,
  parameter_contract,naming}.py -> stdlib; _primitives/job_schema.py -> same contract projection
```

Arrows are import/call directions, not permission for `_discovery`, `_config` and `_engine` to import one another. The public `app` facade may use internal helpers as existing code does; `_cli` uses public modules only. The new data type module has frozen records and no I/O or resolver logic. `ui` and terminal-host files are integration seams, not new owners of the input decision. Existing runtime `Prompt` and Gate routing remain in their current modules. `uv run lint-imports` on the approved base kept all seven contracts; implementation must keep seven of seven.

### Semantic owners and lifetime

| Concern | Sole owner after the change | Contract |
| --- | --- | --- |
| Definition, site, group/class owner, command path | existing admitted `JobDescriptor`, group declarations and site index | File selector filters candidates by resolved source; never invents a file-stem identity. Keep all claimants until collision resolution. |
| Effective field namespace | `_primitives/effective_inputs.py` over `_types/effective_inputs.py` | One canonical key and normalized long/short/boolean spellings per executable path; distinguish class storage group from job-facing field and include only consumed path/off-path GroupOptions. A collision refuses the affected executable, not unrelated siblings. |
| Metadata projection | same contract through `_primitives/job_schema.py` and public `app/utils.py` | Help, completion, TUI typing, MCP schema and cached descriptors read declared type/default presence, owner, aliases and secret intent. No factory call, model instantiation, live source read or effect. |
| Invocation preparation | `_engine/input_preparation.py` called by `JobExecutionEngine` | Presence-aware source resolution, binder conversion, model validation, collection plan, typed/redacted findings and ephemeral prepared values. Reuse existing resolver callbacks; run each independent source/model read once where feasible. |
| Execution and workflow | `_engine/executor.py`, `_engine/workflow_orchestrator.py`, `_engine/workflow_walker.py`, `_engine/effect_recovery.py` | Enter existing lifecycle only after preparation; replay and recovery retain their existing semantics. Guards/freshness, dependency effects and Gates are later, distinct decisions. |
| Host presentation | `app/adapters/surface_gate.py`, `ui` host/dock/session when present | Existing terminal host selects where an authorized question is shown. No terminal policy in preparation. |

**Advisory preview versus submission.** A preview may say `declared-required`, `declared-default`, or `possibly-ready`; it cannot assert a live env/vault value or a user authorization. A bare dual node is selected by command grammar, then a submission prepares its selected job and either executes, collects eligible omissions, or returns findings plus combined help. A green TUI typing indicator means the command is syntactically selectable, not that live resolution has succeeded. Explicit `--help`, listing, completion and schema queries stay metadata-only. This distinction prevents a preview from consuming a secret or running a default factory merely to decide whether a node is ready.

**Cache and prepared values.** Discovery cache persists descriptor/contract metadata only, including prompt marker, default *presence* and factory-present flag, never factory result, secret, collector or prepared object. A cache-version bump is required if descriptor encoding changes; provider/discovery fingerprint, source/declaration signature, GroupOptions declarations, aliases, filters and catalog generation invalidate the affected projection. App memoization and command trie are rebuilt with that generation. A prepared value set is single-invocation, in memory, bound to selected descriptor identity/site, contract generation, request/surface and source snapshot. It is consumed once by the same run; it is not placed in run records, scope stores, request repr or cache. Before any effect attempt, a changed generation/source context causes re-preparation or refusal. Within one accepted preparation, the same resolved model instances and field provenance pass to execution; `ArgumentBinder` and model resolution do not run again. A new process or resumed/failed step prepares anew and never reconstructs raw secrets from redacted logs.

### Ingress and child authorization inventory

`RunRequest.input_collector` is the proposed live `PromptCollector` protocol field: `compare=False`, omitted by hash and `repr`, excluded from `request_from_envelope`, JSON/MCP/Lambda/HTTP payloads, result metadata, tracing and durable records. `RunRequest.replace` may preserve it only for the *same* run; `nested_request` resets it. Explicit child propagation is a caller policy decision, not a dataclass copy. `active_collector` may continue serving existing explicit `Prompt`/Gate behavior but is forbidden as a fallback for new automatic input collection.

| Ingress / producer at base | Collector policy and owner |
| --- | --- |
| `_cli/main.py` project/group/file; `app/adapters/{cli,click_params,lazy_command,_request_builder}.py` embedded Click | On actual interactive submission, the selected host attaches its run-scoped endpoint. No host construction for help/list/completion. Piped/CI and headless missing secrets never read. Current stdout-live path remains until host work integrates. |
| `_cli/inline_tui.py` handoff; `_cli/tui/job_execution.py` worker | Attach the submitting TUI's run endpoint; contention stays single-flight. Preview never attaches or collects. Preserve thread-safe host delivery. |
| `app/core.py::request_for`, `app.execute`, `_app/impl.py` event submit | Only explicitly supplied capability on a programmatic request; event translation has none unless authorized by its own API. No incidental process TTY. |
| HTTP and Lambda envelope parsers; MCP per-job, generic and async producers | No collector in wire envelope; structured missing/invalid/unavailable outcome. Per-job flat arguments split by contract owner; generic arguments and group-option maps retain their existing shape. |
| `_engine/capabilities/invoke.py` sequential child | `nested_request` resets; caller explicitly grants collector only when the child shares the authorized interaction and scope. No implicit group-option override. |
| `_engine/dependency_runner.py` Deps/FromJob child | Same explicit child grant, independent child input set and result; no grant merely because it was reachable. |
| `_engine/workflow_orchestrator.py` reached Step / nested workflow | Grant only to a reached child in the same authorized interaction; new-process resume is headless unless newly authorized. Step graph key is not a CLI alias. |
| `_engine/capabilities/invoke.py` parallel batch | No automatic collection without a coordinated run-aware collector; refusal is deterministic, while child lineage and noninteractive parallel execution remain. |
| `_engine/agent_step.py` registered executor/tool | No inherited human collector. Existing tool/Gate/sudo authority is separate; explicit future policy would need its own decision. |
| `_app/impl.py` workflow-control request | Answer/resume controls do not smuggle a live collector; a resumed new invocation needs fresh authorization. |

All currently constructed `RunRequest(` sites and all four `nested_request(` production sites were enumerated before this table (`rg -n 'RunRequest\(|nested_request\(|request_from_envelope\(' src/functualize plugins/adapters/*/src`). The first batch includes `_types/run_request.py`, `_app/impl.py`, `_cli/inline_tui.py`, `_cli/tui/job_execution.py`, `app/_workflow_control.py`, `app/adapters/_request_builder.py`, `app/core.py` and the three adapter plugin producers. This inventory is the audit set; each must have an explicit supported/no-collector test row. New producers must be added to the inventory before Execute closes.

### Workflow preparation and effect state

```text
DECLARED / admitted ──invalid FromStep+marker──> REFUSED (before graph skip)
       │
       v
ENTRY PREPARE (graph-independent only) ──hard finding/cancel──> STOP, no walk
       │ ready / eligible collection answered
       v
WALK → node skipped ──> no preparation
     → completed record ──> REPLAY value, no preparation or prompt
     → Gate ──> existing durable resolve / block / answer / resume
     → reached Step ──> PREPARE its unresolved inputs
                           ├─ missing/invalid/unavailable ──> failure semantics, attempt=0
                           ├─ cancellation ──> CANCELLED, bypass OnFailure, attempt=0
                           └─ ready ──> validate preconditions ──> record ATTEMPTING
                                                                    └─ execute existing lifecycle
                                                                         ├─ success → complete
                                                                         ├─ failure → existing OnFailure
                                                                         └─ interrupted after attempt
                                                                            → existing IN_DOUBT Gate
```

`EffectRecovery.service` currently replays/reconciles a prior attempt and then calls `begin` before `_run_step`; move only new-attempt preparation before `begin`, and pass its single-use token to the engine so `_run_step` does not bind or prompt twice. Do not prepare when a completed record replays, when recovery asks whether a prior attempt ran, or for a skipped branch. Graph-derived `FromStep`/`FromJob` binds after its predecessor exists; graph-independent workflow entry inputs prepare before the prelude; the epilogue may reprepare unresolved graph-dependent inputs at completion. Preserve `_service_step`'s cancellation-before-broad-exception ordering and apply it to effecting preparation. A headless missing Step fails under existing workflow semantics, never turns into an implicit Gate. Existing `Gate(awaits=...)`, explicit Prompt, AgentStep and interrupted-effect recovery are unchanged.

### Retrieval hit sets and retirement inventory

The architecture pass used repository prose search, symbol references and the committed graph for directional hints. The graph's `built_at_commit` is not present in this checkout, so its line numbers were discarded; source and symbol reads below determine file scope. Exact `rg -l` hit sets at the base: `build_field_contract(` → `_primitives/parameter_contract.py`, `_discovery/{schema_extractor,group_options_extractor}.py`; `nested_request(` → `_types/run_request.py`, `_engine/{dependency_runner,workflow_orchestrator}.py`, `_engine/capabilities/invoke.py`; `resolve_job_fields(` → `_config/resolved_field.py`, `app/utils.py`; `walk_group_path(` → `_cli/{main,dispatch}.py`; `job_input_schema(` → `_primitives/job_schema.py`, `app/{utils,_workflow_view}.py`, `_cli/info.py`, MCP translator and AI tool-scope plugin. The query also found corresponding tests; task scopes include the concrete regression files named there. These are hits, not permission to change every file: unchanged callers must be proven compatible.

| Existing behavior / file | Retirement or preservation decision |
| --- | --- |
| `_cli/main.py::_handle_single_file` + `app/utils.py::import_job` | Retire module-function-only selector *for CLI*. Keep public `import_job` signature/list/result/accepted spelling compatibility. Reuse admitted descriptor/site and existing command tree. |
| `_cli/main.py::_dispatch_group`, `_cli/dispatch.py::walk_group_path`, `app/adapters/cli.py` | Replace group-first dual/listing and position-restricted option decisions with one contract-backed command projection and owner-aware parsing; keep plugin/builtin priority and global flags. |
| `_primitives/job_schema.py` silent field shadow | Remove silent own-field win on an effective path; reuse the one admitted contract for schema/help/MCP. |
| `_primitives/argument_binding.py` first refusal | Keep conversion and TypeAdapter cache; aggregate independent validation findings through preparation, without swallowing dependent errors. |
| `_primitives/parameter_contract.py` eager default factory | Store default metadata without evaluating factory in discovery/preview; evaluate only in accepted invocation preparation. |
| `_config/resolved_field.py` null/absence conflation | Use key presence, then type validation; preserve config precedence and provenance. |
| `_engine/executor.py::_resolve_with_prompt` ambient scalar T45 | Replace only automatic missing-input path with explicit marker/collector preparation; preserve explicit `Prompt`, Gate and sudo fallback. Update old T45 tests and docs as migration evidence. |
| `_engine/effect_recovery.py` early attempt | Move preparation before attempt; keep replay/in-doubt recovery and durable store commands. |
| `_cli/tui/bar.py` and completion's separate readiness hints | Use contract metadata as advisory projection; never resolve live values during typing. |
| `app/adapters/surface_gate.py` and `ui` host seam | Retain current 0.5.0 host decisions, adapt only the collector window; later terminal-host integration reuses its approved seam. |

### Smells, alternatives and boundary audit

Consulted `.agents/skills/python-design-patterns/SKILL.md` (single responsibility, delete before abstracting) and `design-patterns-refactoring/SKILL.md` (Long Method → Extract Method; Divergent Change/Shotgun Surgery → Move Method; Middle Man → remove or justify). A generic rules engine was rejected: the ordered small rule functions have one real consumer and no third-party extension contract. A new peer-layer `_catalog` or `_binding` package was rejected for this 0.5.0 slice because it would require changing the constitution's seven import contracts before the behavior can be proven. A CLI-only readiness resolver was rejected because it reproduces the defect across adapters. The AFTER shape contains no peer cross-import, global mutable cache, ABC port or new engine path.

**Removed smells:** Divergent Change in separate CLI/TUI/MCP schemas and implicit config prompt policy; Feature Envy in the file selector reading Python module attributes instead of selected descriptor owner; Primitive Obsession in bare string keys/flags without owner/site; Shotgun Surgery caused by changing one input rule in several renderers. **Introduced risk:** the public `app/utils.py` corridor can become a Middle Man if it forwards many metadata methods; keep one narrow query and remove obsolete wrappers rather than stacking them.

## Surviving smells

- **Middle Man risk**, `app/utils.py`: one public metadata query forwards to the pure contract builder because `_cli` cannot import internal modules. Maintainer review **required** before Execute; if the corridor grows beyond one query, revise the architecture instead of accepting forwarding wrappers.
- **Long Method**, `_cli/main.py::_handle_single_file`: selector extraction removes the new decision, while existing boot and legacy compatibility orchestration remain. Maintainer review **not required** if the route tests prove the extracted path and no new branch is added to the old method.
- **Long Method**, `_engine/executor.py::_execute_lifecycle`: preparation extraction leaves existing lifecycle orchestration in place. Maintainer review **not required** if the new path is reached by actual submissions and old lifecycle tests remain green.

No forbidden smell is accepted. An engine peer importing `_config` returns to architecture review.

### Integration order, verification and transition

The terminal-host branch is open and independent of the 0.5.0 feature. If it lands first, rebase this child and attach its run endpoint through `terminal_host`, `PromptDock`, `inline_prompt_session` and `prompt_answers`, retaining machine stderr and headless no-read. If this child lands first, rebase the terminal-host branch on it and preserve the explicit run collector contract. Neither order requires a 0.6.0 release before this feature. **Mandatory 0.5.0 proof** covers the current host seam, direct interactive PTY and headless pipe/CI, app/TUI submissions, machine-format stderr, marked/unmarked collection, child isolation, cold/warm file/project parity and all current adapters. **Later combined 0.6.0 proof** repeats the host × prompt matrix with inline/STDOUT/TUI PANEL/handoff/Textual routing, typed-choice intent correction, pending prompt on host switch, exclusive TTY refusal and concurrent-run isolation when those features exist. If the later branch is integrated before this child merges, the shared matrix becomes mandatory on the combined head then; absent code is recorded as a compatibility obligation, not faked as a pass.

The parent branch's historical G8 C-01 strict xfail and AC14 listing/refusal evidence remain historical. On the combined exact head, promote canonical `func jobs/db.py pg start-up` to green; retain bare `start_up` as an explicit refusal; replace only superseded file-listing/retired-selector expectations; preserve unrelated dotted/bare project refusals, G9 source-less lazy ambiguity and the parent G8 baseline. The disposable vault journey from the plugin branch is run on a temporary combined checkout carrying both core changes and that plugin; the plugin owner removes its xfail only after proof. Do not edit the parent's historical matrix to manufacture a green baseline.

Each task names its own file set, gate and production path. Test subprocesses set `HOME` and all three XDG roots; run bounded Step/Wave tests and never launch a local pytest command expected to exceed 600 seconds. Full tip CI is dispatched and reported, not polled. Execute must run Ruff check, Ruff format check, mypy, lint-imports, relevant tests, dead-code delta and the repository's two-push artifact cleanup gate before a future merge. A public marker/request field needs a durable ADR and example caller. Every wire or route change gets a red/restore sabotage after a committed implementation, with the exact failing test and restored green test recorded. `tasks.md` maps D01–D32 and A1–A12 to those witnesses.

**Next gate:** member reviews this Plan, task graph and surviving smells. No Execute, production edit or merge is authorized by this document.
