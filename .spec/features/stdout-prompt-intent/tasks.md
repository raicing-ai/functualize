## Tasks — typed prompt answers on the stdout surface and the stdin fallback

Read with `spec.md`, `contracts.md` and `plan.md`. Each task: **[F]** files (the hit set of
its gate or of the serena reference query that found them), **Do**, **Gate** (run at
authoring and again at completion), **Reach** (the production call path to name and break
before `[x]`). Commit before every sabotage. Every wave ends with:

```
uv run ruff check src/ tests/ && uv run ruff format --check src/ tests/
uv run mypy src/
uv run lint-imports
uv run pytest -n auto -q --no-header $(.agents/skills/test-tiers/scripts/tests-for-diff)
```

Commit messages carry no tracker key, no URL and no `Co-authored-by` for a model or agent.

---

### Wave 0 — carry the prerequisites verbatim

- [ ] **T0.1 Carry the four `523ecace` files byte-for-byte.**
  - **[F]** `src/functualize/_primitives/prompt_answers.py`,
    `src/functualize/_primitives/plain_prompt.py`,
    `tests/primitives/test_prompt_answers.py`, `tests/primitives/test_plain_prompt.py`.
  - **Do:** first verify none exists on the base (`git ls-tree origin/master -- <4 paths>`
    prints nothing). If any already landed, carry only the missing ones and record it here.
    Then `git checkout 523ecace -- <4 paths>`. One commit, nothing else in it.
  - **Gate:** `git diff 523ecace -- <4 paths>` is empty; the two test files pass;
    `lint-imports` is green.
  - **Reach:** none yet (no production caller); declared TRANSITIONAL until T4.1/T4.2.

### Wave 1 — independent foundations

- [ ] **T1.1 Correct the one carried fixture (D1, P11, AC-12).**
  - **[F]** `tests/primitives/test_prompt_answers.py` (one test,
    `test_timeout_returns_the_default_labelled_timeout`).
  - **Do:** give the `SELECT` request `choices=CHOICES`, so `default="eu"` is an enabled
    choice. Own commit, its message stating the reason (D1).
  - **Gate:** `git diff 523ecace -- tests/primitives/test_prompt_answers.py` touches only
    that test; the file passes.
