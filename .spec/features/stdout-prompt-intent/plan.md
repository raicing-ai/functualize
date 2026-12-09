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

### 5. AFTER (accepted design; supersedes every earlier drawing)

```text
 layer          module                                   depends on →
 ─────────────────────────────────────────────────────────────────────────────────────────────
 public app/    app/adapters/_request_builder.py   build_request: format + resolve_interaction ─→ RunRequest(interaction)
 public app/    app/adapters/lazy_command.py (cold) ┐
 public app/    app/adapters/click_params.py (warm) ┴─→ request ─→ ui.stdout_live_session(app, desc, request=) ─→ engine.run(request)
 public app/    app/utils.py   with_interaction(request)   (public reach for _cli doors)
 public _cli/   _cli/inline_tui.py, _cli/tui/job_execution.py ─→ app.utils.with_interaction ─→ push bound to lineage
 public ui/     ui/stdout_surface.py   StdoutSurface(prompt_output = console file); window: pause → PlainPrompter → restore
                    → flush held output → final refresh   ─→ _primitives.plain_prompt, _primitives.prompt_answers
 public app/    app/core.py   push_surface(surface, *, lineage); collector(request); live_zone(request);
                    _terminal_owner = TerminalOwner(SingleFlight + device flock)
 peer _engine/  surface_routing.py   active_collector(app, request) / active_live_zone(app, request):
                    lineage filter on pushed entries → C7 eligibility → arbitrated collect (validate → owner → collect → release)
                    → StdinCollector(sys.stdin, pair_out) built per call
 peer _engine/  executor.py   run(): resolve_interaction(request, ambient=current_interaction());
                    with interaction_scope(grant): … (ContextVar set/reset; §13.7)
 peer _engine/  capabilities/{prompt,shell,tty,live}.py, agent_step.py, workflow_runner/walker, gate_service, effect_recovery
                    ─→ pass the run's request / lineage
 peer _gate/    _context.py(run_request) → prompt_strategy.collector_factory(app, request)
 peer _app/     _app/impl.py execute_parallel ─→ WiredInvoke(parent_request=batch or inherited grant)
 found. _primitives/  prompt_answers.py (carried; + validate_request, SECRET_ECHO_UNAVAILABLE, M-1 empty row)
 found. _primitives/  plain_prompt.py   (carried; + validate first, echo-first secret, Windows getpass guard, `-` select-none)
 found. _primitives/  terminal_owner.py (new: SingleFlight + POSIX tty flock; stdlib only)
 found. _types/  run_request.py   SurfacePolicy.prompt_authority; InteractionGrant; RunRequest.interaction;
                    resolve_interaction(); is_machine_format(); interaction_scope()/current_interaction()
                    (ContextVar, the discovery_report.py pattern)
 plugin         functualize_inline: unchanged; no prompt_output ⇒ excluded under machine formats only
```

Boundary check against the import-linter contracts in `pyproject.toml`:

- `_primitives` imports only `_types` and stdlib (`fcntl` is stdlib).
- `_types` imports nothing internal.
- `ui` and `app` may import `_primitives` and `_types`.
- `_cli` reaches the grant only through `functualize.app.utils`.
- No peer cross-import is added.
- Run `uv run lint-imports` at every wave end.

### 6. Technical approach (wave numbers are `tasks.md`'s)

1. **Carry (wave 0).** The four `523ecace` files byte-for-byte, after checking they have not
   landed.
2. **Grant (wave 1, T1.2).** `SurfacePolicy.prompt_authority`:
   - `terminal`: `func.*`, `app.cli`, `app.execute`, `func.builtin`, `tui.*`;
   - `headless`: `mcp.*`, `http`, `lambda`, `event.job-submit`;
   - `inherit`: `invoke`, `invoke.parallel`, `engine.step`, `engine.dependency`,
     `app.parallel`.

   `InteractionGrant(terminal, lineage)` lives on `RunRequest.interaction` with
   `compare=False`; it is not hashed, not serialized and never parsed from a wire payload.
   `resolve_interaction` intersects with the door policy and fails closed. Carried fixture
   correction (T1.1).
