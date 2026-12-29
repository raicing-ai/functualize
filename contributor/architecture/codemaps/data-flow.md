# Key Data Flow Paths

## 1. Boot Sequence (`FunctualizeApp` initialization)

Fixed order, do not reorder (see `contributor/architecture/boot-sequence.md` for the authoritative version):

| Step | Phase | Budget |
|---|---|---|
| 1 | `core_infra` — HookRegistry, DIRegistry, JobExecutionEngine instantiated | 50ms |
| 2 | `provider_registry` — built-in TOML format provider registered; `IniFormatProvider` needs a plugin (ADR-007) | 10ms |
| 3 | `observability` — EventBus, MiddlewareStack created (before plugins, so plugins can subscribe) | 50ms |
| 3.5 | `project_dirs` — the project read once: anchor, merged config, project root, plugin directories | 2ms |
| 4 | `plugins` — entry-point + file-based plugins loaded via `PluginLoader` (topological sort); directories passed in from 3.5 | 200ms |
| 4b | `domains` — `functualize.domains` discovered; `[<domain>] provider` read from 3.5's merged config | 10ms |
| 5 | `config_entry_points` — format/remote provider entry points discovered | 50ms |
| 6 | `config_resolution` — `ResourceLocator` + `ResolutionChain` built once | 100ms |
| 6.5 | `runtime_store` — the factory registered for the configured scheme selected and prepared; an unset `runtime_store.url` reads as `documents:` | — |
| 7 | — `AFTER_CONFIG_INIT` hook fires | — |
| 8 | `job_registration` — providers from `JobSources` wired | 50ms |
| 9 | `children` — child `FunctualizeApp` projects mounted | 50ms |
| 10 | `app_ready` — `APP_READY` hook fires, boot complete | — |
| 11 | `registry_frozen` — DI registry frozen, `REGISTRY_FROZEN` emitted | — |
| 12 | `adapter.run()` — active adapter takes over delivery | — (TUI: 20ms) |

Total boot budget: 500ms (CI-enforced via `tests/perf/test_startup_budget.py`). Static wiring (all sources explicit) skips steps 2, 5, 6, 8, 9 → boot in <5ms.

The 3.5 budget is measured, not estimated: `boot.project_dirs` reports **1.99ms**
on a warm run. For scale, the largest single phase on that same run was one
plugin's `APP_READY` hook at ~480ms — plugin *loading* was 15.6ms of 1320ms.

## 2. Job Execution Lifecycle

All invocation modes (CLI, `rc.invoke()`, `func` standalone, HTTP, Lambda, MCP) converge on one path:

```
Trigger → adapter builds RunRequest(job_name, surface, kwargs, …)
  │
  ▼
JobExecutionEngine.run(request)
  0. Bind at the door: ArgumentBinder converts the caller's values from the
     job's admitted contracts; an unknown, missing, non-converting or
     injected key is refused → JobResult(status=INVALID), nothing runs
  1. Get ResolutionPlan (built from the contracts)
  2. Build per-invocation capabilities (Log, Invoke, Prompt, Perf, State)
  3. Resolve INJECTED params: capabilities, providers (DI), FromJob
  4. Construct RunContext if function declares it
  5. Fire PRE_EXECUTE hooks       (can BLOCK or MODIFY kwargs)
  6. Fire BEFORE_JOB hooks        (observe only)
  7. Run middleware chain, pre-phase (yield-based generators)
  8. Call job function(**resolved_kwargs)
  9. Run middleware chain, post-phase
 10. Fire AFTER_SUCCESS or AFTER_FAILURE hooks
 11. Fire ON_TEARDOWN hooks       (always)
 12. Return JobResult
```

**Resolution** is by verdict, not by priority: a caller-supplied value (flag,
positional, invocation-only) comes only from the binder; a config field only
from config resolution (CLI → env → file → `.env` → default); an `INJECTED`
parameter only from the engine (capability, provider or `FromJob`). The caller
never reaches an `INJECTED` parameter — a key naming one is refused at the
door — and DI never fills a caller input. Only an in-process `PRE_EXECUTE`
hook may still modify kwargs after binding.

**Global `func` CLI routing** (`_cli/main.py`) classifies each invocation *before*
boot via `detect_mode()` (`.py` file > builtin > job group > job name > alias >
`UNKNOWN`). `GROUP` and `UNKNOWN` both boot the full app, then resolve the target
in `_dispatch_group(app, …)`:

```
func <token> …
  detect_mode() → GROUP  → _handle_group  → boot → _dispatch_group(app, …)
                → UNKNOWN → _handle_job    → boot → (job not found)
                                                   → _dispatch_group / ungrouped
                                                     plugin command / error
```

