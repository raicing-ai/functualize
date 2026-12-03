## Tasks — core terminal prompt routing

Read with `spec.md`, `contracts.md` and `plan.md` of this feature. Every task: commit before any
sabotage (`contributor/guides/wiring-discipline.md` §3), record the sabotage and the test that
turned red under the task, run the step tier
(`uv run pytest -n auto -q --no-header $(.agents/skills/test-tiers/scripts/tests-for-diff)`, exit
`0` only) plus `ruff check`, `ruff format --check`, `mypy src/` and, where a task adds an import
edge, `uv run lint-imports`. A test that spawns `func` sets `HOME` and the three `XDG_*` roots.
"No block" means the call returns within the budget with stdin left open and unwritten.

`[F]` is the file scope; where it came from a query, the query and its hit count are recorded and
re-run at execution time. Drift is reported, not absorbed.

### Wave 0 — foundations

- [x] **1.1 Shared intent semantics** — `_primitives/prompt_answers.py`: `answer(request, raw)`,
  `empty(request)`, `cancelled()`, `timed_out(request)`, `no_owner(request, reason)`,
  `SingleFlight`. Implements spec B4 table, B5 cancel/timeout rows, B6 and C6 wording (job,
  question, reason `no terminal owner` | `terminal busy with another prompt`, remedy; no secret).
  No module-level mutable state.
  [F] `src/functualize/_primitives/prompt_answers.py` (new), `tests/primitives/test_prompt_answers.py` (new).
  Tests: one per B4 row × {answer, empty with/without default}; disabled `SELECT` choice never
  returned (Q3b); `CONFIRM_DESTRUCTIVE` accepts only `yes` (case/space-insensitive); neutral empty
  with no default → `True` (Q3a); `TEXT_INPUT`/`SECRET_INPUT` empty with default → `source="default"`
  (Q3c); timeout → `(default, "timeout")` (Q3e); a Hypothesis property: `answer()` never returns a
  value outside the enabled choices for `SELECT`/`MULTI_SELECT`; `no_owner` raises with all four
  C6 parts and never contains a `SECRET_INPUT` default.
  Acceptance: tests green; `uv run lint-imports` green; `uv run pytest tests/test_primitives_isolation.py -q` green.
  **Evidence:** Call path: none yet — `prompt_answers` is unwired at this task; 2.3 wires `Prompt.ask → prompt_answers.no_owner` and 2.1 wires `PlainPrompter`. Sabotage (vacuity): `no_owner` made never to raise (`if False:`) → 3 red in `tests/primitives/test_prompt_answers.py` (`test_no_owner_required_raises_with_all_four_parts_in_order[×2]`, `test_no_owner_never_carries_a_secret_default`); restored with `git checkout --`. Gates: 49 + isolation 81 green; step tier 264 passed / 72 skipped; ruff, format, mypy, lint-imports (7 kept) green.

- [x] **1.2 ADR-046** — `contributor/adr/046-host-owned-terminal-prompts.md`: hosts attach a
  collector for their window; the ladder is unchanged; new public names `functualize.ui.PromptDock`,
  `functualize.ui.inline_prompt_session`, `functualize.app.adapters.surface_gate.terminal_host`;
  the first runtime `ui → _primitives` import; retirement of `functualize-inline` (tombstone +
  loader guard). Cites ADR-001 §Alternatives (widget embedding still rejected: the host renders).
  [F] the ADR (new) only — `contributor/adr/` has no index file (`ls contributor/adr/README.md` fails).
  The ADR records the member's answers (plan §9, comment `01a2347a-ee53-7ec4-8a86-e1df7f63cd65`,
  2026-12-02T02:00:01Z): the retired distribution name stays in core until `1.0.0` (Q1 → a), the
  TUI class is not grown by this feature (Q2 → a), and the three public names plus the
  `--emit-format` stderr rule are approved as written (Q3 → a).
  Acceptance: `uv run pytest tests/test_contributor_docs.py -q` green.
  **Evidence:** Documentation only: no production call path, so no sabotage applies. `uv run pytest tests/test_contributor_docs.py -q` → 11 passed. Records Q1/Q2/Q3 → (a).

- [x] **1.3 Retired-plugin loader guard** (spec B10 step 4, C3, AC-17) — in
  `_plugins/loader.py` `PluginLoader.load_all`, before `ep.load()`, skip an entry point whose
  distribution (`ep.dist.name`, normalised) is in an immutable retired-distribution mapping
  `{"functualize-inline": <C3 message>}`; log the C3 line once per loader instance. The mapping is
  removed in the `1.0.0` cleanup (plan §9 Q1 → a); the constant's docstring says so.
  [F] `src/functualize/_plugins/loader.py`, `tests/plugins/test_retired_plugin_guard.py` (new).
  Tests: a fake entry point from distribution `functualize-inline` is never loaded and nothing it
  would register reaches `app.extensions`; the line is logged once for two such entry points;
  a piped `func <job>` with that fake installed (via `entry_points` monkeypatched at the loader's
  import site, not by patching the guard) does not block (AC-17).
  Sabotage: delete the skip → the first test red.
  **Transitional (until 5.1) — resolved by 5.1:** this workspace still installs its own `functualize-inline` (a workspace member with an entry point), so with `uv sync --all-packages` every boot logs the retirement line. `tests/cli/test_invalid_call_rendering.py` (4 cases) and, once 5.3 stops the root conftest hiding the plugin, `tests/cli/test_run_tags_layers.py` (1 case) assert a clean stderr and are red until 5.1 removes the entry point; outside this repo the line appears only where a stale copy is installed, which is the intent.
  **Evidence:** Call path: `FunctualizeApp.__init__ → _app/boot (plugins step) → PluginLoader.load_all → _retired_message(ep)` skip, before `ep.load()`. Sabotage: the skip disabled (`if False:`) → all 6 guard tests red, including `test_piped_func_job_with_stale_plugin_installed_does_not_block[func]` and `[app]` (the run blocked on the open, unwritten stdin pipe past the 20 s budget); restored with `git checkout --`. Gates: 7 guard tests green; step tier 264 passed / 72 skipped; ruff, format, mypy, lint-imports (7 kept) green; no new import edge.