3. **Shared answers and host protocol (wave 2).**
   - `validate_request` (D1), called by `empty`, `timed_out`, `no_owner` and the presenter.
   - The M-1 `MULTI_SELECT` empty row, in its own commit after the verbatim carry.
   - `SECRET_ECHO_UNAVAILABLE`.
   - The public `with_interaction`.
   - `push_surface(…, lineage)`, `collector(request)`, `live_zone(request)`.
   - `TerminalOwner`: the app's `SingleFlight` plus a POSIX device `flock` on a fresh open of
     `os.ttyname(stdin)`, non-blocking. Busy when held; refused when it cannot be taken.
4. **Presenter (wave 3).**
   - Validate before writing anything.
   - POSIX secret: echo off before the question, restored in `finally`.
   - Windows secret: `getpass.getpass` only when `sys.stdin is sys.__stdin__` and it is a
     console, with `GetPassWarning` escalated; otherwise refused without a read.
   - `MULTI_SELECT` select-none `-`.
5. **Collectors (wave 4).**
   - `StdinCollector(stdin, out)` on the presenter: no singleton, no per-intent handlers.
   - `StdoutSurface`: `stdout_live_session(app, descriptor=None, *, request)` (C5). No own
     lock: the router arbitrates. Hold buffer and window flag under one output lock. Order:
     validate → present → echo restored → drain held → final refresh → release (spec S8).
6. **Router and engine (wave 5), with the integrated gate (wave 6).**
   - Router: lineage filter, the C7 eligibility table, and arbitrated collection for
     terminal-dependent selections.
   - Engine: resolves the grant once in `run()` (explicit request, else the ambient grant by
     intersection for root doors); runs the body inside `interaction_scope(grant)`.
7. **Callers (wave 7).**
   - `Prompt`, missing-config/sudo, agent steps and prompt gates pass the request.
   - `execute_parallel` passes the batch or inherited grant.
   - `TTY.run` and `Live` bind to the lineage.
8. **Doors (wave 8), then removing the transitional `None` paths (wave 9).**
9. **Consolidated witnesses (wave 10), sabotage, compatibility, Windows evidence, docs (wave
   11), checkpoint and hand-off (waves 12–13).**

### 7. Spec revisions made in Plan and the consolidated reviews

- **S4/S1/C12:** `MULTI_SELECT` per **M-1 (b)**. Enter takes the declared default (`default`)
  or `[]` (`user`); the select-none action gives `[]` (`user`); explicit choices are `user`.
  This amends B4 for every presentation.
- **S6/C10/C11:** one carrier, the interaction grant. Lineage-scoped selection. A two-layer
  terminal owner (S3-A). Same-engine re-entry inherits; cross-app re-entry is not eligible
  (S3-C).
- **S10:** the machine-stdout purity argument and the explicit restriction (S3-B).
- **S5:** the Windows `getpass` guard (`sys.stdin is sys.__stdin__`, console, escalated
  warning).
