# Panel Print Capture — Tasks

## Wave 0 — Bug Reproduction

- [x] **0.1** Author `tests/_cli/test_panel_print_capture_regression.py` covering pre-start sessions, panel write errors, modal rendering, shutdown, slow UI, stalled loop, takeover ordering, and ownership concurrency. Temporarily apply the earlier prototype and confirm both lifecycle bugs (pre-start open/close disables capture; single panel write error disables capture) fail against a real running app.

## Wave 1 — Production Implementation and Changelog

- [x] **1.1** Implement tidied `src/functualize/_cli/tui/panel_print_capture.py` using one FIFO outbox, monotonic counters, bounded condition wait, non-latching error/pre-start handling, literal `Text` rendering (`style="red"` for `stderr`, `style=""` for `stdout`), non-recursive `sys.__stderr__` failure diagnostics, and no dead `_closed` state.
- [x] **1.2** Wire `PanelPrintCapture` once in `FunctualizeInlineTUI.__init__` (`src/functualize/_cli/tui/app.py`) and bracket `app._func_app.execute(request)` inside `_panel_live_zone` (`src/functualize/_cli/tui/job_execution.py`).
- [x] **1.3** Add an `## [Unreleased]` entry in `CHANGELOG.md` describing panel print capture and lifecycle recovery in plain prose.

## Wave 2 — Test Suite

- [x] **2.1** Add `tests/tui_audit/test_panel_print_capture.py` byte-for-byte unchanged and verify its SHA-256 digest matches the source file.
- [x] **2.2** Confirm `tests/_cli/test_panel_print_capture_regression.py` passes hygiene checks and contains all regression cases (including pre-start, write-error, modal, shutdown, slow UI, stalled loop, takeover ordering, timed-out batch ordering, and non-recursive diagnostics).

## Wave 3 — Verification, Sabotage, and Checks

- [ ] **3.1** Run `ruff check`, `ruff format --check`, `mypy src/`, `lint-imports`, protected + regression tests, TUI wave suite, and fast suite (running `tests/test_testing_fake_keyring.py` separately). Commit before sabotaging.
- [ ] **3.2** Run the single-fault sabotage suite on committed code (subscription removed, bracket removed, pre-start latch, draw-error latch, stderr unstyled, output after footer, markup interpreted, trailing spaces lost, takeover barrier removed), restoring with `git checkout --` after each fault and re-verifying green afterwards.
- [ ] **3.3** Run `dead_code_delta.py`, `verify_spec_task_graph.py`, and `verify_message_hygiene.py`. Record results here and push the branch with `.spec/features/panel-print-capture/` retained for review and verification.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["0.1"]},
    {"id": 1, "tasks": ["1.1", "1.2", "1.3"]},
    {"id": 2, "tasks": ["2.1", "2.2"]},
    {"id": 3, "tasks": ["3.1", "3.2", "3.3"]}
  ]
}
```