### Wave 1

- [x] **2.1 Plain presentation** — `_primitives/plain_prompt.py` `PlainPrompter.ask(request)`:
  today's `StdinCollector` wording and layout, values from 1.1; Ctrl-C/EOF → `cancelled()`;
  Q2 → (b): POSIX bounded read via `select` on stdin (loop to newline or budget), `SECRET_INPUT`
  echo-off via `termios` around the same bounded read; elapsed → `timed_out()`. Off POSIX the
  prompt line carries `(no timeout on this platform)`.
  [F] `src/functualize/_primitives/plain_prompt.py` (new), `tests/primitives/test_plain_prompt.py` (new).
  Tests: per intent with a fake stdin (pipe pair); a timeout of 0.2 s with an open, unwritten
  pipe returns `(default, "timeout")` within 1 s; disabled choice by number → re-asks or returns
  the default, never the disabled value; secret never written to the captured stdout.
  Acceptance: tests green; `tests/test_typer_isolation.py` green (stdlib only).
  **Evidence:** Call path: none yet — unwired at this task; 3.1 wires `active_collector → get_stdin_collector → StdinCollector.collect → PlainPrompter.ask`. Sabotage (vacuity): the deadline check disabled (`if False:`) → `test_timeout_on_an_open_unwritten_pipe` red; restored. Gates: 22 plain-prompt tests + `tests/test_typer_isolation.py` + primitives isolation green (114 total in that run); ruff, format, mypy green; no new import edge outside `_primitives → _types`.

- [x] **2.2 One Textual presentation per intent** — `ui/_prompt_widgets.py` `PromptView(Widget)`
  rendering a `PromptRequest` for every intent (layouts from the retired plugin's widgets are
  allowed as reference, semantics only from 1.1), posting `PromptView.Answered(response)`;
  Escape / Ctrl-C → `cancelled()`; fits 40 columns (wraps the question, scrolls choices).
  [F] `src/functualize/ui/_prompt_widgets.py` (new), `tests/ui/test_prompt_view.py` (new),
  `tests/ui/__snapshots__/test_prompt_view/*` (generated).
  Tests: Textual `run_test` pilot per intent asserting the B4 value/source for an answer, empty
  with and without default, cancel; `pytest-textual-snapshot` baselines per intent at 80 and 40
  columns; a secret-typed snapshot contains no secret characters.
  Acceptance: tests green (K-T1).
  **Evidence:** Call path: none yet — hosted by 3.2 (`InlinePromptCollector`), 3.3 (`PromptModal`) and 4.1 (`PromptDock`). Sabotage (vacuity): `_on_input` made to resolve `cancelled()` → 13 of 36 pilot tests red in `tests/ui/test_prompt_view.py` (every typed-answer and empty-answer case on an `Input` intent); restored. Gates: 51 passed (36 pilot + 15 snapshots: 7 intents × 80/40 + one secret-typed; `grep` finds neither the typed secret nor the secret default in any baseline); ruff, format, mypy green; lint-imports 7 kept (`ui → _primitives` edge).

- [x] **2.3 Headless rung uses the shared wording** — `_engine/capabilities/prompt.py`
  `Prompt.ask`: no provider → `prompt_answers.no_owner(filled, "no terminal owner")`.
  [F] `src/functualize/_engine/capabilities/prompt.py`, `tests/context/test_runcontext_prompt.py`.
  Hit set: `git grep -n "No InputProvider registered" -- src tests docs` (re-run; update every hit
  the wording change breaks, add those files to [F] and record the count).
  Tests: required + no host → `InputNotAvailable` containing job, question, `no terminal owner`,
  remedy; with default → `(default, "default")`; no `input` call (spy that fails the test).
  Sabotage: return the default for a required prompt → red. Acceptance: tests green.
  **Evidence:** Hit set re-run: `git grep -n "No InputProvider registered" -- src tests docs` → 1 hit (`prompt.py` itself); no test asserted the old wording, so [F] is unchanged. Call path: `rc.prompts.ask / prompt: Prompt → Prompt.ask → _get_input_provider() is None → prompt_answers.no_owner(filled, NO_TERMINAL_OWNER)` (also reached by the gate strategy through the same `Prompt`). Sabotage: `no_owner` call replaced by `return PromptResponse(filled.default, "default")` → 4 red in `tests/context/test_runcontext_prompt.py` (`TestHeadlessRung::test_required_raises_naming_job_question_reason_and_remedy`, `TestPrompt::test_no_provider_required_no_default_raises`, `::test_no_engine_required_raises`, `TestStdinFallback::test_bare_app_non_tty_still_raises`); restored. Gates: step tier (26 files) 404 passed / 72 skipped; ruff, format, mypy green; `_engine → _primitives` edge, lint-imports 7 kept.

### Wave 2

