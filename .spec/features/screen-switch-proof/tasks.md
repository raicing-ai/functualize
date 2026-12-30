# Tasks: screen-switch-proof

Building approved by the maintainer, 2026-12-30.

Write each new test first and see it fail. Commit before breaking code on purpose.
`pytest` below means `uv run pytest -q`.

**Done for every task:** its gate passes, and `ruff check`, `ruff format --check`,
`mypy src/` and `lint-imports` are clean.

**Transitional:** no task before T10 has a caller in the product, and T10 has one only
in the tests' start script. `plan.md` says why.

## Wave 0

- [x] **T1 A run can be stopped.** Files: `src/functualize/_types/errors.py`,
  `src/functualize/types/__init__.py`, `src/functualize/_primitives/run_control.py`
  (new), `tests/primitives/test_run_control.py` (new),
  `tests/test_public_api_surface.py`.
  - `RunStopped`; `RunControl` with `stop`, `call`, `checkpoint`, `freeze`, `may_save`;
    the list of started commands with "sent" and "could not send".
  - Tests: a loop, a one-line loop, a waiting call, `except Exception`, cleanup, a body
    that always calls a save, a body that ends at the same moment (200 times); raised
    once; the first reason stays.
  - Gate: `pytest tests/primitives/test_run_control.py tests/test_public_api_surface.py`
- [x] **T2 Old input.** Files: `src/functualize/ui/_session/__init__.py` (new),
  `src/functualize/ui/_session/input_gate.py` (new),
  `tests/ui/session/test_input_gate.py` (new).
  - Spec section 2, every rule. Every case is also fed one byte at a time.
  - A Hypothesis test: whatever arrives before the screen is ready, no byte of it comes
    out, and after F2 or the end of the paste a new key does.
  - Gate: `pytest tests/ui/session/test_input_gate.py`
- [x] **T3 Questions.** Files: `src/functualize/ui/_session/question_desk.py` (new),
  `tests/ui/session/test_question_desk.py` (new).
  - Spec section 1, rules 4 and 5; section 5, rules 2 and 3. A clock is passed in.
  - Tests: an old token; an answer at the deadline with the timer held back; answer,
    deadline and cancel from three threads, one outcome; a second question is busy.
  - Gate: `pytest tests/ui/session/test_question_desk.py`
- [x] **T4 What Ctrl+C means.** Files: `src/functualize/ui/_session/stop_policy.py` (new),
  `tests/ui/session/test_stop_policy.py` (new).
  - The table of section 3, with a clock passed in. A held key is many presses.
  - Gate: `pytest tests/ui/session/test_stop_policy.py`

## Wave 1

- [x] **T5 The engine obeys the stop.** Files: `src/functualize/_types/run_request.py`,
  `src/functualize/_engine/executor.py`, `src/functualize/_engine/exec_policy.py`,
  `tests/engine/test_run_stopped.py` (new), `tests/types/test_run_request.py`.
  - The result table of `contracts.md`; `Retry`; hooks run as after a failure; children
    get no control; after `freeze()` nothing closes the run; without a control the same
    calls as before.
  - Gate: `pytest tests/engine/test_run_stopped.py tests/types/test_run_request.py
    tests/engine/test_lifecycle_order.py tests/test_facade_loc_limits.py`
- [x] **T6 Started commands.** Files: `src/functualize/_engine/capabilities/shell.py`,
  `src/functualize/_engine/capabilities/log.py`,
  `src/functualize/_engine/capabilities/state.py`,
  `tests/engine/test_shell_stop.py` (new).
  - One method starts a process and lists it while it runs. `checkpoint()` on return.
  - Tests: each of the four ways to start; a finished command is off the list; a command
    that ignores signals; a signal that cannot be sent.
  - Gate: `pytest tests/engine/test_shell_stop.py` and the existing tests that name
    `Shell` (`rg -l "WiredShell|types.shell|import Shell" tests`)
- [x] **T7 One reader, and the terminal's settings.** Files:
  `src/functualize/ui/_session/key_reader.py` (new),
  `src/functualize/ui/_session/terminal_state.py` (new),
  `src/functualize/ui/_session/piped_app.py` (new), `tests/ui/session/_piped_apps.py` (new),
  `tests/ui/session/test_key_reader_pty.py` (new).
  - Tests on a pseudo-terminal: all keys arrive in order; a pipe nobody empties does not
    stop Ctrl+C; settings that are wrong once, and wrong for good; both Textual drivers
    read from the pipe and nothing else reads the terminal.
  - Gate: `pytest tests/ui/session/test_key_reader_pty.py`

