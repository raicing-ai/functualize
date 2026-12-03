## Plan — core terminal prompt routing across existing hosts

**Phase:** Plan. **Spec:** `spec.md` at `7c42156d` plus the revisions in §6 of this file
(made in this phase, same commit). **Shape:** `shape.md` at
`f0d7526f4ba4df77c986d685e86a9262329b91c2`.

### Alignment

- Shape intent: `https://github.com/raicing-ai/functualize/blob/f0d7526f4ba4df77c986d685e86a9262329b91c2/.spec/features/core-terminal-prompt-routing/shape.md`.
- Approval: the reporter's comment `Shape approved at f0d7526f4ba4df77c986d685e86a9262329b91c2.`
  on the tracker issue, 2026-11-30 22:38 UTC; `Shape state = approved`.
- In scope, in the shape's own words (shape:L197): "host-owned routing for the existing hosts, a
  real inline TUI panel collector, TTY/Live intersections, one meaning per prompt intent, tests
  for the existing host matrix, and retirement of `functualize-inline`".
- Out of scope, in the shape's own words (shape:L199): the full-screen host and layouts, the
  in-process session and switching, the operator model's serialized contract, lifecycle delivery
  to flow-viz, and the `StdoutSurface` intent fix. The lost `print()` output of a PANEL job is
  tracked separately (member decision D) and is not planned here.

### 1. How this pass was run

| Pass | Tool | What it answered |
|---|---|---|
| 3a prose | **zvec-grep** — index built in this worktree (969 files, 15 098 entities, 1 m 25 s, load ~4) | The routing contract in `contributor/architecture/interactivity-model.md:64-92` and `docs/guides/interactivity.md:52-71`; ADR-001's rejected *widget embedding* (`contributor/adr/001-surface-architecture-collapse.md:80`); the public-API rule (`contributor/guides/adding-public-api.md:70-96`, `AGENTS.md:124-125`: a new public surface needs an ADR and an `examples/` caller) |
| 3a surface | **serena** (activated by absolute path) | `get_symbols_overview` of `_cli/tui/job_execution.py` (a module of 16 functions + `_TuiLogHandler`, no class); references of `get_stdin_collector` (one caller, `surface_routing.active_collector`) and `PromptModal` (only `ui/__init__.py` and `ui/textual_app.py`) |
| 3a direction | **graphify** `get_neighbors` | `active_collector` ← `app/core.py.collector`, `_engine/agent_step.py`, `_app/boot.py` (gate strategy); `stdout_live_session` ← `click_params`, `lazy_command`, `_cli/inline_tui._run_handoff`; `PanelLiveZone` ← `job_execution._panel_live_zone` only. Graph staleness: `built_at_commit` `2269b8d3` is not in this checkout's history, so line numbers were re-read from source; edge *shape* was used, not lines |
| Codemaps | `contributor/architecture/codemaps/*.md` | Three contradictions with code, all corrected by T7.2: `entry-points.md:27` says the inline prompt surface registers through `functualize.plugins`; `modules.md:153` lists `functualize-inline`; `interactivity-model.md:73` names an in-app TUI collector (SmartBar / `DynamicInputBar`) that does not exist (spec P3) |
| Skills | `design-patterns-refactoring` (user-level, Refactoring.Guru catalogue: ch31–ch36 smells), `python-design-patterns` (in-repo: SRP, KISS, composition, Rule of Three) | Smell names below; *Decorator* (ch13) for the pausing panel collector; *Extract Method* / *Move Method* (ch38–39) |
| 3b | serena + `git grep` hit sets | Task file lists in `tasks.md`; each task records the command that produced its list |

### 2. BEFORE

Layers: **F** foundation (`_types/`, `_primitives/`), **K** kernel peer (`_engine/`, `_gate/`,
`_plugins/`), **R** composition root (`_app/`), **P** public (`app/`, `ui/` — `ui/` needs the
`[cli]` extra), **C** delivery (`_cli/`, public API only), **X** separate distribution.
`──►` is "imports / calls"; `═push═►` is "pushes onto `app._surface_stack`";
`═reg═►` is "appends to `app._surfaces`".