- [x] **3.1 StdinCollector over PlainPrompter, no global** — `StdinCollector` keeps
  `is_available()` (TTY gate) and delegates `collect` to `PlainPrompter`; `_STDIN_COLLECTOR` and
  the `global` are removed; `get_stdin_collector()` returns a new instance or `None`.
  [F] hit set of `git grep -ln "StdinCollector\|get_stdin_collector" -- src tests` — 4 files at plan
  time: `src/functualize/_engine/capabilities/stdin_collector.py`, `src/functualize/_engine/surface_routing.py`
  (docstring only, if it changes), `tests/context/test_runcontext_prompt.py`, `tests/plugins/test_protocols.py`;
  plus `tests/execution/test_surface_routing.py` for the new stdin-rung test.
  Tests: identity across calls is no longer asserted; stdin rung answers at a TTY (pty pair) and
  is `None` off one. Sabotage (AC-9, stdin rung): make `get_stdin_collector` return `None`
  always → the TTY test red. Acceptance: tests green; `git grep -n "_STDIN_COLLECTOR" -- src` empty.
  **Evidence:** Hit set re-run: `git grep -ln "StdinCollector\\|get_stdin_collector" -- src tests` → 5 files (plan time: 4; drift: `_primitives/plain_prompt.py` from 2.1, docstring only, unchanged here). Edited: `stdin_collector.py`, `tests/execution/test_surface_routing.py`; `surface_routing.py` docstring still accurate, untouched. Call path: `Prompt.ask → app.collector() → surface_routing.active_collector → get_stdin_collector() → StdinCollector.collect → PlainPrompter.ask`. Sabotage (AC-9, stdin rung): `get_stdin_collector` made to return `None` always (`if True:`) → `test_stdin_rung_answers_at_a_terminal` red; restored. `git grep -n "_STDIN_COLLECTOR" -- src` → empty. Gates: 50 passed across the three touched test files; ruff, format green.

- [x] **3.2 H1 inline collector** — `ui/_inline_prompt.py` `InlinePromptCollector` (Textual inline
  app hosting `PromptView`, run with `app.run(inline=True)`; `PlainPrompter` when `TERM=dumb`,
  off the main thread, or stderr not a TTY; `SingleFlight` busy → `no_owner(..., busy)`;
  timeout via `set_timer` → `timed_out()`) and `inline_prompt_session(app)` (push/pop in
  `finally`); export `inline_prompt_session` from `ui/__init__.py`.
  [F] `src/functualize/ui/_inline_prompt.py` (new), `src/functualize/ui/__init__.py`,
  `tests/ui/test_inline_prompt.py` (new), `examples/standalone/showcase/jobs/surfaces.py` (example caller).
  Tests: pilot per intent; `TERM=dumb` → plain path with identical answers (Q5); a prompt from a
  worker thread → plain path, no exception; two concurrent prompts → second is busy (AC-11 H1);
  `NO_COLOR` set → no colour escapes in the rendered segments; session pops on an exception.
  Acceptance: tests green; `uv run lint-imports` green; `tests/test_public_api_surface.py` and
  `tests/test_top_level_exports.py` updated only if they enumerate `functualize.ui` (check, record).
  **Evidence:** `tests/test_public_api_surface.py` and `tests/test_top_level_exports.py` do not enumerate `functualize.ui` (`grep` → 0 hits), so neither changed. Call path at this task: `inline_prompt_session` is reached from `examples/standalone/showcase/jobs/surfaces.py:_run_region_with_inline_prompts` only; the production doors (cold `click_params`, warm `lazy_command`, TUI handoff) are wired by 4.2 / 4.4, whose sabotage covers AC-9 H1. Sabotage (AC-11 H1 busy rung): the `SingleFlight` refusal bypassed → `test_a_second_concurrent_prompt_is_busy` red (the second prompt started a second Textual app over the first); restored. Gates: 21 passed in `tests/ui/test_inline_prompt.py`; showcase example suite 33 passed; ruff, format, mypy green; lint-imports 7 kept.

- [x] **3.3 Threaded bridge; modal and TextualApp on the shared presentation** —
  `ui/_threaded_prompt.py`: the worker-thread bridge (`call_from_thread` show, `threading.Event`
  wait bounded by `request.timeout`, dismiss on timeout, `SingleFlight`), behind a small
  `Protocol` for "show this view / dismiss it" (no implicit `Callable` port). `PromptModal`
  hosts `PromptView` (public constructor unchanged); `TextualApp.collect` uses the bridge.
  [F] `src/functualize/ui/_threaded_prompt.py` (new), `src/functualize/ui/_prompt_modal.py`,
  `src/functualize/ui/textual_app.py`, `tests/ui/test_textual_app.py`, `tests/ui/test_fullscreen_app.py`.
  Hit set: `git grep -ln "PromptModal\|TextualApp" -- src tests examples` (re-run; record).
  Tests: modal answers per intent match 1.1 (H6/H7); unmounted → `(default, "default")` (P9);
  timeout → `(default, "timeout")` and the modal is gone; busy second prompt (AC-11 H6).
  Sabotage (AC-9, H6): skip the `push_surface` in `TTY.run` in a scratch commit → the H6 routing
  test in `tests/ui/test_textual_app.py` red; revert.
  Acceptance: tests green.
  **Evidence:** Hit set re-run: `git grep -ln "PromptModal\\|TextualApp" -- src tests examples` → 13 files (`_prompt_widgets.py` and the showcase `surfaces.py` are new since plan; prose/imports only). Edited: `_threaded_prompt.py` (new), `_prompt_modal.py`, `textual_app.py`, `tests/ui/test_textual_app.py`; `tests/ui/test_fullscreen_app.py` passes unchanged. Call path: `Prompt.ask → active_collector → TextualApp (pushed by TTY.run) .collect → ThreadedPrompt.collect → _ModalPresenter.show_prompt → PromptModal → PromptView`. Sabotage (AC-9, H6): the `push_surface` branch in `TTY.run` disabled → `test_h6_tty_run_routes_the_jobs_prompt_to_the_app_modal` red; (AC-11, H6 busy): the bridge's `SingleFlight` bypassed → `test_a_second_concurrent_prompt_is_busy` red; both restored. Gates: `tests/ui/test_textual_app.py` + `test_fullscreen_app.py` 20 passed; `tests/ui/` 87 passed with all 15 snapshots; ruff, format, mypy green.

