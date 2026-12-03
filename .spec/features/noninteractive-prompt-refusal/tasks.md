# Noninteractive prompt refusal — execution tasks

Status: proposed for reporter review; no task is authorized for Execute yet. Inputs are the confirmed `spec.md`, `contracts.md`, approved `shape.md`, and `plan.md`. Each task is unchecked. The producer order below is binding.

## Authoring evidence and shared rules

The file scopes are the inspected hit sets of Serena references and these author-time `rg -l` queries:

```text
rg -l 'def active_collector' src/functualize/_engine/surface_routing.py
  -> src/functualize/_engine/surface_routing.py
rg -l 'active_collector\(' tests/execution/test_surface_routing.py
  -> tests/execution/test_surface_routing.py
rg -l 'app.extensions.register_surface\(collector\)' tests/config/test_missing_config_prompt.py tests/group_options/test_group_options_missing_prompt.py
  -> both named files
rg -l 'active_collector\(app\)' tests/context/test_runcontext_prompt.py tests/context/test_prompt_properties.py
  -> both named files
rg -l 'app.push_surface\(surface\)' tests/workflow/test_agent_step_walk.py tests/cli/test_prompt_gates_actually_prompts.py
  -> both named files
rg -l '^## \[Unreleased\]' CHANGELOG.md
  -> CHANGELOG.md
```

The current branch's author-time baseline command was `uv run pytest -q --no-header tests/execution/test_surface_routing.py tests/context/test_runcontext_prompt.py tests/context/test_prompt_properties.py tests/config/test_missing_config_prompt.py tests/group_options/test_group_options_missing_prompt.py tests/workflow/test_agent_step_walk.py tests/cli/test_prompt_gates_actually_prompts.py` → **65 passed, 20 skipped**. `uv run lint-imports` → **7 kept, 0 broken**. The future integration gate `uv run pytest -q --no-header tests/integration/test_noninteractive_prompt_refusal.py` was run and returned exit **4**, “file or directory not found”; its red state is expected until task 2.1 creates the file. The focused run and that expected-red probe exhaust this planning turn's two pytest invocations. Execute reruns the appropriate gates after files exist.

For every coding task, record the production call path it exercises. Once code is committed, deliberately remove or bypass the relevant router call, observe a targeted test fail, restore, and record the red result before checking the task. Do not mark a task `[x]` on a test that calls a new helper directly while no production path reaches it. Preserve `spec.md`'s S1–S7 and D1=A; do not edit `executor.py` or the inline plugin. Every subprocess test must isolate `HOME` and all four XDG roots and disable keyring. Follow the repository's two-invocation pytest discipline per verification.

## Wave 0 — routing producer

### [x] 1.1 Central terminal eligibility and routing tests

- **Inputs:** `plan.md` BEFORE/AFTER, the existing `needs_terminal` declaration and `StdinCollector.is_available()` predicate, S1–S7.
- **Allowed and expected files:** `src/functualize/_engine/surface_routing.py`; `tests/execution/test_surface_routing.py` (the two `rg` hit sets above).
- **Work:** Apply the existing terminal predicate at collector selection, skip terminal-dependent pushed and registered collectors off-terminal, preserve relative priority of eligible collectors, and retain the fallback. Assert both-stream TTY, each one-stream-not-TTY cell, probe error, default-terminal attribute, explicit headless opt-out, and stacked/registered ordering. Update old ordering tests to state their terminal assumptions.
- **Invariant:** No new import edge outside `_engine` → `_types` and `_engine` → `_engine`; no protocol member, parallel routing path, per-collector guard, or changed event fan-out. Production path: `FunctualizeApp.collector()` → `active_collector()` → selected collector or `None`.
- **Verification:** Run `tests/execution/test_surface_routing.py`; `uv run lint-imports`; sabotage the eligibility condition after commit and observe a refusal/priority test turn red. Record exact commands, outputs and call path.
- **Dependencies:** none. **Wave:** 0. **Completion evidence:** tested routing code, the red sabotage, and no broken import contract.
- **Execute evidence:** `uv run pytest -q --no-header tests/execution/test_surface_routing.py` on the unfixed base: 6 failed, 8 passed. After the router edit: 14 passed. `uv run lint-imports`: 7 kept, 0 broken. Production path: `FunctualizeApp.collector()` → `active_collector()` → eligible collector/`None`. After commit `9588b157`, changing `terminal_available` to `True` made the targeted router test report 5 failed, 1 passed; the committed router was restored.

## Wave 1 — headless test doubles and user notice

### [x] 1.2 Config and group-option collector doubles