```
 X plugins/adapters/functualize-inline/src/functualize_inline/
     plugin.py  InlinePlugin.__call__ ═reg═► app._surfaces            (only production registrant)
                InlinePlugin.collect ──► apps.InlinePromptApp(inline=True)  ✗ never renders (P: apps.py:45)
                                     └─► _cli_* input() fallback           [intent semantics copy #2]
     widgets.py 7 widgets                                                  [copy #3]
        ▲ loaded by
 K _plugins/loader.py  PluginLoader.load_all ──► entry_points("functualize.plugins")

 P app/adapters/click_params.py  wrapper ─┐  cold path
 P app/adapters/lazy_command.py  lazy    ─┤  warm path   ── wants_stdout_surface()? ──► ui.stdout_live_session ═push═► StdoutSurface
 C _cli/inline_tui.py _run_handoff ───────┘  (handoff: only `uses_live and not requires_tty`  — a different predicate, R6)
       (otherwise nothing is pushed: the job falls to the registered plugin or to input())

 C _cli/tui/job_execution.py run_job ── requires_tty or STDOUT ──► request_handoff ──► _cli/inline_tui._run_handoff
                              └─ PANEL ─► _panel_live_zone ═push═► _cli/tui/panel_live_zone.PanelLiveZone   (no collect: P3)
                                          (optional `tty: TTY | None` stays in PANEL and gets a live handle: R3)

 K _engine/capabilities/tty.py  TTY.run ═push═► ui/textual_app.TextualApp ──► ui/_prompt_modal.PromptModal [copy #4]
 P ui/stdout_surface.py  StdoutSurface._ask                                                               [copy #5, MCH-309]

 K _engine/capabilities/prompt.py Prompt.ask ──► host.collector() (P app/core.py:480) ──► K _engine/surface_routing.active_collector
       ladder: top of _surface_stack that collects → first of _surfaces that collects → get_stdin_collector()
 K _engine/capabilities/stdin_collector.py StdinCollector (+ module global _STDIN_COLLECTOR)        [copy #1]
 K _gate/prompt_strategy.py ◄── R _app/boot.py:580,859 injects active_collector;  K _engine/agent_step.py:303 ──► active_collector
```

Boundary crossings today: `app/adapters → ui` (lazy, inside `suppress(ImportError)`),
`_cli → ui` and `_cli → app/adapters` (public only, contract *_cli uses public API only*),
`_engine → _types`. No kernel module imports Textual.

**Smells the BEFORE carries** (catalogue names, `design-patterns-refactoring` ch31–ch36):

| Smell | Where | Evidence |
|---|---|---|
| **Shotgun Surgery** | one meaning of each intent is spread over five classes: `StdinCollector._*`, `PromptModal._on_input_submitted`, `functualize_inline` widgets, its `_cli_*` fallback, `StdoutSurface._ask` | Q3c (default labelling) needs an edit in four of them; `research.md` R4 lists five disagreements |
| **Duplicate Code** | the direct-run host decision, in `click_params.py:564-576`, `lazy_command.py:110-119`, `_cli/inline_tui.py:215-227` | the third copy has already **diverged** (R6): one job, two collectors depending on the door — pitfall 23's shape |
| **Switch Statements** | `if intent == …` chains in `StdinCollector.collect`, `PromptModal.compose`/`_on_input_submitted`, `InlinePlugin.collect` | three independent dispatches on the same type code |
| **Long Method** | `_cli/tui/job_execution.run_job` (~150 lines, routing decisions inline at `:584-608`) | the optional-TTY rule would add a fourth branch in the middle |
| **Large Class** (pre-existing; *Forbidden Patterns*: god-object growth) | `_cli/tui/app.py` `FunctualizeInlineTUI`, from line 125 to the end of a 2 874-line file | the obvious place to add a prompt widget is its `compose()` |
| **Global mutable state** (*Forbidden Patterns*) | `_engine/capabilities/stdin_collector.py:186-202` `_STDIN_COLLECTOR` | module-level singleton cache of a stateless object |
| **Middle Man** (dead rung) | the registered-collector rung of `active_collector` has exactly one production user, the plugin being retired (R5) | it stays as plugin API by Q1 → (a) |

The **routing ladder itself is not wrong.** Drawing it showed the finding that shapes the whole
AFTER: `active_collector` already ranks "the window that pushed itself" above "a registered
plugin" above "stdin". Every defect in the spec's §1 comes from **hosts that never stand on the
ladder** — the direct CLI without a live zone pushes nothing, the TUI panel pushes a live zone
that cannot collect, and a handoff uses a narrower predicate. So `surface_routing.py` is not
rewritten; the hosts are made to push. That keeps the gate strategy (`boot.py`) and
`agent_step.py`, which also read the ladder, unchanged and covered by the same rule (P10).