`_dispatch_group` merges discovered job groups with `app.get_plugin_commands()`
(plugin commands register at `APP_READY`, so they are invisible pre-boot — e.g.
the `mcp` group). This is why `func mcp serve` works despite global `func` having
no `CliAdapter`. Job wins over a plugin command on an exact name conflict; plugin
commands execute through an ad-hoc single-command Click group (same path as the
scaffolded-project `CliAdapter`).

## 3. Three-Layer Caching

```
Layer 1: Provider Persistence (disk)
  CachedDirectoryScanProvider → .functualize/cache.json (mtime → sha256 → dep-hash invalidation)

Layer 2: Kernel Facade Memo (in-memory)
  app.get_jobs() memoized; invalidated by app.add_job_provider()
  app.get_jobs(where=...) filters that list (_app/job_search.py); it is not memoized

Layer 3: Engine Resolution Plan (in-memory)
  ResolutionPlan cached by id(function); never invalidated (signatures immutable in-process)
```

The `_cli/main.py` fast path additionally reads **routing names** (job/group names) from the same `cache.json` file (resolved via `cache_format.resolve_cache_path`) to skip a cold-boot AST scan for `Mode` detection on every invocation.

### Tag queries

```
job tags:  @job / class / file JOB_TAGS ─▶ discovery cache ─▶ transforms (_app/job_tags.py) ─▶ registry
start tags: settings files, environment, --run-tag, RunRequest ─▶ _config/run_tags.py ─▶ RunRequest.run_tags
both ─▶ run record: `tags` with origins, `group` (_engine/recording/run_tags.py)
live tags: rc.tag ─▶ LiveTags, one per run in its capability map (_engine/recording/live_tags.py)
           ├▶ RunStore.set_live_tags ─▶ run record, at once
           └▶ children=True: laid over RunRequest.run_tags of later children (capabilities/invoke.py)

query text ─▶ _primitives/tag_query.py ─┬▶ _app/job_search.py   info jobs · get_jobs · discover_jobs
                                        └▶ app/_run_view.py     run list · list_runs (Python and MCP)
```

`func.*` tags are computed when a query asks for them and are never stored.

## 4. Hook Event Timeline

| Event | When | Can modify? |
|---|---|---|
| `JOB_REGISTERED` | After discovery adds a job | No |
| `APP_READY` | Boot complete, before freeze | Last chance for DI registration |
| `REGISTRY_FROZEN` | After DI freeze | No |
| `PRE_EXECUTE` | After config resolved, before job runs | Yes — BLOCK or MODIFY kwargs |
| `BEFORE_JOB` | Just before function call | No |
| `AFTER_SUCCESS` / `AFTER_FAILURE` | Job returned / raised | No |
| `ON_TEARDOWN` | Always | No |
| `INVOKE_START` / `INVOKE_END` | Around `rc.invoke()` child execution | No |
| `ON_SCOPE_CREATED` | `WorkflowScope` created | No |
| `TUI_STARTED` | TUI app launches | No |

## 5. Gated Workflow Step Resolution

For jobs decorated with `@workflow(steps=..., edges=...)` (public `functualize.workflow`):

```
workflow graph declared → _validation._validate_workflow_graph() at decoration time
  │  (rejects duplicate step names, unknown step refs, invalid ConditionalEdge targets)
  ▼
Step reached during execution that needs external input
  │
  ▼
GateContext built (frozen dataclass: resolver inputs)
  │
  ▼
GateRegistry.evaluate() walks the gate's ladder, one rung per strategy:
  RESOLVE    → ResolveResolver builds a pydantic model from the config chain (no human interaction)
  PROMPT     → delegates to the active PromptCollector.collect() (interactive)
  AI_INBOUND → external/agent-driven resolution
  DECISION   → DecisionGateResolver asks a DecisionProvider for a proposal and applies the
               gate's declared accept_at/min_margin; records decision-evidence/1 on its rung
  │  ladder for Gate(decide=…):          decision → prompt → resolve
  │  ladder when the decision declares a fallback:  decision → resolve
  │    (the fallback is seeded into the decided field and the decision rung is forced,
  │     so a failed decision is answered by the existing resolve rung — never blocks)
  │  each rung gets its own write-once RungEvidence sink on GateContext
  ▼
every rung recorded as a candidate (source, outcome, detail, evidence — the decision
rung's evidence included) → gate_requests.append_candidate → gate_draft()["resolution"],
read back as one record by decision_record()
  │
  ▼
Step result feeds back into the workflow graph → next Edge/ConditionalEdge
```

## 6. Interactivity Data Flow (Input/Output Decoupling)

The engine is output-agnostic — it emits lifecycle events, adapters render them:

```
Input Providers                    Engine (pivot point)              Output Renderers
─────────────────                  ─────────────────────             ──────────────────
Programmatic kwargs  ─┐                                          ┌─ Silent (return value)
CLI (Click parse)    ─┤                                          ├─ Stdout/Rich panels
Auto TUI form         ┼─► engine.execute() ──► emits events ────►┼─ Inline Textual
Custom Input TUI      ─┘                                         ├─ Full-screen TUI (DataTables)
                                                                  └─ External (webhooks/Slack)
```