- [ ] **T1.2 Prompt authority in the door policy (P-1, S6, C7).**
  - **[F]** `src/functualize/_types/run_request.py`, `tests/types/test_run_request.py`.
  - **Do:**
    - add `SurfacePolicy.prompt_authority` (`terminal` / `headless` / `inherit`, with the
      per-door values in plan §6.3);
    - add `RunRequest.prompt_authority: Literal["terminal","headless"] | None = None`,
      excluded from `__hash__` and never set by `request_from_envelope`;
    - add `resolve_prompt_authority(request, parent)`: pure, and an unresolvable `inherit`
      becomes `headless`;
    - add `is_machine_format(fmt)`;
    - check that `nested_request` copies the field (it copies by `replace`).
  - **Gate:** the totality test covers the new field (`RUN_SURFACES - set(SURFACE_POLICY)`
    is empty). New table test: each door's authority. Property test: `nested_request` keeps
    the parent's resolved authority at any depth. `request_from_envelope({...,
    "prompt_authority": "terminal"})` leaves it `None`.
  - **Reach:** consumed by T5.2.

### Wave 2 — shared answer corrections

- [ ] **T2.1 Request validation boundary and secret reason (D1, S4, C3, C4).**
  - **[F]** `src/functualize/_primitives/prompt_answers.py`,
    `tests/primitives/test_prompt_request_validation.py` (new).
  - **Do:**
    - add `validate_request(request)`: `SELECT`/`MULTI_SELECT` defaults against effective
      enabled values, every multi-select item checked, `None` allowed, `[]` allowed;
      `ValueError` text per C4;
    - call it first in `empty`, `timed_out` and `no_owner`;
    - add `SECRET_ECHO_UNAVAILABLE`;
    - relabel the docstring's foreign "spec B4–B6 / contracts C6" references as
      `core-terminal-prompt-routing`'s.

    Separate commits: validation, reason, relabel.
  - **Gate:** the new tests cover every S4 `MULTI_SELECT` row and the `SELECT` cases, value
    and source asserted separately. The carried test files still pass (after T1.1).
  - **Reach:** via T3.1 (presenter), T6.1 (`Prompt.ask`), T5.1 (no owner).

### Wave 3 — shared presentation corrections

- [ ] **T3.1 Plain presenter: validate first; secret echo-first; Windows no-echo (S5, AC-8).**
  - **[F]** `src/functualize/_primitives/plain_prompt.py`,
    `tests/primitives/test_plain_prompt_secret.py` (new).
  - **Do:**
    - `ask()` calls `validate_request` before writing anything;
    - for `SECRET_INPUT` on a terminal, establish echo suppression **before** writing the
      question: POSIX via `termios`; Windows console via an `msvcrt` no-echo line read
      (unbounded; B5 note);
    - when it cannot be established, read nothing and return `no_owner(request,
      SECRET_ECHO_UNAVAILABLE)` (default or `InputNotAvailable`);
    - restore in `finally` on answer, empty, cancel, timeout and exception;
    - a non-terminal stream keeps the carried behavior (carried test unchanged).
  - **Gate:**
    - POSIX `pty` tests: `tcgetattr` equal before and after on each exit; nothing echoed.
    - A fake tty whose `tcsetattr` raises is never read and the question is never written.
    - The Windows path runs with `msvcrt` substituted and asserts no echo and Ctrl-C →
      cancelled.
    - The carried `test_plain_prompt.py` passes unchanged.
  - **Reach:** `StdinCollector.collect` → `PlainPrompter.ask` (T4.1);
    `StdoutSurface.collect` → `PlainPrompter.ask` (T4.2).

### Wave 4 — the two collectors

- [ ] **T4.1 `StdinCollector` on the shared presenter; no singleton (S1, S6, C7, C8).**
  - **[F]** `src/functualize/_engine/capabilities/stdin_collector.py`,
    `tests/plugins/test_protocols.py`, `tests/engine/test_stdin_collector_shared.py` (new).
  - **Do:**
    - `StdinCollector(stdin=None, out=None)` exposes `prompt_output`, and `collect`
      delegates to `PlainPrompter(stdin, out)`;
    - delete the per-intent handlers, `getpass` and the `_STDIN_COLLECTOR` cache;
    - keep `get_stdin_collector()` building a fresh instance on each call, marked
      `# TRANSITIONAL(T5.1)` (it is deleted when the router builds the fallback itself);
    - `is_available(stdin, out)` checks the given pair.
  - **Gate:**
    - `rg -n "_STDIN_COLLECTOR|getpass" src/functualize/_engine/capabilities/stdin_collector.py`
      returns 0 lines;
    - the new tests assert S1 per intent through the collector and its `prompt_output`;
    - `rg -n "get_stdin_collector" src` hits only its definition and `surface_routing.py`,
      both removed in T5.1.
  - **Reach:** `active_collector` fallback (T5.1). Sabotage (4).
- [ ] **T4.2 `StdoutSurface` window, stream binding and typed answers (S1, S7, S8, C5).**
  - **[F]** `src/functualize/ui/stdout_surface.py`, `tests/ui/test_stdout_surface.py`,
    `tests/ui/test_stdout_surface_ownership.py` (new).
  - **Do:**
    - `stdout_live_session(app, descriptor=None, *, stderr=False)`, with the signature
      identical to `523ecace`; the surface's `prompt_output` is its console file;
    - `collect`:
      1. `SingleFlight`; a busy second prompt goes to `no_owner(…, TERMINAL_BUSY)`;
      2. `validate_request`;
      3. pause the live zone;
      4. `PlainPrompter(sys.stdin, console.file).ask`;
      5. in `finally`: flush held lines in order, one live refresh, release the slot;
    - while the window is held, `handle_event`/`write` append to a per-instance held list
      and construct refreshes set a dirty flag, under one per-instance lock;
    - delete `_ask`.
  - **Gate:** AC-9 (a)–(d) as four separate tests; producers return within the no-block
    budget during an open prompt; AC-3 for `StdoutSurface.collect` (a required request with
    no eligible pair, called directly, neither reads nor defaults).
  - **Reach:** R1/R2/R3 via `stdout_live_session` (T7.1, T7.2). Sabotage (1), (5).

