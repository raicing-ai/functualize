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

- [x] **T0.1 Carry the four `523ecace` files byte-for-byte.**
  - **[F]** `src/functualize/_primitives/prompt_answers.py`,
    `src/functualize/_primitives/plain_prompt.py`,
    `tests/primitives/test_prompt_answers.py`, `tests/primitives/test_plain_prompt.py`.
  - **Do:** first verify none exists on the base (`git ls-tree origin/master -- <4 paths>`
    prints nothing). If any already landed, carry only the missing ones and record it here.
    Then `git checkout 523ecace -- <4 paths>`. One commit, nothing else in it.
  - **Gate:** `git diff 523ecace -- <4 paths>` is empty; the two test files pass;
    `lint-imports` is green.
  - **Reach:** none yet (no production caller); declared TRANSITIONAL until T4.1/T4.2.

  - **Done (`26c7f74e`).** `git ls-tree origin/master` printed nothing for the four paths, so all four were carried. `git diff 523ecace -- <4 paths>` was empty at that commit; the two test files passed (71); `lint-imports` 7 kept. Declared TRANSITIONAL until T4.1/T4.2 (no production caller).
### Wave 1 — independent foundations

- [x] **T1.1 Correct the one carried fixture (D1, P11, AC-12).**
  - **[F]** `tests/primitives/test_prompt_answers.py` (only
    `test_timeout_returns_the_default_labelled_timeout`).
  - **Do:** give the `SELECT` request `choices=CHOICES`. Own commit, with the reason in its
    message. If M-1 = (b), the `MULTI_SELECT` empty-answer row is corrected in a further own
    commit inside T2.1, not here.
  - **Gate:** the diff against `523ecace` touches only that test; the file passes.
  - **Done (`4468fa6c`).** Only `test_timeout_returns_the_default_labelled_timeout` changed (`choices=CHOICES`); the file passes.
- [x] **T1.2 Interaction grant and door policy (P-1, S-3, C10, S6, R2).**
  - **[F]** `src/functualize/_types/run_request.py`, `tests/types/test_run_request.py`,
    `tests/types/test_interaction_grant.py` (new).
  - **Do:**
    - `SurfacePolicy.prompt_authority` with `app.parallel` = `inherit`;
    - `InteractionGrant(terminal, lineage)`, frozen;
    - `RunRequest.interaction`, with `compare=False`, not in `__hash__`, not set by
      `request_from_envelope`;
    - `resolve_interaction(request, *, ambient=None)`: intersect with the door policy, fail
      closed, idempotent; `ambient` is consulted only for root doors with no grant, and only
      lowers;
    - `interaction_scope(grant)` (`@contextmanager`, `ContextVar` set/reset by token, the
      `_types/discovery_report.py:158-167` shape) and `current_interaction()`;
    - `is_machine_format`.
  - **Gate (early witnesses):**
    - totality covers every door;
    - property test: at any depth, a nested grant never has more eligibility than its root;
    - a supplied terminal grant on an `http` door resolves non-eligible;
    - an envelope carrying an `interaction` key leaves it `None`;
    - equal requests with different grants compare equal and hash equal;
    - `interaction_scope` restores the previous value after an exception, and nested scopes
      restore in LIFO order;
    - `asyncio.to_thread` sees the scope; a `ThreadPoolExecutor.submit` worker does not.
  - **Reach:** consumed by T5.2 and T2.2.

  - **Done (`4faee9af`).** Every gate witness is in `tests/types/test_interaction_grant.py`. Sabotage (11) run early: `terminal = supplied.terminal` (no intersection) turned 6 tests red (`test_a_supplied_terminal_grant_on_a_wire_door_resolves_non_eligible[*]`); restored. **Deviation (stricter, never more permissive):** at a root door the ambient grant also narrows a grant the request already carries (`test_ambient_also_narrows_a_grant_supplied_at_a_root_door`), so a grant minted outside a headless run cannot escalate inside it. Reach: consumed by T2.2 (`with_interaction`) and T5.2 (`engine.run`).
### Wave 2 — shared answers, public helper, host protocol

- [x] **T2.1 Request validation boundary (D1, S4, C3, C4).**
  - **[F]** `src/functualize/_primitives/prompt_answers.py`,
    `tests/primitives/test_prompt_request_validation.py` (new).
  - **Do:**
    - `validate_request`, called first in `empty`, `timed_out` and `no_owner`;
    - `SECRET_ECHO_UNAVAILABLE`;
    - docstring relabel.

    - **M-1 (b), its own commit:** `empty()` for `MULTI_SELECT` returns a declared valid
      default with `"default"`, else `([], "user")`. The carried test row
      `(PI.MULTI_SELECT, ["eu"], ([], "user"))` becomes `(["eu"], "default")` in that same
      separately identified commit, with the decision cited in the message.

    Separate commits.
  - **Gate:** every S4 row, with value and source asserted separately; the carried files pass
    with exactly the two corrections T1.1 and M-1.
  - **Done.** `2b48e202` (validate_request, `SECRET_ECHO_UNAVAILABLE`), `297e4bf2` (docstring relabel), `0979bc61` (M-1 (b): `empty()` for `MULTI_SELECT` and the carried row `(MULTI_SELECT, ["eu"]) → (["eu"], "default")` in one identified commit). `answer()` also validates first, and a blank typed multi-select answer is the empty answer. S4 rows in `tests/primitives/test_prompt_request_validation.py`; the carried files differ from `523ecace` only by T1.1 and M-1.
- [x] **T2.2 Public `with_interaction` for `_cli` doors (C10).**
  - **[F]** `src/functualize/app/utils.py`, `tests/app/test_with_interaction.py` (new).
  - **Gate:** returns a request whose grant equals `resolve_interaction`'s; `_cli` imports
    only `functualize.app.utils` (`lint-imports`).
  - **Done.** `with_interaction` resolves with `ambient=current_interaction()`, so inside a headless run it cannot mint a terminal grant. Reach: T8.2/T8.3.
