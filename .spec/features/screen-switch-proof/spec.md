# Feature: screen-switch-proof

A job that runs in the terminal screen keeps running while the person changes
from the inline screen to a full screen and back. A question can be answered in
either screen. Ctrl+C cancels the job, and a second Ctrl+C ends `func` when the
job does not stop.

**Status:** confirmed by the maintainer, 2026-12-30, with all choices as written.
The plan is in `plan.md`. Building it was approved on the same day.

**This is a proof.** It builds the part that could turn out to be impossible, in
the real `func`, and tests it. It is not released, and it is not merged on its
own. If a test below cannot pass, the design changes; the test does not.

## Problem

Today a job started in the inline screen belongs to that screen. When the screen
closes, the job loses the only place that shows its output and asks its
questions. So nobody can move to a full screen in the middle of a run.

Three things were seen to go wrong in trials outside the product:

- `yes` and Enter, typed while the screens change, answered the question in the
  next screen.
- The second half of a cut paste did the same.
- A job that ignores Ctrl+C can only be ended from another terminal.

## Premises, checked at `f484d9cf`

| # | Fact | How it was checked |
|---|---|---|
| P1 | A panel job runs on a thread worker of the inline app. Its output and its prompts go through that app | `_cli/tui/job_execution.py`: `run_job`, `execute_job_sync`; `_cli/tui/panel_prompt.py` |
| P2 | One Textual app can follow another on the main thread while a job thread goes on | trial, Linux, Textual 8.2.7 |
| P3 | A pushed collector answers only the run it was pushed for. An explicit provider on the job's `Prompt` is asked before it | ADR-048; `_engine/capabilities/prompt.py:_get_input_provider` |
| P4 | Ctrl+C at a question of `func jobs.py ask` gives the job `False`. The job goes on, the run is saved as `success`, and the exit code is 0 | run |
| P5 | Ctrl+C in a loop of `func jobs.py loop` stops it at once. Its `finally` block runs, the run is saved as `failure`, and the exit code is 130 | run |
| P6 | A cancel can be raised in a job thread without interrupting Functualize. Loops stopped within 0.02 s. A `time.sleep` or a waiting `subprocess.run` stopped only when the call returned. In 450 runs where the job ended at about the same moment, the exception never reached the code that saves the run | trial, Python 3.11, 3.12 and 3.13, Linux |
| P7 | In a Textual screen Ctrl+C is a key, not a signal. The input thread sees it before the app does, and it still does when the app's main thread is stuck | Textual 8.2.7 `drivers/linux_inline_driver.py`, `driver.py:process_message`; trial |
| P8 | Textual hides errors when it restores the terminal | same driver, `stop_application_mode` |
| P9 | A result is saved in one step: a file is replaced as a whole, a SQLite project commits one transaction | `_primitives/fresh_format.py:atomic_write_json`; SQLite substrate, `BEGIN IMMEDIATE` |
| P10 | On a SQLite project the end of a run is written twice: the run log, which every command reads, and then the `run_attempts` table | `_engine/executor.py:_close_run_record`, `_finish_runtime_attempt` |
| P11 | A command started with `Shell` has its own process group. A timeout kills that group. Only background commands are kept in a list | `_engine/capabilities/shell.py`: `_kill_group`, `_background` |
| P12 | `ctrl+t` and `f2` are bound to nothing in `src/` and `plugins/` | `grep` |
| P13 | One reader can own the terminal's input for the whole session and pass keys on to each screen | trial, Linux, Textual 8.2.7: eight cases of old input, each kept out |

**Prior art.** ADR-048 (a run owns its prompts) and ADR-050 (the host that owns
the terminal answers) stay in force. ADR-035 (an interrupted step with an effect
stops in doubt) decides what happens to a workflow after a forced stop.

## User stories

- As an operator, I start a job inline, see that there is much output, and open a
  full screen without restarting the job.
- As an operator, what I typed too early never confirms a deploy.
- As an operator, I can always leave with Ctrl+C, also when the job hangs.
- As a job author, my cleanup code runs when somebody cancels.

## Scope

**In:** one test job, started from the inline screen of the real `func`; a simple
full screen that shows the job's name, its state, its output and its question;
`Ctrl+T`; Ctrl+C; the rules for old input and for a broken terminal. Linux and
macOS.

The new path is off. Only the tests' own start script turns it on, so there is no
option for it in the product, and every other job runs as today.

**Out:** `Ctrl+T` in a direct `func <job>`; jobs that own the terminal
(`tty: TTY`) or print to the scrollback, which work as today; workflows; limits on
kept output; panels and layouts; settings; what other programs can see; Windows, which works as today.

**Unfinished, on purpose:**

- `Ctrl+Q` while the test job runs is refused with a message. The dialog comes
  later.
- The full screen keeps all output of the test job. Limits come later.
- A direct `func <job>` keeps P4 until the general prompt rules change.

## Behavior

### 1. Changing screens

1. `Ctrl+T` closes the current screen and opens the other one. The job is not
   told and does not wait, unless it asks something.