## Wave 2

- [x] **T8 Forced stop.** Files: `src/functualize/ui/_session/forced_stop.py` (new),
  `tests/ui/session/test_forced_stop_pty.py`, `tests/ui/session/_forced_stop.py` (new).
  - Section 4. Each step is made to hang once, and the others still happen.
  - Gate: `pytest tests/ui/session/test_forced_stop_pty.py`
- [ ] **T9 Full screen and plain output.** Files:
  `src/functualize/ui/_session/output.py` (new),
  `src/functualize/ui/_session/full_screen.py` (new),
  `src/functualize/ui/_session/plain_host.py` (new), `tests/ui/session/test_hosts.py`
  (new).
  - A Pilot test for the screen: name, state, output, question, lock. Plain: every kind
    of question, no echo for a secret, the lock.
  - Gate: `pytest tests/ui/session/test_hosts.py`

## Wave 3

- [ ] **T10 The session in the real `func`.** Files:
  `src/functualize/ui/_session/session.py` (new), `src/functualize/ui/__init__.py`,
  `src/functualize/_cli/tui/session_host.py` (new),
  `src/functualize/_cli/tui/job_execution.py`, `tests/e2e/session/_start.py` (new),
  `tests/e2e/session/_drive.py` (new), `tests/e2e/session/jobs.py` (new),
  `tests/e2e/session/test_switch_pty.py` (new), `tests/test_public_api_surface.py`,
  `tests/test_facade_loc_limits.py`.
  - The seam in `run_job`; the default is today's worker. The tests' start script.
  - Covers A1, A6, A10, A16.
  - Gate: `pytest tests/e2e/session/test_switch_pty.py tests/tui_audit
    tests/_cli/test_job_execution_thread_worker.py tests/_cli/test_keymaps_pilot_coverage.py
    tests/e2e/test_tui_prompt_routing_pty.py tests/e2e/test_handoff_prompt_pty.py
    tests/test_public_api_surface.py tests/test_facade_loc_limits.py`

## Wave 4

Each task writes one test file. A fault it finds is fixed in the module that has it,
with a test there. These fixes are made one after another.

- [ ] **T11 Old input, in `func`.** File: `tests/e2e/session/test_old_input_pty.py` (new).
  Covers A2, A3, A4, A5, A7. Gate: `pytest` on that file.
- [ ] **T12 A broken terminal, in `func`.** File:
  `tests/e2e/session/test_broken_terminal_pty.py` (new). Covers A8, A9. Gate: that file.
- [ ] **T13 Cancel, in `func`.** File: `tests/e2e/session/test_cancel_pty.py` (new).
  Covers A11, A12, A15. Gate: that file.
- [ ] **T14 Forced stop, in `func`.** File: `tests/e2e/session/test_forced_stop_pty.py`
  (new). Covers A13, A14, on files and on SQLite. Gate: that file.

## Wave 5

- [ ] **T15 The result.** Files: `tests/e2e/session/repeat.py` (new),
  `.spec/features/screen-switch-proof/result.md` (new),
  `contributor/architecture/codemaps/modules.md`.
  - The timing cases 20 times each, with the slowest time. A1 to A16 on macOS if a
    runner is there; if not, the result says so.
  - Break each promise once on purpose (the lock, the token, the deadline, the window,
    `may_save`, the signal, the restore check) and see a test fail.
  - The whole test suite once.
  - `result.md` says for each promise: kept, or not kept and why. Then the maintainer
    decides what happens next. No pull request is merged before that.
  - Gate: every line of `result.md` names a test or a measurement.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["T1", "T2", "T3", "T4"]},
    {"id": 1, "tasks": ["T5", "T6", "T7"]},
    {"id": 2, "tasks": ["T8", "T9"]},
    {"id": 3, "tasks": ["T10"]},
    {"id": 4, "tasks": ["T11", "T12", "T13", "T14"]},
    {"id": 5, "tasks": ["T15"]}
  ]
}
```