Two one-method protocols decouple the engine from any specific UI: `Surface`
(`handle_event(event)` — the engine fans every non-framework event out to every
registered surface) and `PromptCollector` (`collect(request) -> PromptResponse`
— one active collector answers `rc.prompt_*()`). An object may satisfy both.
Exceptions inside `handle_event` are swallowed with a warning — they never
interrupt job execution or starve peer surfaces. See
`contributor/architecture/interactivity-model.md`.

## 7. TUI SmartBar Data Flow (full-screen TUI)

```
User keystrokes → bar.py (SmartBar Input + BarReadiness FSM)
   │
   ▼
cli_arg_parser.py tokenizes — `tokenize_bar_text`, shlex-based, the one
inverse of what the emitters quote
   │
   ▼
`resolve_tui_command` walks the tokens as a *path* (`deploy web run`),
consuming any group's flags mid-path → (job_name, args, group_values)
   │
   ▼
job_execution.py turns `resolution.args` — the job's OWN tokens — into kwargs
   │
   ▼
run_job() launches execution as a thread worker (run_worker(..., thread=True))
   │
   ▼
preflight_summary.py shows resolved config when SmartBar is "green"
   │
   ▼
engine.execute() (same path as CLI/programmatic — see §2)
   │
   ▼
Results rendered into panels/job_browser.py, panels/config_table.py, dynamic_footer.py
```

`sync.py` and `config_diff.py` keep the SmartBar text and config panels consistent with pure-Python state (no Textual import), enabling unit testing without a running app.

**The flow above runs backwards too, and that direction is where the defects
live.** A panel edit rebuilds the bar: `sync.py`'s `build_command_line` is the
only emitter, and `emit(resolve(text)) == text` is the property that keeps the
two directions honest. Two things it needs from its caller — both were wrong
once (ADR-009 decision 1, and its amendment):

- the values must be **partitioned** on `FieldDef.group_path` first. A group's
  flag handed in as one of the job's is emitted after the job, where the walk
  reads it as the job's own — no error, no group value, wrong run.
- a value the user typed must carry `edit_origin`, or a reset silently does
  nothing.

`missing_args.py` is **not** in the live path despite the name: readiness and
"what is missing" are answered by `SmartBar.evaluate`. See `STATUS.md`
follow-up 13. See `contributor/architecture/tui-architecture.md` for the full keybinding map and panel ring structure — there is no separate argument-form modal; missing-argument handling stays inline in the SmartBar/pre-flight flow.

## 8. A Workflow Walk's Writes (the runtime store port)

A walk reads and writes only through the runtime store boot selected (`runtime_store.url`; the
document store when unset). It never reaches the legacy `ScopeStore` itself:

```
WorkflowOrchestrator → WorkflowRunner → WorkflowWalker → FrontierWalk(graph, scope_id, runtime_store=…)
  │  every command carries the generation the walk's claim returned
  ▼
claim ............ tx.workflows.claim(ClaimWorkflow)        → Claimed(generation) | Conflict
entry ............ tx.workflows.start(StartWalk)            → running; position kept on resume
node done ........ tx.workflows.record_branch + complete_step   (one unit: branch, record, position, status)
record only ...... tx.workflows.record_step(RecordStep)     → timed out on takeover, routed failure,
                                                               the body's value (EPILOGUE_STEP_KEY)
status only ...... tx.workflows.move(MoveScope)             → nested-gate block, END reached
gate ............. tx.workflows.suspend / tx.inputs.append / tx.inputs.consume
State in a step .. PortBackedState → tx.workflows.write_state(StateBatch)
walk log ......... WorkflowWalker._say → EventBus → WalkLogSubscriber
                   → tx.events.append(type, payload, scope_id=…, generation=…)
                   (the held generation fences the append; no routing state write)
lease ............ tx.workflows.renew(RenewLease) from LeaseHeartbeat: once at walk start, then
                   every 60 s from its thread, during steps too; a takeover → SUPERSEDED.
                   release(ReleaseLease) at the end
  │
  ▼
DocumentRuntimeStore (_primitives/document_store.py) → ScopeStore / RunStore / ScopeStateStore
SqliteRuntimeStore (plugin)                           → relational tables, one batch per unit
```

Reads come back through `WorkflowReader` (`workflow`, `step`, `steps`, `branch`, `branches`,
`state`) and `InputReader` (`for_gate`, `request`, `candidates_for`, `deposited_answer`). A
command under a generation that is no longer current lands nothing; the store refuses it. The
four non-walk `ScopeStore` sites (`executor._scope_store`, `_scope_for`,
`_close_scope`, and `capabilities/state.py`'s `ScopeBackedStateStore`) are allowlisted by
`tests/spec/test_the_walk_writes_only_through_the_port.py`.
