# Tasks — domain capability injection

Only an unchecked task in the lowest incomplete wave may start. A task is checked only after its own acceptance gate and production-path sabotage evidence. Commit finished implementation before sabotage and restore it safely. The selected execution context anchor is `AGENTS.md`, `.spec/CONSTITUTION.md`, `.spec/ARCHITECTURE.md`, `.spec/TESTING.md`, optional `.spec/STATE.md`, and this `tasks.md`.

## Wave 0 — measured baseline and native plan

- [x] **0.1 — Measure hypotheses and record approved behavior.**
  - Scope: this feature's `shape.md`, `spec.md`, `contracts.md`, `plan.md`, and `tasks.md`; read-only probes of `_app/boot.py`, `_plugins/domain_registry.py`, `_plugins/loader.py`, and the two provider plugins.
  - Gate: the live FunctualizeApp probe on `d58500f` shows selected names in DomainRegistry, neither provider in PluginLoader.loaded_plugins, and no AI/Tasks DI binding. The explicit-provider diagnostic shows AI/PydanticAI/TaskProvider in DI and only Tasks still refused. `report_unsupported_parameters` runs after APP_READY on standard and static boot, so early classification is refuted. This task is planning only and adds no source path requiring sabotage.

## Wave 1 — activate selected implementations

- [ ] **1.1 — Connect selected domain entry points to the normal plugin lifecycle.**
  - Scope: `src/functualize/_app/boot.py`, `src/functualize/_plugins/domain_registry.py`, `src/functualize/_plugins/loader.py`; new real-entry-point tests in `tests/plugins/` and `tests/integration/`.
  - Gate: installed single providers appear in the loader's activated instances and create AI / TaskProvider DI bindings at APP_READY. Two-provider fixtures select the configured provider and refuse ambiguity; an unavailable configured name cannot silently fall back. A test removes the activation call after commit and fails on cold and warm app boots. Run focused new tests and `uv run lint-imports`.
  - Production path: `boot_standard` -> domain scan/selection -> loader activation -> ready hook -> DI registry.

## Wave 2 — job-facing type and refusals

- [ ] **2.1 — Bind Tasks and make admission diagnostics actionable.**
  - Scope: `plugins/domains/functualize-tasks-local/src/functualize_tasks_local/_plugin.py`; `src/functualize/_app/boot.py` admission diagnostics; `tests/plugins/` and `tests/integration/`.
  - Gate: app jobs observe a real Tasks backed by the selected local provider; missing AI and Tasks plugins name the installable packages; no provider leaves a runnable job. Commit, remove each new binding/diagnostic handoff in turn, observe the corresponding test red, restore. Run focused tests and the tasks-local package suite.
  - Production path: selected local entry point -> ready hook -> DI(Tasks) -> post-ready admission -> engine resolution -> job body.

## Wave 3 — both CLI doors, examples, and documentation

- [ ] **3.1 — Prove CLI/app parity and repair the examples.**
  - Scope: integration tests in `tests/integration/`, `plugins/domains/functualize-ai-pydantic/examples/travel_plan/`, `plugins/domains/functualize-tasks/examples/todo/`; `docs/guides/jobs-discovery.md`; `CHANGELOG.md`; `.spec/STATUS.md`.
  - Gate: `func` single-file and CWD and FunctualizeApp run on cold and warm cache with the installed loader; AI reaches TestModel, Tasks example takes an injected parameter, and neither parameter appears in caller schema/help. Two installed providers use the configured name; no provider exits nonzero with an installable package named. Commit, break each CLI/app wiring path separately, see its test red, restore. Run the new integration tests and both example suites. Check guide links and `git diff --check`.
  - Production paths: `func` source dispatch or CWD discovery -> FunctualizeApp -> boot/DI -> engine -> job; and direct FunctualizeApp -> same boot/DI -> engine -> job.

## Wave 4 — branch verification and review handoff

- [ ] **4.1 — Verify, measure dead-code delta, and open one PR.**
  - Scope: task state, checks, commit, PR; no new product behavior.
  - Gate: `uv run ruff check src/ tests/ plugins/ examples/`, `uv run ruff format --check src/ tests/ plugins/ examples/`, `uv run mypy src/`, `uv run lint-imports`, focused `uv run pytest` selections bounded by the repository test-tier rule, package example checks, `git diff --check`, and `uv run python .github/scripts/dead_code_delta.py d58500f76ba65ba169451e3cb4af3820e271e266 HEAD`. Paste commands and actual outputs, including red sabotage results, into the handoff. Push only the feature branch and open a ready PR against master. Keep feature artifacts on the PR branch for review; do not perform deletion-only cleanup or merge.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["0.1"]},
    {"id": 1, "tasks": ["1.1"]},
    {"id": 2, "tasks": ["2.1"]},
    {"id": 3, "tasks": ["3.1"]},
    {"id": 4, "tasks": ["4.1"]}
  ]
}
```
