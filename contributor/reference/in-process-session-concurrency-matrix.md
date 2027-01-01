# In-process session and adapter concurrency test matrix

**Status:** research / proposed coverage, not an implementation contract.  
**Baseline:** `raicing-ai/functualize` `origin/master` at `d58500f76ba65ba169451e3cb4af3820e271e266` (#145), fetched 2026-11-29. Code citations below refer to that SHA.  
**Rechecked:** against `master` at `c66b0e38` (0.5.0, #168) on 2026-12-22 and updated for 0.6.0 (`#186` MCP worker threads); see [Status at 0.6.0](#status-at-060). Line numbers in the baseline table still refer to `d58500f7`.  
**Research record:** the full audit, raw probe output and reproducible probe scripts live off `master` on a research branch (`contributor/architecture/research/**` is never tracked on `master`, per AGENTS.md). This page is the durable half: the findings that tests and designs must cite, and the matrix itself.

## Purpose and boundary

The 0.6.0 session is an **in-process** long-lived `FunctualizeApp` plus an attachable host. CLI, inline TUI and full-screen TUI may hand off while a job continues. A request/job remains a separate run with a fresh `RunContext` and workflow scope; do not create a new app per request. A host switch must not change run identity, lease generation, store, or job thread.

This research distinguishes three kinds of concurrency:

1. **Concurrent independent runs through one app** (HTTP already does this with `asyncio.to_thread`).
2. **Two runs sharing a workflow scope or answering one parked gate** (a different and currently unsafe case).
3. **Concurrent adapter requests / process replication** (MCP, Lambda, CLI), where protocol scheduling and store guarantees matter independently of core run concurrency.

A green adapter test must not imply the core can safely route prompts/events across concurrent runs. The current app-wide surface stack and missing event/prompt run identity make that unsafe.

## Findings (measured vs code-read)

| Surface | Evidence at baseline | Conclusion |
|---|---|---|
| HTTP | `functualize-http/__init__.py:208-210` uses `await asyncio.to_thread(app.execute, request)`. Probe: 1s jobs, N=1/4/16, wall 1.153/1.183/2.494s; all responses correct. N=16 ran in two waves, bounded by Python's default executor. | Concurrent independent requests are supported; the default executor, not a stated adapter limit, bounds overlap. Tests should use start/barrier/finish markers and assert the declared bound, not a CPU-dependent fixed pool size. |
| MCP | `_server.py:189-203,268` has `async def run` call synchronous `_execute_job` → `app.execute`. In-process two-session probe: 1.5s jobs entered serially and event-loop ticker max gap was 1.519s. Real streamable-HTTP two-session probe also showed sequential server-side marks and a multi-second loop stall. | **Measured defect:** MCP blocks the event loop and serializes jobs/protocol work. Move synchronous execution off-loop (HTTP's thread bridge is the model), then test server-side overlap and liveness. **Fixed after 0.5.1:** every MCP tool that executes a job now uses `asyncio.to_thread`; `test_jobs_run_off_the_event_loop.py` covers liveness, and overlap is still untested. |
| Lambda | `functualize-lambda/__init__.py:194-200,225-237` directly calls `app.execute`; one app is reused by a warm adapter/container. Three sequential invocations produced distinct default scopes, no implicit state bleed, and three records; explicit same-scope resume read stored state. | Warm reuse is app-per-container, not app-per-invocation. AWS process replication is external platform behavior; do not claim this local probe measures AWS scheduling. Test adapter reuse, isolation, and store-backed resume separately. |
| Core `app.execute` | Eight independent 1s jobs overlapped on file and SQLite stores (1.249s / 1.466s; 8/8 success). | Independent-run concurrency works on this probe; this does not certify all plugins/capabilities or shared scopes. |
| Shared scope/state | Eight threads using one `workflow_scope_id` failed on both stores; duplicate scope construction can raise `ValueError` and `_ensure_scope` catches broadly, then runs scopeless. `rc.state` read-modify-write lost updates. | **Measured core defect:** serialize/idempotently create one scope per id; define atomicity or prohibit concurrent writes to one scope. Preserve error classification; don't silently continue without scope. A separate probe on 2026-12-22, at the 0.5.0 code, reproduced the lost update inside one run: two parallel children (`Invoke.parallel`) of one workflow, each adding 1 to the same `State` key 200 times, left 201 of 400. |
| Raced gate answers | File store: 5/5 races deployed once; loser returned `gate_already_answered`. SQLite: deployed once, but loser raised raw `IntegrityError` in 5/5. | Side effect did not duplicate in these probes, but SQLite's losing answer must become a typed refusal/outcome, not leak a driver exception. |
| Surface/collector | One run pushed a surface+collector; a second run's prompt was answered by the first run's collector, and the first surface observed both runs' events. | **Measured cross-run leak:** `_surface_stack`/collector are app-wide (`app/core.py:717-735`, `_engine/surface_routing.py:46-95`). Concurrent session runs are unsafe until routing becomes run-scoped. **Fixed in 0.5.0** by #166 (ADR 048): a pushed surface answers and hosts `Live` only for its own run's lineage. |
| Flow-viz | Interleaved two-run lifecycle/custom events into one `FlowVizConstruct`; second root replaced first and first run's custom event became a child of the second. | Plugin stores one tree per construct; it needs per-run state or an explicit single-run refusal. Also note lifecycle framework events are filtered in `runcontext.py:130-137` at this baseline. |
| CLI/TUI | Inline TUI refuses a second job while a worker runs (`_cli/tui/job_execution.py:549-551`). Two CLI processes on one file project ran distinct jobs concurrently and produced two records. | TUI's single-run limit is current UI policy; CLI concurrency is process-level. Preserve/refine the refusal until internal concurrency guarantees exist. |
| Discovery cache | Four cold CLI processes concurrently populated discovery cache; all returned the same four jobs and cache JSON parsed. Warm runs succeeded. | No corruption in this sample; this is a smoke result, not a proof for all filesystems. |
| SQLite selection probe | An earlier probe tried `.functualize.toml` and other spellings and concluded CLI configuration failed to select SQLite. That conclusion is **not supported**: those spellings do not exercise the `config.*` file chain used by boot. The existing `tests/plugins/test_substrate_offer.py` and `tests/spec/test_a_substrate_plugin_loads_through_its_entry_point.py` use `config.base.toml` and prove selection. | Withdraw P10 as a finding. Rerun only if a reproducible `func <job>` probe uses `config.base.toml`, installed plugin discovery, and isolated HOME/XDG roots. Do not file a store-selection defect based on the earlier probe. |

Probe scripts and raw outputs are kept with the research record. P10 was corrected after reading `src/functualize/_types/settings.py:41-57`, `tests/plugins/test_substrate_offer.py:125-155`, and `tests/spec/test_a_substrate_plugin_loads_through_its_entry_point.py:70-115`.

## Core mechanisms and required guarantees

| Mechanism | Current scope / evidence | Session risk and required coverage |
|---|---|---|
| Engine, scope registries | App-owned engine. Scope maps are app-wide and unlocked (`app/core.py:601-606`; `_engine/executor.py:1005-1021`). | Same scope id races; separate scopes can execute independently, subject to capability/plugin safety. Test identity and state invariants at 2/N threads. Never swallow failed scope construction and continue scopeless. |
| RunContext/capabilities | New per run (`runcontext.py:139-247`), but it points to shared app services. | Verify every capability on two simultaneous runs; trace, state, invoke, shell, vault, stdout, Live, TTY and stdin. Track identity on prompts/events. |
| Event bus, hook registry | Per-app, synchronous event bus; `StructuredEvent` has trace/span but no run/scope id (`_events/bus.py:37-60`). Subscription lists mutate without a lock. | Event interleaving cannot be attributed; late host attach has no replay. Add run identity and subscription lifecycle tests; either make subscription mutation safe or freeze during runs. |
| Prompts/surfaces/live zones | App-wide `_surface_stack` and active collector; prompt request has source job/step but no run id (`_types/interactivity.py:199-215`). | A host may answer another run's prompt; attach/detach order can reroute an in-flight prompt; a pending prompt is not yet persisted state. Run-scoped pending prompt and collector routing is prerequisite to concurrent jobs. |
| Lease/heartbeat/fencing | Lease is per scope; default 300s, renewal every 60s during a walk; heartbeat thread per walk (`_primitives/lease.py`, `_engine/lease_heartbeat.py`). Generation fences writes (`_engine/frontier.py:224-255`). | Host switch must not cancel or release a live lease. Competing CLI/process must surface `SUPERSEDED`, never retry as a new owner. Define hostless waiting-prompt behavior separately from mid-run host switch. |
| Outbox / in-doubt effects | ADR-034: synchronous drains, no dispatcher thread. ADR-035: explicit human resolution for in-doubt effects. | Preserve at-least-once/idempotency semantics. Pending prompt UX may never default, cancel or dismiss an in-doubt recovery choice. Audit run-close drain cadence before proposing changes. |
| Config, discovery, plugins, DI | Boot-frozen plugins/DI; `refresh()` is documented unsafe during a job and does not reboot plugins (`_app/impl.py:1286-1312`). Lazy wrappers pin first import (`_discovery/lazy_wrapper.py:236-257`). | Refresh only at a safe boundary with zero active runs, or refuse. Changes to plugin/DI/store require fresh process. Test cold/warm cache and edited jobs; don't promise hot reload of modules/config that is not implemented. |
| Process-global facilities | `AppState` is locked but process-global; `perf_timeline`, logging handlers, signal handlers, cwd/env reads have process-level effects. | Two apps in a process may overwrite `AppState`; logging sinks can cross runs; marks grow/interleave; signal installation is main-thread-only. Test second-app isolation, bounded history/metrics, handler restoration, and prohibit `chdir`. |
| Persistence/history | Store is selected once at boot (`_app/store_selection.py:74-114`); runtime-store port owns durable state. `documents:` advertises `multi_process=False`; SQLite serializes writes. | Session-owned data must use the selected store/history port, not private files. Distinguish lossy run-history behavior from fenced workflow truth. Exercise SQLite busy/retry and run retention during a long-lived process. |

## Matrix dimensions

Use pairwise/representative selection plus mandatory high-risk triples, not the full Cartesian product.

| Dimension | Values |
|---|---|
| Entry point/adapter | `app.execute`, func CLI, inline TUI, full-screen TUI, HTTP, Lambda handler, MCP stdio, MCP streamable HTTP/SSE, embedded library app |
| Host lifecycle | cold attach, warm attach, switch inline↔full-screen mid-run, detach while job runs, pending prompt at switch, abrupt host/process death |
| Concurrency | 1, 2 independent jobs, 2 runs same job, 2 sharing scope id, N=8, burst/load; one process vs two processes same project |
| Job/surface | plain, stateful, workflow+gate, invoke/nested/parallel, freshness-cached, outbox effect, failing/cancelled/long (>60s), PANEL/STDOUT/EXCLUSIVE |
| Capability/prompt | none; confirm/destructive confirm/select/multi-select/text/secret; answered/cancelled/EOF/timeout-default/InputNotAvailable; TTY, Live panel/stdout, vault |
| Store/runtime | `documents:` file, SQLite; D1/Turso when available; warm container vs process replication; retryable busy and gate-resume |
| Boot/reload | cold/warm discovery, refresh between runs, attempted refresh in-flight, job file edited after materialization; platform Linux/macOS/Windows |

### Required test cases

| Test | Setup and assertion | Sabotage that must fail |
|---|---|---|
| `test_ka7_http_concurrent_independent_runs` | Four HTTP requests synchronize at a barrier; assert four unique run records and overlapping server-side intervals. Separately run N=16 and assert the configured executor policy, not an assumed CPU count. | Replace `asyncio.to_thread` with direct `app.execute`; overlap/liveness fails. |
| `test_ka7_mcp_job_does_not_block_protocol_loop` | One long job + server-side event-loop ticker + `tools/list`/second session call. Assert ticker continues and second request is served while first job runs. | Restore synchronous `app.execute` inside async `run`; ticker gap and request liveness fail. |
| `test_ka7_mcp_two_sessions_overlap` | Independent MCP sessions, barrier-started calls; assert server-side job intervals overlap and both responses map to their own run IDs. | Serialize through one blocking loop or misattribute result; test fails. |
| `test_ka7_lambda_warm_invocation_isolation_and_resume` | One adapter/app, multiple invocations: new scope is isolated; explicit scope resume reads store-backed state; records accumulate. Also test cold-container behavior separately. | Cache RunContext/state on app or create app per invocation; identity/record assertions fail. |
| `test_same_scope_creation_is_idempotent_under_contention` | Barrier-start N runs with the same scope id. Assert one scope identity and no run proceeds without scope. | Remove registry lock/atomic get-or-create or swallow construction failure. |
| `test_same_scope_state_concurrency_contract` | Concurrent read-modify-write in a shared scope. Either assert atomic result if supported, or assert explicit typed refusal/serialized execution if unsupported; never accept silent lost update. | Remove serialization/atomic update or allow race. |
| `test_gate_two_answers_are_typed_on_each_store` | Park at a gate; race two answers on file and SQLite. One side effect only; winner succeeds; loser is typed `gate_already_answered`, never raw `IntegrityError`. | Remove unique/fence handling or leak driver exception. |
| `test_surface_collector_is_run_scoped` | Run A pushes collector/surface; run B prompts/emits. Assert B cannot be answered by A and no B event reaches A. | Key only by trace/source job or use app-wide top-of-stack. |
| `test_prompt_survives_inline_fullscreen_switch` | Pause at a pending prompt, detach one host, attach another, answer once; same job thread and run id continue. Include Live output and PANEL/STDOUT variants. | Route prompt to transient host object; prompt is lost, duplicated, or answered by old host. |
| `test_switch_refused_while_exclusive_tty_owned` | Run under `tty: TTY`; attempt switch. Refuse until ownership returns; job retains terminal. | Remove exclusive ownership guard. |
| `test_refresh_boundary` | Edit job/config; refresh between runs and verify documented invalidation. Attempt refresh during active/pending prompt and assert refusal/serialization. | Mutate registries or contexts mid-run; test catches mixed config or stale function. |
| `test_second_app_and_long_lived_session_isolation` | Two apps in one process, then 600 runs in a session. Assert project identity/config separation, bounded history/maps/perf marks, constant handler counts; panel tolerates eviction. | Reuse process-global state, omit cleanup/retention. |
| `test_parallel_children_carry_trace_and_run_identity` | `invoke_parallel` N=8; assert children retain trace and run identity, event log attribution is correct. | Omit context propagation or run id. |
| `test_outbox_and_indoubt_survive_host_change` | Commit an effect, switch hosts, drain following ADR-034 cadence; test repeated drain idempotency. For in-doubt step, require explicit human resolution across switch. | Add background dispatcher, auto-answer recovery gate, or duplicate side effect. |
| `test_plugin_state_per_run_or_declared_serial` | Flow-viz and each stateful plugin receive interleaved run events. Assert isolated roots or documented single-run refusal. | Reuse one mutable construct tree across runs. |
| `test_process_replication_same_store` | Two CLI/HTTP processes, same project; assert workflow fencing and per-store record semantics. Run on `documents:` and SQLite; document the former's multi-process limitation. | Remove lease generation fence or replace locked record update with blind write. |

Every test should include an explicit sabotage that turns it red, per `contributor/guides/wiring-discipline.md`; use stable identity/count/barrier assertions instead of timing alone.

## Composition with the existing adapter × store matrix

Keep one shared harness — the adapter × store matrix in the delivery plan; add axes rather than a second matrix. Add rows for inline host, full-screen host, in-process session with host switch, and session plus external CLI/process. Add scenarios for (g) concurrent independent runs, (h) host switch with prompt/Live active, (i) pending prompt answered by a different host/process, (j) refresh between runs, (k) session+CLI same project, and (l) session crash/reclaim with leases/fencing/in-doubt recovery. That matrix has six scenarios today (a–f); the research proposes extending the existing matrix with (g)–(l), not claiming those rows already exist. A new harness fixture should do `start(n) → barrier → collect` and preserve the explicit selected store.

Important: `FUNCTUALIZE_TEST_SUBSTRATE=sqlite` patches the document substrate; it is not the `sqlite:` runtime-store column. The SQLite leg must enable the actual workspace plugin and set `runtime_store.url = "sqlite:"` in a recognized config source. Core and plugin tests currently separate the installed-plugin leg (`tests/conftest.py`); the harness must prove which store was selected for each cell, not infer it from environment variables.

Adapter standard: extend K-A7 into subcriteria: (1) real concurrency, (2) declared bounds, (3) shared-state safety, (4) protocol liveness while a job runs, (5) cold start/import budget. K-A1 still tests real transport and every outcome family, including timeout/cancel/failure while another request remains in flight. Existing coverage includes store-level writer tests, lease fencing, single-run cancellation races, MCP workflow loop, TUI unit tests; none covers all the adapter-level concurrency cells above.

## Persistence alignment constraints

1. Store selection remains boot-time and adapter-neutral. No session-owned event/prompt/history file outside the selected runtime store/history port.
2. A host switch is not a workflow transition: do not cancel, release lease, change generation, or rewrite run tags. A competing process that supersedes a generation is a visible refusal, not a silent retry.
3. Preserve ADR-034 synchronous at-least-once outbox semantics and ADR-035 explicit in-doubt resolution. Audit actual drain-on-close paths before changing cadence; never add a resident dispatcher in this session scope.
4. Gates are durable workflow state; ordinary prompts are not yet durable. Decide whether prompts are host-local/session-local in 0.6.0 or require a new store port/migration before promising cross-process answers.
5. Refresh only at a safe between-runs boundary, and never move existing work onto new code: the maintainer has decided that a nonterminal workflow, including one parked at a durable Gate, is not upgraded to newer code. New code serves new runs; an old scope continues with its original code or is refused; plugin, DI, store, and boot environment changes require fresh process unless separately designed. Any config fingerprint/session stale indicator must align with clone-to-run project identity.
6. Retention differs: file rings trim on write; SQLite pruning is prepare-time today (verify implementation before asserting long-lived behavior). Set retention policy at a session boundary and ensure history readers tolerate eviction.
7. D1/Turso distributed resume, Cloudflare Workers, AgentFS/workspace persistence and identity/vault work remain independent roadmap work. The session must not become a boot requirement or prevent CLI-only cross-machine resume; Worker threading capability is an open question for the Workers adapter spike, not an assumed fact.
8. History `redact=auto` needs “on this machine” semantics; `StoreProfile.remote` means networked operations, not localness. Avoid introducing an unmeasured profile property without measured evidence (StoreProfile values are measured, not asserted).

## Sequencing recommendation and unresolved decisions

- Run-scoped event and prompt identity precedes concurrent session runs.
- The shared adapter × store harness gets concurrency and verified-store-selection cells before session claims adapter coverage.
- MCP off-loop execution landed in `#186` (`asyncio.to_thread` across `_server.py`, `_tools.py`, and `_workflow_tools.py`, alongside async-job refusal). Keep liveness tests green and add explicit overlap tests before certifying concurrent MCP job execution.
- The session and the full-screen host can develop together, but ship concurrent session execution only after the core scope/event/prompt tests pass. Until then, serialize one run per attached TUI session; HTTP's concurrency remains separately tested.
- External host integrations can then consume the stable operator contract; session work stays in-process and functualize does not depend on any specific external host.

Open decisions to record before implementation: (a) whether a session runs multiple jobs concurrently post-0.6.0 (deferred until shared-scope semantics are specified); (b) what a session does when every host detaches while a job is awaiting user input; (c) whether pending prompts are durable across processes or only across host switches; (d) retention and retry policy for long-lived app/store; (e) how to represent “local machine” for redaction; (f) how Workers renew leases if threads are unavailable; (g) how to classify SQLite's raced second gate answer.

## Status at 0.6.0

Originally rechecked against `master` at `c66b0e38` (0.5.0) on 2026-12-22; MCP row updated against `0.6.0` (`#186`, `c4242a40`) on 2027-01-01. Code was read, not re-probed, unless a row says so.

| Finding | At 0.6.0 |
|---|---|
| HTTP thread bridge | Unchanged: `asyncio.to_thread(self._app.execute, request)` in `functualize_http/__init__.py`. |
| MCP blocks the event loop | Fixed in `#186` (`c4242a40`): per-job tools (`_server.py`), `run_job` (`_tools.py`), and workflow/gate tools (`_workflow_tools.py`) run via `asyncio.to_thread(...)`, and async jobs/steps/hooks are refused explicitly. Liveness is covered by `test_jobs_run_off_the_event_loop.py`; explicit concurrent overlap remains untested. |
| Lambda warm reuse | Unchanged design; not re-probed. |
| Shared scope/state | Still open; lost update reproduced on 2026-12-22 (row above). `_ensure_scope` is now at `_engine/executor.py:1055`. |
| Raced gate answers | `gate_already_answered` is the typed outcome in `app/_workflow_answer.py` and `app/_workflow_resume.py`; the SQLite race was not re-probed. |
| Surface/collector cross-run leak | Fixed by #166 (ADR 048): surfaces are bound to the run's interaction lineage (`app/core.py` `push_surface`, `_engine/surface_routing.py`). The `test_surface_collector_is_run_scoped` row is now a regression guard, not a red test. |
| Event run identity | Still open: `StructuredEvent` carries trace and span ids, no run or scope id (`_events/bus.py`). |
| Flow-viz single tree | Not rechecked by probe; no flow-viz change since the baseline beyond #158's config fix. |
| Refresh during a run | Unchanged rule: refresh only between runs (`_app/impl.py:1336`), and existing work is never moved to new code (constraint 5). |

## Findings of 2026-12-22: parallel children and scope completion

Probes at the 0.5.0 code (default document store; SQLite not yet run) add two findings, and the owner has since decided both questions they raised. They sharpen the shared-scope rows above and the `test_parallel_children_carry_trace_and_run_identity` and `test_same_scope_state_concurrency_contract` cases.

1. **A child can write after its parent's scope has completed.** A parent called `Invoke.parallel` with a 0.5 s timeout on a child that slept 2 s. The parent saw `TIMEOUT`, its epilogue ran and the scope was recorded `completed`. The child then kept running: its `State.set` succeeded, its external effect ran, and the late value is in the completed scope's stored state. Whether the SQLite substrate's walk generation refuses that late write is untested.
2. **Parallel children share one scope's `State` without isolation.** Two parallel children each adding 1 to the same key 200 times left 201 of 400 (the shared-scope row above).
3. **Two invariants frame the fixes.** A run's admission (identity, parent, binding, authority, inputs) is fixed when it starts and can only narrow afterwards; and a run reads and writes only inside a scope that is still live, so a scope completes only after its running children have finished or been stopped. Effects stay behind the outbox boundary.

Owner decisions of 2026-12-23 settle both. A scope completes only after every child it started has stopped: a timed-out child gets a cancel request, and a write to a completed scope is refused. A parallel child reads the parent's `State` as of its start plus its own writes; its writes merge into the parent's `State` at the join, and the same key written by two children is a typed conflict. An explicitly shared scope gets version-checked writes, atomic or refused. No release is set for either. Until they are implemented, the matrix keeps both cases as required red tests (a write after completion is refused; a concurrent update is either atomic or refused), not as supported behaviour.

## Sources / existing tests

- Core tests: `tests/primitives/test_store_concurrency.py`; `tests/primitives/test_lease_fencing.py`; `tests/workflow/test_cancel_wins_the_race.py`; `tests/integration/test_mcp_workflow_loop_e2e.py`; `tests/execution/test_surface_routing.py`; `tests/execution/test_lazy_materialization.py`; `tests/core/test_app_persistent_consumer_api.py`; `tests/ui/test_textual_app.py`; `tests/_cli/test_display_refresh_thread_worker.py`; store-selection tests `tests/plugins/test_substrate_offer.py` and `tests/spec/test_a_substrate_plugin_loads_through_its_entry_point.py`.
- Adapter sources: `plugins/adapters/functualize-http/src/functualize_http/__init__.py`; `plugins/adapters/functualize-mcp/src/functualize_mcp/_server.py`; `plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py`; `plugins/adapters/functualize-flow-viz/src/functualize_flow_viz/plugin.py`.