### 3. AFTER

```
 F _types/interactivity.py         PromptRequest / PromptResponse / PromptCollector / InputNotAvailable   (unchanged)
          ▲
 F _primitives/prompt_answers.py   NEW  one meaning per intent (B4): answer(), empty(), cancelled(), timed_out();
          ▲                              no_owner(request, reason) → default | InputNotAvailable (B6, C6); SingleFlight (busy)
 F _primitives/plain_prompt.py     NEW  PlainPrompter: input()/getpass presentation + POSIX-bounded read (Q2)
          ▲              ▲
          │      K _engine/capabilities/stdin_collector.py  StdinCollector = TTY gate + PlainPrompter   (global removed)
          │      K _engine/capabilities/prompt.py           Prompt.ask: no provider → prompt_answers.no_owner
          │      K _engine/surface_routing.py               UNCHANGED ladder: stack top → registered → stdin → None
          │
 P ui/_prompt_widgets.py           NEW  PromptView: the one Textual presentation per intent; values via prompt_answers
          ▲            ▲                         ▲
 P ui/_inline_prompt.py  NEW       P ui/_threaded_prompt.py  NEW  worker-thread bridge: call_from_thread + Event
   InlinePromptCollector (H1)           + timeout + SingleFlight (one copy, two users)
   inline_prompt_session()  ◄─┐          ▲                      ▲
   (Textual inline on stderr; │   P ui/textual_app.py          P ui/prompt_dock.py  NEW, public
    PlainPrompter when TERM=  │     TextualApp.collect (H6/H7)   PromptDock(Widget): a PromptCollector that
    dumb / off main thread /  │     P ui/_prompt_modal.py         renders PromptView inside any Textual layout (H4)
    stderr not a TTY)         │       PromptModal hosts PromptView        ▲
                              │                                           │ mounted per PANEL run
 P app/adapters/surface_gate.py terminal_host()  NEW — the ONE door decision:      C _cli/tui/panel_prompt.py NEW
     STDOUT zone (stdout_live_session, on stderr for json/ndjson) | inline collector | nothing (headless)
     ▲ cold: app/adapters/click_params.py   ▲ warm: app/adapters/lazy_command.py   ▲ handoff: C _cli/inline_tui._run_handoff
                                                                                   ═push═► PromptDock wrapped by a
 C _cli/tui/job_execution.py run_job ── route_for(descriptor): requires_tty | optional_tty | STDOUT → handoff
                                        PANEL → _panel_live_zone + panel_prompt_window        pausing Decorator over
 K _engine/capabilities/tty.py TTY.run ═push═► TextualApp   (unchanged; innermost window wins)  PanelLiveZone (B3)

 K _plugins/loader.py  load_all skips the retired `functualize-inline` distribution, logs once (C3, AC-17)
 X plugins/adapters/functualize-inline/  → tombstone: pyproject.toml, README.md, LICENSE, NOTICE  (TRANSITIONAL(retire-after-tag))
```

**Who stands on which rung** (B1 → code):

| Row | Door | What is pushed for the run's window | Answers |
|---|---|---|---|
| H1 | `terminal_host` (cold + warm) | `InlinePromptCollector` | inline widget |
| H2 | `terminal_host` | `StdoutSurface` (existing) | `StdoutSurface` (MCH-309 owns its intent fix) |
| H3, H8 | `terminal_host` / no host | nothing | rung 3: `prompt_answers.no_owner` |
| H4 | `panel_prompt_window` | `PromptDock`, behind a pause-live Decorator | dock in the TUI |
| H5, optional TTY | `_run_handoff` → `terminal_host` | as H1 / H2 | as H1 / H2; `tty.run` pushes on top |
| H6, H7 | `TTY.run` | `TextualApp` (existing) | its modal → `PromptView` |
| embedder at a TTY | none | none | registered collector, else `StdinCollector` → `PlainPrompter` |

**Boundary check against the seven import-linter contracts** (`pyproject.toml`):

