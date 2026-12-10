# Wave 4 Host & Ingress Capability Checkpoint (Internal G4)

**Checkpoint Status:** Implementer-recorded internal G4 checkpoint under the owner-reconfirmed gate-cadence amendment (`2b601f0b` / `6921d2a4`). **No self-approval is claimed.** Independent cross-family verification of Wave 4 (including this checkpoint's capability/no-leak matrix, current-host matrix, parent baseline rows, and planned replacement rows) is required in the dedicated **Wave-4 section** of the consolidated final review and separate Verification QA run at the final Wave 8 head.

- **Branch:** `sdd/script-class-job-door`
- **Base at Wave 4 continuation:** `37c31a52ed58ae6f1c4c1c3572148f9aa9e38f93` (Task `4.1` completed at `1c27f329`)
- **Current `origin/master`:** `de28f55a830f994dc695aa357cb35e70425a17a4` (terminal-host branch is not merged on `master`; fallback host order from `plan.md` governs)
- **Measured commits:**
  - `9f76494b`: continuation-owner record
  - `0565178b`: bounded Task 2.4 regression repair (`app/utils.py::_cache_entry_sources_fresh` skips non-sha256 synthetic placeholder hashes)
  - `8f0bc938` -> `d0547b5a`: Task 4.2 (CLI & embedded host collector binding)
  - `46f7b688` -> `f0d984a3`: Task 4.3 (TUI & shell-handoff run-scoped collector binding)
  - `b8ba795c` -> `d2c3b5b3` -> `96d10a33`: Task 4.4 (deliberate sequential `Invoke` / `Deps` collector grant; parallel withholding)
  - `8a474776`: Task 4.5 (complete producer inventory & wire/event/workflow-control/MCP/agent ingress audit)

## Complete Producer Inventory (`RunRequest(` / `nested_request(` / `request_from_envelope(`)

Pinned by automated repository scan in `tests/engine/test_run_request_ingress.py::test_producer_inventory_matches_audited_set` across `src/functualize/` and `plugins/adapters/*/src/`:

| Module | Surface(s) / Door | Collector Policy | Witness |
| --- | --- | --- | --- |
| `src/functualize/_types/run_request.py` | `request_from_envelope`, `nested_request` | `input_collector=None` by default; excluded from equality, hash, repr | `tests/types/test_run_request.py`, `tests/engine/test_run_request_ingress.py` |
| `src/functualize/app/adapters/_request_builder.py` | `cli`, `func.*`, `app.adapter.*` | Attached iff `surface in CONSOLE_SURFACES` and `resolve_host_collector(...)` sees active interactive terminal / host (`host_collector_scope`); never on `--help`, preview, pipe, non-TTY, or `StdoutSurface` off-TTY | `tests/adapters/test_request_builder.py::TestHostCollectorBinding` |
| `src/functualize/_cli/tui/job_execution.py` | `tui.inline` | Run-scoped `_TuiRunCollector` keyed by per-run `_active_input_run_token`, marshalled via `call_from_thread`, closed in `finally` | `tests/integration/test_cli_workflow_parity.py::TestTuiRunScopedCollectorBinding` |
| `src/functualize/_cli/inline_tui.py` | `tui.shell` | Run-scoped `_ScopedHandoffCollector` bound to the active run only; non-owning / cancelled runs refused | `tests/integration/test_cli_workflow_parity.py::TestTuiRunScopedCollectorBinding` |
| `src/functualize/_engine/capabilities/invoke.py` | `invoke`, `invoke.parallel` | Sequential `WiredInvoke` explicitly forwards `parent_request.input_collector` within same scope; parallel batch forces `input_collector=None` | `tests/engine/test_nested_delivery_inputs.py`, `tests/engine/test_run_request_ingress.py` |
| `src/functualize/_engine/dependency_runner.py` | `engine.dependency` | Explicit same-scope grant (`input_collector=parent.input_collector` only on same scope) | `tests/engine/test_nested_delivery_inputs.py`, `tests/engine/test_run_request_ingress.py` |
| `src/functualize/_engine/workflow_orchestrator.py` | `engine.step` | `nested_request` resets to `None` today (reached-step staged grant implemented in Task 6.2); headless workflows carry `None` | `tests/engine/test_run_request_ingress.py` |
| `src/functualize/app/core.py` | `app.execute` (`request_for`) | `input_collector=None`; zero TTY/getpass probes | `tests/engine/test_run_request_ingress.py::test_app_event_and_workflow_control_producers_carry_no_collector_or_tty` |
| `src/functualize/_app/impl.py` | `event.job-submit` (`on_job_submit_event`) | `input_collector=None`; zero TTY/getpass probes | `tests/engine/test_run_request_ingress.py::test_app_event_and_workflow_control_producers_carry_no_collector_or_tty` |
| `src/functualize/app/_workflow_control.py` | `guarded_execute` | `input_collector=None`; zero TTY/getpass probes | `tests/engine/test_run_request_ingress.py::test_app_event_and_workflow_control_producers_carry_no_collector_or_tty` |
| `plugins/adapters/functualize-http/src/functualize_http/__init__.py` | `http` | Ignores spoofed `"input_collector"` key in envelope; executes with `input_collector=None` and zero TTY/getpass probes | `plugins/adapters/functualize-http/tests/test_request_envelope.py::TestWireEnvelopeRefusesCollectorAndTty` |
| `plugins/adapters/functualize-lambda/src/functualize_lambda/__init__.py` | `lambda` | Refuses `"input_collector"` payload key (`400 Invalid`, zero runs); valid event runs with `input_collector=None` and zero TTY/getpass probes | `plugins/adapters/functualize-lambda/tests/test_request_envelope.py::TestLambdaWireHasNoCollectorOrTty` |
| `plugins/adapters/functualize-mcp/src/functualize_mcp/_server.py` | `mcp.tool` | `input_collector=None`; zero TTY/getpass probes | `tests/engine/test_run_request_ingress.py::test_mcp_producers_carry_no_collector_or_tty` |
| `plugins/adapters/functualize-mcp/src/functualize_mcp/_tools.py` | `mcp.run-job`, `mcp.async` | `input_collector=None`; zero TTY/getpass probes | `tests/engine/test_run_request_ingress.py::test_mcp_producers_carry_no_collector_or_tty` |
| `src/functualize/_engine/agent_step.py` (consumer boundary) | `CliPromptExecutor` | Hostless `CliPromptExecutor(host=None)` raises `InputNotAvailable` without probing `active_collector`/`getpass` and ignores `RunRequest.input_collector` | `tests/workflow/test_agent_step_refusals.py::TestAgentStepDoesNotInheritHumanCollector` |

## Capability & No-Leak Matrix (D28)

- **Serialization / Equality / Hash / Repr:** `_Collector` with poison `__repr__`, `__str__`, `__deepcopy__`, `__reduce__` never appears in `RunRequest` equality, `hash(req)`, `repr(req)`, `JobResult`, `JobResult.metadata`, event-bus `*` stream, scope/run stores, or any file under `HOME`/`XDG_*`/project (`test_run_request_ingress.py`).
- **0.5.0 Current-Host Matrix (Fallback Order per `plan.md`):**
  - Terminal-host PR #159 is absent on `origin/master` (`de28f55a`), so Wave 4 binds to the 0.5.0 host seam: `host_collector_scope` + `resolve_host_collector` in `src/functualize/app/adapters/_request_builder.py`, `_cli/main.py` host calls, `_TuiRunCollector` in `_cli/tui/job_execution.py`, and `_ScopedHandoffCollector` in `_cli/inline_tui.py`.
  - Ambient `app.extensions` and non-interactive `StdoutSurface` off-TTY do not supply a fallback collector in `resolve_host_collector`.
  - Future integration note: when terminal-host integrates later, 0.5.0 host bindings map onto `terminal_host` / `PromptDock` / `inline_prompt_session` / `prompt_answers`, and Task 6.4 retires ambient T45 automatic prompting.

## Parent Baseline Preservation & Planned Replacement Rows

Historical parent witnesses (`matrix/baseline.md`, preserved SHA-256 hashes unchanged) remain untouched in Wave 4:
- `matrix/unfixed-g8.md` (`9f72def58c521bdaf39edf7e926dd57d9d2dcb387c0c60785e370fe62930f70`)
- `matrix/unfixed-g9.md` (`56db5c1b5b9969add78dd7eded8a324b536794a5fc3c04ac0d2f4c860ad136c1`)
- Parent G8 / G9 / AC-4 / AC-7 / AC-11 baseline controls remain green (`tests/surfaces/test_job_identity_parity.py`, `tests/execution/test_lazy_materialization.py`).
- Planned child replacement rows (executed in Waves 5 & 8, audited at Task 8.2):
  - Canonical `C-01` class-method single-file selection & retired raw/dotted selector refusal (Task 5.1 -> Task 8.1/8.2).
  - Dual-node readiness & one-grammar parity across `func`, embedded Click, TUI, and completion (Tasks 5.2–5.6 -> Task 8.1).
  - Shared single-read `InputPreparationService` cutover retiring ambient T45 prompts (Task 6.4 -> Tasks 7.1, 8.1, 8.2).

## Static Gates & Dead-Code Delta at Wave 4 Exit

- `uv run ruff check src/ tests/ plugins/ examples/` -> passed
- `uv run ruff format --check src/ tests/ plugins/ examples/` -> 1833 files formatted
- `uv run lint-imports` -> 7 kept, 0 broken
- `uv run mypy src/` -> 0 issues in 426 source files
- `uv run python .github/scripts/dead_code_delta.py 37c31a52ed58ae6f1c4c1c3572148f9aa9e38f93 8a4747769a618e95eb0d300f06d09832ed983879` -> `NEW_DEAD: 0  TESTS_ONLY: 0`
- Bounded Wave 4 suites all green (`tests/pipeline/test_completions_data.py` + `test_display_provider_discovery.py` + `test_cache_qualified_names.py` 26 passed; `tests/adapters/test_request_builder.py` + `test_adapter_entry_point_parity.py` 29 passed, 1 skipped; `tests/integration/test_cli_workflow_parity.py` + `test_job_execution_thread_worker.py` 26 passed; `tests/engine/...` 394 passed, 1 skipped; Task 4.5 core + HTTP/Lambda/MCP suites 28 + 13 + 51 + 4 passed).

## Open Discrepancies (Out of Wave 4 Scope, Tracked)

1. `tests/cli/test_root_boundary_migration.py` under `--all-packages` hangs when attached to a controlling `/dev/tty` because legacy ambient-T45 + `functualize-inline` (`InlinePlugin`) calls `getpass` on `/dev/tty` (pre-existing legacy behavior; retired in Task 6.4).
2. Inherited `X1`: `tests/test_public_api_surface.py::TestAllMatchesExpected::test_no_unexpected_additions[functualize.job]` (`PromptIfMissing`, originated in Task 1.1; addressed in Wave 7 Task 7.1 / ADR-049).
3. Inherited `X2`: `tests/integration/test_decision_gate_e2e.py::test_a_rate_limited_provider_blocks_at_once` load-sensitive timing test under `-n auto`.

**Go/No-Go for Wave 5 (Implementer Internal Record):** All Wave 4 tasks (`4.1`–`4.6`), capability/no-leak witnesses, bounded suites, static checks, and `dead_code_delta.py` (`NEW_DEAD: 0`) pass locally; ready to begin Wave 5 (`5.1`) under the continuous-sequence gate-cadence amendment (independent review and separate QA occur once at the final Wave 8 head).