- **Inputs:** task 1.1's routing rule and D1=A.
- **Allowed and expected files:** `tests/config/test_missing_config_prompt.py`; `tests/group_options/test_group_options_missing_prompt.py` (the register-surface query's complete hit set).
- **Work:** Declare the scripted answer collectors headless. Keep the tests with no collector proving the original validation panel. Add or retain an assertion that a routed, explicitly headless collector still answers the missing-value path.
- **Invariant:** The production Pydantic no-collector path remains `ValidationError`, exit 2, and never starts the job body; no edit to `executor.py`. Production path: config validation → host collector → `active_collector` → scripted collector or no collector.
- **Verification:** Run both named test files; the previously run batch baseline was green. Record the exact routed test and its result.
- **Dependencies:** 1.1. **Wave:** 1. **Completion evidence:** green tests for routed headless and no-collector outcomes.
- **Execute evidence:** Headless scripted collectors and unflagged-refusal tests exercise config validation → `FunctualizeApp.collector()` → `active_collector()`. The six-file wave run reported 61 passed, 20 skipped; the five-file focused run reported 63 passed. With the committed router's terminal condition bypassed, both config and group-option unflagged tests failed (jobs ran instead of preserving `ValidationError`). Source restored.

### [x] 1.3 RunContext prompt doubles

- **Inputs:** task 1.1 and the unchanged `Prompt.ask` default/refusal contract.
- **Allowed and expected files:** `tests/context/test_runcontext_prompt.py`; `tests/context/test_prompt_properties.py` (the `active_collector(app)` query's complete hit set).
- **Work:** Declare fake providers headless where they are routed through the mock app; keep an unflagged collector case that is refused off-terminal and a defaulted case returning `source="default"`.
- **Invariant:** `rc.prompts` and injected `Prompt` use the same host routing; no fabricated answer on EOF. Production path: RunContext → Prompt → host collector → `active_collector`.
- **Verification:** Run both named test files and document the failing assertion after routing is bypassed. The author-time batch baseline was green.
- **Dependencies:** 1.1. **Wave:** 1. **Completion evidence:** green routed-provider and no-provider assertions with red sabotage.
- **Execute evidence:** RunContext → Prompt → host collector → `active_collector()` returns the default or raises `InputNotAvailable` for an unflagged provider off-terminal. The focused run passed; bypassing the committed router's terminal condition made the unflagged required-prompt assertion fail to raise. Source restored.

### [x] 1.4 Workflow and prompt-gate doubles

- **Inputs:** task 1.1; prompt-gate and agent-step call sites from Serena.
- **Allowed and expected files:** `tests/workflow/test_agent_step_walk.py`; `tests/cli/test_prompt_gates_actually_prompts.py` (the push-surface query's complete hit set).
- **Work:** Declare scripted pushed surfaces headless. Assert that an unflagged surface off-terminal cannot satisfy a required prompt gate or agent step, while a flagged headless surface can. Preserve existing walk/gate continuation coverage.
- **Invariant:** `_app/boot.py` keeps injecting the shared router; no direct `_gate` → `_engine` import added. Production paths: gate strategy's injected collector factory → `active_collector`; agent step → `active_collector`.
- **Verification:** Run both named test files; record routed red sabotage and green behavior. The author-time batch baseline was green.
- **Dependencies:** 1.1. **Wave:** 1. **Completion evidence:** both doors exercise eligibility and retain headless operation.
- **Execute evidence:** Agent step → `active_collector()` and gate strategy → injected host collector → `active_collector()` both pass with flagged headless surfaces and refuse unflagged surfaces. The focused run passed; bypassing the committed router's terminal condition made both unflagged tests fail because the workflows completed. Source restored.

### [x] 1.5 Changelog for the stream boundary

- **Inputs:** approved shape §10 and `spec.md` S7.
- **Allowed and expected file:** `CHANGELOG.md` (the Unreleased-heading query's complete hit set).
- **Work:** Add a hand-written Unreleased entry explaining that terminal-dependent prompts refuse when either standard stream is redirected, including the stdout-piped terminal case, while explicit headless collectors may answer.
- **Invariant:** No claim that `/dev/tty` is consulted or that existing messages other than D1 changed.
- **Verification:** Review the entry against `spec.md` and the current behavior, then run `git diff --check`.
- **Dependencies:** 1.1. **Wave:** 1. **Completion evidence:** accurate entry and clean diff.
- **Execute evidence:** Unreleased prose covers either redirected stream, stdout-piped terminal, defaults, and explicit headless collectors. `git diff --check` was clean before commit; documentation has no runtime call path to sabotage.

## Wave 2 — public-route matrix

### [x] 2.1 End-to-end matrix and sharp cells

- **Inputs:** tasks 1.1–1.5; approved shape §7 and `spec.md` S1–S7.
- **Allowed and expected file:** `tests/integration/test_noninteractive_prompt_refusal.py` (new domain-mirrored integration file; no pre-existing hit set; the author-time missing-file probe is recorded above).
- **Work:** Run a bounded, coordinate-labelled matrix for core-only versus inline-plugin configurations; stdin data pipe, closed stream, or PTY; stdout pipe or PTY; prompt intents and defaults. Assert no stdin consumption, no secret echo warnings, exact D1=A Pydantic panel and exit 2, required prompt refusal and exit 1, live-job refusal, and interactive PTY behavior. Cover the shell sudo door and explicitly list unreachable cells. Set subprocess HOME, XDG_CONFIG_HOME, XDG_CACHE_HOME, XDG_DATA_HOME, XDG_STATE_HOME, and failing keyring backend; use no controlling TTY in off-terminal probes.
- **Invariant:** A collector cannot consume a pipe unless it explicitly declared headless; an interactive collector still masks a secret on a PTY. Production path: public `func` or `FunctualizeApp` invocation → host collector → `active_collector` → either eligible collector or no-collector behavior.
- **Verification:** Run the new test file (author-time result was missing-file exit 4); after committing, sabotage the guard and observe S1/S2/S6/S7 or their matrix cells fail, then restore. Keep each subprocess bounded so the gate cannot hang on an attempted read.
- **Dependencies:** 1.1–1.5. **Wave:** 2. **Completion evidence:** passing matrix with named coordinates and recorded red sabotage.
- **Execute evidence:** After `uv sync --frozen --all-extras --all-packages` installed the inline entry point, `uv run pytest -q --no-header tests/integration/test_noninteractive_prompt_refusal.py` reported **32 passed in 63.30s**. Ten off-terminal stream/configuration coordinates each exercise seven intents with and without defaults; sharp cells cover config, required prompts, stdin preservation, live jobs, sudo, and four tty/tty interactive cases. The only stream coordinate excluded from the off-terminal matrix, tty/tty, is explicitly covered by the interactive test. Public path: `func` → app host collector → `active_collector()` → eligible collector/none. After commit `ebca5885`, bypassing terminal eligibility made `test_missing_secret_keeps_validation_panel[pipe-pipe-inline]` fail: exit 0 and `RAN_DEPLOY` with `GetPassWarning` instead of validation exit 2. The source was restored. A first sabotage with the inline package absent from the virtualenv was vacuous; the final test asserts the entry point exists so that cannot recur.

## Wave 3 — checkpoint

### [x] 3.1 Verification and architecture checkpoint

- **Inputs:** all previous tasks and their evidence.
- **Allowed files:** none; read-only verification.
- **Work:** Check the production reachability records and sabotage evidence, examine dead-code delta against `origin/master`, and run the repository's required lint, format, type, import, and pytest gates under command discipline. Confirm D1=A, no changed implementation outside the router, and no forbidden import edge or new surviving smell. Record any unmet gate instead of checking this task.
- **Invariant:** No task closes on a unit-only call path; `spec.md` and `contracts.md` still match observed behavior.
- **Verification:** `uv run ruff check src/ tests/ plugins/ examples/`; `uv run ruff format --check src/ tests/ plugins/ examples/`; `uv run mypy src/`; `uv run lint-imports`; relevant pytest tier; `uv run python .github/scripts/dead_code_delta.py origin/master HEAD --json` (advisory). The baseline `lint-imports` gate was run at authoring and reported 7 kept, 0 broken; the other gates are completion checks for changed code and must be run during Execute.
- **Dependencies:** 2.1. **Wave:** 3. **Completion evidence:** exact gate output, reachability proof, and any advisory dead-code classification.
- **Execute evidence:** `uv run ruff check src/ tests/ plugins/ examples/` → `All checks passed!`; `uv run ruff format --check src/ tests/ plugins/ examples/` → `1819 files already formatted`; `uv run mypy src/` → `Success: no issues found in 422 source files`; `uv run lint-imports` → `Contracts: 7 kept, 0 broken`; `.agents/skills/test-tiers/scripts/tests-for-diff --run` → `121 passed, 20 skipped, 4 warnings in 40.11s` (the four warnings are Python 3.13 `forkpty` deprecations under xdist); `uv run python .github/scripts/dead_code_delta.py origin/master HEAD --json` → `NEW_DEAD: 0`, `TESTS_ONLY: 0`, no findings. The router is the only production edit, D1=A remains unchanged, and wave 0–2 production paths have post-commit red sabotage records above. The matrix's off-terminal tty/tty exclusion is covered separately by four interactive cases.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["1.1"]},
    {"id": 1, "tasks": ["1.2", "1.3", "1.4", "1.5"]},
    {"id": 2, "tasks": ["2.1"]},
    {"id": 3, "tasks": ["3.1"]}
  ]
}
```