- **S9/C9:** "no `RunRequest` change" now reads "no caller- or wire-visible input".
- **C7:** each eligibility dimension mapped to its enforcement or protocol guarantee.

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
   - **adopts the M-1 B4 amendment in its presentations:** its widgets, panel dock and modal
     each provide an explicit select-none action for `MULTI_SELECT`, with their own
     affordance (the `-` spelling is the plain presentation's only). Enter with a declared
     default returns it with `"default"`. Its B4 table in
     `core-terminal-prompt-routing/spec.md` and the matching contract rows are amended to S4
     here (MCH-288 ledger note posted);
   - reruns its full gates on the exact new head. No earlier verdict transfers.

   Expected textual conflicts: `surface_routing.py`, `stdout_surface.py`, `lazy_command.py`,
   `click_params.py`, `inline_tui.py`, `stdin_collector.py`.
4. Later host-routing work keeps the legacy plugin's retirement and the modal migration (S10).
   Its 0.6.0 gate inherits the F2 predicate asymmetry.

### 10. Risks and constitution check

- **Forbidden patterns:** the AFTER removes one (the `_STDIN_COLLECTOR` singleton) and adds
  none.
  - No ABC: `prompt_output` is duck-typed like `needs_terminal`.
  - No module-level mutable state: the hold buffer and lock are per surface instance;
    `SingleFlight` is per app; the device lock lives in the OS on the terminal, not in Python;
    the ambient grant is a context-scoped `ContextVar`, set and reset by token. That is the
    existing `_types/discovery_report.py` and `_events/tracing.py` pattern: no process-wide
    value, and no stack to drift.
  - No peer cross-import.
  - No CLI library in a kernel layer: Rich stays in `ui`.
  - No lasting compatibility shim: between waves 2 and 9, `request=None`/`lineage=None` paths
    keep not-yet-migrated callers working. They are marked `TRANSITIONAL(T9.1)` and deleted in
    wave 9, before the consolidated witness wave.
- **God-object growth:** `JobExecutionEngine` changes by a parameter and one resolution call.
  Gate (T5.2): `git diff --numstat` on `executor.py` adds at most 6 net lines across T5.2 and
  T7.2 (§11, §13.7).
- **Risks.**
  - Gate plumbing (T7.4) touches eight workflow/gate/boot files mechanically (largest blast
    radius).
  - Windows: GitHub runners have no interactive console. T11.3 attempts a ConPTY witness;
    failing that, QA records a manual Windows-host witness.
  - The device `flock` also serializes prompts across *processes* sharing one terminal (for
    example two background `func` jobs): the second becomes busy instead of interleaving
    reads. That is a safe behavior change, documented in T11.4.
  - Seven test modules reference `StdinCollector` (six monkeypatch `is_available`, serena) and two stub `app.collector`; they change meaning and
    are updated in the routing task's hit set.

### 11. Surviving smells

| Smell | Where | Why accepted | Maintainer review |
|---|---|---|---|
| **Duplicate code** (transitional) | the legacy inline plugin fallback and the `TextualApp` modal keep their own per-intent logic (S10) | removal belongs to MCH-288's 0.6.0 gate | no, decided (Q-4/D2) |
| **Large class** (pre-existing) | `JobExecutionEngine`, `executor.py` | not decomposed here; growth capped at **6 net lines** across T5.2 and T7.2 (grant resolution and one `with interaction_scope(...)`, §13.7) | no |
| **Divergent change** (accepted) | event fan-out stays app-wide while prompts, input and `Live` are lineage-scoped (S10, gap G-05) | events carry no run identity; adding it is operator-model/session work, and doing it here is the broad event refactor the review excludes | no, disclosed |
| **Duplicate code** (forced by layering; found in review, declared at finalization) | the stack/lineage alignment is written twice: `_app/impl.py` (`_surface_lineages`, `pushed_surfaces`) and `_engine/surface_routing.py` (`_pushed`) | `_engine` may not import `_app` (import-linter "Peer layers are independent"); each copy names the other in its docstring, and each is witnessed (sabotage (10), `test_an_unbound_push_answers_no_run`) | no, declared (ADR-048) |

The earlier S-3 smell ("shared mutable collaborator": an app-wide pushed surface visible to
unrelated runs) is **removed** by §13.2: selection is lineage-scoped.

### 12. Decision ledger

| ID | Decision | Where recorded |
|---|---|---|
| D1 | invalid choice default → `ValueError` at the shared boundary | spec S4, C4 |
| D2 | generic eligibility contract; machine stdout isolation unconditional | spec S6, C7 |
| P-1 | internal request carrier: approved, folded into the interaction grant | C10 |
| S-3 | Option B, run-scoped binding: approved, with clarifications S3-A/B/C | spec S6/S10, C11, AC-15 (i)–(k) |
| M-1 | Option b: Enter takes a declared default; explicit select-none; B4 amended for every presentation; the `-` spelling is plain-presentation only | spec S1/S2/S4, C12, §9 |
| G-01…G-12 | approved or consolidated per the member (F1RB register, PR #10) | §13.5 |
| G-13 | not decided; scenarios returned to the member | issue thread |

No open decision blocks Execute.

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
| R5 Windows | **accepted, with a simpler mechanism** | the review's premise (we would replace `getpass`) was the earlier plan's error. Keeping stdlib `getpass.getpass` on a Windows console reuses `msvcrt` no-echo and its Ctrl-C handling with no custom code, and refusing a non-console stdin first avoids `getpass`'s echoing `GetPassWarning` fallback. **Real console witness:** GitHub `windows-latest` runs steps without an interactive console, so `msvcrt.getwch` cannot be driven there. The arrangement is (i) a CI unit with `getpass` substituted, (ii) a ConPTY witness via `pywinpty` attempted in T11.3, and (iii) if ConPTY is not driveable in CI, a recorded manual QA witness on a Windows host, named as a QA obligation |
| R6 task graph | **accepted** | graph recalculated (`tasks.md`); witnesses moved into their implementation waves; T5.1 and T5.2 share an integrated gate (T5.3) |
| R7 integration | **accepted** | C5's signature change makes PR #159's rebase *smaller*: its `terminal_host` passes the request it already builds instead of a boolean. The grant and lineage become the keys the session work reuses (§13.3) |
| 10 / 10A F1RB | **done** | register G-01…G-12 (§13.5) in the funccloud F1RB home; standing requirement assessed (§13.5) |

#### 13.2 Option B as designed (surgical)

- **One carrier:** `RunRequest.interaction` (C10) replaces P-1's bare authority literal. That
  avoids two sources of authority.
- **Lineage** is an opaque token minted at root resolution and copied to nested runs. It is not
  the run id, so unrecorded runs are covered (AC-15h).
- **Re-entry (revised in §13.7):** `engine.run` executes the body inside
  `interaction_scope(grant)`, a `ContextVar` set and reset by token. A root door that arrives
  with no grant intersects its door policy with `current_interaction()`. `execute_parallel`
  reads it and passes an explicit `parent_request` to `WiredInvoke(parent_request=…)`
  (`invoke.py:338`). The explicit request stays authoritative; ambient context only lowers.
- **Bindings:** `push_surface(surface, *, lineage)` at the three push sites:
  - `stdout_live_session` uses `request.interaction`;
  - `TTY.run` uses `rc._parent_request.interaction`;
  - the panel live zone uses the TUI run's request.

  `active_collector(app, request)` and `active_live_zone(app, request)` filter pushed entries
  by lineage identity. `Live` resolves through `host.live_zone(request)`.
- **Physical terminal (S3-A):** `TerminalOwner` = the app's `prompt_answers.SingleFlight` plus,
  on POSIX, a non-blocking `flock` on a fresh open of the terminal device for the window
  (verified exclusive across independent opens). The router wraps every terminal-dependent
  selection: validate → owner or busy → `collect` → release in `finally`. That covers legacy
  collectors and fresh fallbacks in one place.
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
| Added tasks (vs the `d8821e41` graph) | +3 | **+7** (T2.2, T2.3, T6.1, T7.5, T7.6, T8.3, T10.8) | +25–40 |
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

#### 13.6 M-1 — `MULTI_SELECT` empty answer with a declared default (**resolved: b**, member 2026-12-09)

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

#### 13.7 Scoped lifecycle: context managers, `ExitStack`, `ContextVar` (review of 2026-12-09)

**Verdict: mostly reuse.**
- **Changes:** one simplification (`ContextVar` replaces the per-engine thread-local stack and
  the cross-app detector).
- **Expressed as context managers:** three new scopes that the tasks already create (terminal
  owner, echo suppression, presentation window).
- **Rejected:** `ExitStack`.

| Concern | Existing pattern reused (evidence) | Decision |
|---|---|---|
| Grant scope establishment and restoration | `ContextVar` set/reset by token inside a `@contextmanager`: `_types/discovery_report.py:158-167`; token objects in `_events/tracing.py:110,150,160` | `interaction_scope(grant)` and `current_interaction()` in `_types/run_request.py`, the same shape. It replaces the per-engine `threading.local` stack and the `run_log` cross-app detector: one mechanism instead of two |
| Nested lineage | explicit `nested_request` delivery-input copy (`run_request.py:362-395`) | **no context manager.** Authority travels on the request; ambient context is consulted only by root doors, by intersection |
| Surface binding and unbinding | `stdout_live_session` `@contextmanager` push/pop in `finally` (`ui/stdout_surface.py:39-61`); `TTY.run` try/finally (`tty.py:95-102`); `_panel_live_zone` `@contextmanager` (`_cli/tui/job_execution.py:60-98`) | keep all three as they are; add the `lineage=` argument only. No new binding abstraction |
| Terminal ownership | `@contextmanager` with try/finally, like `shell.cd`/`prefix` (`shell.py:153-180`) | `TerminalOwner.claim()` is a `@contextmanager` yielding `acquired`/`busy`/`unavailable`; it releases only what it acquired. Not modelled on `LeaseHeartbeat`, whose class `__enter__`/`__exit__` exists for a background thread with stop events (`lease_heartbeat.py`) |
| Echo suppression | carried `_LineReader` uses an explicit restore callable with try/finally (`523ecace` `plain_prompt.py`) | T3.1 has to rewrite this path anyway (echo before the question). Write it as `@contextmanager _echo_suppressed(fd)` yielding whether suppression holds, in the separately identified correction commit. Leave the carried non-secret read unchanged |
| Pause, flush, resume | today a bare try/finally (`stdout_surface.py:207-221`) | `@contextmanager _presentation_window()` on the surface: pause → `yield` → `finally`: drain held output, then the final refresh, under the output lock (spec S8) |
| Composing several resources | — | **nested `with` across layers, no `ExitStack`.** The three scopes live in three layers, and nesting fixes the LIFO release order spec S8 requires: router `owner.claim()` ⊃ surface `_presentation_window()` ⊃ presenter `_echo_suppressed()`. Echo is restored before the flush, and the owner is released last. `ExitStack` pays off when one function acquires a variable number of resources; none does, and it would hide the order the spec pins |

**`ContextVar` vs per-engine `threading.local`:**

| Situation | `threading.local` stack | `ContextVar` (chosen) |
|---|---|---|
| Nesting on one thread (step, dependency, `rc.invoke`) | works | works. These carry the grant on the request anyway |
| asyncio tasks interleaving on one thread | **leaks** between tasks | isolated per task. The kernel is synchronous today, but MCP calls `app.execute` on its loop thread, and the future session may host tasks |
| `asyncio.to_thread(app.execute, …)` from inside a job | worker sees **no** grant, so the root door gets its policy: an **escalation** from a headless parent | `to_thread` copies context, so the worker sees the parent's grant, and intersection keeps it non-escalating |
| HTTP `asyncio.to_thread(self._app.execute, …)` (`functualize_http/__init__.py:210`) | empty | the copied loop context holds no grant (it is never set outside `engine.run`), so the result is identical |
| `ThreadPoolExecutor` workers (`invoke.py:810,1060`) | empty | empty: `submit` does not copy context. Explicit `parent_request` is authoritative there, by design |
| Cross-app re-entry | invisible, so a separate detector was needed | visible; one mechanism. Intersection makes it non-escalating |
| Unrecorded run (`run_id is None`) | works | works: independent of the run id |
| Raw `threading.Thread` from user code | empty | empty. Out of scope for both (documented) |
| Future session | needs its own per-run binding | the session runs work with `contextvars.copy_context().run(...)`; this maps directly |

**Counterarguments considered.**
1. *An ambient grant is ambient authority.* Constrained three ways: it is read only by root
   doors; intersection can only lower eligibility; and the run's request still carries the
   resolved grant, which is what every router call reads. AC-15(i) and sabotage (11) pin this.
2. *`ContextVar` is module state.* The value is context-scoped with no process-wide current
   value, and the repo already accepts it in `_types` and `_events`. A per-engine
   `threading.local` is the weaker choice, because it fails the asyncio and `to_thread` rows.
3. *Convert the carried primitives to context managers wholesale.* Rejected: it is stylistic,
   and it would break the verbatim-carry evidence. Only the paths the tasks already rewrite
   change.

**Effect:**
- **Tasks:** T5.2 is smaller (no stack, no detector). T1.2 gains `interaction_scope` and
  `current_interaction`. T2.3, T3.1 and T4.2 write their scopes as `@contextmanager`. No new
  task.
- **Executor growth:** cap lowered to 6 net lines.
- **Spec:** S3-C is refined from "cross-app is not eligible" to "inherits by intersection".
  That is never more permissive than the parent; spec §8 records the change.