### Wave 3

- [x] **4.1 PromptDock (public)** — `ui/prompt_dock.py` `PromptDock(Widget)`: a `PromptCollector`
  that mounts `PromptView` inside itself via the 3.3 bridge, hidden when idle; export from
  `ui/__init__.py`; an `examples/` caller (a `TextualApp` subclass that docks prompts instead of
  using the modal).
  [F] `src/functualize/ui/prompt_dock.py` (new), `src/functualize/ui/__init__.py`,
  `tests/ui/test_prompt_dock.py` (new), one new file under `examples/standalone/showcase/`.
  Tests: pilot: collect from a worker thread, answer by keys, focus returns; busy; timeout;
  40-column snapshot of the docked prompt. Acceptance: tests green; example collected by `examples/` suite.
  **Evidence:** Call path at this task: `examples/standalone/showcase/tests/test_docked_prompts.py:DockedApp.collect → PromptDock.collect → ThreadedPrompt → PromptDock.show_prompt → PromptView` (example caller, collected by the `examples/` suite); the production caller `_cli/tui/panel_prompt.py` is task 4.3. Sabotage (vacuity): `show_prompt` mounts nothing → 4 of 6 dock tests and the example red; restored. Gates: `tests/ui/test_prompt_dock.py` 6 passed (incl. the 40-column snapshot); showcase example suite 34 passed; mypy, lint-imports (7 kept), ruff, format green.

- [x] **4.2 One door decision for the direct CLI** — `app/adapters/surface_gate.terminal_host(app,
  descriptor, *, uses_live, output_format=None)` (context manager; added to `__all__`):
  no terminal → nothing; `wants_stdout_surface` → `stdout_live_session(app, descriptor,
  stderr=<json|ndjson>)`; else `inline_prompt_session(app)`; under `json`/`ndjson` ownership is
  judged on stdin and stderr (spec B5 revised). `ui/stdout_surface.stdout_live_session` gains
  keyword `stderr: bool = False` (passes `Console(stderr=True)`). Both dispatch paths call it.
  [F] `src/functualize/app/adapters/surface_gate.py`, `src/functualize/app/adapters/click_params.py`,
  `src/functualize/app/adapters/lazy_command.py`, `src/functualize/ui/stdout_surface.py`,
  `tests/adapters/test_surface_gate.py`, `tests/cli/test_command_path_surface.py`.
  Hit set: `git grep -n "stdout_live_session\|wants_stdout_surface" -- src` (
  16 lines in 6 files at plan time: `surface_gate.py` (2), `click_params.py` (4), `lazy_command.py` (4),
  `ui/stdout_surface.py` (2), `ui/__init__.py` (2, export unchanged), `_cli/inline_tui.py` (2 — task 4.4).
  Tests: for cold and warm paths (AC-4): TTY + no live → inline collector on the stack during the
  body; live → `StdoutSurface`; piped → nothing pushed and a required prompt raises with no `input`
  call; `requires_tty` → inline collector, never `StdoutSurface`; `--emit-format json` → zone on
  stderr. Sabotage (AC-9, H1): drop the `inline_prompt_session` branch → red on both paths.
  Acceptance: tests green; `uv run lint-imports` green.
  **Evidence:** Hit set re-run: `git grep -n "stdout_live_session\\|wants_stdout_surface" -- src` → 16 lines in 6 files, as at plan time. Call paths: cold `func <job>` → `create_job_click_command.wrapper → terminal_host`; warm `app.cli` → `make_lazy_command.callback → terminal_host`; each → `inline_prompt_session` | `stdout_live_session(stderr=…)` | nothing. Sabotage (AC-9, H1): the inline branch disabled → 5 red (3 `TestTerminalHost` + `test_terminal_run_is_answered_inline_on_both_paths[func]`/`[app]`); per door: the warm `lazy_command` call replaced by `nullcontext()` → `[app]` cases red; the cold `click_params` call replaced → `[func]` and `[app]` red (an `app` cold boot also takes `click_params`); all restored. Deviation: off a terminal the STDOUT zone is still pushed for a live/ambient job (so its final state prints, as before) — its prompts now go to the headless rung (`StdoutSurface._ask` → `prompt_answers.no_owner`) instead of returning a fabricated default; the plan's "no terminal → nothing" holds for every job without a zone. Gates: step tier (67 files) 2086 passed / 138 skipped; ruff, format, mypy, lint-imports (7 kept) green.

### Wave 4

- [x] **4.3 H4 panel collector** — `_cli/tui/panel_prompt.py`: `panel_prompt_window(app, zone)`
  mounts a `PromptDock` before `#output-log`, pushes `_PausingCollector(dock, zone)` (Decorator:
  `zone.pause()`/`resume()` around `collect`), pops and unmounts in `finally`; pushed
  independently of the live zone's degradable push. `PanelLiveZone` gains `pause()`/`resume()`
  (refresh deferred, flushed on resume). `execute_job_sync` enters the window next to
  `_panel_live_zone`.
  [F] `src/functualize/_cli/tui/panel_prompt.py` (new), `src/functualize/_cli/tui/panel_live_zone.py`,
  `src/functualize/_cli/tui/job_execution.py` (one `with` line), `tests/tui/test_panel_prompt.py` (new).
  Tests (AC-2 pilot, AC-11 H4, AC-7 PANEL half): TUI `run_test`, PANEL job prompts, answer in the
  dock; TUI still mounted; exactly one `App` instance for the run; `builtins.input` spy fails the
  test if called; job receives the value; a gate prompt (`TEXT_INPUT` via `PromptGateResolver`)
  answered the same way (R7); live update before/after the prompt both render, the after-update
  only once the prompt closed; cancel closes only the prompt.
  Sabotage (AC-9, H4): remove the push → the `input` spy or the `InputNotAvailable` assertion red.
  Acceptance: tests green; `git diff --stat <base>..HEAD -- src/functualize/_cli/tui/app.py` is
  empty (plan: *Large Class* not grown).
  **Evidence:** Call path: `run_job → (thread worker) execute_job_sync → with _panel_live_zone(...) as zone, panel_prompt_window(app, zone) → push _PausingCollector(PromptDock)`; a job's `rc.prompts.*` → `Prompt.ask → active_collector → _PausingCollector.collect → zone.pause → PromptDock.collect → ThreadedPrompt`. Sabotage (AC-9, H4): the push (and its pop) removed → all 5 tests in `tests/tui/test_panel_prompt.py` red (no dock ever opened, the job's prompt went to the headless rung); restored. `git diff --stat e7b74dcc..HEAD -- src/functualize/_cli/tui/app.py` → empty. Scope drift, disclosed: `ui/_prompt_widgets.py` (2.2) gained `PromptView.on_key` — the TUI's own key dispatcher (`_cli/tui/key_handler.py`, reached from `app.py` `on_key`) consumed Enter/arrows before Textual's bindings, and neither of those files may change here; `_panel_live_zone` now yields its zone (one-line signature change). Gates: step tier (324 files) + `tests/tui_audit` → 6021 passed / 585 skipped; ruff, format, mypy, lint-imports (7 kept) green.

