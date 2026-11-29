# Tasks — domain capability injection

Only an unchecked task in the lowest incomplete wave may start. A task is checked only after its own acceptance gate and production-path sabotage evidence. Commit finished implementation before sabotage and restore it safely. The selected execution context anchor is `AGENTS.md`, `.spec/CONSTITUTION.md`, `.spec/ARCHITECTURE.md`, `.spec/TESTING.md`, optional `.spec/STATE.md`, and this `tasks.md`.

## Wave 0 — measured baseline and native plan

- [x] **0.1 — Measure hypotheses and record approved behavior.**
  - Scope: this feature's `shape.md`, `spec.md`, `contracts.md`, `plan.md`, and `tasks.md`; read-only probes of `_app/boot.py`, `_plugins/domain_registry.py`, `_plugins/loader.py`, and the two provider plugins.
  - Gate: the live FunctualizeApp probe on `d58500f` shows selected names in DomainRegistry, neither provider in PluginLoader.loaded_plugins, and no AI/Tasks DI binding. The explicit-provider diagnostic shows AI/PydanticAI/TaskProvider in DI and only Tasks still refused. `report_unsupported_parameters` runs after APP_READY on standard and static boot, so early classification is refuted. This task is planning only and adds no source path requiring sabotage.

## Wave 1 — activate selected implementations

- [x] **1.1 — Connect selected domain entry points to the normal plugin lifecycle.**
  - Scope: `src/functualize/_app/boot.py`, `src/functualize/_plugins/domain_registry.py`, `src/functualize/_plugins/loader.py`; new real-entry-point tests in `tests/plugins/` and `tests/integration/`.
  - Gate: installed single providers appear in the loader's activated instances and create AI / TaskProvider DI bindings at APP_READY. Two-provider fixtures select the configured provider and refuse ambiguity; an unavailable configured name cannot silently fall back. A test removes the activation call after commit and fails on cold and warm app boots. Run focused new tests and `uv run lint-imports`.
  - Production path: `boot_standard` -> domain scan/selection -> loader activation -> ready hook -> DI registry.
  - Done: step 4a `boot_domain_registry` now runs before step 4; `DomainRegistry.active_entry_points()` -> `PluginLoader.load_all(domain_providers=...)`. Ambiguity and an uninstalled configured name activate nothing and warn. Tests: `tests/integration/test_domain_provider_activation.py` (8, real entry points, cold/warm parametrized, second provider as a real `dist-info` on `sys.path`), `tests/plugins/test_domain_registry.py::TestTheSelectionIsHandedToTheLoader` (4). Sabotage (removed `domain_providers=` in `boot.py`, after commit): 5 red — `test_both_domain_providers_load_and_bind[cold]`, `[warm]`, `test_a_disabled_provider_is_not_activated`, `test_the_configured_provider_is_activated_and_the_other_is_not[cold]`, `[warm]`; restored. `lint-imports`: 7 kept, 0 broken. `boot_static` is unchanged: it discovers nothing, and that is deliberate.

- [x] **1.2 — Keep activation off the boot budget (inferred during Execute; not in the planned list).**
  - Why it exists: activating `ai-pydantic` on every boot imported `pydantic_ai` at plugin import (~2.5 s). `tests/perf/test_startup_budget.py::TestWarmCommandBudget` went red: `warm func ping took 5206ms ... over the 4000ms budget`. It is green at `d58500f` and green again after this task.
  - Scope: `plugins/domains/functualize-ai-pydantic/src/functualize_ai_pydantic/_provider.py`, `_tool_translator.py`. `pydantic_ai` is now imported where an agent or tool is built; the type names are under `TYPE_CHECKING`.
  - Gate: the warm budget test is green serially; `import functualize_ai_pydantic` leaves `pydantic_ai` out of `sys.modules`. Plugin mypy shows the same 4 pre-existing `Agent(...)` overload errors as at base, unchanged.

## Wave 2 — job-facing type and refusals

