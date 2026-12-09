## Plan — typed prompt answers on the stdout surface and the stdin fallback

**Phase:** Plan. **Inputs:** `spec.md` and `contracts.md` as confirmed at `72055e28` (the
member's decisions D1 and D2 included), revised here where the architecture pass required it
(§7). **Base:** `origin/master` `ccdf2bf0` (unchanged since Specify). **Prerequisite source:**
`523ecace`. Nothing below authorizes Execute.

### 1. Alignment

- **Product reference:** re-checked at Plan on the same pinned edition; no section changed.
  Every behavior remains ALIGNED or IMPLEMENTATION-GAP (spec §Alignment). The wire-door
  authority rule (S6) closes a gap against the recorded headless rule ("even with incidental
  server TTY"). The full matrix stays in the private sidecar.
- **Constraints honored:**
  - reused `core-terminal-prompt-routing` decisions B1, B4–B6 and the answers Q1, Q2, Q3a–e;
  - the merged off-terminal refusal (redirected streams never answer);
  - ADR-001 (one active collector, by stack position);
  - pitfall 23 (cold/warm parity);
  - `contributor/guides/wiring-discipline.md` (every production path named and sabotaged);
  - constitution *Forbidden Patterns* (§10).
- **Claims absorbed:** the stdout collector defect, the machine-format routing gap, the
  invalid-default rule (D1) and the eligibility contract (D2).
- **Conflict found:** the spec said `RunRequest` is unchanged, but the per-run authority
  carrier needs one internal field. This is put to the member as **P-1** (§12), not resolved
  silently. No other conflict was found.

### 2. Retrieval record (architecture pass, step 2)

| Tool | Used for | Result |
|---|---|---|
| zvec-grep (index built this session, 15 506 entities) | prose prior art | ADR-001, interactivity-model prompt-door rule, ADR-033, `composition.md` §5.5, changelog "redirected streams" entry |
| serena `find_referencing_symbols` | real callers | `active_collector`: `app/core.collector`, `agent_step.CliPromptExecutor._collector`, `_app/boot` (gate strategy factory, both boot paths), 4 test modules. `StdinCollector`: `surface_routing`, 7 test modules (`is_available` monkeypatches). `FunctualizeApp.collector`: `tests/execution/test_surface_routing.py` only |
| `rg` | counts and negatives | `host.collector()` callers in `src`: 3 (`prompt.py:112`, `executor.py:2055`, `agent_step.py:299`); `stdout_live_session` production calls: 3; `ContextVar(` in `src`: 3 (none prompt-related); no wire-door guard in routing or adapters |
| graphify (`graphify explain active_collector`) | dependency direction | shape agrees with serena (boot → routing ← core, agent_step; routing → stdin fallback). `graph.json` is built at a commit not in this branch's history, so it is used for shape only |
| codemaps | repo's own account | `data-flow.md` (PROMPT gate → active collector), `modules.md` (`StdoutSurface` + `stdout_live_session` in public `ui`), `dependencies.md` (interactivity contract in `_types`) — no contradiction found |

**Skills consulted:** `python-design-patterns` (repo) and `design-patterns-refactoring`
(user-level Refactoring.Guru catalogue). Smell names below come from the latter.

### 3. BEFORE

```text
 layer          module (real path)                                    depends on →
 ───────────────────────────────────────────────────────────────────────────────────────
 public app/    app/adapters/lazy_command.py   (cold door) ─┐
 public app/    app/adapters/click_params.py   (warm door) ─┼─→ ui.stdout_live_session()   [stdout only]
 public _cli/   _cli/inline_tui.py             (handoff)   ─┘    then → _request_builder.build_request  (format resolved AFTER the surface opened: P5)
 public ui/     ui/stdout_surface.py  StdoutSurface._ask → console.input → raw str            (no _primitives)
 peer _engine/  _engine/capabilities/prompt.py   Prompt.ask → host.collector() → own InputNotAvailable text
 peer _engine/  _engine/surface_routing.py       active_collector(app) ── probes sys.stdin+sys.stdout (process-wide) ──→
 peer _engine/  _engine/capabilities/stdin_collector.py  StdinCollector (own per-intent table, print/input/getpass)
                                                 + module singleton _STDIN_COLLECTOR             ← forbidden pattern
 peer _engine/  _engine/executor.py  _resolve_prompt_capability() → host.collector()   (missing-config, sudo)
 peer _engine/  _engine/agent_step.py  CliPromptExecutor._collector → host.collector() / active_collector
 peer _gate/    _gate/prompt_strategy.py  collector_factory(app)   (registered by _app/boot.py)
 found. _types/ _types/run_request.py  SURFACE_POLICY {door → owns_stdin, records_batch_items}
 found. _types/ _types/interactivity.py  PromptRequest/Response/Intent, needs_terminal()
 plugin         plugins/.../functualize_inline/plugin.py  registered collector, print/input on stdout
```

Smells already present, by catalogue name:

- **Duplicate code / divergent change:** four meanings per intent (`StdoutSurface._ask`,
  `StdinCollector`, `Prompt.ask` no-owner, plugin fallback). A change to one intent's meaning
  must be made, and kept consistent, in each place.
- **Global data:** `_STDIN_COLLECTOR` module singleton (`stdin_collector.py:186`). It is also
  on the constitution's forbidden list.
- **Temporal coupling:** the warm door opens the surface before the request resolves its format
  (`click_params.py:568-590`).
- **Primitive obsession:** "who may answer" is recomputed from raw `isatty()` calls at each
  routing call, instead of being a value owned by the run.
- **Large class:** `JobExecutionEngine` (`executor.py:235`, ~2 700 lines). Pre-existing; this
  plan must not grow it materially (§10).

### 4. Candidate AFTERs (step 6 loop)

| Candidate | Carrier of the run's authority | Smells it introduces | Verdict |
|---|---|---|---|
| A. **`RunRequest` carries it** — one internal field, resolved once by the engine at the root door and inherited by `nested_request` like the other delivery inputs | the run's own request, already on `RunContext._parent_request`, `AgentStepContext.request` and the workflow runner | none new; one field on a value object | **selected** (pending P-1) |
| B. Engine-instance registry `run_id → authority`, inherited via `parent_run_id` | engine state | *temporal coupling* (lookup must follow record creation); fails closed for unrecordable runs (`run_id is None`), silently losing prompts in degraded mode; *feature envy* by every caller on the engine | rejected |
| C. Thread-local stack beside `_events/run_log` | module `threading.local` | *global data*; breaks on `invoke_parallel` workers without a second mechanism (B) | rejected |
| D. Recompute from `request.surface` alone | none | nested doors (`invoke`, `engine.*`) cannot see their root, so an HTTP job's `rc.invoke` child could read the server TTY | rejected (fails S6) |

Stream compatibility was iterated the same way. A per-intent or capability declaration
protocol was rejected as *speculative generality* (D2 forbids a negotiation framework). Name
checks were rejected because D2 forbids them. The selected mechanism is one optional
duck-typed attribute, `prompt_output`, the sibling of the existing `needs_terminal` (C7).

### 5. AFTER

```text
 layer          module                                            depends on →
 ───────────────────────────────────────────────────────────────────────────────────────────
 public app/    app/adapters/lazy_command.py   build_request ─→ request ─→ ui.stdout_live_session(stderr=machine(request))
 public app/    app/adapters/click_params.py   build_request ─→ request ─→ (same)          (F3: format resolved once)
 public _cli/   _cli/inline_tui.py             RunRequest(tui.shell) ─→ (same, normal format)
 public ui/     ui/stdout_surface.py   StdoutSurface ── prompt_output=its console file
                    collect: SingleFlight window → pause → PlainPrompter(out=console file) → resume, held output flushed
                    ──→ _primitives.plain_prompt, _primitives.prompt_answers                     (ui → _primitives: legal)
 peer _engine/  capabilities/prompt.py   Prompt.ask: prompt_answers.validate_request → host.collector(rc request)
                    no owner → prompt_answers.no_owner
 peer _engine/  surface_routing.py   active_collector(app, request): authority(request) + pair(request)
                    + needs_terminal + prompt_output fd check ──→ stdin fallback built per call
 peer _engine/  capabilities/stdin_collector.py   StdinCollector(stdin, out) → PlainPrompter; no singleton
 peer _engine/  executor.py / capabilities/shell.py / agent_step.py / workflow_* / gate_service.py
                    pass the run's request to host.collector(request)
 peer _gate/    _gate/_context.py (+run_request) → prompt_strategy.collector_factory(app, request)
 found. _primitives/  prompt_answers.py (carried + validate_request, secret reason)   → _types only
 found. _primitives/  plain_prompt.py   (carried + echo-first secret, Windows no-echo)   → prompt_answers, _types
 found. _types/  run_request.py   SurfacePolicy.prompt_authority {terminal|headless|inherit};
                    RunRequest.interaction: InteractionGrant(terminal, lineage) (internal, engine-resolved;
                    §13.2); resolve_interaction(); is_machine_format()
 public app/    app/core.py  push_surface(surface, *, lineage); collector(request); live_zone(request);
                    one app-owned terminal-input owner (SingleFlight instance)  (§13.2)
 plugin         functualize_inline: unchanged; has no prompt_output → excluded under machine formats only
```

Boundary check against the import-linter contracts in `pyproject.toml`:

- `_primitives` imports only `_types` (contract "Primitives import nothing internal").
- `_types` imports nothing internal ("Types import nothing internal").
- `ui` may import `_primitives`; `ui` is public, and the contract "internal never imports
  public" is not crossed because `_engine` does not import `ui`.
- `_gate` and `_engine` already depend on `_types`.
- No peer cross-import is added: `_gate` does not import `_engine`, and the request is a
  `_types` value.
- Run `uv run lint-imports` at the end of every wave.

### 6. Technical approach

Wave numbers in this section are the original draft's. `tasks.md` holds the recalculated
graph (§13), and §13.2 amends steps 3–5.

1. **Carried primitives (wave 0).** Copy the four files byte-for-byte from `523ecace`.
   Verify first that master still lacks them; if any has landed, carry only the missing ones
   and record it.
2. **Shared corrections (waves 1–2), each its own commit.**
   - `prompt_answers.validate_request(request)` (D1): `SELECT` or `MULTI_SELECT` defaults are
     checked against effective enabled values, raising `ValueError` (C4). It is called by
     `empty`, `timed_out` and `no_owner`, and by `PlainPrompter.ask` before writing anything.
   - `prompt_answers.SECRET_ECHO_UNAVAILABLE` reason.
   - `plain_prompt`: secret echo is established before the question is written (POSIX
     `termios`; Windows console no-echo read via `msvcrt`, as `getpass` does). If it cannot be
     established on a terminal, resolve through `no_owner(…, SECRET_ECHO_UNAVAILABLE)` without
     reading, and restore in `finally`.
   - The one carried fixture (P11) gains `choices=`.
3. **Authority carrier (wave 1), amended by §13.2.** `SurfacePolicy` gains
   `prompt_authority`:
   - `terminal`: `func.*`, `app.cli`, `app.execute`, `func.builtin`, `tui.*`;
   - `headless`: `mcp.*`, `http`, `lambda`, `event.job-submit`;
   - `inherit`: `invoke`, `invoke.parallel`, `engine.step`, `engine.dependency`,
     `app.parallel` (R2).

   The carrier is `RunRequest.interaction: InteractionGrant | None` (C10), not a bare
   authority literal. `resolve_interaction` intersects any supplied grant with the door policy
   and fails closed. `is_machine_format(fmt)` lives beside it.
4. **Routing (wave 2).** The signature becomes `active_collector(app, request)` and
   `EngineHost.collector(request)`; `request=None` means headless-only. All in-run callers pass
   the run's request:
   - `Prompt` via `rc._parent_request`;
   - `executor._resolve_prompt_capability(request)`, and `shell.py` via `ctx.context.request`;
   - `agent_step` via `ctx.request`;
   - the gate path via `GateContext.run_request`, threaded runner → walker → gate service →
     registry.

   Eligibility follows C7: headless collectors always; a terminal-dependent collector needs
   terminal authority and both streams of the run's pair to be TTYs; under machine formats it
   also needs `prompt_output`'s fd to equal `sys.stderr`'s. The fallback is
   `StdinCollector(stdin=sys.stdin, out=pair_output)`, built per call and exposing
   `prompt_output`.
5. **Stdout surface (wave 3).**
   - `stdout_live_session(..., *, stderr=False)` (C5); the surface exposes `prompt_output`.
   - `collect` is a `SingleFlight` window: a busy second prompt resolves through `no_owner`
     with `TERMINAL_BUSY`. While the window is held, `handle_event`/`write` append to a held
     list and construct updates set a dirty flag, both under one `threading.Lock`.
   - On exit (`finally`), in this order: echo restored (by the presenter), held lines flushed
     in order, one live refresh with the final state, slot released.
   - Presentation is `PlainPrompter(stdin, out=console.file)`.
6. **Doors (wave 4).** Cold and warm build the request first, then open the surface from
   `request.output_format`. The handoff opens it from its own request (normal format). No door
   reads `ctx.obj` itself (F3).
7. **Witnesses, sabotage, docs (waves 5–7).** See `tasks.md`. Concurrency evidence (owner
   item 2) uses `app.execute` on threads with different formats and doors, and
   `rc.invoke_parallel` children, asserting each run's collector, stream and authority.

### 7. Spec revisions made in this phase

- **S4/S1:** `MULTI_SELECT` absent / explicitly empty / non-empty defaults reconciled with B4.
  The empty answer is always `([], "user")`; the default is consumed only by timeout and no
  owner (owner item 3). AC-7 asserts every row.
- **S9/C9:** "no `RunRequest` change" narrowed to "no caller- or wire-visible input". The one
  internal field is decision **P-1**.
- **C7:** how each eligibility condition is established (owner item 7): the `prompt_output`
  attribute; intent support is the protocol's.

### 8. Contract and acceptance mapping (owner item 6)

The references resolve to the contracts' own definitions: C1–C9 in `contracts.md`. The carried
primitives' docstrings cite *another* feature's numbering ("spec B4–B6; contracts C6" mean
`core-terminal-prompt-routing`'s artifacts). Correction commit in T2.1 relabels them, so this
feature's C6 is not confused with that one.

| Contract | Tasks | Evidence |
|---|---|---|
| C1 prompt API (typed `ask`, D1 raise) | T2.1, T7.1 | AC-1, AC-3, AC-7 |
| C2 types unchanged | T12.1 | `git diff --stat ccdf2bf0 -- src/functualize/_types/interactivity.py` empty |
| C3 refusal text and exit 2 | T2.1, T3.1, T7.1 | AC-2, AC-8 |
| C4 invalid default `ValueError` | T2.1, T3.1, T4.2, T7.1 | AC-7, sabotage (6) |
| C5 `stdout_live_session(request=)` | T4.2, T8.1, T8.2, T9.1 | AC-4, AC-15(f), sabotage (2) |
| C6 stream contract, format resolved once | T1.2, T8.1, T8.2 | AC-4 (ambient, foreign-app, sequential, concurrent) |
| C7 eligibility | T5.1, T6.1, T7.1–T7.4 | AC-6, AC-14, sabotage (3), (8), (9) |
| C8 internal modules and boundaries | T0.1, T2.1, T3.1 | `lint-imports`, AC-12 |
| C9 not changed | all | T12.1 diff audit |
| C10 interaction grant | T1.2, T2.2, T5.2, T7.5 | AC-15(e)(h), sabotage (9), (11) |
| C11 run-bound stack + terminal owner | T2.3, T5.1, T7.6, T8.3, T9.1 | AC-9, AC-15, sabotage (10), (12) |

| AC | Earliest witness (implementation wave) | Consolidated |
|---|---|---|
| AC-1 typed answers PTY | T4.1/T4.2 units | T10.1 |
| AC-2 headless / redirect | T5.1 units | T10.2 |
| AC-3 low-level collectors | T4.1, T4.2 | T10.3 |
| AC-4 machine streams + sequential + concurrent | T5.1, T6.1 | T10.4 |
| AC-5 handoff | T8.2 | T10.5 |
| AC-6 / AC-14 eligibility + plugin | T5.1 (AC-14 c) | T10.6 |
| AC-7 invalid default | T2.1 | T10.3 |
| AC-8 secrets (POSIX + Windows) | T3.1 | T10.7, T11.3 |
| AC-9 presentation ownership | T4.2 | T10.8 |
| AC-10 sabotage (1)–(12) | — | T11.1 |
| AC-11 Textual floor/latest | — | T11.2 |
| AC-12 carried tests | T0.1, T1.1 | T12.1 |
| AC-13 governance | — | T12.1, T12.2 |
| AC-15 run-scoped ownership | T1.2, T5.1, T5.2, T6.1, T7.5 | T10.8 |

### 9. Integration sequence (owner item 8)

1. This branch carries the four `523ecace` files verbatim (T0.1), then the corrections as
   separate commits. Nothing from PR #159's host architecture (`terminal_host`, `PromptDock`,
   inline prompt session) is imported.
2. The feature PR is reviewed (independent family) and QA'd (separate), then merged by the
   member. On merge, the existing dependency wakeup moves the dependent issue forward. This
   plan adds no new dependency.
3. PR #159 rebases onto that verified base:
   - drops its copies of the four files;
   - re-points its `terminal_host` at `stdout_live_session(app, descriptor, request=…)` (C5) and
     at `active_collector(app, request)`, binding its own pushes to the request's lineage (C11);
   - deletes its own `active_collector` edit, since #159 removed the terminal gate and this
     feature replaces it with the authority contract;
   - reruns its full gates on the new head. No earlier verdict transfers.

   Expected textual conflicts: `surface_routing.py`, `stdout_surface.py`, `lazy_command.py`,
   `click_params.py`, `inline_tui.py`, `stdin_collector.py`.
4. Later host-routing work keeps the legacy plugin's retirement and the modal migration (S10).
   Its 0.6.0 gate inherits the F2 predicate asymmetry.

### 10. Risks and constitution check

- **Forbidden patterns:** the AFTER removes one (the `_STDIN_COLLECTOR` singleton) and adds
  none.
  - No ABC: `prompt_output` is duck-typed like `needs_terminal`.
  - No module-level mutable state: the hold buffer and lock are per surface instance, and
    `SingleFlight` is per instance.
  - No peer cross-import.
  - No CLI library in a kernel layer: Rich stays in `ui`.
  - No lasting compatibility shim: `collector()` takes the request. Between waves 5 and 7 a
    `request=None` branch keeps the not-yet-migrated callers working; it is marked
    `TRANSITIONAL(T7.3)` and deleted in wave 7, before any witness wave.
- **God-object growth:** `JobExecutionEngine` changes by a parameter and one resolution call.
  Gate (T5.2): `git diff --numstat` on `executor.py` adds at most 10 net lines across T5.2 and T6.2 (§11).
- **Risks.**
  - Gate plumbing (T6.4) touches eight workflow/gate/boot files mechanically (largest blast radius).
  - Windows no-echo cannot be exercised on Linux CI except through substitution; the Windows
    job runs it for real (T9.3).
  - Seven test modules reference `StdinCollector` (six monkeypatch `is_available`, serena) and two stub `app.collector`; they change meaning and
    are updated in the routing task's hit set.

### 11. Surviving smells

| Smell | Where | Why accepted | Maintainer review |
|---|---|---|---|
| **Duplicate code** (transitional) | the legacy inline plugin fallback and the `TextualApp` modal keep their own per-intent logic (S10) | removal belongs to MCH-288's 0.6.0 gate | no, decided (Q-4/D2) |
| **Large class** (pre-existing) | `JobExecutionEngine`, `executor.py` | not decomposed here; growth capped at **10 net lines** across T5.2 and T6.2 (grant resolution and the per-engine active-grant stack, §13.2) | no |
| **Divergent change** (accepted) | event fan-out stays app-wide while prompts, input and `Live` are lineage-scoped (S10, gap G-05) | events carry no run identity; adding it is operator-model/session work, and doing it here is the broad event refactor the review excludes | no, disclosed |

The earlier S-3 smell ("shared mutable collaborator": an app-wide pushed surface visible to
unrelated runs) is **removed** by §13.2: selection is lineage-scoped.

### 12. Decisions for the member

- **P-1:** approved (Option A, amended into the grant by §13.2).
- **S-3:** the review chose Option B; §13.2 shows it meets the authorized scope boundary.
- **M-1 (new, genuine): `MULTI_SELECT` empty answer with a declared default.** See §13.6. It
  blocks only T2.1's three multi-select empty-answer rows. Every other task proceeds.

### 13. Consolidated review amendments (review at `d8821e41`)

#### 13.1 Verdicts

| Finding | Verdict | Evidence and reasoning |
|---|---|---|
| P-1 requirements (trusted resolution, no caller elevation, no nested escalation, fail closed, wire/hash/serialization, eligibility vs ownership) | **accepted, all six met by C10/§13.2** | **Equality:** the grant is excluded with `compare=False`, like `capture` (`run_request.py:240`). **Hash:** the explicit tuple at `run_request.py:256-280` does not include it. **Serialization:** the run record writes named fields only (`executor.py:1081`). **Wire:** `request_from_envelope` builds from named keys only (`run_request.py:352`). **Nested copy:** `nested_request` uses `replace` (`run_request.py:395`), so the grant is copied. **Elevation:** intersection with the door policy. **Eligibility vs ownership:** two mechanisms, the grant and the terminal-input owner |
| S-3 run-scoped ownership | **accepted: Option B** (§13.2–13.3) | meets all five scope conditions; estimates in §13.3 |
| R1 full D2 enforcement | **partially accepted** | Intent support is already a **protocol guarantee**: `PromptCollector.collect(PromptRequest)` has no intent subset. Adding a declaration would be the negotiation framework D2 forbids, so no check is added (C7 table). The review's real catch is valid: `needs_terminal=False` must not exempt a *pushed* headless collector from lineage. C7 now says so, and AC-15(f) and sabotage (10) cover it |
| R2 `app.parallel` | **accepted, and widened** | `execute_parallel` builds items with no parent request (`_app/impl.py:1444-1500`), so as planned a headless job calling `app.execute_parallel` would mint terminal items. Fix: `app.parallel` → `inherit`, and the root doors `app.execute`/`app.execute_parallel` inherit the active grant when re-entered from inside a run on the same thread. **Independently found:** the same hole exists for `app.execute` re-entry, not only `app.parallel` |
| R3 `MULTI_SELECT` | **requires member decision (M-1)** | the member's table contradicts approved B4 and the carried test (exact clauses in §13.6). The Plan's earlier "every empty answer is `([], "user")`" matched B4 but silently departed from approved Specify `72055e28` S4. That departure is withdrawn and the conflict is returned (§13.6) |
| R4 presentation ownership | **accepted** | one owner (the app's terminal-input flight) replaces the surface's own `SingleFlight`, so there are no overlapping locks. Ordering and failure semantics are in spec S8. Witnesses use `threading.Event`/`Barrier`, not sleeps |
| R5 Windows | **accepted, with a simpler mechanism** | the review's premise (we would replace `getpass`) was the earlier plan's error. Keeping stdlib `getpass.getpass` on a Windows console reuses `msvcrt` no-echo and its Ctrl-C handling with no custom code, and refusing a non-console stdin first avoids `getpass`'s echoing `GetPassWarning` fallback. **Real console witness:** GitHub `windows-latest` runs steps without an interactive console, so `msvcrt.getwch` cannot be driven there. The arrangement is (i) a CI unit with `getpass` substituted, (ii) a ConPTY witness via `pywinpty` attempted in T9.3, and (iii) if ConPTY is not driveable in CI, a recorded manual QA witness on a Windows host, named as a QA obligation |
| R6 task graph | **accepted** | graph recalculated (`tasks.md`); witnesses moved into their implementation waves; T5.1 and T5.2 share an integrated gate (T5.3) |
| R7 integration | **accepted** | C5's signature change makes PR #159's rebase *smaller*: its `terminal_host` passes the request it already builds instead of a boolean. The grant and lineage become the keys the session work reuses (§13.3) |
| 10 / 10A F1RB | **done** | register G-01…G-12 (§13.5) in the funccloud F1RB home; standing requirement assessed (§13.5) |

#### 13.2 Option B as designed (surgical)

- **One carrier:** `RunRequest.interaction` (C10) replaces P-1's bare authority literal. That
  avoids two sources of authority.
- **Lineage** is an opaque token minted at root resolution and copied to nested runs. It is not
  the run id, so unrecorded runs are covered (AC-15h).
- **Re-entry:** `JobExecutionEngine` keeps a per-instance `threading.local` stack of active
  grants, pushed and popped in `run()` beside `push_run`. It is consulted only when a root door
  arrives with no grant on a thread already inside a run. `execute_parallel` reads it and
  passes a parent request carrying the grant to `WiredInvoke(parent_request=…)`, which already
  accepts one (`invoke.py:338`). This is instance state, not module state.
- **Bindings:** `push_surface(surface, *, lineage)` at the three push sites:
  - `stdout_live_session` uses `request.interaction`;
  - `TTY.run` uses `rc._parent_request.interaction`;
  - the panel live zone uses the TUI run's request.

  `active_collector(app, request)` and `active_live_zone(app, request)` filter pushed entries
  by lineage identity. `Live` resolves through `host.live_zone(request)`.
- **Physical terminal:** `FunctualizeApp` owns one `prompt_answers.SingleFlight`. The router
  wraps every terminal-dependent selection in an arbitrated collect: validate → `try_enter` or
  busy → `collect` → `leave` in `finally`. This covers legacy collectors too, at one place, and
  fresh fallback instances share it.
- **`_cli` doors** (`inline_tui`, `tui/job_execution`) resolve through the public
  `functualize.app.utils.with_interaction(request)` before pushing. They import no internals.
- **Not touched:** event fan-out, run log, host lifecycle, session, Click grammar, wire
  schemas.

#### 13.3 Comparison

| | A — minimal refusal | **B — run-scoped binding (selected)** | C — full sessions |
|---|---|---|---|
| Production changes beyond `d8821e41` | app owner + arbitrated collect (`surface_routing.py`, `app/core.py`) | A + grant/lineage (`run_request.py`), `push_surface`/`collector`/`live_zone` lineage (`protocols.py`, `core.py`, `surface_routing.py`), push sites (`stdout_surface.py`, `tty.py`, `live.py`, `_cli/tui/job_execution.py`, `_cli/inline_tui.py`), re-entry (`executor.py`, `_app/impl.py`), `app/utils.py` helper | session object owning job threads, event buffers, pending prompts, host attach/detach, run identity on events, host-switch protocol (ch-08 §5, ch-10 "Session versus host") |
| Reuses | `SingleFlight`, router | + `nested_request` delivery-input rule, `SURFACE_POLICY` totality, `WiredInvoke(parent_request)`, `push_run` placement | everything, and replaces the stack |
| New abstractions | none | `InteractionGrant` (frozen value), one optional `lineage` argument | session, host protocol, pending-prompt state, operator model |
| Added tasks (vs the `d8821e41` graph) | +3 | **+7** (T1.3, T5.3, T5.4, T5.5, T6.5, T6.6, T8.8) | +25–40 |
| Effort (impl / review+QA) | ~1 d / 0.5 d | **~2.5–3 d / ~1 d** | 2–3 weeks + |
| Leaves invariant gap | **yes**: run Y can answer through run X's pushed surface and bind Y's `Live` into X's zone (the member rejected this) | no (events excepted, disclosed) | no |
| Future work discarded | the owner survives; nothing discarded | none: the grant becomes the session's run binding, the lineage the session's run key, the owner the host's terminal ownership | n/a |
| 0.5.0 critical path | +~1.5 d | **+~3.5 d** | not 0.5.0 |

The ChatGPT estimates are roughly right for A and B. B lands at the low end (7 tasks, not
7–12) because no new registry is needed: lineage rides the existing delivery-input copy, and
the owner is an existing class. Option C is consistent with B and not in conflict: F1RB ch-10
"Session versus host" assigns the session ownership of pending prompts and the attached host,
and B's lineage, grant and owner are exactly the keys that session needs. B builds no
competing session.

#### 13.4 Mandatory invariant witnesses

AC-15 (a)–(h) map one to one onto the review's list: same-format, mixed-format, competing
fallbacks, headless/terminal, nested parallel, cleanup after cancel/exception, unrecorded run.
All use deterministic synchronization.

#### 13.5 F1RB gap discovery

The register lives beside the canonical reference, in the funccloud F1RB home, as
`docs/reference/functualize-1.0/gap-register.md` (funccloud PR #10, branch `docs/f1rb-gap-register`). It lists
G-01…G-12: classification, F1RB rev-12 locator, scenario, recommendation, conformance
obligation, whether member approval is needed, owner and status.

**Standing requirement:** the alignment workflow already requires a per-feature book-impact
record ("update book or record explicit no-impact rationale"). It does **not** require
proactive gap discovery or a durable register. The same PR proposes one canonical clause in
`alignment-workflow.md`, for the member to merge; the Alignment Hub already defers to that
file, so nothing is duplicated.

#### 13.6 M-1 — `MULTI_SELECT` empty answer with a declared default

- **Clauses.**
  - `core-terminal-prompt-routing` spec B4 table, row `MULTI_SELECT`: empty answer → `[]`.
    The carried `prompt_answers.empty` returns `PromptResponse(value=[], source="user")`
    without reading the default. The carried test pins `(MULTI_SELECT, ["eu"], ([], "user"))`.
  - This feature's approved Specify `72055e28` S4: "empty-answer, timeout and no-owner return
    `[]` with `source="default"` for the explicit empty default".
  - The member's review: the empty answer returns the declared default with `source="default"`.
- **Implication.** Under the member's rule, a user facing a non-empty default has no way to
  select *nothing* in the plain presentation, because Enter means "the default". B4 kept Enter
  as "none" for exactly that reason.
- **Options.**
  - (a) Keep B4. The Specify's `[]`-default sentence is corrected to `([], "user")`, and the
    default is used only on timeout and no owner.
  - (b) Adopt the member's rule as a B4 amendment for **all** presentations (shared table, so
    PR #159's widgets follow), and give the plain presentation an explicit "none" entry, such
    as typing `-` (provisional wording per shape §7). The carried test row changes in a
    separately identified commit.
- **Recommendation: (b).** It makes Enter mean "accept the default" for every intent, which is
  the rule SELECT, TEXT and confirms already follow, and the "none" entry keeps "nothing" a
  reachable answer. It touches an MCH-288 decision, so it needs the member's explicit approval.