### Wave 5 — routing and the engine's authority

- [ ] **T5.1 Eligibility contract in the router (D2, S6, C7).**
  - **[F]** `src/functualize/_engine/surface_routing.py`, `src/functualize/_types/protocols.py`
    (`EngineHost.collector`), `src/functualize/app/core.py` (`FunctualizeApp.collector`),
    `tests/execution/test_surface_routing.py`, `tests/execution/test_prompt_eligibility.py`
    (new).
  - **Do:**
    - `active_collector(app, request)`: authority from `request.prompt_authority` (`None` →
      headless only); the pair from `is_machine_format(request.output_format)`;
    - terminal-dependent collectors need terminal authority and a TTY pair; under machine
      formats they also need `prompt_output` with `fileno() == sys.stderr.fileno()`;
    - the fallback is `StdinCollector(sys.stdin, pair_out)` when eligible;
    - order unchanged;
    - `collector(request=None)` on the host protocol and the app; delete `get_stdin_collector`;
    - until wave 6 lands, `request is None` keeps today's rule (normal pair, terminal
      authority), marked `# TRANSITIONAL(T7.3)`, so the callers not yet migrated keep
      working between waves.
  - **Gate:**
    - unit matrix: door family × format × pair TTY-ness × collector kind (headless; terminal
      without `prompt_output`; terminal with a stderr `prompt_output`; terminal with a stdout
      `prompt_output`) → the expected collector or `None`, compositional rather than
      exhaustive;
    - `rg -n "\.collector\(\)" src` is tracked to 0 by T7.3.
  - **Reach:** `Prompt._get_input_provider` → `host.collector(request)` (T6.1). Sabotage
    (3), (8), (9).
- [ ] **T5.2 The engine resolves authority once per run (P-1, F1).**
  - **[F]** `src/functualize/_engine/executor.py` (`JobExecutionEngine.run` only),
    `tests/engine/test_prompt_authority_resolution.py` (new).
  - **Do:** in `run()`, `request = resolve_prompt_authority(request)` before
    `_ensure_scope`, so every `RunContext._parent_request`, `context.request` and child built
    by `nested_request` carries it.
  - **Gate:**
    - each door family resolves as tabled;
    - `http` → `rc.invoke` child → `rc.invoke_parallel` grandchild (worker thread) all
      `headless`;
    - `func.job` → workflow step → dependency all `terminal`;
    - `git diff --numstat ccdf2bf0 -- src/functualize/_engine/executor.py` adds ≤ 6 net
      lines across T5.2 + T6.2.
  - **Reach:** `engine.run` is the one entry.

### Wave 6 — every in-run caller passes its request

- [ ] **T6.1 `Prompt` (C1, C3, D1).**
  - **[F]** `src/functualize/_engine/capabilities/prompt.py`,
    `tests/context/test_prompt_properties.py`, `tests/context/test_runcontext_prompt.py`.
  - **Do:** `ask`: `validate_request` first, then `host.collector(rc._parent_request)`;
    when there is no provider, `prompt_answers.no_owner(filled, NO_TERMINAL_OWNER)`.
  - **Gate:** the old "No InputProvider registered" text is gone
    (`rg -n "No InputProvider registered" src` returns 0); the existing tests pass with their
    `app.collector` stubs taking the request.
  - **Reach:** `rc.prompts.*`.
