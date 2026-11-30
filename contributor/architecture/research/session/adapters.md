# Adapter / plugin concurrency: measured behaviour and a test matrix

Read at `d58500f76ba65ba169451e3cb4af3820e271e266` (origin/master, fetched
2026-11-29). Inputs read: Confluence 30376045 §7.8 (chapter 08), 30375988
(chapter 04, adapter × store), `functualize-plugin-test-standard.md` §4 K-A rows
(K-A1, K-A7). Every claim below is tagged **MEASURED** (with the probe that
produced it) or **INFERRED** (code read only). Probes are saved in
`session-research/probes/` and were run from a detached worktree with
`HOME`/`XDG_*` pointed at a scratch dir.

## 1. Probe results (MEASURED)

| # | Probe (command) | Setup | Result | Verdict |
|---|---|---|---|---|
| P1 | `probe_http.py N 1.0` × N∈{1,4,16} | one app, `HttpServerCore`, N concurrent POSTs to a 1 s job | wall 1.153 s / 1.183 s / 2.494 s; all bodies correct | HTTP is concurrent; N=16 ran in **two waves of 10** = `asyncio.to_thread`'s default pool (`min(32, cpu+4)`, 6 CPUs) |
| P2a | `probe_mcp_serial.py` | in-process FastMCP, **two** Client sessions, 1.5 s job | calls serialised (enter .21 → exit 1.71 → enter 1.74); server-loop ticker max gap **1.519 s** for a 20 ms tick | MCP blocks the event loop |
| P2b | `probe_mcp_http_two.py` | real streamable-HTTP transport, two sessions | 3.133 s; marks enter-a 2.13 → exit 3.63 → enter-b 3.66; loop ticker max gap **3.124 s** | same block over the wire |
| P2c | `probe_mcp_http.py` | one session, `tools/list` + a second tool 0.5 s into a job | 14 ms / 32 ms | **misleading** — answer was served before the slow call left the client (session lock). Server-side marks are the only valid measurement |
| P3 | `probe_lambda.py` | one process, one app, 3 handler invocations | inv1 scope `write_state-3c94eeb0`; inv2 new scope `read_state-380c41a3`, `k=null`; inv3 same scope, `k="v1"`; 3 run records; `adapter._app is app` | no leakage across warm invocations; state lives in the store, not the process. Boot 1.38 s warm-cache, 13.6 s in one cold run |
| P4 | `probe_app_concurrent2.py jobs 8 file\|sqlite` | 8 threads, one app, 1 s job | file 1.249 s, sqlite 1.466 s, 8/8 success | `app.execute` itself is concurrent on both stores |
| P4b | `probe_app_concurrent2.py state 8 file\|sqlite` | 8 threads, **one shared `workflow_scope_id`**, `rc.state` read-modify-write | file: counter values `[1,2,2,3]`, 4 runs `Failure`; sqlite: `[1]`, 7 runs `Failure`. Exception: `ValueError: Workflow scope 'shared-scope' already exists` at `_app/impl.py:673-674`, swallowed by `executor.py:982-985`, run proceeds scopeless → `StateUnavailableError` | **red**: shared-scope concurrency both loses updates and fails runs |
| P4c | `probe_gate_race.py file\|sqlite` ×5 each | park a workflow at a gate, two threads `resume_scope` with the same input | file 5/5: one `success`, one `gate_already_answered`, `deploy` ran **once**; sqlite 5/5: `deploy` once, loser raised **`IntegrityError('UNIQUE constraint failed: input_decisions.request_id')`** | side effect correct on both; sqlite error is uncaught/undocumented |
| P5 | `probe_surface_stack.py` | run A pushes a Surface+Collector for 2 s; run B prompts and emits 0.5 s in | B's prompt answered `answered-by-A` (`source="user"`); A's recorder saw events from **both** threads | `_surface_stack` is app-wide: prompts and events cross runs |
| P6 | `probe_discovery.py 4` | 4 `func` processes, cache deleted, then warm | cold 6.017 s wall (~5.9 s each), all report the same 4 jobs; `cache.json` valid JSON, 4 entries; warm 4.4 s each, all correct | no corruption or partial cache under a cold stampede; warm saves ~1.5 s |
| P7 | `probe_two_process.py --store=file slow 1` | two `func` processes, same project | rc 0/0, wall 3.736 s (jobs overlapped), 2 run records, no lock warnings | two processes on the file store are safe for distinct runs |
| P8 | `probe_flowviz.py` | one `FlowVizConstruct`, interleaved events of two runs | rendered root is `beta`; `alpha`'s tree discarded; `alpha.step.done` shown **as a child of beta** | flow-viz cannot represent two runs |
| P9 | `probe_tasks_concurrent.py` | job declaring `tasks: Tasks`, 2 concurrent runs | both `INVALID`: *"No provider is registered for …Tasks without a qualifier"* | blocked by MCH-299; refusal happens pre-run, so there is no concurrency behaviour to test |
| P10 | CLI with `[runtime_store] url="sqlite:"` in `.functualize.toml`, `.functualize/functualize.toml`, `pyproject.toml` (`[tool.functualize]` dotted and table) | `func slow` | all four wrote `runs.json`; no `state.db` | **store selection by config file did not take effect**; only an explicit `DefaultSource` (the sqlite plugin's own test pattern) selected `SqliteRuntimeStore` |

## 2. What the code says, now confirmed

1. **HTTP** (`functualize_http/__init__.py:208-210`): `await asyncio.to_thread(self._app.execute, request)`. Concurrency is bounded by the *default* executor, not by the adapter: at N=16 a 1 s job took 2.49 s (P1). Any K-A7 "N concurrent" assertion must therefore state the cap it expects, or it will be flaky on a different CPU count. Status mapping is one table (`http_status_for_status`), so concurrency adds no new outcome family.
2. **MCP** (`_server.py:189-203`, `:268`): `async def run` calls `_execute_job` → `app.execute` **synchronously on the event loop**. P2a/P2b show a 1.5 s job stalls all protocol traffic for 1.5 s and every second call waits. This is the anti-pattern chapter 08 §7.8 names; it is now reproduced, not inferred.
3. **Lambda** (`functualize_lambda/__init__.py:194-200,225-237`): one `app.execute` per invocation, one app per container. Warm reuse leaks nothing (P3) because every invocation mints a scope and `rc.state` is scope-backed; the only cross-invocation carrier is the store, which is why chapter 04's `lambda × file/sqlite` resume cells are red on a cold container and green on a warm one.
4. **`app.execute` concurrency** is real (P4) but **shared-scope concurrency is not safe** (P4b). Root cause: `app/core.py:597-606` does `_scope_registry.get()` then `create_workflow_scope()`, which raises `Workflow scope … already exists` (`_app/impl.py:673-674`) when another thread inserts first; `executor._ensure_scope` (`executor.py:980-986`) swallows every exception and returns the request *without* a scope. The run then fails on first `rc.state` use. Even when both runs get a scope, `rc.state.get`+`set` is not atomic, so updates are lost (final counter 1–3 of 8).
5. **Gate answers** are the one shared-scope path that is nearly safe: an already-answered gate is refused by name on the file store (P4c). On SQLite the same race surfaces as a raw `IntegrityError` from `input_decisions.request_id`, which no adapter maps to an outcome family — an MCP/HTTP caller would get a 500/`isError` with a DB message.
6. **`_surface_stack`** (`app/core.py:717-735`, `_engine/surface_routing.py:46-95`) is an app-wide list and `active_collector` takes its top. P5 shows a collector pushed by run A answering run B's prompt, and events from both runs reaching A's surface. `StructuredEvent` carries `trace_id`/`span_id` but no run id (`_events/bus.py:37-60`), so a host cannot filter. This is exactly chapter 08 §7.8's warning, measured.
7. **flow-viz** keeps one `_root`/`_node_stack` per construct (`plugin.py:130-145`) and *restarts* the tree on any depth-0 start (`:225-245`). Two runs therefore overwrite each other and custom events land on the wrong node (P8). It is a `LiveConstruct`, not a `Surface`, so `needs_terminal` fan-out does not protect it.
8. **CLI/TUI**: the inline TUI refuses a second job — `run_job` logs *"ignored trigger — a job worker is already running"* (`_cli/tui/job_execution.py:549-551`), so TUI concurrency is a single-run door by design. The CLI has one run per process; its concurrency axis is *processes*, and P6/P7 show that is safe for distinct runs.
9. **Store selection**: chapter 04's columns assume `[runtime_store] url` picks the backend. Measured (P10), no config-file spelling reached boot through the CLI, while an explicit `DefaultSource` did. Until that is fixed, every `× sqlite` cell has to be driven by the sqlite plugin's own construction (as its tests do), or the cell silently tests the file store — the worst kind of green.

## 3. Dimensions and the selection

| Dimension | Values | Why it is a dimension |
|---|---|---|
| Adapter | `app.execute`, `func` CLI, inline TUI, http, lambda handler, mcp stdio, mcp http/sse | different bridging (none / thread / blocking / process) |
| Concurrency | 1, 2, N=8, burst 32 | 2 is the pair that races; N exposes executor caps; burst exposes the 10-s lock degrade |
| Job kind | plain, `rc.state`, workflow+gate, `invoke`/parallel, freshness-cached, effecting/outbox, long (>60 s lease renewal), failing, cancelled | each one writes/reads a different store and takes a different lock |
| Store | file, sqlite (+D1/Turso later) | the column of chapter 04 |
| Topology | 1 process, 2 processes same project | the only concurrency Lambda/CLI actually get |
| Boot | cold (no discovery cache), warm | P6 shows the cold stampede is a distinct code path |

Full product = 7×4×9×2×2×2 ≈ 2 000 cells; nobody runs that. **Pairwise** (every
value of every dimension paired with every other at least once) is ~22 cases with
the defaults `store=file, topology=1 process, boot=warm`; adding `× sqlite` and
`2 processes` for the four adapters that can have them gives ~34. Two triples are
promoted because pairwise misses them and they are the actual failures found
today: `(shared-scope, stateful, 2 threads)` and `(gate, two answers, sqlite)`.

### Must-run cells (the ones that were red or are load-bearing)

| Cell | Adapter | Kind | Store | Expectation today |
|---|---|---|---|---|
| C1 | http | plain ×16 | file | green, two waves (assert the cap) |
| C2 | http | long (>60 s) | sqlite | green; lease renewed by the one thread |
| C3 | mcp (either transport) | plain ×2 | file | **red**: serialised, loop blocked |
| C4 | mcp | plain + `tools/list` during run | file | **red**: `tools/list` waits (must measure server-side) |
| C5 | lambda | stateful ×3 invocations | file | green in one warm container; red across containers |
| C6 | app.execute | stateful, one scope ×8 threads | file & sqlite | **red** (P4b) |
| C7 | app.execute | workflow gate, two answers | file & sqlite | green side effect; sqlite raises `IntegrityError` |
| C8 | TUI | second run while first runs | file | green refusal (single-run door) |
| C9 | CLI ×2 processes | plain, same project | file & sqlite | green (P7); no lost run records |
| C10 | http | failing + cancelled | sqlite | green; terminal records + lease release |
| C11 | mcp | gate-blocked then resume over the wire | sqlite | green; `scope_id` survives |
| C12 | any | effecting/outbox step, 2 runs | file | green; at-least-once, no double delivery |

## 4. The tests (name, setup, assertion, sabotage)

Each test is a K-A7 sub-row. Naming: `test_ka7_<adapter>_<kind>_<store>.py`.

1. **`test_ka7_http_concurrent_sleep_is_parallel`** — one app, `HttpServerCore`, 4 POSTs to `sleepy(1.0)`, own client `ThreadPoolExecutor`. Assert wall < 2.5 s and 4 distinct run records. *Sabotage*: replace `to_thread` with a direct call → 4 s, red.
2. **`test_ka7_http_executor_cap_is_declared`** — 16 POSTs; assert `ceil(16/pool)` waves and that all 16 succeed. *Sabotage*: raise the pool to 32 → the wave assertion fails, forcing the number into the test's contract.
3. **`test_ka7_mcp_call_does_not_block_loop`** — start a 1.5 s job on one Client, run an `asyncio` ticker **in the server process**, assert max tick gap < 0.2 s. *Sabotage*: leave `run` as `async def` + sync `app.execute` → 1.5 s gap (P2a). A client-latency version of this test must not be used (P2c).
4. **`test_ka7_mcp_second_session_concurrent`** — two Clients, two calls; assert overlap from server-side marks. Red today; turns green the day `_execute_job` goes through `asyncio.to_thread`.
5. **`test_ka7_lambda_warm_invocations_share_nothing`** — one adapter, invoke `write_state`, `read_state`, `read_state(scope_id)`. Assert `k is None`, then `k == "v1"`, and 3 run records (P3). *Sabotage*: cache `rc.state` on the app → the second assert fails.
6. **`test_ka7_shared_scope_state_is_atomic`** — 8 threads, one `workflow_scope_id`, atomic `+=1`. Assert final `n == 8` **and** zero `StateUnavailableError`. Red today (P4b); it is the regression test for the `scope_for` race and the read-modify-write.
7. **`test_ka7_gate_two_answers_one_step`** — park, two threads `resume_scope`. Assert `deploy` ran once and both replies are dicts with either `success` or `gate_already_answered` (no exception) — the sqlite `IntegrityError` is the sabotage-proof failure.
8. **`test_ka7_surface_stack_does_not_cross_runs`** — run A pushes a collector, run B prompts. Assert B's answer's `source` is `default`, not `user`, and A's recorder holds zero of B's events. Red today (P5); it is the gate for run-scoped routing (MCH-311).
9. **`test_ka7_discovery_cold_stampede`** — delete `cache.json`, boot 4 processes, assert every job list equals the manifest and `cache.json` parses fuzz-free (P6). *Sabotage*: write the cache before verifying the entries → a truncated file must fail the parse.
10. **`test_ka7_two_processes_merge_run_records`** — two `func` processes, 1 s job, assert 2 records and no "could not take lock" line (P7). *Sabotage*: replace locked read-modify-write with a plain write → one record lost.
11. **`test_ka7_flowviz_two_runs`** — build a construct, feed interleaved events, assert two roots or a documented "single run only" refusal (P8). *Sabotage*: return the same `_root` for both → cross-run child.
12. **`test_ka7_store_selection_is_honoured`** — project file with `[runtime_store] url="sqlite:"` through the CLI; assert `state.db` exists and `runs.json` does not. Red today (P10); without it every `× sqlite` cell can be a false green.

Sabotage rule for the whole set: a concurrency test must fail when the bridge is
removed, not when a timer is shortened. Every assertion above is a **count or an
identity** (records, deploy runs, tick gaps, collector provenance), never a
duration threshold alone.

## 5. How it slots into the standard and the harness

- **K-A1** (real transport, every outcome family) is untouched by concurrency but
  supplies the vocabulary the new cells reuse: `timeout`, `cancelled`, `failure`
  must be exercised **while another run is in flight**, which today none of them
  is — no adapter test file contains `threading`, `asyncio.gather` or
  `concurrent` (`git grep` over `plugins/adapters/*/tests` returns nothing).
- **K-A7** currently reads "load tests (N concurrent calls), large payloads,
  slow-client behaviour; Lambda import-time budget". Split it so a green run
  means something: **K-A7.1** concurrency is real (C1, C6); **K-A7.2** concurrency
  is bounded and the bound is declared (C1 cap, C3 serialisation, C5 one event
  per container); **K-A7.3** shared-state safety (C6, C7, C8); **K-A7.4**
  protocol liveness under a running job (C4, C11); **K-A7.5** cold-start and
  stampede (C9, import budget). C3/C4 are *red today* and must be recorded as a
  red K-A7.4 row against `functualize-mcp` (MCH-287), not skipped.
- **Chapter 04 harness (MCH-297)**: add `(g) two concurrent runs` to the six
  scenarios in §3, and a `concurrency` fixture that gives each cell `start(n) →
  barrier → collect`. The harness already parameterises adapter × store; the
  concurrency cells are that same fixture with `n=2` and `n=8`. The lambda row
  keeps its own process-replication note; the sqlite column needs §2.9's fix
  first or every cell is silently the file store.
- **Existing coverage** (cite in the PR): `tests/primitives/test_store_concurrency.py`
  (8 threads + subprocesses merging records — covers C9's store half),
  `tests/core/test_state.py:61-99` (thread-safe `AppState`, not `rc.state`),
  `tests/pipeline/test_builtin_parallel.py` (parallel CLI output/interleaving),
  `tests/primitives/test_lease_fencing.py` (generation claim, not renewal under
  load), `tests/workflow/test_cancel_wins_the_race.py` (cancel vs step, single
  run), `tests/integration/test_mcp_workflow_loop_e2e.py` (gate loop, strictly
  sequential). None covers an adapter under concurrency; C1–C12 are new files.

## 6. Open items

- **Blocked**: `Tasks` injection (probe P9, MCH-299) — every run is `INVALID`
  before executing, so no concurrency cell can be written for the tasks provider
  until injection lands.
- **Not present**: no `decision-jev` plugin in `plugins/` at this SHA, so the
  gate-strategy cell is hermetic-only (`Gate` + `InlineStrategy`), and the matrix
  records it as "not installed" rather than green.
- **Not probed**: D1/Turso (no shim in the worktree), Workers adapter (MCH-147),
  outbox double-delivery under two runs (needs an effecting receiver; code says
  drain is synchronous at boot and after each answer, ADR-034 — **INFERRED**).
- **The two defects found** (shared-scope `StateUnavailableError` + lost updates;
  sqlite `IntegrityError` on a raced answer) are worth their own issues against
  `functualize` core and `functualize-substrate-sqlite`; both have probes that
  fail deterministically at N=8 and 2 respectively.