- [x] **2.1 — Bind Tasks and make admission diagnostics actionable.**
  - Scope: `plugins/domains/functualize-tasks-local/src/functualize_tasks_local/_plugin.py`; `src/functualize/_app/boot.py` admission diagnostics; `tests/plugins/` and `tests/integration/`.
  - Gate: app jobs observe a real Tasks backed by the selected local provider; missing AI and Tasks plugins name the installable packages; no provider leaves a runnable job. Commit, remove each new binding/diagnostic handoff in turn, observe the corresponding test red, restore. Run focused tests and the tasks-local package suite.
  - Production path: selected local entry point -> ready hook -> DI(Tasks) -> post-ready admission -> engine resolution -> job body.
  - Done, part 1 — `Tasks` is bound. `LocalTasksPlugin` binds `Tasks(_provider=<its LocalTaskProvider>, _event_bus=app.event_bus)` beside `TaskProvider`. `tests/integration/test_domain_provider_activation.py::TestAJobReceivesTasks` runs `plan(tasks: Tasks)` through `FunctualizeApp.execute` on cold and warm boots and checks that the injected `Tasks` is over the plugin's own provider. Sabotage (binding removed): `[cold]` and `[warm]` red; restored.
  - Done, part 2 — refusals say what to do. The question recorded in the first pass ("where does the package name come from") is settled by the contract's *Refusal examples* (relayed in the continuation dispatch): the names are literal refusal text. `_app/boot.py` `_DOMAIN_PROVIDER_PACKAGES` maps `ai` -> `functualize-ai-pydantic` and `tasks` -> `functualize-tasks-local`. `domain_remedy()` is applied in `admit_contracts` before the result is stored, so the boot report, `app.admitted_contracts`, the engine's bind refusal and a refused CLI command all carry the same reason. `DomainInfo.configured_provider_name` keeps the configured name even when it matches nothing.
  - Proof, `tests/integration/test_domain_provider_refusals.py` (9 tests; real entry points; "not installed" is the distribution hidden from discovery, as an uninstall would hide it). Each case checks the admitted contract, the `UnsupportedParameter` report and an `execute` that ends `INVALID`:
    - no AI provider -> `Install functualize-ai-pydantic`, `[cold]` and `[warm]`;
    - no Tasks provider -> `Install functualize-tasks-local`, `[cold]` and `[warm]`;
    - two AI providers, none chosen -> `[ai] provider = "<name>"`; two Tasks providers -> `[tasks] provider = "<name>"`;
    - configured `nope` -> `` `[ai] provider = 'nope'` `` and `` `[tasks] provider = 'nope'` ``;
    - an unrelated class keeps the generic refusal.
  - Sabotage, each after commit and then restored: with `_with_domain_remedy` removed, 8 red (all but the generic case); with the `configured_provider_name` recording removed, the 2 configured-name cases red. The tasks-local package suite still passes.
  - "No provider leaves a runnable job": `execute` ends `INVALID` in every refusal case above.

## Wave 3 — both CLI doors, examples, and documentation