- [x] **T2.3 Host protocol: lineage-bound pushes, request-aware selection, terminal owner
  (C11).**
  - **[F]** `src/functualize/_types/protocols.py`, `src/functualize/app/core.py`,
    `src/functualize/_primitives/terminal_owner.py` (new),
    `tests/app/test_app_terminal_owner.py` (new),
    `tests/primitives/test_terminal_owner.py` (new).
  - **Do:**
    - `push_surface(surface, *, lineage=None)`; stack entries keep the lineage;
    - `collector(request=None)` and `live_zone(request=None)`; `None` keeps today's behavior,
      marked `# TRANSITIONAL(T9.1)`;
    - `TerminalOwner(stdin)`, used as `with owner.claim() as state:` (`@contextmanager`
      yielding `acquired`/`busy`/`unavailable`; it releases only what it acquired). Internally
      it takes the app's `SingleFlight`, then, on POSIX,
      a non-blocking `fcntl.flock(LOCK_EX|LOCK_NB)` on a fresh `os.open(os.ttyname(fd),
      O_RDWR|O_NOCTTY)`. It returns *acquired*, *busy* or *unavailable* (no tty name or lock
      error). The `finally` unlocks, closes and leaves the flight. The app owns one instance as
      `_terminal_owner`. Stdlib only, with no module state.
  - **Gate (early AC-15 j):**
    - two `TerminalOwner`s from two apps on one pty: the second is busy, and acquirable after
      release;
    - *unavailable* maps to refusal;
    - an entry pushed without a lineage is recorded as `None`.

  - **Done.** Deviation from [F]: the push/pop bodies live in `_app/impl.py` (beside the existing `pop_surface`) to keep `FunctualizeApp` within its 320-line facade budget. Stack entries keep their lineage in `_surface_lineages` beside `_surface_stack` (`_app/impl.py` `push_surface`/`pop_surface`/`pushed_surfaces`); fan-out reads the stack unchanged. `TerminalOwner` in `_primitives/terminal_owner.py`; `FunctualizeApp.__init__` creates `_terminal_owner` (facade 316/320 lines). `collector(request)`/`live_zone(request)` accept the request; selection stays lineage-blind until T5.1, marked `TRANSITIONAL(T5.1)` in `app/core.py`.
### Wave 3 — shared presentation

- [x] **T3.1 Plain presenter: validate first; echo-first secret; Windows via `getpass` (S5,
  R5).**
  - **[F]** `src/functualize/_primitives/plain_prompt.py`,
    `tests/primitives/test_plain_prompt_secret.py` (new).
  - **Do:**
    - POSIX: `@contextmanager _echo_suppressed(fd)` yields whether suppression holds; it is
      entered before the question is written and restores in its `finally`. This lands in the
      separately identified correction commit; the carried non-secret read is unchanged;
    - Windows: only when `sys.stdin is sys.__stdin__` **and** `os.isatty(sys.stdin.fileno())`,
      call `getpass.getpass(question)` inside `warnings.catch_warnings()` with `GetPassWarning`
      set to `error`; otherwise return `no_owner(…, SECRET_ECHO_UNAVAILABLE)` without reading;
    - an unestablishable POSIX echo-off takes the same refusal;
    - `MULTI_SELECT`: the prompt line names the select-none `-`; `-` →
      `answer(request, [])` with `"user"`; Enter → `empty(request)` (M-1).
  - **Gate (early AC-8 units):**
    - `tcgetattr` is equal before and after on answer, cancel, timeout and a raised
      exception;
    - a fake tty with `tcsetattr` raising is never read and the question is never written;
    - with Windows substituted, `getpass` is called; with a replaced `sys.stdin` (not
      `sys.__stdin__`) or a non-console stdin it is **not** called and nothing is read; a
      `GetPassWarning` raised inside it becomes a refusal, never an echoing read;
    - multi-select `-`, Enter with and without a default, and explicit choices;
    - the carried tests are unchanged.

  - **Done (`0a8e61fb`, the separately identified correction commit).** `_echo_suppressed(fd)` is entered before the question is written; the carried non-secret read is unchanged; the unused post-question `_echo_off` helper is removed. Gate in `tests/primitives/test_plain_prompt_secret.py` on a real pty: `tcgetattr` equal before/after on answer, EOF, Ctrl-C, timeout and a raised exception; `tcsetattr` raising → never read, question never written, default → `(default,"default")`, none → `InputNotAvailable` (secret reason); Windows substituted: `getpass` called only for the real console `sys.stdin`; replaced or non-console stdin, or another stream, → refused without a read; `GetPassWarning` → refusal. Multi-select `-`, Enter with/without default, explicit choices. Carried tests unchanged and green.
### Wave 4 — the two collectors

- [x] **T4.1 `StdinCollector` on the presenter; no singleton.**
  - **[F]** `src/functualize/_engine/capabilities/stdin_collector.py`,
    `tests/plugins/test_protocols.py`, `tests/engine/test_stdin_collector_shared.py` (new).
  - **Do:** as before; `get_stdin_collector()` builds a fresh instance per call, marked
    `# TRANSITIONAL(T5.1)`.
  - **Gate:** `rg -n "_STDIN_COLLECTOR|getpass" src/functualize/_engine/capabilities/stdin_collector.py`
    returns 0. S1 per intent through the collector.
  - **Done (`7d2c5763`).** `rg -n "_STDIN_COLLECTOR|getpass" …/stdin_collector.py` → 0. `StdinCollector(stdin, out)` delegates to `PlainPrompter`; `prompt_output` exposes its question stream (C7). S1 per intent in `tests/engine/test_stdin_collector_shared.py` (17 rows, EOF/timeout, stream, invalid default, no singleton). `get_stdin_collector()` builds a fresh instance, `# TRANSITIONAL(T5.1)`. Reach: `surface_routing.active_collector` → `get_stdin_collector()` (fallback rung), broken in T5.1's sabotage.