| New edge | Contract | Legal |
|---|---|---|
| `_primitives/*` → `_types.interactivity` | *Primitives import nothing internal* forbids `_events.._cli`, not `_types`; precedent `_primitives/argument_binding.py`, `config_class_detection.py`, `document_store.py` | yes |
| `_engine` → `_primitives` | none forbids | yes |
| `ui` → `_primitives` (runtime) | *Internal never imports public* is the other direction; public → internal is how `functualize.plugin` re-exports (`plugin/__init__.py:12-120`) | yes — the first runtime internal import inside `ui/`, recorded in the ADR |
| `app.adapters` → `ui` | *Delivery adapters go through the request* forbids only `_engine` | yes, kept lazy inside `suppress(ImportError)` so a kernel-only install degrades to rung 2/3 |
| `_cli` → `ui.PromptDock`, `app.adapters.surface_gate.terminal_host` | *_cli uses public API only* | yes — that is why both are public |
| Textual | *Forbidden Patterns*: runtime CLI imports in kernel layers | only `ui/` and `_cli/` import Textual; `_primitives/plain_prompt.py` imports `getpass`, `select`, `termios` (stdlib); `tests/test_typer_isolation.py` stays the gate |

`uv run lint-imports` is part of every task's acceptance that adds an edge (T1.1, T3.2, T4.2, T5.1).

### 4. Iterations — candidate AFTERs rejected

1. **Rewrite `active_collector` around a new "terminal owner" registry.** Rejected: the ladder
   already encodes B1; a second registry introduces *Divergent Change* in the one module three
   consumers share (Prompt, gate strategy, agent step) and adds state.