2. It is one run: one record, one job thread, one answer for each question.
3. The new screen shows the job's output so far and the open question.
4. A question that opens during the change is shown when the new screen is ready.
   Its time limit counts from when the job asked.
5. Only the screen that is ready may answer. An answer that the old screen sends
   after `Ctrl+T` is refused. The first accepted outcome counts: an answer, the
   time limit, or a cancel. An answer at or after the end of the time limit loses,
   also when `func` had not noticed the end yet.
6. Without a running job, `Ctrl+T` changes screens too.
7. One job at a time per terminal, as today. This also holds after a change.
8. If the new screen cannot open and the terminal is in order, the old one opens
   again with a message. If that fails too, output goes on as plain lines, and a
   question is asked in plain text.

### 2. Old input

Old input is what arrives after `Ctrl+T` and before the next screen is ready, and
the rest of a paste, an escape sequence or a character that began before that.

1. Old input never reaches a question, a field or a command. Only Ctrl+C acts.
2. If nothing arrived, the new screen takes keys at once, without a delay.
3. If something arrived, input is locked, and the screen says so:

   ```text
   Type yes to confirm: (locked: input from before the switch was ignored)
   Press F2 to answer.
   ```

4. If all that arrived is part of a paste, an escape sequence or a character that
   has not ended, the lock opens by itself when its end arrives. If anything else
   arrived, only F2 opens it.
5. Time never opens a lock. F2 always does. If the rest of a paste arrives after
   F2, it is dropped.
6. An F2 that arrived before the screen was ready is old input too.
7. Right before any question is shown, waiting input is dropped, and rules 3 to 6
   apply. This holds for both screens and for plain text.

*Known limits.* Inside a paste that has not ended, the bytes of F2 look the same
whether somebody presses the key or the paste contains them. Both unlock. Some
terminals do not mark pastes. If such a paste pauses during
the whole change and then goes on, it looks like typing.

### 3. Ctrl+C

The first row that fits counts.

| Moment | What Ctrl+C does |
|---|---|
| The run is stopping, less than 1 second after the cancel | nothing; the message is shown again |
| The run is stopping, 1 second or more after the cancel | forced stop (section 4) |
| A question is open, also while locked or between screens | cancels the run; the question ends without an answer |
| A job is running, in a screen, between screens or in plain output | cancels the run |
| No job is running | as today |

**What a cancel does to the job.** It works like Ctrl+C in `func <job>` today
(P5): an exception is raised in the job, `except Exception` does not catch it,
and `finally` blocks run.

- It is raised once for a run: while the job is in its own code or a library, or
  when a call to Functualize returns. It never interrupts Functualize itself, for
  example while it saves something.
- If the job ends at the same moment, one of the two counts: the job's own result
  or the cancel. The record, the message and the exit code then agree.
- If the job is inside a call that waits, such as `time.sleep` or a command, it is
  raised when the call returns. Until then the screen says that the job has not
  stopped. The command itself is not touched.
- If the job reaches a new question before the exception was raised, the question
  is not shown and the exception is raised there. Questions that its cleanup asks
  afterwards are shown.
- `Retry` does not start the job again.
- A job that lets the exception through is saved as `cancelled`, with exit code
  1. A job that catches it and returns is saved with the result it really had.

**What counts as a press.** Every Ctrl+C that `func` reads, except one inside a
paste. A key that is held down sends the same bytes as quick presses, so holding
Ctrl+C for more than a second forces a stop. A shorter hold only cancels.

**After the run ends**, the next Ctrl+C starts again at the first row that fits.

### 4. Forced stop

```text
functualize: force stopped. deploy (run-01MA...) did not finish and stays unfinished.
Sent a kill signal to 1 command started through Functualize; not checked whether it
ended. Programs the job started in other ways may still be running.
```

1. `func` ends with exit code 130 within 1.1 s of reading the second Ctrl+C,
   whatever the screen, the job, the store or a command is doing.
2. It tries, each with its own limit, to restore the terminal (0.3 s), to collect
   the terminal's last reply so that it does not land in the shell (0.5 s), and to
   write the message to stderr (0.3 s). What does not fit is skipped.
3. Every command that is running through `Shell`, in the foreground or in the
   background, is sent the kill signal that a timeout sends today. `func` does not
   wait for it. If a signal cannot be sent, the message says so.
4. From the moment the second Ctrl+C is read, no new save of the result starts. The
   run stays unfinished. It is never saved as `success` or `cancelled`.
5. A result that was saved before the second Ctrl+C was read stays, and the
   message says that the job had already finished.
6. A save that is under way at that moment ends complete or not at all. Another
   program never reads half of it. On a SQLite project the run log decides; the
   attempts table can stay one step behind it.
7. A workflow is left as after a crash.

*Where it cannot work.* `func` must be able to read the key. It cannot while
native code holds Python's lock, or while the process is stuck in the operating
system. Then `kill` from another terminal is the way out.

### 5. A terminal that cannot be restored

After every screen closes, `func` compares the terminal's settings with the ones
from before. If they differ, it restores them once and checks again. It always
sends the codes that leave the full-screen page, show the cursor and turn off
mouse reporting, because those cannot be checked.