- [x] **T4.2 `StdoutSurface`: window, held output, run-bound session (S7, S8, C5).**
  - **[F]** `src/functualize/ui/stdout_surface.py`, `tests/ui/test_stdout_surface.py`,
    `tests/ui/test_stdout_surface_ownership.py` (new).
  - **Do:**
    - `stdout_live_session(app, descriptor=None, *, request=None)`, with `None` marked
      `# TRANSITIONAL(T9.1)`; stream from `request.output_format`; push with
      `lineage=request.interaction.lineage`;
    - `collect`: validate → `with self._presentation_window():` (a `@contextmanager`: pause →
      `yield` → `finally` drains held output and performs the final refresh under the output
      lock) → `PlainPrompter` inside it. Nesting gives the S8 order: echo restored (presenter)
      ⊂ window drained ⊂ owner released (router);
    - **no own `SingleFlight`** (the router owns arbitration, T5.1);
    - delete `_ask`.
  - **Gate (early AC-9):** four separate tests (busy via a stubbed owner, held events in
    order, a single final frame, each failure path including an exception in flush) using
    `threading.Event`/`Barrier`; producers return within the no-block budget.

  - **Done (`231ad8dc`).** `stdout_live_session(app, descriptor=None, *, request=None)` (`None` → stdout, unbound: `TRANSITIONAL(T9.1)`); `collect` = validate → off-pair refusal (P3) → `with self._presentation_window():` → `PlainPrompter`. `_ask` deleted; no own `SingleFlight`. Hold buffer, window flag and dirty flag under one `RLock`. Gate in `tests/ui/test_stdout_surface_ownership.py`: (a) busy via a stubbed `TerminalOwner` with nothing drawn, (b) held events/writes once each in order, producers < 1 s, (c) one resume frame `count=3` only, (d) cancel/timeout/exception/flush-failure each release the owner, restore `tcgetattr`, clear the window and (except flush failure, which keeps the unwritten lines queued) flush and resume; plus typed answers on a pty, the session's stream per format and lineage-bound push. Added a `stdin=` keyword to `StdoutSurface` for scripted streams (defaults to `sys.stdin`). Reach: the three door calls of `stdout_live_session` (T8.1/T8.2).
### Wave 5 — routing and the engine

- [x] **T5.1 Router: eligibility, lineage selection, arbitrated collection (D2, C7, C11, S6).**
  - **[F]** `src/functualize/_engine/surface_routing.py`,
    `tests/execution/test_surface_routing.py`, `tests/execution/test_prompt_eligibility.py`
    (new).
  - **Do:**
    - `active_collector(app, request)` and `active_live_zone(app, request)`;
    - pushed entries only when their lineage `is` the request's;
    - registered collectors are app-level;
    - the C7 table;
    - the fallback is `StdinCollector(sys.stdin, pair_out)`; delete `get_stdin_collector`;
    - terminal-dependent selections are returned wrapped: validate → `try_enter` on the app
      owner or busy (`no_owner(…, TERMINAL_BUSY)`) → `collect` → `leave` in `finally`.
  - **Gate (early AC-15 a, c, d, f; AC-14 c):** compositional matrix, with no sleeps.
  - **Done (`30dbfba7`).** `active_collector(app, request)` / `active_live_zone(app, request)`; pushed entries only when `bound is request.interaction.lineage`; registered collectors app-level; the C7 table (grant, pair TTYs, `prompt_output` is stderr under machine formats); fallback `StdinCollector(sys.stdin, pair_out)` per call; terminal-dependent selections wrapped in `_Arbitrated` (validate → `owner.claim()` → busy/unavailable → `no_owner`, else `collect`). `get_stdin_collector` deleted; `request=None` keeps the old selection as `_legacy_collector`, `# TRANSITIONAL(T9.1)`. Deviation from [F]: `app/core.py` forwards the request (removing its `TRANSITIONAL(T5.1)` note) and two tests in `tests/context/test_runcontext_prompt.py` that patched the deleted helper were re-pointed. Gate: `tests/execution/test_prompt_eligibility.py` (26: pair matrix ×8, wire doors ×6, nested, headless collector, AC-14 c exclusion with the fallback answering and zero plugin calls, stderr-presenting collector eligible, normal-format plugin eligible, order, AC-15 f incl. headless pushed and live zone, unbound push, AC-15 a/c busy with exactly one read, AC-15 d, validate before claim). Reach: `FunctualizeApp.collector(request)`/`live_zone(request)` → router; production callers pass the request from wave 7.
- [x] **T5.2 Engine: resolve the grant once; run inside the interaction scope (P-1, F1, R2,
  S3-C).**
  - **[F]** `src/functualize/_engine/executor.py` (`JobExecutionEngine.run` only),
    `tests/engine/test_interaction_resolution.py` (new).
  - **Do:** `request = resolve_interaction(request, ambient=current_interaction())` before
    `_ensure_scope`, then run the lifecycle inside `with interaction_scope(request.interaction):`
    within the existing `try`, beside `push_run`. No stack and no detector (plan §13.7).
  - **Gate (early AC-15 e partial, h, i):**
    - `http` → `rc.invoke` → `rc.invoke_parallel` is non-eligible at every level;
    - `func.job` → step → dependency share one lineage;
    - a failing run-store write keeps the lineage;
    - from inside a headless run, `app.execute`, `appB.execute` and
      `asyncio.to_thread(app.execute, …)` are non-eligible; from a terminal run they keep the
      parent's eligibility and lineage;
    - executor net growth ≤ 6 lines.

  - **Done (`6276ae4b`).** `git diff --numstat` on `executor.py`: +27/−24 (net **+3**; the import became `from functualize._types import run_request as _rr`). Gate: `tests/engine/test_interaction_resolution.py` (7): `http` → `rc.invoke` → `rc.invoke_parallel` non-eligible with one lineage; workflow step and dependency share the root's lineage; scope reset after the run; `_open_run_record` → `None` keeps lineage and a new root mints its own; from `http` and `func.job` roots, `app.execute`, `appB.execute` and `asyncio.to_thread(app.execute)` keep exactly the parent's eligibility and lineage; a pool worker gets its grant from the request. Sabotage: deleting the resolve line → 6 red; scoping `None` → 3 red (both re-entry cases and the wire tree); restored. Reach: `JobExecutionEngine.run` is the single entry every door reaches.
