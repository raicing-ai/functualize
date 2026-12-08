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
                    RunRequest.prompt_authority (internal, engine-resolved); is_machine_format()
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
3. **Authority carrier (wave 1).** `SurfacePolicy` gains `prompt_authority`:
   - `terminal`: `func.*`, `app.cli`, `app.execute`, `app.parallel`, `func.builtin`,
     `tui.inline`, `tui.shell`;
   - `headless`: `mcp.*`, `http`, `lambda`, `event.job-submit`;
   - `inherit`: `invoke`, `invoke.parallel`, `engine.step`, `engine.dependency`.

   `RunRequest.prompt_authority: Literal["terminal","headless"] | None = None` is internal.
   `request_from_envelope` never sets it, and it is not in `__hash__`'s wire identity. The
   engine resolves it once in `run()` with a pure function in `_types/run_request.py`: a door's
   own value, or for `inherit` the parent request's value, which `nested_request` already
   copies down. An unresolvable `inherit` fails closed to `headless`.
   `is_machine_format(fmt)` lives beside it (`json`, `ndjson`).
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
| C1 prompt API (typed `ask`, D1 raise) | T6.1, T2.1 | AC-1, AC-3, AC-7 |
| C2 types unchanged | T10.1 (no edit to `interactivity.py`) | `git diff --stat ccdf2bf0 -- src/functualize/_types/interactivity.py` empty |
| C3 refusal text and exit 2 | T2.1, T6.1, T3.1 | AC-2, AC-8 |
| C4 invalid default `ValueError` | T2.1, T3.1, T4.2, T6.1 | AC-7, sabotage (6) |
| C5 `stdout_live_session(stderr=)` | T4.2, T7.1 | AC-4, sabotage (2) |
| C6 stream contract, format resolved once | T1.2, T7.1, T7.2 | AC-4 (ambient, foreign-app, sequential, concurrent) |
| C7 eligibility | T1.2, T5.1, T5.2, T6.1–T6.4, T7.3 | AC-6, AC-14, sabotage (3), (8), (9) |
| C8 internal modules and boundaries | T0.1, T2.1, T3.1 | `lint-imports`, AC-12 |
| C9 not changed | all | T10.1 diff audit |

| AC | Tasks producing the witness |
|---|---|
| AC-1 PTY typed answers, cold/warm | T8.1 |
| AC-2 headless / redirect | T8.2 |
| AC-3 low-level collectors | T4.1, T4.2, T8.3 |
| AC-4 machine streams + ambient + sequential + **concurrent** | T7.1, T8.4 |
| AC-5 handoff | T7.2, T8.5 |
| AC-6 plugin cannot pre-empt (normal) | T8.6 |
| AC-7 invalid default, all paths | T2.1, T8.3 |
| AC-8 secrets (POSIX + Windows) | T3.1, T8.7, T9.3 |
| AC-9 presentation ownership (4 tests) | T4.2 |
| AC-10 sabotage (1)–(9) | T9.1 |
| AC-11 Textual floor/latest | T9.2 |
| AC-12 carried tests verbatim + one fixture | T0.1, T1.1 |
| AC-13 governance (B1–B6, Q1–Q3, review, QA) | T10.1, T10.2 |
| AC-14 D2 evidence (a)–(g) | T8.6 |

### 9. Integration sequence (owner item 8)

1. This branch carries the four `523ecace` files verbatim (T0.1), then the corrections as
   separate commits. Nothing from PR #159's host architecture (`terminal_host`, `PromptDock`,
   inline prompt session) is imported.
2. The feature PR is reviewed (independent family) and QA'd (separate), then merged by the
   member. On merge, the existing dependency wakeup moves the dependent issue forward. This
   plan adds no new dependency.
3. PR #159 rebases onto that verified base:
   - drops its copies of the four files;
   - re-points its `terminal_host` at `stdout_live_session(stderr=…)` from the request and at
     `active_collector(app, request)`;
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
  Gate (T5.2): `git diff --numstat` on `executor.py` adds at most 6 net lines across T5.2 and T6.2.
- **Risks.**
  - Gate plumbing (T6.4) touches eight workflow/gate/boot files mechanically (largest blast radius).
  - Windows no-echo cannot be exercised on Linux CI except through substitution; the Windows
    job runs it for real (T9.3).
  - Seven test modules reference `StdinCollector` (six monkeypatch `is_available`, serena) and two stub `app.collector`; they change meaning and
    are updated in the routing task's hit set.

### 11. Surviving smells

| Smell | Where | Why accepted | Maintainer review |
|---|---|---|---|
| **Duplicate code** (transitional) | legacy inline plugin fallback and `TextualApp` modal keep their own per-intent logic (S10) | removal belongs to the later host-routing work under its 0.6.0 gate; migrating here would import host architecture the shape excludes | no, already decided (Q-4/D2) |
| **Large class** (pre-existing) | `JobExecutionEngine`, `executor.py` | not decomposed by this slice; growth capped at 6 net lines | no |
| **Shared mutable collaborator** | pushed `StdoutSurface` lives on the app-wide surface stack, so an unrelated *concurrent terminal* run in the same app could see it | the stack is app-wide by design until run-scoped routing exists (session work); authority and stream binding are per run, so wire and headless runs can never use it (AC-4 concurrent, AC-14(f)) | **yes**: confirm the 0.5.0 claim stops at "concurrent runs cannot inherit authority or stream", not "concurrent terminal runs are isolated" |

### 12. Decisions for the consolidated review

- **P-1 — carry the run's prompt authority as one internal `RunRequest` field.** This is the
  only genuine architectural decision left. The spec and approved shape said `RunRequest` is
  unchanged, and the later missing-input feature owns `RunRequest` contract changes. Option B
  (engine registry) fails closed for unrecordable runs and couples every caller to the engine;
  option C needs global data. **Recommendation: A.** It is engine-resolved, never parsed from
  a wire payload, and inherited through the existing `nested_request` delivery-input rule. It
  is not an input collector and authorizes no automatic collection.
- **Wire-door item (Specify item 4):** reconciled with S6 and owner item 4; no longer a
  decision. One shared deterministic boundary (`SURFACE_POLICY.prompt_authority`, total by the
  existing totality test) plus compositional evidence: the policy table test, one
  representative run per door family, and one nested chain per inherit door, rather than every
  door × intent × format combination.