- [x] **3.1 — Prove CLI/app parity and repair the examples.**
  - Scope: integration tests in `tests/integration/`, `plugins/domains/functualize-ai-pydantic/examples/travel_plan/`, `plugins/domains/functualize-tasks/examples/todo/`; `docs/guides/jobs-discovery.md`; `CHANGELOG.md`; `.spec/STATUS.md`.
  - Gate: `func` single-file and CWD and FunctualizeApp run on cold and warm cache with the installed loader; AI reaches TestModel, Tasks example takes an injected parameter, and neither parameter appears in caller schema/help. Two installed providers use the configured name; no provider exits nonzero with an installable package named. Commit, break each CLI/app wiring path separately, see its test red, restore. Run the new integration tests and both example suites. Check guide links and `git diff --check`.
  - Production paths: `func` source dispatch or CWD discovery -> FunctualizeApp -> boot/DI -> engine -> job; and direct FunctualizeApp -> same boot/DI -> engine -> job.
  - Done. `tests/integration/test_domain_capability_parity.py` holds 31 passed and 8 structural skips (an app script has no single-file mode). It uses real entry points, and `AI_MODEL=test` selects PydanticAI's `TestModel`. Doors:
    - `func caps.py <job>` (`_cli/main.py::_handle_single_file`);
    - `func <job>` from the CWD (`_handle_job`), on the `func` surface and on an app script's own CLI (`cli_run`'s `app` surface);
    - `FunctualizeApp.execute`.

    Each door runs cold and warm for `ask(ai: AI)`, which answers `success (no tool calls)`, and for `plan(tasks: Tasks)`. Single-file mode writes no discovery cache (measured), so its warm row is a second run that asserts the cache is absent. `--help` has no `--ai` / `--tasks`, and `job_input_schema` has neither property. With two AI providers installed and `[ai] provider = "pydantic"`, every door uses pydantic. With `functualize-ai-pydantic` hidden, every CLI door exits nonzero and the app door is refused, all naming `functualize-ai-pydantic`.
  - Sabotage, each after commit and then restored:
    - boot `domain_providers=` removed: all 20 injection rows red (every door, cold and warm, and the configured-provider rows);
    - single-file door's app built with the providers disabled: only its 5 rows red;
    - CWD door (`_handle_job`'s `plugin_sources`) the same way: only its 5 `func-cwd` rows red;
    - `_with_domain_remedy` removed: the 4 no-provider rows red.

    The direct app door has no door-specific wiring; its rows are among the 20 the boot hand-off turns red. The first CWD sabotage was inert: it edited the `PluginSources(...)` half of `... if _disabled_plugins else None`, and with nothing disabled the `None` branch ran. It was redone on the `else` branch. `_boot_project_app` (group commands) is not exercised, because the matrix has no `JOB_GROUP` job.
  - Examples:
    - `functualize-tasks/examples/todo`: `plan_release(tasks: Tasks, rc)`, with no `MockTasks()` inside the job. 2 passed: unit with `MockTasks`, and a `FunctualizeApp` with the local provider.
    - `functualize-ai-pydantic/examples/travel_plan`: new `test_travel_plan.py` runs the documented `func travel_plan.py run --city Tokyo` offline. 2 passed: it reaches the model, and `--help` has no `--ai`.
  - Docs: `docs/guides/jobs-discovery.md` § *Domain capabilities*, whose 11 relative links resolve, anchors included. `CHANGELOG.md` `[Unreleased]`. `.spec/STATUS.md`. `git diff --check` is clean.
  - Findings outside this task, recorded in STATUS:
    - `PydanticAIPlugin` reads `[ai]` only from the environment rung (`AI_MODEL`); project config files do not reach it.
    - CI collects neither `plugins/domains/*/examples` directory.

## Wave 4 — branch verification and review handoff

- [x] **4.1 — Verify, measure dead-code delta, and open one PR.**
  - Scope: task state, checks, commit, PR; no new product behavior.
  - Gate: `uv run ruff check src/ tests/ plugins/ examples/`, `uv run ruff format --check src/ tests/ plugins/ examples/`, `uv run mypy src/`, `uv run lint-imports`, focused `uv run pytest` selections bounded by the repository test-tier rule, package example checks, `git diff --check`, and `uv run python .github/scripts/dead_code_delta.py d58500f76ba65ba169451e3cb4af3820e271e266 HEAD`. Paste commands and actual outputs, including red sabotage results, into the handoff. Push only the feature branch and open a ready PR against master. Keep feature artifacts on the PR branch for review; do not perform deletion-only cleanup or merge.
  - Done. Every gate was run at `cf9460c584c0069682cc8f555f3ce48ebd31862f`, after `uv sync --frozen --all-extras --all-packages` (exit 0):
    - `ruff check src/ tests/ plugins/ examples/` → All checks passed!
    - `ruff format --check …` → 1816 files already formatted
    - `mypy src/` → Success: no issues found in 422 source files
    - `lint-imports` → Contracts: 7 kept, 0 broken
    - `git diff --check d58500f7… HEAD` → exit 0
    - `dead_code_delta.py d58500f76ba65ba169451e3cb4af3820e271e266 HEAD` → `NEW_DEAD: 0  TESTS_ONLY: 0`, exit 0. Five pre-existing `NEIGHBOURHOOD` attributes in `_app/boot.py` remain; none was added by this branch.
  - Tests at the same head:
    - step tier: `tests-for-diff` exit 0, 38 paths; the `tests/` paths gave 541 passed, 80 skipped;
    - wave tier: `tests/plugins tests/spec` 1092 passed, 208 skipped; `tests/integration` 501 passed, 42 skipped;
    - `tests/perf/` run serially: 46 passed, 17 skipped.
  - Package suites:
    - `functualize-ai` 22 passed; `functualize-ai-pydantic` 27; `functualize-tasks` 15; `functualize-tasks-local` 15;
    - example suites: `ai-pydantic/examples` 2 passed, `tasks/examples` 2 passed;
    - root `examples/` (CI's examples job) 287 passed.
  - Sabotage evidence is recorded under 1.1, 2.1 and 3.1. 4.1 adds no product behaviour, so it was not re-run. The full suite (tip tier) is CI's, on the PR. `.spec/features/domain-capability-injection/` stays on the branch, with no cleanup commit and no merge.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["0.1"]},
    {"id": 1, "tasks": ["1.1", "1.2"]},
    {"id": 2, "tasks": ["2.1"]},
    {"id": 3, "tasks": ["3.1"]},
    {"id": 4, "tasks": ["4.1"]}
  ]
}
```