- [ ] **T6.2 Missing-config and sudo prompts.**
  - **[F]** `src/functualize/_engine/executor.py` (`_resolve_prompt_capability` and its two
    callers), `src/functualize/_engine/capabilities/shell.py`,
    `tests/config/test_missing_config_prompt.py`,
    `tests/group_options/test_group_options_missing_prompt.py`.
  - **Do:** `_resolve_prompt_capability(request)`; pass `context.request` and
    `ctx.context.request`. No change to *when* missing-config prompting happens (out of
    scope, S9).
  - **Gate:** the existing tests pass with the run's authority; a wire-door run with a
    missing promptable field refuses instead of prompting at the process TTY.
- [ ] **T6.3 Agent steps.**
  - **[F]** `src/functualize/_engine/agent_step.py`, `tests/workflow/test_agent_step_walk.py`.
  - **Do:** `_collector(ctx.request)`.
  - **Gate:** the existing tests pass, plus one wire-door case.
- [ ] **T6.4 Prompt gates.**
  - **[F]** `src/functualize/_gate/_context.py`, `src/functualize/_gate/_registry.py`,
    `src/functualize/_gate/prompt_strategy.py`, `src/functualize/_engine/gate_service.py`,
    `src/functualize/_engine/effect_recovery.py`,
    `src/functualize/_engine/workflow_walker.py`,
    `src/functualize/_engine/workflow_runner.py`, `src/functualize/_app/boot.py`,
    `tests/plugins/test_prompt_gate_strategy.py`,
    `tests/plugins/test_prompt_gate_strategy_properties.py`,
    `tests/cli/test_prompt_gates_actually_prompts.py`.
  - **Do:** thread the runner's `self._request` to `GateContext.run_request`; the factory
    becomes `collector_factory(app, request)`; the walker takes the request and derives
    `prompt_gates` from it.
  - **Gate:**
    - the existing tests pass;
    - `rg -n "collector_factory\(self\._app\)" src` returns 0;
    - a machine-format gate prompt goes to stderr.

### Wave 7 — doors

- [ ] **T7.1 Cold and warm doors open the surface from the built request (F3, P5, C6).**
  - **[F]** `src/functualize/app/adapters/lazy_command.py`,
    `src/functualize/app/adapters/click_params.py`, `tests/adapters/test_request_builder.py`.
  - **Do:** build the request first, then `stdout_live_session(app, descriptor,
    stderr=is_machine_format(request.output_format))`. No `ctx.obj` read in the doors.
  - **Gate:**
    - `rg -n "stdout_live_session\(" src/functualize/app/adapters` returns 2 lines, each
      passing `stderr=`;
    - an ambient-only format and a foreign-app ambient dict both resolve through
      `build_request` (AC-4 parts).
  - **Reach:** `func <job>` cold and warm. Sabotage (2).
- [ ] **T7.2 Handoff opens from its own request (P6).**
  - **[F]** `src/functualize/_cli/inline_tui.py`.
  - **Do:** open the surface after building `RunRequest(surface="tui.shell")`, from its
    format (normal).
  - **Gate:** `rg -n "stdout_live_session\(" src/functualize/_cli/inline_tui.py` returns 1
    line, after `RunRequest(`.

- [ ] **T7.3 Remove the transitional `None` rule (fail closed).**
  - **[F]** `src/functualize/_engine/surface_routing.py`,
    `tests/execution/test_surface_routing.py`.
  - **Do:** `request=None` now means headless collectors only; delete the
    `TRANSITIONAL(T7.3)` branch.
  - **Gate:** `rg -n "TRANSITIONAL\(T7.3\)|\.collector\(\)" src` returns 0 lines; one test
    asserts that a terminal-dependent collector is not returned for `None`.

### Wave 8 — acceptance witnesses (independent of the implementation as oracle)

- [ ] **T8.1 AC-1 PTY, cold and warm.** **[F]** `tests/e2e/test_stdout_prompt_intent_pty.py`,
  `tests/e2e/fixtures/stdout_prompt_intent/jobs.py` (new).
- [ ] **T8.2 AC-2 redirect/headless.** **[F]** `tests/integration/test_stdout_prompt_redirect.py`
  (new); asserts exit 2, the message parts, stdin bytes left unread, no block.