### Wave 5

- [x] **4.4 TUI routing for optional TTY and the handoff door** — `job_execution.run_job`: extract
  `_route_for(app, descriptor)` (`requires_tty` | `optional_tty` | STDOUT → handoff, else PANEL);
  `_cli/inline_tui._run_handoff`: `optional_tty` treated as STDOUT for logging; replace its
  `stdout_live_session` block with `terminal_host` (H5, R6).
  [F] `src/functualize/_cli/tui/job_execution.py`, `src/functualize/_cli/inline_tui.py`,
  `tests/_cli/test_orchestrator_handoff.py`, `tests/tui/test_tui_app.py`.
  Hit set: `git grep -ln "_run_handoff\|request_handoff" -- tests` (6 files at plan time:
  `tests/_cli/{test_builtin_command_pilot,test_builtin_handoff,test_orchestrator_handoff,test_shell_mode}.py`,
  `tests/cli/test_command_path_surface.py`, `tests/tui/test_tui_app.py`; touch only those whose assertions
  change, record which).
  Tests: an optional-TTY job from the TUI calls `request_handoff` and never reaches the worker
  (spy on `execute_job_sync` fails the test, AC-6); a STDOUT-hinted job without `live` gets the
  inline collector after handoff (R6). Acceptance: tests green; `run_job` is shorter than at base
  (`awk` line count recorded).
  **Evidence:** Hit set re-run: `git grep -ln "_run_handoff\\|request_handoff" -- tests` → 6 files, as at plan time; only `tests/_cli/test_orchestrator_handoff.py` changed (the other five pass unchanged: 145 passed across all six). Call paths: `run_job → _route_for → app.request_handoff` (optional TTY, required TTY, STDOUT); `launch loop → _run_handoff → terminal_host → inline_prompt_session | stdout_live_session`. Sabotage (AC-6): the `optional_tty` rung of `_route_for` removed → `test_run_job_hands_off_an_optional_tty_job_and_never_reaches_the_worker` red (the `execute_job_sync` spy fired); (H5/R6): `_run_handoff`'s `terminal_host` replaced by `nullcontext()` → `test_stdout_handoff_without_live_is_answered_by_the_inline_collector` red; both restored. `run_job`: 149 lines at base → 129 at head (`awk` from `def run_job(` to the next top-level `def`). Gates: step tier (324 files) 6023 passed / 585 skipped; ruff, format, mypy, lint-imports (7 kept) green.

### Wave 6 — retirement, references first

