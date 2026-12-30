# Plan: screen-switch-proof

Spec confirmed by the maintainer on 2026-12-30. All facts are at `f484d9cf`.

## Retrieval

- **Tools.** `rg`, reading, and graphify (graph `fresh`, fingerprint `46ae72b0dd1e`).
  zvec-grep and serena are not installed on this machine, so prose was read
  directly and references were taken with `rg`.
- **Skills consulted:** `python-design-patterns` (this repository). No refactoring
  catalogue was available. The smell names are the common catalogue names.
- **Trials,** both thrown away. (1) Two screens in turn with one reader for all
  keys: `yes` and Enter in the gap, two cut pastes, half an escape sequence, half a
  character, Ctrl+C in the gap, and two clean switches. All eight did what the spec
  says. (2) A cancel raised in a job thread: see P6.

Findings that shaped the approach:

| # | Finding | Effect |
|---|---|---|
| F1 | Textual ignores `driver_class` for an inline app (`App._build_driver`), and both drivers read `self.fileno`. In the first trial two readers shared the terminal, and more than half of the keys were lost | One reader owns the terminal's input. Each screen gets a pipe: the host replaces `driver.fileno` after `_build_driver` |
| F2 | With one reader, Ctrl+C, the gap, the lock and a stuck screen are one case, not one for each driver | No hook in Textual's input thread |
| F3 | A terminal's reply can arrive in the middle of an unfinished escape sequence. Read in order, the sequence never ends and the lock stays | Known replies are lifted out first. They never lock |
| F4 | A pipe that a stuck screen does not empty would block the reader, and with it Ctrl+C | The pipe does not block. Keys that do not fit are dropped |
| F5 | Textual does not show the cursor again when `tcgetattr` fails, which it does on a pipe | The session sets and restores the terminal's settings and sends the codes itself |
| F6 | `run_job` starts a worker that belongs to the screen, and `execute_job_sync` writes to widgets | The start gets one seam. The session has its own run body |
| F7 | One place runs a job's body: `_call_recording_escape` | The cancel's window opens and closes there |
| F8 | `Shell` starts processes in four places and lists only background ones | One method starts and lists them all |
| F9 | A job that is nearly always inside Functualize gives another thread no moment to raise the cancel | `Log`, `State` and `Shell` also check when they return |

## BEFORE

```text
_cli/inline_tui.py   launch_inline_tui: runs one app after another
      |
      v
_cli/tui/app.py  FunctualizeInlineTUI ---- Textual driver reads the terminal
      |                                    and restores it, errors hidden
      v
_cli/tui/job_execution.py                  _cli/tui/panel_prompt.py
  run_job -> app.run_worker  ----------->    PromptDock in this app (ui/)
  execute_job_sync writes to this app
      |  app.execute(request)
======|=========================== public / internal ====================
      v
_engine/executor.py -> exec_policy.py (Retry) -> _call_recording_escape -> job
      |                                                |
      v                                                v
_primitives/run_store.py                 _engine/capabilities/shell.py
  close_run                                4 x Popen, lists background only
```

Smells it carries:

- **Large class**: `FunctualizeInlineTUI` (2,865 lines) and `JobExecutionEngine`.
- **Feature envy**: `execute_job_sync` runs a job but works mostly on the app's
  widgets. This is why the run cannot outlive the screen.
- **Duplicated code**: four `Popen` calls in `shell.py`.

## AFTER

```text
_cli/tui/session_host.py (new)   launch_session_tui; SessionInlineTUI
      |          \                 (subclass: driver, start of a job, Ctrl+Q)
      |           \--> _cli/tui/job_execution.py: run_job -> app's job starter
      v                                             (default: the worker, as today)
ui/_session/ (new)
  session.py ------ owns the job thread and the order of hosts
    |-- input_gate.py      bytes -> keys; old input, lock, unlock     (no I/O)
    |-- key_reader.py      the only reader of the terminal; pipe to a screen
    |-- question_desk.py   one question, who may answer, first wins   (no I/O)
    |-- stop_policy.py     what a Ctrl+C means now                    (no I/O)
    |-- terminal_state.py  save, check and restore the settings
    |-- output.py          the job's output, for every host
    |-- forced_stop.py     the 1.1 s way out
    |-- full_screen.py     thin Textual screen
    '-- plain_host.py      plain lines and plain questions
      |                                   |
======|===================================|===== public / internal ======
      v                                   v
_engine/executor.py, exec_policy.py   _primitives/run_control.py (new)
_engine/capabilities/shell.py ------>   the stop request, the window of the
  log.py, state.py                      job's own code, "may a result be
      |                                 saved", started commands
      v                                   |
_primitives/run_store.py                  v
  (unchanged)                         _types/errors.py  RunStopped
_types/run_request.py  + control  (carried like input_collector)
```

