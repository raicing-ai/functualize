| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Proposed (revision 1) |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Base | `c66b0e38` |

## 1. Shape at a glance

Plain `print()`, `sys.stdout.write()`, and `sys.stderr.write()` output produced while a job runs on the `PANEL` surface inside `FunctualizeInlineTUI` appears live in `#output-log` before the run's status footer (`✓ Done`, `✗ Failed`, or `✗ Error`). Each line is rendered literally (never parsed as Rich markup), with stderr lines styled red in the same pane and stdout lines unstyled.

Direct CLI runs, `rc.log()` delivery, `STDOUT`/`EXCLUSIVE` terminal handoff, headless stream echo, execution outcomes, exit codes, and app shutdown remain unchanged.

```text
job body:
  print("starting")
  print("warning", file=sys.stderr)
  return

#output-log:
  starting                         (literal, unstyled)
  warning                          (literal, red)
  ✓ Done
  ────────────────────────────────────────
```

## 2. Problem and current reality (at `c66b0e38`)

While a Textual app runs, Textual replaces `sys.stdout` and `sys.stderr` with `_PrintCapture`. Writes are forwarded only to devtools, to the real stdout stream in headless mode, and to targets registered via `begin_capture_print`.

At `c66b0e38`:

- `rg -n "begin_capture_print|end_capture_print" src/functualize/_cli/tui/` returns **0 matches**.
- Plain `print()` output from a `PANEL` job never reaches `#output-log` (`src/functualize/_cli/tui/app.py:386`, `RichLog(id="output-log", wrap=True, highlight=True, markup=True)`).
- `rc.log()` output works through a separate path: `_TuiLogHandler`, attached in `execute_job_sync` (`src/functualize/_cli/tui/job_execution.py:313-316`).

Two lifecycle traps must not exist in the implementation:

1. Opening or closing a capture session before the app has started must not permanently disable capture for the rest of that app's lifetime.
2. A single exception while writing to `#output-log` must not permanently disable capture for the rest of that app's lifetime.

## 3. Normative behaviour

1. **Host ownership (`PANEL` vs handoff).** The host attached to a run owns where its plain output is shown. On `PANEL`, that host is the inline TUI. `STDOUT` and `EXCLUSIVE` jobs are handed off to the terminal without a `PANEL` run.

2. **Stable subscription.** Starting and ending a run never changes the set of print subscribers that Textual's writing threads iterate, so a write racing a run's start or end cannot fail or be lost through subscription churn.

3. **Capture session ownership and lifecycle.**
   - Each `PANEL` execution opens one capture session immediately before `app._func_app.execute(request)` and closes it in its own `finally` block inside `_panel_live_zone` and before any status footer (`✗ Error`, `✓ Done`, or `✗ Failed`) is written. An app object without a capture target runs the job uncaptured.
   - A capture session remains open until the earliest of normal close, takeover by a newer execution, or shutdown.
   - Accepted output belongs to that capture session, independent of the writing thread's identity. With no capture session open, nothing is captured.
   - **Takeover:** If a `PANEL` execution begins while an earlier capture session is still open (reachable via direct `execute_job_sync` calls, or if the `run_job` worker guard at `src/functualize/_cli/tui/job_execution.py:653` stops seeing a running worker), it first ends the earlier capture session, delivering everything that earlier session accepted to the panel, and only then runs its own job body. The earlier run's later close has no effect.
   - **Inert closes:** A close that does not come from the opener of the current capture session (stale, duplicate, post-takeover, or post-shutdown) has no effect on the current capture session.
   - **No replay:** Text accepted by a capture session that has ended is never delivered into a later capture session.
   - **Scope of concurrency:** Concurrent execution through direct calls is supported only for capture-session ownership. This shape does not introduce general concurrent `PANEL` execution or guarantee extra ordering between the headers, footers, results, or logging of overlapping executions.

4. **Live delivery.** Complete lines become eligible for UI delivery as soon as their terminating newline is accepted. Delivery does not depend on the job returning or the capture session closing. While a capture session remains active and the UI can process delivery work, complete lines are shown live. At capture session close, any remaining accepted output is delivered before the footer, subject to the shutdown and app-state rules below.