If the settings are still wrong:

1. The old screen gives up the terminal all the same, and the failure is reported
   as its own kind of error, not only as text. No screen opens. Output goes on as plain lines.
2. A question that is open, or that opens later, is not asked. **Its default is
   never used.** The run ends as "not answered": the same exception as for a
   cancel, with its own reason. It is saved as `failure`, with exit code 1,
   also when the job catches the exception and returns. It can never be `success`.
3. An answer or a passed time limit from before the failure stays valid.
4. A job that asks nothing runs to its end with its own exit code.
5. Ctrl+C keeps working where the terminal still delivers it.
6. `func` ends when the run ends. It tries the restore once more and names the
   command `reset`.

```text
functualize: the terminal could not be restored, so func cannot ask "Deploy to prod?".
The job was stopped without an answer. Work it did before the question is not undone.
```

A terminal that is gone (a closed window, a lost connection) ends the process as
today. It is not a cancel.

## Acceptance criteria

Every test starts the real `func` on a pseudo-terminal. Tests hold the program at
named points instead of sleeping. The hooks for that live in the tests, not in an
option of the product.

| # | Test | It must fail if |
|---|---|---|
| A1 | A job asks inline; hold it between the screens; answer in the full screen; and the other way round. Count records, job threads and accepted answers | there is not exactly one of each, or the terminal's settings are wrong at a change |
| A2 | After `Ctrl+T` the old screen sends an answer; then the new screen does | the first is accepted, or the second is refused |
| A3 | A time limit passes between the screens; then somebody answers. The same in one screen, with the timer held back | there is not exactly one outcome, or the late answer wins |
| A4 | Between the screens: `yes` and Enter; keys that keep coming; a cut paste whose rest comes after 0 s, after 3 s, after F2, and never; half an escape sequence; half a character. Before and after the point where the screen becomes ready | old input is in the field or is submitted, the lock is not shown, time opens it, or F2 does not |
| A5 | The same as A4 with the rules switched off, inside the test | `yes` does **not** arrive: then A4 proves nothing |
| A6 | A change without any input, then one key | the key is lost, needs F2, or waits |
| A7 | Old input without a question; then a command is typed | the old input starts a job |
| A8 | After closing a screen: echo off, raw mode on, the full-screen page left open. With an open question, a later question, a question from between the screens, and none; with a job that catches the exception and returns. In both directions and on quit | a default is used, the old screen keeps its claim on the terminal, a question or a screen appears, the run is `success`, or the failure is not reported |
| A9 | The same, but the second restore works | the question is not shown |
| A10 | The new screen fails halfway | the job stops, or nobody can answer |
| A11 | First Ctrl+C: in a loop, in `time.sleep`, at a question, between the screens, with a locked field, in plain output; with cleanup that asks something; with a job that catches it; with `Retry`; while Functualize saves something for the job | the save is interrupted, cleanup does not run, it is raised twice, the job starts again, or the saved result is not what happened |
| A12 | First Ctrl+C at the moment the job ends | the record or the exit code disagrees with the result, or the save is interrupted |
| A13 | Second Ctrl+C with: a stuck main thread; a terminal that stops reading; a blocked stderr; a held store lock; a save under way; a command that ignores signals. In both screens, between them, in plain output, and at a question | it takes longer than 1.1 s from reading the key, the code is not 130, a step that could work is left out (the terminal restored, the message written, the signal sent), a failed signal is not reported, or the message claims that a command ended |
| A14 | After A13 another process reads the run, on a file project and on a SQLite project; with a result saved just before the key was read, and a job that finishes just after | a save starts after the key was read, unfinished work reads as `success` or `cancelled`, a saved result is lost, or half a record is found |
| A15 | Ctrl+C a second time after 0.2 s; after 1.2 s; held down for 0.8 s; held down for 3 s; pressed by hand five times a second for 2 s; a second one in a paste after 1.2 s | the first, the third or the last forces a stop, or one of the others does not |
| A16 | The existing tests of the inline screen, its prompts and its key rules, and a start of `func` without the tests' script | any of them fails, or the new path is on |

A13 is measured on the reading of the key and also reported from the press. The
timing cases run 20 times each. The report says how often each passed.

**What this will not prove:** real terminal programs, SSH, tmux and Windows.
macOS counts as proven only if A1 to A16 also ran there; the report says whether
they did.

## Choices

Decided by the maintainer on 2026-12-30:

- A question that the job reaches after a cancel is not shown. Questions of its
  cleanup are.
- Holding Ctrl+C for more than a second forces a stop.

Confirmed with this specification:

| # | Choice | Instead of |
|---|---|---|
| C-1 | A cancel is raised in the job like Ctrl+C today, so a plain loop stops at once | Raising it only when the job next calls Functualize. A plain loop would never notice the first Ctrl+C |
| C-2 | "Not answered" is saved as `failure` | `cancelled`, although nobody cancelled |
| C-3 | F2 unlocks | Another key. F2 is free here, but some laptops need Fn for it, and byobu uses it |
| C-4 | Nothing is merged on its own. The result comes back first | Merging the proof to master |
