# Session research & concurrency audit — 0.6.0

**Baseline:** `raicing-ai/functualize` `origin/master` at `d58500f76ba65ba169451e3cb4af3820e271e266` (#145), fetched 2026-11-29. Code citations use that ref. This is research, not an implementation or approved concurrency contract.

**Plan of record:** [Functualize 1.0 delivery plan](https://raicing-ai.atlassian.net/wiki/spaces/SD/pages/30441490), especially chapters [04 — adapter × store](https://raicing-ai.atlassian.net/wiki/spaces/SD/pages/30375988) and [08 — 0.6.0 hosts/session](https://raicing-ai.atlassian.net/wiki/spaces/SD/pages/30376045). **Research record:** [chapter 09 — Session concurrency research](https://raicing-ai.atlassian.net/wiki/spaces/SD/pages/30441626). **Tracker:** [MCH-316](https://multica.app/issues/MCH-316), under 0.6.0 tracker [MCH-308](https://multica.app/issues/MCH-308); relevant children MCH-287 (MCP), MCH-297 (shared store harness), MCH-311 (operator contract), MCH-312 (session), MCH-313 (full-screen host), MCH-315 (TUI cleanup), MCH-304 (history). Jira: [FUN-16](https://raicing-ai.atlassian.net/browse/FUN-16), [FUN-22](https://raicing-ai.atlassian.net/browse/FUN-22). Full internals, measured adapter probes, and runtime-store alignment are included in this report and in the research branch.


## Files in this research record

| Path | What |
|---|---|
| `README.md` | this synthesis (session concurrency, 2026-11-29) |
| `core-internals-audit.md` | 23 core mechanisms a long-lived session touches: scope (process/app/run/thread), thread-safety evidence, what breaks under concurrent runs / host switch / refresh / long life; internal test matrix |
| `adapters.md` | measured adapter probes (HTTP, MCP, Lambda, app.execute, gate race, surface stack, flow-viz, discovery stampede, two processes) and the adapter concurrency matrix (K-A7 split, C1–C12) |
| `alignment.md` | alignment with the runtime-store roadmap: 11 invariants, FUN-22/Workers/AgentFS/identity, composition with the adapter × store matrix, rules R1–R10, sequencing, open questions |
| `probes/` | the reproducible probe scripts behind `adapters.md` |
| `frontend/` | **in progress** — optional Rust `func` front-end vs Python `func`: boundary design, prior art, invocation-cost measurements (see `frontend/README.md`) |

Corrections recorded after publication: probe P10 (SQLite not selected by config) is withdrawn — it used config spellings that do not exercise the supported path; existing tests select SQLite through `config.base.toml`. `alignment.md` carries the corrected wording.

## Executive result

The adapter model is **one long-lived app per process/container, one independent run context/scope per request**—not one app/session per request. HTTP demonstrably overlaps independent requests on worker threads. Lambda reuses its app in warm invocations; AWS process scaling is separate platform behavior. MCP currently runs synchronous `app.execute` inside an async tool handler: concurrent calls serialize and block that event loop. That behavior was reproduced in-process and over real streamable HTTP.

Core independent runs overlapped in a probe on both the document and SQLite stores. This does **not** mean a session can safely enable concurrent interactive runs. Two measured blockers are serious: two same-scope runs race scope creation/state, and the app-wide surface/collector lets one run answer another run's prompt and receive its events. SQLite's raced second gate answer also escapes as a raw `IntegrityError`. Flow-viz has one mutable tree per construct and loses/intermixes runs.

**Recommendation:** keep the session in-process and host-switchable, but serialize interactive jobs per session initially. Do not advertise multi-job session concurrency until run/scope identity, event and prompt routing, scope-creation semantics, plugin state isolation, and multi-store tests are fixed. MCP's event-loop defect can be fixed independently. Preserve the store/lease/outbox contracts and extend MCH-297's one adapter × store harness rather than creating a parallel matrix.

## Measured probes (all in detached scratch worktree)

| Probe | Observed | Status |
|---|---|---|
| HTTP N=1/4/16, each job sleeps 1s | Wall 1.153/1.183/2.494s; all correct. N=16 arrived in two waves due to the default executor. | MEASURED; `probes/probe_http.py` |
| MCP, two independent FastMCP sessions, 1.5s job | Calls entered sequentially (0.21s, 1.74s); a server-loop 20ms ticker stalled 1.519s. | MEASURED; `probes/probe_mcp_serial.py` |
| MCP streamable HTTP, two sessions | Sequential server marks and ~3s total for two 1.5s calls; loop ticker stalled for seconds. | MEASURED; `probes/probe_mcp_http_two.py` |
| Lambda warm handler, three invocations | Same adapter app; default scopes distinct; no implicit state bleed; explicit same-scope resume read state from the store; 3 records. | MEASURED locally; does not emulate AWS scaling |
| `app.execute`, 8 independent jobs | File 1.249s; SQLite 1.466s; 8/8 succeeded. | MEASURED |
| 8 runs with same workflow scope id and `rc.state` read-modify-write | Both stores had scope-creation failures and state loss; file had 4 failed runs, SQLite 7; missing-scope exception was swallowed and state access failed. | MEASURED, `probe_app_concurrent2.py` |
| Two simultaneous answers to one parked gate, repeated 5× | File: one deployment and typed `gate_already_answered`. SQLite: one deployment, but losing caller raised raw unique-key `IntegrityError` every trial. | MEASURED, `probe_gate_race.py` |
| One run pushes surface+collector while another prompts/emits | Second run's prompt was answered by first run's collector; events from both ran into first surface. | MEASURED, `probe_surface_stack.py` |
| Flow-viz with interleaved two-run events | One root overwrote the other; first run's event appeared under second run. | MEASURED, `probe_flowviz.py` |
| Four concurrent cold discovery CLI processes | All listed same jobs; cache parsed as valid JSON. Two-process distinct-job run on file store produced two records. | MEASURED sample, not filesystem proof |
| SQLite selection claim from earlier probe | It tried config spellings not sufficient to establish the supported project config path. Existing tests explicitly select SQLite via `config.base.toml` (`tests/plugins/test_substrate_offer.py`, `tests/spec/test_a_substrate_plugin_loads_through_its_entry_point.py`). | Withdraw P10 as a defect; rerun with correct path before drawing a conclusion. |

Exact probe scripts/raw outputs live under `contributor/architecture/research/session/probes/` on the research branch. The worktree was detached at the baseline SHA; dependencies installed successfully (`uv sync --all-packages --all-extras`, exit 0).

## Core scope and failure map

- **Per app:** `JobExecutionEngine`, event bus/hook registry, plugin instances, dependency injection, settings chain, discovery registry, `_scope_registry`, `_surface_stack`, active prompt collector/live zone. Most are constructed/frozen at boot. Several mutable registries have no run-level partitioning or locking.
- **Per run:** `RunContext` and capabilities, run record, lease claim/generation, workflow scope identity (but shared scope registry is app-wide), freshness decisions. A run can continue through host switching only if its executing thread and process remain alive.
- **Per process:** `AppState` (locked but shared across apps), logging configuration/handlers, `perf_timeline`, signals, cwd, environment, cached `StdinCollector`, lazy job function first-import pins. Multiple app objects or very long uptime expose process cross-talk/staleness.
- **Thread/context:** tracing uses ContextVar; run log uses `threading.local`. Parallel child trace propagation and several plugin logger interactions need testing.

Specific high-risk seams and citations:

1. `app/core.py:601-606` does get-then-create scope registry; `_app/impl.py:673-674` refuses duplicate IDs. `_engine/executor.py:980-986` broadly catches scope construction failure and can continue without a scope. Define one atomic/idempotent scope per ID; never silently run scopeless.
2. `app/core.py:717-735` and `_engine/surface_routing.py:46-95` hold surfaces/collectors at app scope. `PromptRequest` (`_types/interactivity.py:199-215`) and `StructuredEvent` (`_events/bus.py:37-60`) lack run/scope identity. Put identity on event and prompt envelopes; key pending prompts and routing by run.
3. Event bus subscriber lists are per app, synchronous and not guarded against concurrent subscription changes (`_events/bus.py`). No replay buffer exists for a host attaching after event emission; define buffer bounds and attach cursor semantics.
4. `refresh()` documents it is not safe during a run and does not reboot plugins (`_app/impl.py:1286-1312`). Lazy wrappers pin the first imported function (`_discovery/lazy_wrapper.py:236-257`). Refresh only between runs until a stronger lifecycle exists; plugin, DI, store, and environment changes require a new process unless separately designed.
5. The lease is scope-level; default 300s, heartbeat renews every 60s during a walk (`_primitives/lease.py`, `_engine/lease_heartbeat.py`). Generation fencing is authoritative (`_engine/frontier.py:224-255`). Switching host is not cancelling/releasing the lease. A live session with no attached host while a prompt is pending remains an open policy question.
6. Outbox delivery remains ADR-034's synchronous, at-least-once model; no daemon/dispatcher thread. Verify actual run-close drain behavior before changing cadence. ADR-035 in-doubt effects always require explicit human resolution; no default, timeout or generic prompt cancellation may dismiss recovery.
7. Store selection is once at boot (`_app/store_selection.py:74-114`); no adapter-specific store. All session records (pending prompt if persisted, event buffer if durable, history) follow substrate/history ports (DP-5/MCH-304). `documents:` run history may be lossy across processes; keep it distinct from generation-fenced workflow truth. SQLite busy/retry and retention need long-lived-session tests.
8. `RUNS_LIMIT=500`, `EVENTS_PER_RUN_LIMIT=200`; SQLite retention is described as prepare-time. Verify actual call sites before asserting a long-running app skips pruning. History readers must tolerate eviction.
9. `StoreProfile.remote` means network operations, not “not on this machine”; DP-8 redaction's locality predicate is unresolved. Do not invent a measured profile field.
10. Process cwd/env are boot-/call-time mixed. Do not `chdir` inside a shared session. Define the project/config fingerprint and stale indicator with FUN-29; settings and store selection are boot boundaries.

## Test dimensions and representative cells

Do not run the full Cartesian product. Use pairwise/representative selections plus mandatory triples where a known race requires them.

| Dimension | Values to cover |
|---|---|
| Door | `app.execute`, CLI, inline TUI, full-screen TUI, HTTP, Lambda, MCP stdio, MCP HTTP/SSE, embedded app |
| Host lifecycle | cold/warm attach; inline↔full-screen mid-run; detach while running; pending prompt; abrupt process death |
| Concurrency/topology | 1, 2 different jobs, 2 same job, shared scope ID, N=8, burst; 1 process vs 2 processes same project |
| Job kind | plain, `rc.state`, workflow/gate, invoke/nested/parallel, freshness, effect/outbox, long >60s, failing, cancelled |
| Surface/capabilities | PANEL/STDOUT/EXCLUSIVE; TTY/Live; no prompt, confirm/text/secret/select; answer/cancel/EOF/timeout default |
| Store/boot | documents/file, SQLite; D1/Turso when available; warm container vs process replication; cold/warm cache; between-run refresh vs in-flight refresh |
| Plugin | stateless, stateful LiveConstruct (flow-viz), task injection (blocked on MCH-299), gate policy |

Mandatory tests, each with setup, assertions and sabotage:

| Test | Assertions | Sabotage |
|---|---|---|
| HTTP `K-A7` independent concurrency | Barrier-start 4 requests; unique run IDs, overlapping server-side intervals; declare executor limit. Run N=16 separately. | Replace `asyncio.to_thread` with direct call; overlap fails. |
| MCP loop liveness + overlap | Long job while server-side ticker, `tools/list`, second session call proceed; server marks overlap after thread bridge fix. | Call `app.execute` synchronously in async handler. |
| Lambda warm isolation/resume | Same app across invocations, fresh default scope, explicit scope resume reads store state, records accumulate. AWS scaling separately marked platform test. | Cache `RunContext/state` on app or re-create app each invocation. |
| Same-scope creation and state policy | N threads barrier on one scope ID; exactly one scope identity, no scopeless runs. Then assert either atomic read-modify-write or explicit serialization/refusal. | Remove get-or-create lock/serialization or swallow missing scope. |
| Gate two-answer race | File + SQLite: deploy once; winner success, loser typed already-answered; never raw DB exception. | Remove typed conflict mapping / uniqueness handling. |
| Surface/prompt run isolation | Run A pushes collector; B prompts and emits; B cannot be answered by A and A sees no B events. | Use app-wide top-of-stack or key only by job/trace. |
| Host switch with pending prompt and Live | Pause prompt, detach inline, attach full-screen, answer once; same run identity/thread/lease continues; include PANEL and STDOUT. | Retain prompt only on old host object or duplicate answer. |
| EXCLUSIVE switch refusal | Job owns terminal via TTY; attempted switch is refused until ownership yields. | Remove ownership check. |
| Refresh boundary | Edit job/config; refresh between runs follows documented behavior; attempt during active run/prompt is refused or serialized. | Mutate engine/config while run is in flight. |
| Process isolation/long session | Two app instances, 600 runs; project config separation, bounded maps/metrics/handlers; history panel tolerates eviction. | Reuse process-global app state or omit cleanup/retention. |
| Parallel context propagation | `invoke_parallel` N=8 retains trace/run identity and event attribution. | Drop context propagation. |
| Outbox/in-doubt switch | Repeated drains obey idempotency; host switch does not duplicate effects; in-doubt requires explicit human resolution. | Add dispatcher thread/auto-answer/dismiss recovery. |
| Flow-viz plugin | Interleave 2 runs; separate trees or declared refusal. | Reuse one root/node stack. |
| Same-store processes | Two CLI/HTTP processes; assert workflow fencing and per-store record semantics on each supported store. `documents:` limitations explicit. | Remove generation fencing or locked record update. |

Use sabotage evidence per `contributor/guides/wiring-discipline.md`: tests should fail from removing the bridge/identity/ownership guard, not only from timing threshold changes. Existing partial coverage: store-level writer tests, lease fencing, cancellation race, sequential MCP workflow loop, surface-routing units, lazy materialization/refresh-between-runs, single-host Textual. These do not cover all adapter concurrency cells.

## Adapter standard and shared harness

Keep one test matrix and harness owned by MCH-297 / chapter 04. Extend the existing adapter×store table with rows for inline host, full-screen host, in-process session with host switch, and session+external CLI. Add scenarios (g) concurrent runs, (h) switch with prompt/Live, (i) prompt answered by a different host/process, (j) refresh between runs, (k) session+CLI same project, (l) session death/reclaim and in-doubt behavior. A common concurrency fixture should perform `start(n) → barrier → collect` and report selected store identity.

Important: `FUNCTUALIZE_TEST_SUBSTRATE=sqlite` substitutes a document substrate; it is not the `sqlite:` runtime-store column. The SQLite leg must prove actual plugin discovery and the selected runtime store (config path verified in existing tests above). The research proposes adding (g)–(l); these are not claimed to exist already in chapter 04.

Split plugin-standard K-A7 into measurable subcriteria: real concurrency; declared bounds; shared-state safety; protocol liveness during a job; cold start/import budget. K-A1 still exercises every outcome family under actual transport, including failures/cancellation while another request remains active. Existing tests cover pieces (store-level writers, lease fencing, single-run cancellation, MCP workflow loop, surface routing, TUI); they do not cover all adapter-level concurrency cells.

## Runtime-store / roadmap alignment

- **FUN-22, D1/Turso, cross-machine resume:** session memory must not become necessary workflow truth. Gates are durable; ordinary prompts are not yet durable. Cross-machine resume remains CLI/store work until a prompt port/migration is specified. Network latency and retryable busy errors must not run/block the UI thread or appear as a failed run.
- **Workers / MCH-147:** session remains an optional host-side layer, not a boot requirement. Thread availability in the target Python Worker runtime is open; verify MCH-147 P2 before changing heartbeat assumptions.
- **FUN-23 / AgentFS:** keep `cwd` read-only identity; no `chdir`. Workspace files that a resumed run needs cannot be hidden in session-local memory.
- **FUN-28/29:** secret refresh and clone-to-run identity/fingerprint need a defined refresh/stale-session boundary.
- **DP-3/5/8, MCH-304:** single selected store, session records follow it; history redaction locality must be defined; history remains a port, not a second local file writer.
- **ADR-033/034/035/040:** fencing remains authoritative, synchronous at-least-once outbox remains (no resident dispatcher), in-doubt resolution remains explicit, run tags are fixed per run and do not change at host switch.
- **Retention:** verify policy on both stores; a months-long process must not quietly diverge from the existing limits/pruning model.

## Sequencing and decisions to track

1. MCH-287 MCP event-loop offloading is independently actionable and should receive a real-transport K-A7 regression.
2. MCH-311 operator contract/run identity precedes concurrent interactive session runs.
3. MCH-297 shared harness and explicit SQLite selection precede claiming cross-adapter/store coverage.
4. MCH-312 session and MCH-313 full-screen host can be developed together (DP-16), but session concurrency stays one-at-a-time until scope/event/prompt/plugin guarantees pass.
5. MCH-314 mod consumes the stable operator contract; it lives in `integrations/herdr-app/`, without functualize depending on herdr.
6. Do not block FUN-22: cross-machine resume remains durable-store/CLI unless prompts become durable by a separately approved port/schema change.

Unresolved: (a) multi-job session concurrency in 0.6.0; recommendation defer until guarantees land; (b) hostless session while a job awaits input; (c) pending prompt durability scope; (d) retention boundary/retry policy; (e) “on this machine” for redaction; (f) Worker heartbeat if threads unavailable; (g) typed SQLite duplicate gate answer. These need decisions or ADRs before implementation assumes an answer.