5. **Delivery before the footer, exactly once.**
   - Every complete line and residual partial line accepted by a capture session is delivered exactly once before its owning execution's status footer (`✓ Done`, `✗ Failed`, or `✗ Error`), except where shutdown makes delivery impossible or the app-state rules allow loss.
   - This holds on success, on a returned failure, on an exception escaping `execute`, and when the app's message queue is busy as the job ends.
   - At takeover, all accepted output of the earlier capture session is delivered before the newer job body begins.
   - Previously accepted text from an ended capture session is never replayed into a later capture session. Fresh writes from lingering threads are governed by rule 7.
   - Existing execution outcomes and return codes are unchanged.

6. **Line semantics.**
   - `stdout` and `stderr` have separate partial-line buffers.
   - Complete lines are delivered in the order their terminating newlines are accepted. No order is promised for incomplete fragments across the two streams, or between printed lines and `rc.log()` lines.
   - At close, any residual `stdout` partial line comes before any residual `stderr` partial line.
   - Leading and trailing whitespace and blank lines are preserved.
   - A multi-line write splits into multiple lines.
   - A zero-length write adds nothing.
   - A final newline does not add an extra empty line.
   - `flush()` does not force an incomplete partial line out; it appears on its terminating newline or at close.
   - Each line is rendered literally, never parsed as Rich markup.
   - `stderr` lines render red in the same `#output-log` pane; `stdout` lines are unstyled.

7. **Process-wide while a capture session is open.** Any thread's Python writes to the Textual-managed streams while a capture session is open are accepted by whichever capture session is open at the moment of the write. With no capture session open, fresh writes are not shown. A thread that outlives its run, or a run whose capture session was taken over, may write into a later run's open capture session; that fresh text is accepted and delivered by the later session under rule 5 (distinct from replaying already-accepted text of an ended session, which rule 3 forbids). No per-thread attribution is promised.

8. **Shutdown.** Capture must not prevent shutdown or prevent an otherwise terminating job from completing. Once rendering is unavailable, subsequent capture operations safely discard undeliverable output. Capture cleanup completes without an exception escaping the execution path, without retaining ended capture-session output, and without preventing restoration of the process streams. Termination of arbitrary non-cooperative job code is not promised. Undeliverable text is discarded. Optional diagnostics must not write through the capture path, re-enter the subscriber, or require UI availability.

9. **App states (capture is never permanently switched off).** What happens to output depends on the app's state at that moment, and every subsequent capture session starts with working capture:
   - *Not started:* A capture session can be opened and accepts output. A capture session still open when the app starts delivers normally. Output of a capture session that ends before the app starts may be discarded because there is no panel yet. Pre-start use never disables capture once the app runs.
   - *Running:* Live delivery and delivery-before-footer apply. At takeover, the earlier capture session's accepted output — including output the app thread is already writing — is delivered before the newer job body begins.
   - *Running but slow:* A capture operation on a job thread may stop waiting for the app thread after a bounded timeout. The output it handed over stays queued and is delivered, in order and exactly once, when the app thread gets to it: before that execution's footer, and before any output of a newer capture session. Slowness never causes accepted output to be discarded.
   - *Delivery error while running:* If writing to `#output-log` raises an exception, the lines in that failing batch may be lost. Later output and later sessions continue to be accepted and delivered normally.
   - *Stopping or stopped:* Undeliverable output is discarded under rule 8. Every capture operation returns within its bound and raises nothing.

## 4. Implementation constraints and architecture

### Constraints

- **One subscription for the app's life.** `FunctualizeInlineTUI.__init__` creates one `PanelPrintCapture` print target (not a widget) and subscribes it once for `stdout` and `stderr` via `begin_capture_print` before Textual redirects the streams. Neither `begin_capture_print` nor `end_capture_print` is called again while the app lives.
- **No other stream interception.** No other replacement of `sys.stdout`, `sys.stderr`, or any process-global stream; no monkeypatching of Textual; nothing that mutates Textual's capture registry during a run.
- **Non-wedging concurrency.** On the writing thread, the subscriber does not touch widgets and never waits on the event loop while holding state that a writing thread also needs.
- **One ordered delivery path.** Everything a capture session accepts reaches `#output-log` through one ordered outbox/flush path on the app thread, so that a line accepted after a takeover — or after an earlier caller's wait timed out — cannot overtake output accepted earlier.
- **Bounded scope.** Changes stay inside `src/functualize/_cli/tui/`: `app.py`, `job_execution.py`, and the new `panel_print_capture.py`.

