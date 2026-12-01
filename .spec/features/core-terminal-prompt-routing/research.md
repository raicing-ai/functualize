## Research — core-terminal-prompt-routing (Specify pass)

Findings that change or qualify the shape of the feature. Facts that are simply true are in
`spec.md` §2. Measured at `f0d7526f` (tree `d58500f7` plus the shape). Never a gate.

### R0 — How this pass was run

- **Live sources read:** delivery plan chapter 08 (Confluence SD, page 30376045, **version 4**,
  updated 2026-11-30 06:38 UTC); the plugin test standard attached to MCH-288 (K-T1…K-T6,
  §4.4); MCH-309's description (for the boundary only).
- **Prose prior art (zvec-grep): not run.** The checkout had no index. The standing
  authorization was used: `zg index … --embedding local/potion-code-16m-v2` was run three
  times in the foreground (`timeout 500/500/560`), each killed at the limit with the host at
  load average ~79–83 (`uptime`), reaching 773/969 files and then stalling at `0/179`. The MCP
  search over the partial index returned no matches. The prose pass was therefore done with
  `rg`/`grep` over `contributor/adr/`, `contributor/reference/pitfalls.md`,
  `contributor/architecture/interactivity-model.md` and `docs/guides/` — which finds named
  terms, not arguments. **Plan's 3a pass should re-run the prose search with a built index**
  before it draws the AFTER shape.

### R1 — MCH-309's headline example does not reach the job through `confirm()`

`StdoutSurface._ask` does return the raw string (`ui/stdout_surface.py:207-240`), but
`Prompt.confirm` coerces it: `value.lower() in ("yes", "y", "true", "1")`, else `False`
(`_engine/capabilities/prompt.py:170-176`). So `rc.prompts.confirm(...)` answered `n` returns
`False` today, and `if not rc.prompts.confirm(...)` takes the decline path. The raw-string
defect is real for `rc.prompts.ask(...)` callers, for `SELECT` (an undeclared value is
accepted), `MULTI_SELECT` (a string, not a list), `SECRET_INPUT` (echoed), `ACKNOWLEDGE`
(the typed text, not `True`), a destructive confirm (`y` is accepted where the other
implementations require `yes`), and for cancel (`value=default` with `source="cancelled"`,
which shape:L111 forbids). This does not change this spec — the STDOUT cells still wait on
MCH-309 — but MCH-309's PTY test of "`n` takes the decline path" would pass on today's code and
so cannot be its sabotage-sensitive test. Reported on MCH-288 for the owner of MCH-309.

### R2 — The retirement hit set is wider than chapter 08 §3.8

`git grep -n "functualize-inline\|functualize_inline" -- . ':!plugins/adapters/functualize-inline'`
adds, beyond §3.8: `AGENTS.md:50,255,331`, `CONTRIBUTING.md:55`, `.spec/ARCHITECTURE.md:369,378`,
`contributor/reference/testing-strategy.md:142`, `.agents/skills/release/SKILL.md:414`,
`.agents/skills/release/references/release-checklist.md:218`, `src/functualize/_cli/plugin_cmd.py:10,17`,
`tests/_cli/test_plugin_cmd.py:4,124`, and two example lock files
(`examples/project/{monorepo_children,weather_app}/uv.lock`). `graphify-out/graph.json` has 802
hits and is generated. Line numbers for `tests/scaffold/test_full_interactivity_template.py`
differ from §3.8 (`:181,190` assert presence; `:264,274` already assert absence). Full table:
`spec.md` B9.

### R3 — `tty: TTY | None` can nest a Textual app inside the inline TUI

The executor degrades an optional TTY to `None` only when `terminal_available()` is false
(`_engine/executor.py:1926-1944`), and that function checks `isatty` alone
(`_engine/capabilities/tty.py:105-116`), whose own docstring defers "the Phase 5 orchestrator
refines it with the resolved surface (e.g. a job selected inside the func TUI hands off …)". No
such refinement exists (`git grep -n "optional_tty" -- src` reaches only discovery, descriptors
and the cache format). Inside the inline TUI both streams are TTYs, so a PANEL job gets a live
handle and `tty.run(app)` would start a second Textual app from the worker thread — the same
nesting the shape forbids for prompts (shape:L58, L192). `contributor/architecture/interactivity-model.md`
already documents the intended rule ("injected when EXCLUSIVE can be granted, else `None`").
Spec Q4.

### R4 — The per-intent implementations disagree in five places

Compared `_engine/capabilities/stdin_collector.py:66-183`, `ui/_prompt_modal.py:170-245`,
`ui/textual_app.py:97-122`, and the plugin's `widgets.py`/`apps.py`:

| Case | StdinCollector | PromptModal / TextualApp | Plugin widgets |
|---|---|---|---|
| Neutral confirm, empty, no default | `True` | `True` | `True` |
| Disabled `SELECT` choice picked | `value=default, source="user"` | not selectable | not selectable |
| `TEXT_INPUT` empty with default | `default`, `source="default"` | `str(default)`, `source="user"` | (widget-specific) |
| `SECRET_INPUT` empty with default | `""`, default ignored | `""` | — |
| Timeout | not honoured (blocks in `input()`) | `value=default, source="timeout"` | `value=None, source="timeout"` |
| Cancel / Ctrl-C / EOF | `value=None, source="cancelled"` | same | same |

The agreement on cancel is what B5 keeps; the rest is spec Q3 and Q2.

### R5 — After retirement, no production code registers a collector

`git grep -n "register_surface(" -- src plugins` finds one caller outside the definitions,
`functualize_inline/plugin.py:62`. Once it is gone, the "registered collector" rung of
`active_collector` has no production user; it survives only as public plugin API
(`app.extensions.register_surface`). Whether it stays, moves below the host, or goes is spec Q1.