### Wave 6 — integrated gate

- [x] **T6.1 T5.1 + T5.2 integrated acceptance (R6).**
  - **[F]** `tests/execution/test_routing_authority_integration.py` (new).
  - **Do:** a real `FunctualizeApp` runs the grant and routing end-to-end. Cases: terminal
    and headless roots; nested, same-engine re-entrant and cross-app re-entrant entries; two
    lineages with a pushed surface; competing fallbacks; two apps on one pty (S3-A).
  - **Gate:** green on the head of wave 5, before any caller migrates.

  - **Done (`ee6b5a6b`).** `tests/execution/test_routing_authority_integration.py` (6), green on the wave-5 head before any caller migrated: terminal/headless roots with nested, same-engine re-entrant and cross-app re-entrant probes; a terminal root answering through the fallback on a pty; a pushed surface serving only its own lineage (collector and live zone) while another root runs; competing fallbacks one-app and two-apps (S3-A): one reads, the other is busy. Streams are attached in the test body (pytest reinstalls its capture streams between fixture setup and the call).
### Wave 7 — every in-run caller passes its request

- [x] **T7.1 `Prompt`.**
  - **[F]** `src/functualize/_engine/capabilities/prompt.py`,
    `tests/context/test_prompt_properties.py`, `tests/context/test_runcontext_prompt.py`.
  - **Do:** validate → `host.collector(rc._parent_request)` → shared `no_owner`.
  - **Gate:** `rg -n "No InputProvider registered" src` returns 0.
  - **Done (`4e3bf082`).** `rg -n "No InputProvider registered" src` → 0. `Prompt.ask`: validate → `host.collector(rc._parent_request)` → `prompt_answers.no_owner`. Witness in `tests/context/test_runcontext_prompt.py::TestPromptAsksWithTheRunsRequest` (wire doors never read the process terminal; a terminal run's select returns the declared value; invalid default → `ValueError`). Two test stubs of `app.collector` now accept the request.
- [x] **T7.2 Missing-config and sudo.**
  - **[F]** `src/functualize/_engine/executor.py` (`_resolve_prompt_capability` + 2 callers),
    `src/functualize/_engine/capabilities/shell.py`,
    `tests/config/test_missing_config_prompt.py`,
    `tests/group_options/test_group_options_missing_prompt.py`.
  - **Done (`521e467f`).** `_resolve_prompt_capability(request)`; `_resolve_with_prompt(…, request=)` from both callers (`context.request`); `Shell` passes `ctx.context.request`. Executor net growth vs base: **+5** (33/28) across T5.2+T7.2, under the 6-line cap. Witness: `tests/config/test_missing_config_prompt.py::TestTheRunsRequestDecidesWhoIsAsked` (terminal collector asked for `func.job`, not for `http`/`lambda`). Sabotage: `host.collector()` without the request → 2 red; restored. The sudo path shares the function (no separate witness).
- [x] **T7.3 Agent steps.**
  - **[F]** `src/functualize/_engine/agent_step.py`, `tests/workflow/test_agent_step_walk.py`.
  - **Done (`3dc82f74`).** `CliPromptExecutor._collector(ctx.request)`. The walk tests register their stand-in surface (`register_surface`) instead of pushing it unbound.
- [x] **T7.4 Prompt gates.**
  - **[F]** `src/functualize/_gate/_context.py`, `src/functualize/_gate/_registry.py`,
    `src/functualize/_gate/prompt_strategy.py`, `src/functualize/_engine/gate_service.py`,
    `src/functualize/_engine/effect_recovery.py`,
    `src/functualize/_engine/workflow_walker.py`,
    `src/functualize/_engine/workflow_runner.py`, `src/functualize/_app/boot.py`,
    `tests/plugins/test_prompt_gate_strategy.py`,
    `tests/plugins/test_prompt_gate_strategy_properties.py`,
    `tests/cli/test_prompt_gates_actually_prompts.py`.
  - **Gate:** `rg -n "collector_factory\(self\._app\)" src` returns 0.
  - **Done (`b0642c1b`).** `rg -n "collector_factory\(self\._app\)" src` → 0. `GateContext.run_request`; `GateRegistry.evaluate/resolve_gate(run_request=)`; `GateService.service(request=)`; `WorkflowWalker(request=)` from `WorkflowRunner`; `EffectRecovery` passes `walker._request`; the strategy calls `collector_factory(app, ctx.run_request)`. `_app/boot.py` needed no change (`active_collector(app, request)` already fits). **Deviation from [F]:** `_engine/capabilities/invoke.py` also passes `run_request=self._parent_request` on the `rc.invoke(…, gate_strategy=…)` gate path — an in-run prompt caller the hit set missed. Witness: `tests/cli/test_prompt_gates_actually_prompts.py::test_a_gate_asks_a_terminal_surface_only_for_a_terminal_run`; sabotage (factory given `None`) → 1 red; restored.
- [x] **T7.5 `app.execute_parallel` inherits the caller's grant (R2).**
  - **[F]** `src/functualize/_app/impl.py` (`execute_parallel`),
    `tests/app/test_execute_parallel_authority.py` (new).
  - **Do:** `execute_parallel` is a root program door when no run is active on the calling
    thread. It then mints one root grant for the batch (the `app.execute` policy). When a run
    is active, it inherits that run's grant. Either way it passes `parent_request` carrying
    the grant to `WiredInvoke`, so every item (`app.parallel`, `inherit`) shares the batch's
    grant and lineage.
  - **Gate:**
    - called from inside an `http`-door run, the items are non-eligible;
    - from `func builtin parallel`, the items are eligible, share one lineage and contend
      through the owner (one prompts; a simultaneous second is busy).
  - **Done (`6da4d9e0`).** `tests/app/test_execute_parallel_authority.py` (3): from an `http` job the items are non-eligible on the root's lineage; a top-level batch's items share one eligible lineage; two items contend — one prompts on the pty, the simultaneous second resolves busy (`("d","default")`).
- [x] **T7.6 `TTY.run` and `Live` bind to the run's lineage.**
  - **[F]** `src/functualize/_engine/capabilities/tty.py`,
    `src/functualize/_engine/capabilities/live.py`,
    `tests/execution/test_tty_live_lineage.py` (new).
  - **Do:** push with `rc._parent_request.interaction.lineage`;
    `Live(_zone=host.live_zone(request))`.

  - **Done (`bae5ded4`).** `TTY(request=…)` from `ctx.context.request` pushes with the grant's lineage; `_make_live` asks `host.live_zone(request)`. `tests/execution/test_tty_live_lineage.py` (3). Sabotage: TTY push unbound → 1 red; `live_zone()` without the request → 2 red; restored. `tests/execution/test_tty_live_capabilities.py` now pushes its zone bound to the run's resolved lineage.
### Wave 8 — doors

- [x] **T8.1 Cold and warm doors (F3, C5, C6).**
  - **[F]** `src/functualize/app/adapters/lazy_command.py`,
    `src/functualize/app/adapters/click_params.py`, `tests/adapters/test_request_builder.py`.
  - **Do:** `build_request` resolves the grant; the surface opens from that request
    (`request=`); the same request goes to `engine.run`.
  - **Gate:** `rg -n "stdout_live_session\(" src/functualize/app/adapters` returns 2 lines,
    each passing `request=`.
  - **Done (`cdffb80c`).** `build_request` returns `resolve_interaction(…, ambient=current_interaction())`; both doors build the request first, then `stdout_live_session(…, request=request)`, then `engine.run(request)` with the same object. Gate: `rg -n "stdout_live_session\(" src/functualize/app/adapters` → 2 lines, each with `request=` (the warm door's local `_descriptor` was renamed `job_desc` so the call fits one line). Witness: `tests/adapters/test_request_builder.py::TestTheSurfaceOpensFromTheRunsRequest` (warm and cold: the surface's request `is` the engine's; per-door grant).
- [x] **T8.2 Handoff.**
  - **[F]** `src/functualize/_cli/inline_tui.py`.
  - **Do:** `with_interaction(RunRequest(...))` then `stdout_live_session(…, request=)`.
  - **Done (`a0684d89`).** `with_interaction(RunRequest(surface="tui.shell"))` before `stdout_live_session(app, request=request)`; the same request to `app.execute`. Witness: `tests/_cli/test_orchestrator_handoff.py::test_run_handoff_opens_the_surface_from_the_request_it_runs`.
- [x] **T8.3 TUI panel zone push is lineage-bound.**
  - **[F]** `src/functualize/_cli/tui/job_execution.py`.

  - **Done (`a0684d89`).** `_panel_live_zone(app, job_name, lineage)` pushes with the run's lineage from `with_interaction(RunRequest(surface="tui.inline"))`. Sabotage: unbound push → 2 red in `tests/_cli/test_panel_live_zone.py`; restored. That file is green again (the wave-7 transitional red is closed).
### Wave 9 — remove transitional paths

- [x] **T9.1 Fail closed.**
  - **[F]** `src/functualize/_engine/surface_routing.py`, `src/functualize/app/core.py`,
    `src/functualize/_types/protocols.py`, `src/functualize/ui/stdout_surface.py`.
  - **Do:** `request`/`lineage` become required; `None` means headless only.
  - **Gate:** `rg -n "TRANSITIONAL\(T9\.1\)|TRANSITIONAL\(T5\.1\)|\.collector\(\)" src`
    returns 0. `rg -n "push_surface\(" src` returns 3 production sites, each passing
    `lineage=`.

  - **Done (`f0de19d5`).** `rg -n "TRANSITIONAL\(T9\.1\)|TRANSITIONAL\(T5\.1\)|\.collector\(\)" src` → 0. `rg -n "push_surface\(" src` → 3 production sites (`ui/stdout_surface.py`, `_engine/capabilities/tty.py`, `_cli/tui/job_execution.py`), each `lineage=`; the other hits are the definitions. `request=None` now means headless collectors and registered zones only; `_legacy_collector` and `StdinCollector.is_available` (the process-wide probe) are deleted; `push_surface(…, *, lineage)` and `stdout_live_session(…, *, request)` are required. Tests that patched the old probe or pushed unbound were restated (`test_surface_routing.py` collect section rewritten to the no-request rule; `test_runcontext_prompt.py` stdin-fallback pair replaced by the no-request refusal, the terminal path being `TestPromptAsksWithTheRunsRequest`; `test_surface_resolution.py`, `test_panel_live_zone.py`).
### Wave 10 — consolidated acceptance (extends the early witnesses)

- [x] **T10.1 AC-1 PTY cold/warm.** **[F]** `tests/e2e/test_stdout_prompt_intent_pty.py`,
  `tests/e2e/fixtures/stdout_prompt_intent/jobs.py` (new).
  - **Done (`ee7ad4dc`).** `tests/e2e/test_stdout_prompt_intent_pty.py` (30, `slow`): a real `func live_ask` on a pty, cold (cache removed) and warm (`func --help` builds it); values via `rc.prompts.ask` printed by `tests/e2e/fixtures/stdout_prompt_intent/jobs.py`. Shared harness `tests/e2e/_prompt_e2e.py` (HOME and the four XDG roots isolated).
- [x] **T10.2 AC-2 redirect/headless.** **[F]** `tests/integration/test_stdout_prompt_redirect.py`.
  - **Done (`4035d73b`).** `tests/integration/test_stdout_prompt_redirect.py` (32): R1/R2/R4 with stdin+stdout piped and no controlling TTY; required → refusal naming job, question and `no terminal owner`, pipe unread; defaulted → `(default,"default")`, pipe unread, nothing drawn. **Spec finding (not changed):** AC-2 says the required case exits **2**; at the base an explicit in-job prompt refused off-terminal exits **1** (pinned by `tests/integration/test_noninteractive_prompt_refusal.py::test_required_prompt_refuses_without_reading`). P12's evidence lines are the missing-config path, which does exit 2 and is unchanged. The witness asserts 1; changing it would be an untasked behaviour change, returned to the designer.
- [x] **T10.3 AC-3 + AC-7 all paths.** **[F]** `tests/execution/test_prompt_paths.py`.
  - **Done (`35eb41c2`).** `tests/execution/test_prompt_paths.py` (102): 23 S1/S3 rows × {stdout surface, stdin fallback, `rc.prompts.ask` in a run}; direct off-terminal `StdoutSurface.collect` neither reads nor defaults; D1 on 8 paths × 4 invalid defaults (terminal answer, empty, timeout, stdin, run terminal, run json, run `http`, busy owner) with nothing drawn and the typed input still unread.
- [x] **T10.4 AC-4 machine streams, ambient, foreign app, sequential and concurrent.**
  **[F]** `tests/e2e/test_machine_format_prompt_streams.py`,
  `tests/execution/test_prompt_authority_concurrency.py`.
  - **Done (`150635d7` fix, `f6f8eac4`, `ad253b28`).** **Defect found and fixed:** Rich `Live` redirects `sys.stdout` by default, so under json the stderr live zone captured the job's document (stdout empty). `StdoutSurface._ensure_live` now passes `redirect_stdout=not console.stderr`; sabotage (revert) → 10 red. `tests/e2e/test_machine_format_prompt_streams.py` (24): json/ndjson × live/non-live × cold/warm × pipe/file — question on stderr, stdout only the document, no prompt text/ANSI/box glyph; stdin or stderr off a TTY → default. `tests/execution/test_prompt_authority_concurrency.py` (7): ambient-only format (P5) opens the surface with `json`, a foreign app's ambient is ignored; sequential json→auto and auto→json each on their own stream; concurrent same/mixed formats, one prompts, the other busy. Flow-viz was not separately asserted active in these runs (residual).
- [x] **T10.5 AC-5 handoff.** **[F]** `tests/e2e/test_handoff_prompt_pty.py`.
  - **Done (`47aa0ac8`).** `tests/e2e/test_handoff_prompt_pty.py`: bare `func` with `FUNCTUALIZE_TUI_DEFAULT_SURFACE=stdout`, type `live_ask`, answer `2` → `RESULT:'us'|user`, the shell returns. Uses a 4 s settle before typing (Textual drops keys while composing); 3 of 3 green.
- [x] **T10.6 AC-6 + AC-14 (a)–(g), plugin installed.**
  **[F]** `tests/e2e/test_prompt_eligibility_plugin.py`.
  - **Done (`1badc559`).** `tests/e2e/test_prompt_eligibility_plugin.py` (24) with the inline plugin active and its `collect` replaced by a recorder (`SPY_WRAPPER`): AC-6 live cold/warm → surface answers, 0 plugin calls; non-live normal format → plugin answers. AC-14 (a)(b)(d) file and terminal stdout pure, 0 calls; (e) default without stdin/stderr TTY; (f) `http`/`mcp.tool` in a TTY process (in-process); (g) secret on stderr not echoed. (c) is T5.1's in-process witness.
- [x] **T10.7 AC-8 secrets PTY.** **[F]** `tests/e2e/test_secret_prompt_pty.py`.
  - **Done (`796a56f8`).** `tests/e2e/test_secret_prompt_pty.py` (16): live/plain × cold/warm × answer/Ctrl-D/Ctrl-C/timeout: secret and default absent from the transcript, `tcgetattr` equal before/after. The raised-exception and cannot-hide paths are the T3.1 in-process witnesses.
- [x] **T10.8 AC-15 (a)–(k) end-to-end, cold and warm.**
  **[F]** `tests/e2e/test_run_scoped_ownership.py`,
  `tests/e2e/test_machine_purity_concurrency.py` (new, AC-15 k: a json invocation with live,
  prompting and event-producing runs concurrent with an `auto` `app.execute` run producing
  events; stdout parses as only the document).

  - **Done (`7fd0576c`).** `tests/e2e/test_run_scoped_ownership.py` (6): (j) two `func` processes on one pty — first prompts, second busy → default, no draw; (e) `func builtin parallel` and `rc.invoke_parallel` — one prompts, one busy; cold/warm. `tests/e2e/test_machine_purity_concurrency.py` (4): (k) json `purity` run with a concurrent `auto` `app.execute` event producer — stdout only the document. (a)–(d), (f)–(i) are mapped to their in-process witnesses in the module docstring.
### Wave 11 — sabotage, compatibility, platform, docs

- [x] **T11.1 AC-10 sabotage (1)–(12).** **[F]** `tasks.md` (record).
  - **Done.** Each mutation applied to the committed tree, the named tests run with `-x`, then `git checkout --` restored it (tree clean after every run). All twelve red:

    | # | Mutation | First red test(s) |
    |---|---|---|
    | 1 | `StdoutSurface.collect` returns the raw typed line | `test_prompt_paths.py::test_every_path_answers_from_the_one_table[stdout-surface-*]` (5 red) |
    | 2 cold | lazy door opens the surface with `output_format="auto"` | `tests/adapters/test_request_builder.py::…::test_one_request_opens_the_surface_and_runs[cold]` |
    | 2 warm | eager door opens the surface with `output_format="auto"` | `tests/e2e/test_machine_format_prompt_streams.py::…[pipe-json…]` (5 red) |
    | 3 | router drops the pair TTY checks | `test_prompt_eligibility.py::test_the_fallback_is_built_on_the_runs_own_pair[…-None]` (3 red) |
    | 4 | `StdinCollector` reads a raw line instead of the presenter | `test_stdin_collector_shared.py` (5 red) |
    | 5 | `_Arbitrated` releases the owner before collecting | `test_prompt_eligibility.py::test_two_terminal_runs_one_reads_and_the_other_is_busy` |
    | 6 | `no_owner` skips `validate_request` | `test_prompt_request_validation.py::test_every_resolution_refuses_an_invalid_default_first[no-owner/busy-*]` (6 red) |
    | 7 | fallback stream fixed at first use | `test_prompt_eligibility.py::test_the_fallback_is_built_on_the_runs_own_pair[*]`, `test_prompt_authority_concurrency.py::test_sequential_runs_each_ask_on_their_own_pair` (4 red) |
    | 8 | machine-format stream check skipped | `test_prompt_eligibility.py::test_a_terminal_collector_that_cannot_show_stderr_is_excluded` |
    | 9 | router ignores the grant's terminal eligibility | `test_prompt_eligibility.py::test_a_wire_door_never_gets_a_terminal_collector[http/mcp.tool/lambda]` |
    | 10 | pushed selection ignores lineage | `test_prompt_eligibility.py::test_another_lineage_never_answers_through_a_pushed_surface[*]`, `test_an_unbound_push_answers_no_run` (4 red) |
    | 11 | supplied grant not intersected | `test_interaction_grant.py::test_a_supplied_terminal_grant_on_a_wire_door_resolves_non_eligible[*]` |
    | 12 | fallback returned without the owner | `test_prompt_eligibility.py::test_the_fallback_is_built_on_the_runs_own_pair[auto…/json…]` (2 red) |

    Notes: under `func`, cold and warm runs both reach the eager door (`click_params`); `lazy_command` serves an embedded app's own CLI when its job is a deferred-import stand-in (`app/adapters/cli.py:396-413`), so (2 cold) is witnessed in-process — P4's door attribution is imprecise (returned to the designer). (5) and (12) first hung the busy witness; `50d7772b` bounds it so a bypass is red, not a hang. (12)'s red is structural (the selection is no longer wrapped); the behavioural witness is the same busy test once wrapped.
- [x] **T11.2 AC-11 Textual floor and latest.** Record both versions.
  - **Done (`2ee0fbe1`).** `PROMPT_E2E_MODULE=1` makes the harness run `python -m functualize` on the current interpreter, so `uv run --with textual==…` is what the spawned `func` uses (verified: the child imports Textual 8.0.0). The AC-1, AC-4, AC-5, AC-6/AC-14 and AC-9 selection (`test_stdout_prompt_intent_pty`, `test_machine_format_prompt_streams`, `test_handoff_prompt_pty`, `test_prompt_eligibility_plugin`, `test_stdout_surface_ownership`, `test_prompt_authority_concurrency`): **Textual 8.0.0 (the `[cli]` floor) 107 passed; Textual 8.2.8 (latest) 107 passed.** The lock pins 8.2.7.
- [x] **T11.3 Windows evidence (R5).**
  - **[F]** `.github/workflows/keyring-platforms.yml`.
  - **Do:** a Windows-only step running `tests/primitives/test_plain_prompt_secret.py`;
    attempt a ConPTY witness (`pywinpty`, test-only dependency) and record the result. If the
    runner cannot drive a console, record that limitation and hand QA a manual Windows-host
    witness.
  - **Done, partly unverified (`47ee359f`).** `keyring-platforms.yml` Windows leg now runs `tests/primitives/test_plain_prompt_secret.py` and `test_plain_prompt.py`, and a `continue-on-error` ConPTY witness (`uv run --with pywinpty`, not locked) asserting the secret is not echoed. Not run here (no Windows runner from this host); the workflow triggers on PRs touching the presenter or that test, or by dispatch. **QA obligation:** a manual witness on a real Windows console — run a job asking `SECRET_INPUT`, type, confirm no echo — whatever the ConPTY step reports.
- [x] **T11.4 Docs.**
  - **[F]** `docs/guides/interactivity.md`, `CHANGELOG.md`.
  - **Do:** typed answers; machine-format stderr; wire doors; lineage-scoped prompts and the
    busy rule for concurrent prompts; the `prompt_output` attribute; the invalid-default
    error; `stdout_live_session(request=)`; F5 example or exemption; the multi-select
    select-none `-` (plain presentation); the terminal lock serializing prompts across
    processes on one terminal; the Windows single-app boundary; the machine-stdout explicit
    restriction (S10).

  - **Done (`cf8a27cf`, `a27ced4c`).** `docs/guides/interactivity.md` → *What an answer means*, *Machine formats and concurrent prompts* (typed answers, `-` select-none, invalid-default `ValueError`, secrets and the refusal reason, stderr under machine formats, wire doors, run-scoped surfaces, the busy rule, the terminal lock across processes, the Windows boundary, the stdout-purity restriction, `stdout_live_session(request=)` and `prompt_output`). `CHANGELOG.md` Unreleased → *Fixed* with each deliberate behaviour change. F5: `examples/standalone/stdout_session/test_stdout_session.py` is the public caller of `with_interaction` and `stdout_live_session(request=)`.
### Wave 12 — checkpoint

- [x] **T12.1 Full gates and audits.**
  - the five checks; the tip tier on CI; the dead-code delta;
  - `_types/interactivity.py` unchanged;
  - no wire-schema diff.

  - **Done (gates green locally; CI re-run in flight).**
    - `ruff check` (src, tests, plugins, examples) green; `ruff format --check` 1884 files; `mypy src/` 427 files clean; `lint-imports` 7 kept.
    - Tip tier on CI, run 48255693562 at `21512889`: `test-full (3.13)` **19523 passed, 5 failed** — the five slow `tests/plugins/test_prompt_gate_strategy_properties.py` cases still passed a one-argument collector factory (skipped locally without `--run-slow`); fixed in `bed551b1` (19 green with `--run-slow`). 3.11/3.12 were cancelled by the 3.13 failure. `index-freshness` was stale; refreshed in `e1cd176a` (`index-preflight --mode gate`: fresh). `spec-artifacts-cleared` fails by design until the cleanup commit. Every other job green (lint, typecheck, lint-imports, test-fast, examples, clean-clone-examples, docs-build, doc-verify, plugins). Re-dispatched at the fixed head: run 48293730445.
    - Local fast tier, chunked: `tests/cli/` 1993 passed, 428 skipped (the unchunked run exceeds one tool call).
    - `_types/interactivity.py`: `git diff origin/master` empty (C2). No wire-schema diff: nothing under `plugins/` changed, `request_from_envelope` unchanged.
    - Dead-code delta `ccdf2bf0..e1cd176a` (advisory): `NEW_DEAD 6` — the six fixture jobs in `tests/e2e/fixtures/stdout_prompt_intent/jobs.py` (**KNOWN**: convention-discovered jobs, copied into a throwaway project and run by `func`); `TESTS_ONLY 1` — `_app/impl.py:222 pushed_surfaces` (**UNMARKED**: a test-facing reader of the stack/lineage pair; the router keeps its own alignment because `_engine` may not import `_app`). Not deleted (advisory phase).
### Wave 13 — hand-off

- [ ] **T12.2 Independent cross-family review, then separate QA (AC-13).** Not performed by
  the implementer.
  - **State at finalization (recorded by the implementer, not a verdict).** A medium-tier
    review stopped at pre-flight and escalated to a heavy tier; a heavy same-family review
    approved the code and kept the cross-family gate open; the maintainer then waived further
    cross-family review and routed QA, whose verification report at `f8a6d7ab` is
    INCONCLUSIVE only on CI at that literal head and the Windows console witness. The
    maintainer accepted its passing criteria, deferred the Windows witness as non-blocking
    (NOT_TESTED, to be performed separately), and directed finalization. Finalization
    addressed the one documentation finding (the stack/lineage alignment duplicated across
    `_app/impl.py` and `_engine/surface_routing.py`, now declared in plan §11, ADR-048 and
    both docstrings, no refactor), migrated the durable half to `.spec/STATUS.md` and
    `contributor/adr/048-a-run-owns-its-prompts.md`, refreshed the graph index, and then
    clears these artifacts in a deletion-only commit. A bounded delta verification follows.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["T0.1"] },
    { "id": 1, "tasks": ["T1.1", "T1.2"] },
    { "id": 2, "tasks": ["T2.1", "T2.2", "T2.3"] },
    { "id": 3, "tasks": ["T3.1"] },
    { "id": 4, "tasks": ["T4.1", "T4.2"] },
    { "id": 5, "tasks": ["T5.1", "T5.2"] },
    { "id": 6, "tasks": ["T6.1"] },
    { "id": 7, "tasks": ["T7.1", "T7.2", "T7.3", "T7.4", "T7.5", "T7.6"] },
    { "id": 8, "tasks": ["T8.1", "T8.2", "T8.3"] },
    { "id": 9, "tasks": ["T9.1"] },
    { "id": 10, "tasks": ["T10.1", "T10.2", "T10.3", "T10.4", "T10.5", "T10.6", "T10.7", "T10.8"] },
    { "id": 11, "tasks": ["T11.1", "T11.2", "T11.3", "T11.4"] },
    { "id": 12, "tasks": ["T12.1"] },
    { "id": 13, "tasks": ["T12.2"] }
  ]
}
```

## Execution log

- **Wave gates.** Waves 0–5: `ruff check`, `ruff format --check`, `mypy src/` (427 files) and `lint-imports` (7 kept) green at each wave end. Step tier: wave 2 5389 passed; wave 4 237 passed; wave 5 4029 passed, 1 failed — `tests/engine/test_invoke_capture.py::TestCapture::test_a_timed_out_child_returns_what_it_recorded_by_the_deadline` (a 0.1 s child timeout under `-n auto` load); it passed 3 of 3 runs alone and touches no changed code path. Recorded as load-sensitive, not fixed here.
- **Wave 6–7 gate.** Lint, format, types and contracts green. Step tier over the wave-7 diff: 2978 passed, 14 failed, then 12 fixed in `cfb7343d` (the refusal matrix declared invalid choice defaults, now a `ValueError` by D1; the second-probe case pinned the deleted legacy double probe). **Transitional, disclosed:** `tests/_cli/test_panel_live_zone.py` (2) is red between T7.6 and T8.3 because the TUI panel still pushes its zone unbound and `Live` now asks with the run's lineage; T8.3 binds it.
- **Behaviour delta (disclosed).** A terminal stream that passes the TTY probe but cannot be claimed by the owner (no device name, lock unsupported) is refused through no-owner (spec S6). On the missing-config path that surfaces as the typed "Missing required value '<field>' … <ENV_VAR>" error rather than the validation panel; exit status 2 and the unread pipe are unchanged (`test_second_isatty_error_preserves_validation_and_pipe`).
- **Wave 8–9 gate.** Lint, format, types, contracts green. Step tier over the wave 8–9 diff: 5256 passed, 6 failed; 5 were tests still calling `active_live_zone(app)` or reading the panel zone without a run (restated in `f0de19d5`), 1 was `tests/engine/test_walk_claims_through_the_port.py::TestConflictNeverStarts::test_a_slow_claim_does_not_leave_the_first_step_claimable`, a timing test that passed 3 of 3 alone and touches no changed path (load-sensitive, like wave 5's).
- **Wave 10 gate.** All new end-to-end files together: 141 passed (`--run-slow -n 6`, 86 s).