### Architecture sketch

All modules sit inside `src/functualize/_cli/tui/` with no new inter-layer edges:

```text
BEFORE (c66b0e38)

  job thread                          app thread
  ──────────                          ──────────
  execute_job_sync()
    └─ _panel_live_zone
         └─ app._func_app.execute()
              ├─ rc.log() ──────────► _TuiLogHandler ──────────► #output-log
              └─ print()  ──────────► Textual _PrintCapture ───► (no subscriber; lost)


AFTER

  FunctualizeInlineTUI.__init__()
    └─ PanelPrintCapture(self)        (print target, not a widget)
         └─ begin_capture_print(..., stdout=True, stderr=True)   [once per app life]

  job thread                          app thread
  ──────────                          ──────────
  execute_job_sync()
    └─ _panel_live_zone
         ├─ token = capture.open()    (ends any prior session & flushes its outbox first)
         ├─ app._func_app.execute()
         │    ├─ rc.log() ──────────► _TuiLogHandler ──────────► #output-log
         │    └─ print()  ──────────► Textual _PrintCapture
         │                              └─ PanelPrintCapture.post_message()
         │                                   ├─ per-stream partial buffers + pending queue
         │                                   └─ coalesced call_later(_drain)
         └─ finally: capture.close(token)
              └─ hand pending → ordered outbox, schedule _flush_on_ui,
                 bounded wait on condition (lock not held during UI write)
                                      _flush_on_ui()
                                        └─ drain outbox in FIFO order
                                             └─ output.write(Text(line, style="red" | ""))
                                        └─ notify waiters; on write error drop batch only
  (after close)
  _write("✓ Done" / "✗ Failed" / "✗ Error") ───────────────────► #output-log
```

### Bounded wait and cost

- Live complete lines are coalesced through `call_later`.
- `open()` and `close()` on a job thread hand pending lines into the ordered outbox, schedule `_flush_on_ui` via `call_soon_threadsafe`, and wait up to a bounded timeout on a condition variable (releasing the lock during UI writes). They schedule delivery even when nothing new is pending so an in-progress UI write finishes before returning.
- Footers and `rc.log()` keep their existing `call_from_thread` path; this shape bounds capture only.

## 5. Unchanged surfaces, overlap, and non-goals

### Unchanged

- Direct CLI execution (`func <job>`).
- Headless echo to the real streams, outside a run and during one.
- `rc.log()` delivery via `_TuiLogHandler`.
- `STDOUT` and `EXCLUSIVE` terminal handoff.
- Child-process capture, builtins, `out.emit()` / `--emit-format`, snapshot outcomes, execution outcomes, and exit codes.

### Adjacent surface overlap

Open PR `#159` (host-owned terminal prompt routing) also edits `execute_job_sync` in `src/functualize/_cli/tui/job_execution.py` around `with _panel_live_zone(...)` (it does not edit `src/functualize/_cli/tui/app.py`). Keeping the `job_execution.py` change minimal and wrapped tightly around `app._func_app.execute(request)` keeps rebasing in either order straightforward.

### Non-goals

- Per-run or per-thread attribution of printed text, and a session-owned output buffer.
- HTTP and MCP result delivery changes.
- Prompt routing changes.

## 6. Acceptance and sabotage expectations

- **Real running Textual app.** Tests exercise a real running `FunctualizeInlineTUI` app rather than fakes that can hide threading, queue, or lifecycle bugs.
- **Both lifecycle fixes proven.** Dedicated tests exercise (a) opening/closing a capture session before the app starts and (b) raising an exception during a panel write while running, confirming subsequent capture still delivers.
- **Behavioural and regression suites.** Protected behavioural checks live under `tests/tui_audit/` unchanged; regression tests cover shutdown, slow UI, app states, and single-ordered-delivery races under takeover and timeout.
- **Sabotage verification.** Breaking one invariant at a time must turn at least one test red, including:
  - removing the capture subscription,
  - permanently disabling capture on pre-start open/close,
  - permanently disabling capture on a panel write error,
  - dropping red styling on `stderr` lines,
  - delivering captured output after the status footer,
  - parsing Rich markup instead of rendering literal `Text`,
  - dropping trailing whitespace.

## 7. Open decisions

None. The behaviour is settled; this shape awaits approval at its commit SHA before Specify begins.