- [ ] **T8.3 AC-3 + AC-7 all paths.** **[F]** `tests/execution/test_prompt_paths.py` (new):
  every S4 row through terminal answer, empty, timeout, busy and no owner, normal and machine,
  with spies proving nothing was drawn or read before a `ValueError`.
- [ ] **T8.4 AC-4 machine streams, ambient, sequential and concurrent (owner item 2).**
  - **[F]** `tests/e2e/test_machine_format_prompt_streams.py`,
    `tests/execution/test_prompt_authority_concurrency.py` (new).
  - **Concurrent cases:**
    - two `app.execute` threads (`json` and `auto`, both terminal doors) each prompt on
      their own pair's stream;
    - an `http`-door run concurrent with a terminal run never gets a terminal collector;
    - `rc.invoke_parallel` children inherit the root's authority on worker threads.
- [ ] **T8.5 AC-5 handoff.** **[F]** `tests/e2e/test_handoff_prompt_pty.py` (new).
- [ ] **T8.6 AC-6 + AC-14 (a)–(g), legacy plugin installed and active.**
  **[F]** `tests/e2e/test_prompt_eligibility_plugin.py` (new); stdout is a separate PTY for
  (b).
- [ ] **T8.7 AC-8 secrets end-to-end (POSIX PTY; machine format too).**
  **[F]** `tests/e2e/test_secret_prompt_pty.py` (new).

### Wave 9 — sabotage, compatibility, platform, docs

- [ ] **T9.1 AC-10 sabotage (1)–(9).**
  - **[F]** `.spec/features/stdout-prompt-intent/tasks.md` (record only).
  - **Do:** for each mutation, commit-first, run the named witness, record red, restore.
- [ ] **T9.2 AC-11 Textual floor and latest.** **[F]** none (record). Run the T8.1, T8.4,
  T8.5, T8.6 and T4.2 selection with `textual==8.0` and the latest; name both versions.
- [ ] **T9.3 Windows no-echo in CI (owner item 5).**
  - **[F]** `.github/workflows/keyring-platforms.yml`.
  - **Do:** a `windows`-only step running `tests/primitives/test_plain_prompt_secret.py`.
  - **Gate:** the step runs on the PR.
- [ ] **T9.4 Docs.**
  - **[F]** `docs/guides/interactivity.md`, `CHANGELOG.md`.
  - **Do:**
    - the typed answers table;
    - machine-format stderr prompting;
    - wire doors never prompt;
    - the `prompt_output` attribute for collector authors;
    - the invalid-default `ValueError`;
    - F5: an `examples/` caller for `stdout_live_session(stderr=)` or a recorded exemption.

### Wave 10 — checkpoint

- [ ] **T10.1 Full gates and audits.**
  - the five checks;
  - the tip tier dispatched to CI;
  - `uv run python .github/scripts/dead_code_delta.py ccdf2bf0 HEAD` (KNOWN/UNMARKED
    classified);
  - `git diff --stat ccdf2bf0 -- src/functualize/_types/interactivity.py` is empty (C2);
  - no wire-schema diff (C9).
- [ ] **T10.2 Hand-off.** Independent cross-family review, then separate QA (AC-13). Not
  performed by the implementer.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["T0.1"] },
    { "id": 1, "tasks": ["T1.1", "T1.2"] },
    { "id": 2, "tasks": ["T2.1"] },
    { "id": 3, "tasks": ["T3.1"] },
    { "id": 4, "tasks": ["T4.1", "T4.2"] },
    { "id": 5, "tasks": ["T5.1", "T5.2"] },
    { "id": 6, "tasks": ["T6.1", "T6.2", "T6.3", "T6.4"] },
    { "id": 7, "tasks": ["T7.1", "T7.2", "T7.3"] },
    { "id": 8, "tasks": ["T8.1", "T8.2", "T8.3", "T8.4", "T8.5", "T8.6", "T8.7"] },
    { "id": 9, "tasks": ["T9.1", "T9.2", "T9.3", "T9.4"] },
    { "id": 10, "tasks": ["T10.1"] },
    { "id": 11, "tasks": ["T10.2"] }
  ]
}
```