Every arrow goes down. `ui/` already imports `_primitives` at runtime (ADR-050).
`_engine` never imports `ui/` or `_cli/`: both ends meet in `RunControl`. No peer
layer imports another. `_cli` uses `functualize.ui.TerminalSession` only.

**Drafts that were rejected**

1. *Recognize Ctrl+C in Textual's input thread, with a second reader for the gap.*
   Two readers, two copies of the old-input rules, and a handover between them in
   the most fragile moment. F1 and F2.
2. *Raise the cancel from the reader without looking.* It can land in the code that
   saves the run.
3. *Turn `sys.monitoring` on when somebody cancels.* A loop that is already running
   never saw it (Python 3.12 and 3.13), and 3.11 does not have it.
4. *Put the session into `app.py`.* It would grow a class that is already too large.

**Smells that this shape could bring, checked.** `session.py` could become the next
*large class*: the rules live in three modules without I/O, and the class has a limit
of 300 executable lines in a test. `RunControl` has three jobs that change for one
reason, the stop of a run; the list of commands is a class of its own in the same file.

## Approach

**Stop request (`_primitives/run_control.py`).** `RunControl.stop(reason)` keeps the
first reason. A helper thread looks at the job thread's stack every 2 ms. It asks
Python for the exception only when no `functualize` frame lies above the job's body.
`RunControl.call(function, kwargs)` is the window: when the body ends it closes the
window, takes back a request that has not arrived, and catches one that arrives late.
`checkpoint()` raises on the return from `Log`, `State` and `Shell`. After
`freeze()`, `may_save()` is false for ever.

**Engine.** `_call_recording_escape` calls the body through the control if there is
one. A `RunStopped` that leaves the job gives `CANCELLED`, or `FAILURE` for
`not_answered`; the second also when the job caught it. `Retry` never repeats it.
The three places that close a record or a scope ask `may_save()` first. Children do
not inherit the control. Without a control nothing changes.

**Old input (`input_gate.py`).** A state machine from bytes to tokens: key, paste,
report. It knows F2 and Ctrl+C in the old and the new keyboard protocol. It keeps
unfinished input across screens. It is told only three things: the switch began, the
screen is ready, a question is about to be shown.

**Questions (`question_desk.py`).** The run's `PromptCollector`. The job thread waits
here, not in a screen. A host gets a token when it is ready, and an answer without the
current token is refused. The deadline is compared when an answer arrives, not only
when a timer fires.

**Order of hosts (`session.py`).** Screen closes; check the terminal; open the next
one, or the old one again, or plain output. The main thread does this and nothing
else, so a stuck screen stops only itself.

**Forced stop (`forced_stop.py`).** Runs in the reader's thread: freeze, tidy up from a
helper thread, ask the terminal for a last reply, send the signals, write the message,
`os._exit(130)`. Each step has its own limit and none takes a lock that a job can hold.

**No switch in the product.** Nothing in `src/` calls `launch_session_tui` yet. The
tests' start script puts it in the place of `launch_inline_tui` and then runs the real
`main`.

## Files

New: the ten modules of `ui/_session/` (with `__init__.py`), `_cli/tui/session_host.py`,
`_primitives/run_control.py`. Changed: `_types/errors.py`, `types/__init__.py`,
`_types/run_request.py`, `ui/__init__.py`, `_engine/executor.py`,
`_engine/exec_policy.py`, `_engine/capabilities/{shell,log,state}.py`,
`_cli/tui/job_execution.py`. No new dependency.

## Surviving smells

| Smell | Where | Why | Maintainer review |
|---|---|---|---|
| **Dead code** for a while | `launch_session_tui` has no caller in `src/` | The proof must not change the product. It ends when the session replaces the worker, or when the proof fails and the code goes | **yes** |
| **Inappropriate intimacy** | `session_host.py` and `full_screen.py` override Textual's private `_build_driver` and set `driver.fileno` | Textual has no public way to give an inline app its input (F1). One helper does it, and a test fails if Textual changes it | **yes** |
| **Large class** | `JobExecutionEngine`, `FunctualizeInlineTUI` | Older. The first grows by about 15 lines, the second not at all | no |
| **Duplicated code** for a while | The session's run body beside `execute_job_sync` | Merging them now would change every panel job | no |

Nothing on the *Forbidden Patterns* list is in the AFTER shape.

## Risks

- **R1.** Raising in another thread uses `PyThreadState_SetAsyncExc`, a CPython function.
  On another Python the cancel falls back to the checkpoints and to questions.
- **R2.** Looking at the stack is not exact to the instruction. The window catches a
  late one, and A12 runs that case many times.
- **R3.** A library that is interrupted can be left in a bad state. This is also true
  for Ctrl+C in `func <job>` today.
- **R4.** Slow machines: the 1.1 s of A13 is measured by the program from the reading of
  the key, so a slow test runner does not decide.
- **R5.** If a promise cannot be kept, work stops and the result goes to the maintainer.