2. **Put the panel prompt inside `FunctualizeInlineTUI.compose()` / reuse `DynamicInputBar`.**
   Rejected: grows the *Large Class* past a forbidden threshold it already exceeds, and mixing
   answering into the command bar is *Divergent Change* on the bar. The dock is mounted by a new
   `_cli/tui/panel_prompt.py` at run time; `_cli/tui/app.py` is not edited (T4.3's gate checks it).
3. **Answer PANEL prompts with the existing public `PromptModal` pushed on the TUI.** Rejected:
   the inline TUI renders in inline mode with a bounded height; a modal hides the panel the
   prompt is about, and the threaded bridge would still have to be copied into `_cli/` (*Duplicate
   Code*), because `_cli` may not reach `TextualApp`'s private bridge.
4. **Semantics in `_types/`.** Rejected: `_types/` is the vocabulary layer ("dataclasses/enums/
   protocols only", `codemaps/overview.md`); answer resolution is behaviour. `_primitives/` is the
   zero-dependency utility layer both `_engine` and `ui` may import.
5. **Keep `_STDIN_COLLECTOR`.** Rejected: it is a *Forbidden Patterns* entry (module-level
   singleton) on a module this plan rewrites, so the AFTER may not carry it. `StdinCollector` is
   stateless; `get_stdin_collector()` returns a new instance. Spec B7 revised (§6).
6. **Make `PlainPrompter` live in `_engine` and have `ui` import it there.** Rejected: `ui → _engine`
   would couple the public UI package to the kernel's execution layer for a stdlib-only helper.

Each surviving candidate was checked for the smells it **introduces**: the two new `ui` modules
used by one caller each would be *Speculative Generality* — hence the bridge has two users
(`TextualApp`, `PromptDock`) and `PromptView` three (inline, dock, modal) before it exists.

### 5. Technical approach

**Shared semantics (T1.1).** `prompt_answers.answer(request, raw)` maps a raw presentation result
to the B4 value/source table; `empty(request)`, `cancelled()`, `timed_out(request)` cover the
B4–B5 events; `no_owner(request, reason)` returns `PromptResponse(default, "default")` or raises
`InputNotAvailable` with the C6 text (job, question, reason, remedy; never a `SECRET_INPUT`
value). `SingleFlight` is a per-collector non-blocking lock (no module state): `try_enter()`
false → the caller returns `no_owner(request, "terminal busy with another prompt")`.

**Plain presentation (T2.1).** `PlainPrompter.ask(request)` keeps `StdinCollector`'s current
wording and calls `prompt_answers` for values. Timeout (Q2 → b): POSIX reads go through
`select.select` on `sys.stdin` with the remaining budget, in canonical mode, and `SECRET_INPUT`
uses `termios` echo-off around the same bounded read; elapsed → `timed_out(request)`. Where
`select` on stdin is unavailable (Windows), the prompt line says `(no timeout on this platform)`
and the read is unbounded; the docs say so (T7.1).

**H1 (T3.2).** `InlinePromptCollector.collect` chooses the presentation per call: Textual inline
(a short-lived `App` run with `app.run(inline=True)` — the plugin's `App.__init__(inline=True)`
defect is not carried) **iff** stdin and stderr are TTYs, `TERM != "dumb"`, and the caller is
the main thread (Textual installs signal handlers); otherwise `PlainPrompter`. Textual's inline
driver writes to `sys.__stderr__` (`textual/drivers/linux_inline_driver.py:38`, Textual 8.2.7),
so stdout never carries a prompt glyph. `NO_COLOR` is honoured by Textual itself; a test pins it.

**One door decision (T4.2).** `surface_gate.terminal_host(app, descriptor, *, uses_live,
output_format=None)` is a context manager returning the pushed object or `None`:
no terminal (H3) → push nothing; `wants_stdout_surface(...)` → `stdout_live_session(app,
descriptor, stderr=machine_format)`; otherwise → `inline_prompt_session(app)`. `requires_tty`
jobs get the inline collector (prompts before `tty.run`); `TTY.run` pushes the job app on top.
`click_params`, `lazy_command` and `_run_handoff` all call it; the third copy and its narrower
predicate disappear (R6, H5).

**H4 (T4.3).** `panel_prompt_window(app, zone)` mounts one `PromptDock` above `#output-log` for
the run, pushes `_PausingCollector(dock, zone)` — a *Decorator* that calls `zone.pause()` /
`zone.resume()` around `dock.collect` (B3: updates during the prompt are shown after it) — and
pops/unmounts in `finally`. It is pushed **independently** of the live zone (whose push degrades
in a DOM-less unit test), so no PANEL run can ever fall through to rung 2.

**Optional TTY from the TUI (T4.4).** `run_job` gains an extracted `_route_for(descriptor)`
(*Extract Method*, shrinking `run_job`): `requires_tty or optional_tty or STDOUT` → handoff;
`_run_handoff` treats `optional_tty` like STDOUT for logging and calls `terminal_host`.

**Retirement (W5).** Per spec B9/B10 with the tombstone route (decision B) and the loader guard
(decision C). The tombstone's `pyproject.toml` keeps `[tool.uv.sources] functualize = { workspace = true }`
and declares `[tool.hatch.build.targets.wheel] bypass-selection = true` so `uv build
--all-packages` produces a code-free wheel.

**Public API (T1.2, T7.1).** Two new public names in `functualize.ui`: `PromptDock` and
`inline_prompt_session`, plus `terminal_host` in `app/adapters/surface_gate.__all__`. ADR-046
records them and the first runtime `ui → _primitives` import; each gets an `examples/` caller
(`contributor/guides/adding-public-api.md` step 8). Raised with the member (§9).

### 6. Spec revisions made in this phase

| Where | Was | Now | Why |
|---|---|---|---|
| `spec.md` B7 | "The cached `StdinCollector` instance … is existing state and is unchanged" | The cache is removed; `get_stdin_collector()` returns a fresh instance | *Forbidden Patterns* (global mutable state); the AFTER may not carry it |
| `spec.md` B2 H1/H3, B5 `--emit-format` row, C4 | H1/H3 judged on stdin **and stdout** | Unchanged for the default output; under `--emit-format json`/`ndjson` the prompt draws on stderr and ownership is judged on stdin **and stderr** | AC-10 captures stdout separately, so stdout is not a TTY in that very test; as written AC-10 contradicted H3. Q6 → (b) asked for exactly this |
| `spec.md` AC-13 | kept rows: `plugin_cmd.py` history line, absence assertions, synthetic path | adds the loader guard constant and its AC-17 test | the guard has to name the distribution it refuses |
| `contracts.md` C1, C3 | "contingent on Q4 … `None` inside a PANEL run"; "follows the answer to Q1" | the decided behaviour (A; Q1 → a); C3 names the three new public symbols | stale after the member's decisions |
| `spec.md` B2 H5, AC-5; `tasks.md` 6.2 | A STDOUT-hinted handoff without `live` uses H1's widget | H2 through the shared `terminal_host` predicate | The approved shape §5 makes a handoff behave as direct CLI STDOUT; MCH-309 owns the STDOUT zone's typed-intent presentation gap. No routing fork is added. |

### 7. Files to change (hit sets in `tasks.md`)

New: `src/functualize/_primitives/{prompt_answers,plain_prompt}.py`,
`src/functualize/ui/{_prompt_widgets,_threaded_prompt,_inline_prompt,prompt_dock}.py`,
`src/functualize/_cli/tui/panel_prompt.py`, `contributor/adr/046-host-owned-terminal-prompts.md`,
tests listed per task. Edited: `_engine/capabilities/{stdin_collector,prompt}.py`,
`ui/{__init__,textual_app,_prompt_modal,stdout_surface}.py`, `app/adapters/{surface_gate,click_params,lazy_command}.py`,
`_cli/inline_tui.py`, `_cli/tui/{job_execution,panel_live_zone}.py`, `_plugins/loader.py`, and the
B9 retirement set. Not edited: `_engine/surface_routing.py`, `_cli/tui/app.py`, `_app/boot.py`.

### 8. Risks

| Risk | Mitigation / owner |
|---|---|
| Textual inline from a non-main thread raises on signal setup | T3.2 picks `PlainPrompter` off the main thread; a test prompts from a worker thread |
| `select` on a canonical-mode TTY returns before a full line on some terminals | T2.1 loops until newline or budget; PTY test with a timeout |
| Textual 8.0 floor lacks an API PromptView uses | T8.1 runs the interactive selection at `textual==8.0` and latest (AC-12); a floor failure is fixed or the floor is raised with a member decision, never skipped |
| Tombstone wheel build fails with no packages | T5.1 runs `uv build --package functualize-inline` in its acceptance |
| STDOUT typed-answer cells stay red until MCH-309 | Reported red, not skipped (spec AC-7) |
| `graphify-out/graph.json` 802 retired-name hits | Regenerated in T8.1, never hand-edited |
| pexpect tests flaky under load | budgets from `contributor/reference/testing-strategy.md`; never retried in a loop |

## Surviving smells

| Smell (catalogue) | Where | Why accepted | Maintainer review |
|---|---|---|---|
| **Switch Statements** | two presentations dispatch on `PromptIntent`: `ui/_prompt_widgets.PromptView` and `_primitives/plain_prompt.PlainPrompter` | Each presentation genuinely draws each intent differently (option list vs numbered list). The *meaning* is one table in `prompt_answers` — the *Shotgun Surgery* is removed, which is what the smell was costing. Replacing the dispatch with one class per intent per presentation would be *Parallel Inheritance Hierarchies* (14 classes) | no |
| **Magic literal** (a hard-coded distribution name) | `_plugins/loader.py` retired-distribution constant `"functualize-inline"` | It is the guard's whole purpose (decision C); one immutable module constant, not state. It is permanent core code naming a dead package | **answered Q1 → (a)**: kept until `1.0.0`, deleted in the 1.0 cleanup |
| **Dead Code**, transitional | `plugins/adapters/functualize-inline/` tombstone | Decision B: it exists only so the next core release uploads it once; marked `TRANSITIONAL(retire-after-tag)`; deleted by the first commit after that tag | no (decided as B) |
| **Large Class** (pre-existing; *Forbidden Patterns*: god-object growth) | `_cli/tui/app.py` `FunctualizeInlineTUI` | **Not carried as growth**: this plan adds 0 lines to it (T4.3's acceptance asserts `git diff --stat` leaves the file untouched). Decomposing it is out of scope; named so nobody reads the AFTER as having fixed it | **answered Q2 → (a)**: no growth is the bar; splitting it is a separate refactor |

Removed by the AFTER: *Shotgun Surgery* (intent semantics), *Duplicate Code* (three door
decisions → `terminal_host`), *Long Method* growth in `run_job` (route extracted), *Global mutable
state* (`_STDIN_COLLECTOR`), and the plugin-side copies. *Middle Man* on the registered rung is
kept deliberately as plugin API (Q1 → a), so it is not a smell of this design but its decision.

### 9. Raised with the member at task review

Answered 2026-12-02T02:00:01Z in tracker comment `01a2347a-ee53-7ec4-8a86-e1df7f63cd65`:
**(a)** to all three.

1. The two *needs maintainer review* smells above — **Q1 → (a)**: the retired-distribution name
   stays in core until `1.0.0` and is deleted in the 1.0 cleanup; **Q2 → (a)**: "no growth" is the
   bar for `FunctualizeInlineTUI`, splitting it is a separate refactor.
2. Three new public names (`ui.PromptDock`, `ui.inline_prompt_session`,
   `surface_gate.terminal_host`) and ADR-046 — **Q3 → (a)**: approved as written.
3. The `--emit-format json` ownership revision (§6, row 2) — **Q3 → (a)**: approved as written.

ADR-046 (T1.2) records the answers; T1.3 carries the `1.0.0` deletion horizon in the guard's
docstring.