- [x] **5.2 Retire from source, catalog and scaffold** — remove the catalog row, the scaffold
  dependency/entry point/README mention, correct `entry_point_groups.py` prose and the
  `plugin_cmd.py` docstring (history line may stay without naming an installable package).
  [F] hit set of `git grep -n "functualize-inline\|functualize_inline" -- src tests/cli tests/scaffold tests/_cli/test_plugin_cmd.py`:
  `src/functualize/_cli/data/plugin_catalog.toml` (1), `_cli/plugin_cmd.py` (2),
  `_cli/scaffold/registry.py` (1), `_cli/scaffold/templates/full-interactivity/{README.md.j2 (1), main.py.j2 (1), pyproject.toml.j2 (2)}`,
  `_primitives/entry_point_groups.py` (1), `tests/_cli/test_plugin_cmd.py` (5),
  `tests/scaffold/test_registry.py` (1), `tests/scaffold/test_full_interactivity_template.py` (4: keep the
  two absence assertions, flip the two presence ones), plus `tests/cli/test_plugin_catalog.py` (0 hits; must still pass).
  Acceptance: those tests green; the grep returns only kept rows.
  **Evidence:** Hit set re-run: 18 hits at execution, as planned plus the loader guard rows from 1.3 (kept). After: the grep returns only the kept rows — `_plugins/loader.py` (guard, 4 lines) and the two absence assertions in `test_full_interactivity_template.py` (:268, :278). Drift, disclosed: (1) `tests/scaffold/test_full_interactivity_template.py::test_entry_points_has_inline` asserted the bare entry-point name `inline`, which the hit-set pattern cannot match — flipped to an absence assertion (three presence assertions flipped, not two); (2) `tests/cli/test_plugin_catalog.py` requires recommended == `[all]`, so the `[all]` line in `pyproject.toml` and its `uv.lock` entry (2 lines) moved here from 5.1. Call path: `func builtin plugins` / `plugin_cmd` → `_cli/data/plugin_catalog.toml`; `func scaffold full-interactivity` → `scaffold/registry.py` + templates. Sabotage: the catalog row re-added → `test_recommended_set_matches_the_all_extra` red; restored. Gates: `tests/cli/test_plugin_catalog.py`, `tests/_cli/test_plugin_cmd.py`, `tests/scaffold` 348 passed; mapper exit 3 (`pyproject.toml`/`uv.lock`), so the wave tier ran instead: `tests/cli tests/_cli tests/scaffold` 3539 passed, 4 failed — exactly the four `test_invalid_call_rendering.py` cases disclosed under 1.3 as transitional until 5.1; `uv lock --check` green.

- [x] **5.3 Retire from the remaining tests** — re-point at an installed workspace plugin or
  delete the assertion. [F] `tests/conftest.py` (1), `tests/_cli/test_builtin_command_pilot.py` (1),
  `tests/_cli/test_manifest.py` (2), `tests/_cli/test_self_management_surfaces.py` (1),
  `tests/spec/test_the_spec_gate_survives_nesting.py` (1), `tests/spec/test_every_declared_group_has_a_reader.py` (1).
  `tests/test_tests_for_diff.py` (4, synthetic path) unchanged. Counts from
  `git grep -c "functualize-inline\|functualize_inline" -- tests` at plan time.
  Acceptance: those files green; conftest change → run the tip tier (mapper exit 3) by dispatch.
  **Evidence:** Counts re-run: `git grep -c` matched the plan (conftest 1, builtin_command_pilot 1, manifest 2, self_management_surfaces 1, spec nesting 1, spec groups 1; `test_tests_for_diff.py` 4 unchanged). After: `tests/` holds only the kept rows (guard test, scaffold absence assertions, synthetic `test_tests_for_diff.py` path). Re-pointed at `functualize-flow-viz` (installed workspace plugin); the conftest entry is deleted with a note pointing at the loader guard. Tests only: no production call path, so no sabotage applies. Gates: the six files plus `tests/cli tests/context tests/execution` → 2896 passed, 5 failed — the four `test_invalid_call_rendering.py` cases and `tests/cli/test_run_tags_layers.py::...test_a_stray_key_beside_the_tags_stays_off_the_run_path[func]`, all asserting an empty stderr and all red only because this environment still installs the workspace's own `functualize-inline` entry point (transitional under 1.3; 5.1 removes it). Mapper exit 3 (conftest): the tip tier runs on the PR's CI after 5.1.

### Wave 7