### R6 — A STDOUT handoff without `live` has no host collector today

`_cli/inline_tui.py:215-235` pushes `StdoutSurface` only for `uses_live and not requires_tty`.
The direct CLI pushes it on a wider predicate (`surface_gate.wants_stdout_surface`: live, an
eligible ambient construct, or an explicit STDOUT preference). So a job hinted to STDOUT is
answered by `StdoutSurface` when run directly but by the plugin/stdin fallback after a handoff —
one job, two collectors depending on how it was reached. `spec.md` B2 H5 makes the handoff
behave as the matching direct-CLI row.

### R7 — Gate prompts share the routing

`_app/boot.py:580-582,859-861` inject `active_collector` into the prompt gate strategy
(`_gate/prompt_strategy.py:50-66`), which asks with `TEXT_INPUT` (`:120`). Every routing change
here also changes who answers a `@workflow` `Gate` field at a terminal. The acceptance tests
should include one gate prompt in H1 and H4 so the shared path is covered, not assumed.

### R8 — Prior art consistent with the shape

- ADR-001 (`contributor/adr/001-surface-architecture-collapse.md:79-80`) rejected job-mounted
  widgets in the host TUI and named host-rendered structured prompts (`PromptRequest →
  DynamicInputBar`) as the better path. A host-owned panel collector is that path. The
  `DynamicInputBar` it names exists (`_cli/tui/dynamic_input_bar.py`) but collects nothing
  (`spec.md` P3); whether the panel collector reuses it is Plan's choice.
- Pitfall 7 (`pitfalls.md:155`): the inline TUI cannot suspend; terminal work hands off.
- Pitfall 10 (`pitfalls.md:185`) and `steering_textual_tui.md` §2.5: blocking work runs on a
  thread worker. The panel collector blocks the job worker and marshals to the loop
  (`Surface` threading contract, `_types/interactivity.py:199-224`).

### R9 — Premises in the dispatch, checked

| Premise | Command | Result |
|---|---|---|
| The feature directory holds no prior draft | `git ls-files .spec/features/` at `f0d7526f`; `ls .spec/features/core-terminal-prompt-routing` | Only `shape.md` |
| The approved shape is present at `f0d7526f` **on `master`** | `git branch -r --contains f0d7526f` | **False as stated.** `f0d7526f` is only on `origin/docs/shape-core-terminal-prompt-routing`; `master` (`736375b0`) does not contain it and has no `.spec/features/` by design (spec-workflow: absent from master). The shape is present at that SHA on its branch, which is what this branch is cut from |
| Dead-code delta of a spec-only branch is zero | `uv run python .github/scripts/dead_code_delta.py f0d7526f <head>` | See the hand-off comment |

### R10 — What a job sees when it runs from the TUI (Q4 assessment, Q9)

Read at `f0d7526f` with Textual `8.2.7` (the registered clone's venv). From reading; not run.

- **The job is told it has a terminal.** While a Textual app runs, it replaces `sys.stdout` and
  `sys.stderr` with `_PrintCapture` (`textual/app.py:3491-3492`), whose `isatty()` returns
  `True` with the comment *"Pretend we're a terminal"* (`textual/app.py:285-288`). `sys.stdin`
  is the real terminal, owned by Textual's driver. So inside a PANEL job,
  `terminal_available()` and `StdinCollector.is_available()` are both `True`: an optional TTY
  gets a handle, and the stdin fallback believes it may call `input()`.
- **That belief is wrong.** The job owns neither stream: the keyboard belongs to the TUI's
  driver, and the screen to its compositor. The correct model is "this run has a *host*", not
  "this run has a TTY", which is what B1 encodes.
- **`print()` from a PANEL job appears to vanish.** `App._print` forwards captured text to
  devtools, to stdout only in headless mode, and to widgets that called `begin_capture_print`.
  `git grep -n "begin_capture_print" -- src` returns 0, so nothing in the TUI receives it
  (Q9). Logging is unaffected: `_TuiLogHandler` routes records to the output panel
  (`_cli/tui/job_execution.py:101`, class `_TuiLogHandler`).
- **What `live: Live` is for** (`_engine/capabilities/live.py:106-120`). `live.add(construct)`
  shows a Rich renderable that updates in place — a progress bar, a table, a tree — inside
  whatever host runs the job: the TUI panel, the stdout zone, or nothing when headless.
  `live.panel(construct)` additionally mounts it as an interactive, focusable panel in the TUI
  (j/k/Enter actions); on STDOUT it degrades to a passive render. It covers "show me something
  rich while I run, and let me poke it", without taking the terminal. It does **not** cover a
  full Textual `App` with its own screens, modals, layout or arbitrary widgets, an editor, or a
  curses program. Those need the whole terminal, which is what `tty` is for.
- **What a typical author expects.** `tty: TTY | None` with `if tty: tty.run(Dashboard())`
  reads as "give me the full-screen UI when a person is at a terminal". From bare `func` a
  person *is* at a terminal, so injecting `None` (option (a)) would show the plain summary
  there and the dashboard from `func report`. The same job would behave differently by
  entry point, which the author would read as a bug. The member's (b) matches the expectation.
- **Refinement.** Hand the job off as for STDOUT rather than declaring it EXCLUSIVE up front.
  The job gets the real terminal and a working handle; the window becomes EXCLUSIVE only if it
  calls `tty.run`; otherwise its output lands in the scrollback; the TUI returns afterwards.
  This keeps shape:L126 ("does not itself force EXCLUSIVE") true. The cost is that an
  optional-TTY job always leaves the panel, even on a run where it ends up not using the
  terminal. The guidance for authors becomes one sentence: *`tty: TTY | None` means "I want the
  whole terminal when there is one"; `live` means "show this inside whichever host runs me"*.