- [x] **5.1 Tombstone and packaging** (decision B) — delete `plugins/adapters/functualize-inline/{src,tests,examples}`;
  rewrite its `pyproject.toml` (version `0.5.0`, `Development Status :: 7 - Inactive`,
  dependency `functualize[cli]>=<next core version>`, no entry point, hatch `bypass-selection = true`)
  and `README.md` (moved into `functualize[cli]`, uninstall this package,
  `TRANSITIONAL(retire-after-tag)`); keep `LICENSE`, `NOTICE`. Remove it from `[all]` and the
  root `[tool.uv.sources]`; regenerate `uv.lock` and both example locks.
  [F] the plugin directory (15 tracked files → 4), `pyproject.toml` (2 hits), `uv.lock` (5),
  `examples/project/monorepo_children/uv.lock` (1), `examples/project/weather_app/uv.lock` (1).
  Acceptance: `uv lock --check`; `uv build --package functualize-inline` produces a wheel with no
  Python module and no entry point (inspect with `unzip -l`); `uv sync --frozen --all-extras --all-packages` succeeds.
  **Evidence:** Plugin directory: 15 tracked files → 4 (`pyproject.toml`, `README.md`, `LICENSE`, `NOTICE`). `pyproject.toml`: the `[tool.uv.sources]` entry removed here (the `[all]` line already went in 5.2). Locks: `uv.lock` regenerated (the package stays a workspace member, so 3 `functualize-inline` rows remain: member list, package, editable source), both example locks drop their 1 row. Acceptance: `uv lock --check` → resolved, no change; `uv build --package functualize-inline` → `functualize_inline-0.5.0-py3-none-any.whl` holding only `dist-info/{METADATA,WHEEL,RECORD,licenses/LICENSE,licenses/NOTICE}` — no module, no `entry_points.txt`; METADATA `Version: 0.5.0`, `Classifier: Development Status :: 7 - Inactive`, `Requires-Dist: functualize[cli]>=0.4.0`; `uv sync --frozen --all-extras --all-packages` → exit 0, and no `functualize.plugins` entry point from that distribution remains. Deviation, disclosed: the dependency floor is `>=0.4.0` (the workspace's core version), marked `TRANSITIONAL(retire-after-tag)` for the release commit to raise to the published core version — a higher floor fails `uv lock` inside the workspace. Packaging only: no production call path, so no sabotage applies. Gates: wave tier `tests/cli tests/_cli tests/plugins tests/scaffold tests/spec` → 4638 passed / 863 skipped, which clears every transitional failure disclosed under 1.3 and 5.3.

### Wave 8 — PTY acceptance

- [x] **6.1 Direct CLI PTY suite** (AC-1, AC-3, AC-4, AC-10, AC-13 scaffold, K-T2/K-T3/K-T5) —
  pexpect: the shape §1 job answered by keys on cold and warm paths; piped stdin, piped stdout,
  `CI=1` without PTY, MCP-style `app.execute` → no block, no Textual app, no `input`;
  `NO_COLOR`, `TERM=dumb`, Ctrl-C and EOF mid-prompt; 40 columns; `--emit-format json` with
  stdout captured to a file: prompt answered on the PTY, stdout `json.loads`-clean with the value
  and no ANSI/box-drawing/prompt text, the same with flow-viz installed; a scaffolded
  `full-interactivity` project's prompt renders.
  [F] `tests/e2e/test_prompt_routing_pty.py` (new), fixture jobs under `tests/e2e/fixtures/prompt_routing_cli/` (new).
  Acceptance: green except the cells spec AC-7 marks blocked on MCH-309, which are reported red with that reason.
  **Evidence:** `func <file> run` → cold/warm dispatch → `terminal_host` →
  `inline_prompt_session` → `InlinePromptCollector.collect`; the no-owner path
  reaches `prompt_answers.no_owner`. Real PTY suite: 16 passed (`--run-slow`),
  covering destructive confirm and selection by keys, cold/warm, `TERM=dumb`,
  `NO_COLOR`, CI on a PTY, 40 columns, Ctrl-C, EOF on the plain terminal path,
  three pipe/CI combinations with stdin left open, no `input`/Textual app in
  headless children, embedder `app.execute`, defaults, JSON stdout with and
  without an eligible flow-viz construct, and a generated interactive job.
  Sabotage after commit: disconnecting `terminal_host`'s `_owns_terminal`
  branch made both cold and warm PTY cases red; restored.
  Gates: default `tests-for-diff` exits 3 because earlier waves changed
  `pyproject.toml`; `--base HEAD` selected this new PTY file and the required
  step command exited 0 (16 skipped by the fast profile). `ruff check` pass;
  `ruff format --check` 1847 files formatted; `mypy src/` with cli/keychain
  extras 429 files clean; `lint-imports` 7 kept, 0 broken.

- [x] **6.2 Inline TUI PTY suite** (AC-2 PTY half, AC-5, AC-6, AC-7) — bare `func`: PANEL prompt
  by keys; STDOUT-hinted job → H2 stdout-zone prompt after handoff (typed intents red until MCH-309);
  `tty: TTY` → modal while the TUI draws
  nothing; optional TTY: with and without `tty.run`, TUI returns both times; live in PANEL and
  STDOUT (STDOUT typed answers red until MCH-309).
  [F] `tests/e2e/test_tui_prompt_routing_pty.py` (new), fixtures under `tests/e2e/fixtures/prompt_routing_tui/` (new).
  Acceptance: as 6.1.
  **Evidence:** Bare `func` → `run_job` PANEL with `PromptDock`, or `request_handoff` →
  `_run_handoff` → `terminal_host` → H2 `StdoutSurface` for an explicit STDOUT hint;
  `tty.run` pushes the job's modal for its own window. Real PTY suite: 8 passed,
  2 strict xfails (MCH-309 select semantics) with `--run-slow`. The H2 text test
  distinguishes the zone's bare prompt from the stdin fallback's default hint;
  direct CLI optional TTY returns a handle, piped CLI returns `None` without
  blocking. Sabotage after commit: disconnecting `_run_handoff` from
  `terminal_host` made `test_stdout_handoff_uses_h2_zone_for_text_prompt` red
  (`handoff missed the H2 stdout zone`); restored. Gates: default mapper exits
  3 (earlier `pyproject.toml` edit); `--base HEAD` step tier exits 0 (10 slow
  skips); `ruff check`, `ruff format --check` (1849 files), mypy (429 files),
  lint-imports (7 kept, 0 broken) green.

### Wave 9 — documentation

- [x] **7.1 User docs and record** (AC-14) — `docs/guides/interactivity.md` (routing table = B2;
  timeout on the plain fallback and its platform note; `--emit-format` prompts on stderr;
  `tty: TTY | None` vs `live` one-liner), `docs/guides/plugins.md` (:501, :523; registered
  collectors answer only with no host), `docs/contributing.md` (:88), `CHANGELOG.md` `[Unreleased]`,
  `plugins/PUBLISHING.md` (rows :112/:208/:253 → tombstone row marked `TRANSITIONAL(retire-after-tag)`; counts stay until the tag).
  [F] those five files. Acceptance: `uv run pytest tests/skills/ -q`; every python block in
  `docs/guides/interactivity.md` passes `ast.parse`.
  **Evidence:** The user guide now follows the H1–H8 host table, plain timeout,
  stderr machine-output rule and optional TTY distinction. Plugin and publishing
  records name the inactive tombstone. Docs only: no production call path, so
  sabotage does not apply. `tests/skills/`: 80 passed, 4 skipped (also with
  `-n auto`); all five Python blocks parse. The diff mapper selected no tests
  for documentation, so the declared `tests/skills/` tier ran explicitly.
  `ruff check`, `ruff format --check` (1849 files), mypy (429 files) green;
  no import edge added.

- [x] **7.2 Contributor docs** — `contributor/architecture/interactivity-model.md` (routing table
  :65-75 and :115), codemaps `modules.md` (:38 new ui names, :153), `entry-points.md` (:27),
  `contributor/reference/code-map.md` (:261), `contributor/reference/testing-strategy.md` (:142),
  `.spec/ARCHITECTURE.md` (:369, :378), `AGENTS.md` (:50, :255, :331), `CONTRIBUTING.md` (:55),
  `.agents/skills/release/SKILL.md` (:414), `.agents/skills/release/references/release-checklist.md` (:218).
  [F] those eleven files (hit set of spec B9 contributor row + the three codemap contradictions in plan §1).
  Acceptance: `uv run pytest tests/test_contributor_docs.py tests/skills/ -q` green.
  **Evidence:** Updated the host routing table, public `ui` names, codemaps,
  inactive plugin references, architecture and release instructions. The
  enumerated scope contains ten distinct files (the task's "eleven" count was
  a typo); no extra file was changed. Docs only: no production call path, so
  sabotage does not apply. Explicit step tier `tests/test_contributor_docs.py`
  plus `tests/skills/`: 91 passed, 4 skipped with `-n auto`; the diff mapper
  selects no tests for docs. `ruff check`, `ruff format --check` (1849 files),
  mypy (429 files) green; no import edge added.

### Wave 10 — checkpoint

- [x] **8.1 Feature verification** — (a) AC-12/K-T6: run 2.2, 3.2, 4.1, 4.3, 6.1, 6.2 with
  `uv run --with textual==8.0` and with the latest Textual; record both versions. (b) AC-9: list
  each rung's sabotage commit/test from 1.3, 2.3, 3.1, 3.2, 3.3, 4.2, 4.3. (c) AC-13:
  `git grep -n "functualize-inline\|functualize_inline" -- . ':!CHANGELOG.md' ':!graphify-out' ':!.spec/features'`
  returns only the kept rows (loader guard + its test, tombstone dir, its PUBLISHING row, the
  scaffold absence assertions, the synthetic path in `test_tests_for_diff.py`, the `plugin_cmd.py`
  history line if kept). (d) AC-15 gates and `tests/test_typer_isolation.py`. (e) AC-16
  dead-code delta classified. (f) regenerate `graphify-out/graph.json` (`graphify extract . --code-only`).
  [F] `graphify-out/graph.json`; no source edits — a failure reopens the task that owns it.
  **Evidence:** AC-12: the six declared suites under Textual 8.0.0 and the
  freshly resolved latest 8.2.8 each gave 107 passed, 2 strict xfails
  (STDOUT select semantics pending MCH-309), 16 snapshots passed. AC-9 sabotage
  records (commit → red test): 1.3 `2e9fc274` → six retired-plugin guard
  tests; 2.3 `c5004b62` → four required-no-owner prompt tests; 3.1 `35370712`
  → `test_stdin_rung_answers_at_a_terminal`; 3.2 `25238302` →
  `test_a_second_concurrent_prompt_is_busy`; 3.3 `055db2f9` →
  `test_h6_tty_run_routes_the_jobs_prompt_to_the_app_modal`; 4.2 `bbb100b0`
  → `test_terminal_run_is_answered_inline_on_both_paths[func/app]` and three
  gate tests; 4.3 `e59696f1` → all five `tests/tui/test_panel_prompt.py`
  cases. Each sabotage was restored in its task. AC-13: retained-name grep
  contains only tombstone/lock metadata, the loader guard, tests (including
  scaffold absence and synthetic paths), and historical or transitional
  documentation; no active inline plugin entry point. AC-15: `ruff check`,
  `ruff format --check` (1849 files), mypy with cli/keychain extras (429 files),
  lint-imports (7 kept, 0 broken), `tests/test_typer_isolation.py` (10 passed)
  green. AC-16: dead-code delta from `2901c3ab` found 10 `NEW_DEAD`, all
  KNOWN dynamically discovered fixture job functions (2 CLI, 8 TUI), 0
  UNMARKED; advisory only. Graph regenerated with `graphify extract .
  --code-only`: 11870 nodes, 27646 edges, 350 communities; six SQL files
  contributed no AST nodes because the optional SQL parser is absent. This
  task changes no source. Verification only: no new production call path or
  sabotage applies. The diff mapper selects no tests for the graph artifact;
  the six declared suites ran explicitly instead.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3"] },
    { "id": 1, "tasks": ["2.1", "2.2", "2.3"] },
    { "id": 2, "tasks": ["3.1", "3.2", "3.3"] },
    { "id": 3, "tasks": ["4.1", "4.2"] },
    { "id": 4, "tasks": ["4.3"] },
    { "id": 5, "tasks": ["4.4"] },
    { "id": 6, "tasks": ["5.2", "5.3"] },
    { "id": 7, "tasks": ["5.1"] },
    { "id": 8, "tasks": ["6.1", "6.2"] },
    { "id": 9, "tasks": ["7.1", "7.2"] },
    { "id": 10, "tasks": ["8.1"] }
  ]
}
```
