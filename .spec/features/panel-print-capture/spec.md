# Panel Print Capture — Specification

## 1. Summary

Plain `print()`, `sys.stdout.write()`, and `sys.stderr.write()` output produced while a job runs on the `PANEL` surface inside `FunctualizeInlineTUI` is captured and rendered live in `#output-log` before the run's status footer (`✓ Done`, `✗ Failed`, or `✗ Error`). Each line is rendered literally (never parsed as Rich markup), with `stderr` lines styled red in the same pane and `stdout` lines unstyled.

Direct CLI runs, `rc.log()` delivery, `STDOUT`/`EXCLUSIVE` terminal handoff, headless stream echo, execution outcomes, exit codes, and app shutdown remain unchanged.

## 2. Normative Behaviour

1. **Host ownership (`PANEL` vs handoff).** The host attached to a run owns where its plain output is shown. On `PANEL`, that host is `FunctualizeInlineTUI`. `STDOUT` and `EXCLUSIVE` jobs hand off to the terminal without a `PANEL` run.

2. **Stable subscription.** Starting and ending a run never changes the set of print subscribers that Textual's writing threads iterate, so a write racing a run's start or end cannot fail or be lost through subscription churn.

3. **Capture session ownership and lifecycle.**
   - Each `PANEL` execution opens one capture session immediately before `app._func_app.execute(request)` and closes it in its own `finally` block inside `_panel_live_zone` and before any status footer (`✗ Error`, `✓ Done`, or `✗ Failed`) is written. An app object without a capture target runs uncaptured.
   - A capture session remains open until the earliest of normal close, takeover by a newer execution, or shutdown.
   - Accepted output belongs to the open capture session, independent of the writing thread's identity. With no capture session open, nothing is captured.
   - **Takeover:** If a `PANEL` execution begins while an earlier capture session is still open (reachable via direct `execute_job_sync` calls, or if the `run_job` worker guard stops seeing a running worker), it first ends the earlier capture session, delivering everything that earlier session accepted to `#output-log`, and only then runs its own job body. The earlier run's later close has no effect.
   - **Inert closes:** A close that does not come from the opener of the current capture session (stale, duplicate, post-takeover, or post-shutdown) has no effect on the current capture session.
   - **No replay:** Text accepted by a capture session that has ended is never delivered into a later capture session.
   - **Scope of concurrency:** Concurrent execution through direct calls is supported only for capture-session ownership. This feature does not introduce general concurrent `PANEL` execution or guarantee extra ordering between the headers, footers, results, or logging of overlapping executions.

4. **Live delivery.** Complete lines become eligible for UI delivery as soon as their terminating newline is accepted. Delivery does not depend on the job returning or the capture session closing. While a capture session remains active and the UI can process delivery work, complete lines are shown live. At capture session close, any remaining accepted output is delivered before the footer, subject to the shutdown and app-state rules below.

5. **Delivery before the footer, exactly once.**
   - Every complete line and residual partial line accepted by a capture session is delivered exactly once before its owning execution's status footer (`✓ Done`, `✗ Failed`, or `✗ Error`), except where shutdown makes delivery impossible or the app-state rules allow loss.
   - Holds on success, on a returned failure, on an exception escaping `execute`, and when the app's message queue is busy as the job ends.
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

8. **Shutdown.** Capture must not prevent shutdown or prevent an otherwise terminating job from completing. Once rendering is unavailable, subsequent capture operations safely discard undeliverable output. Capture cleanup completes without an exception escaping the execution path, without retaining ended capture-session output, and without preventing restoration of the process streams. Termination of arbitrary non-cooperative job code is not promised. Optional diagnostics must not write through the capture path, re-enter the subscriber, or require UI availability.

9. **App states (capture is never permanently switched off).** What happens to output depends on the app's state at that moment, and every subsequent capture session starts with working capture:
   - *Not started:* A capture session can be opened and accepts output. A capture session still open when the app starts delivers normally. Output of a capture session that ends before the app starts may be discarded because there is no panel yet. Pre-start use never disables capture once the app runs.
   - *Running:* Live delivery and delivery-before-footer apply. At takeover, the earlier capture session's accepted output — including output the app thread is already writing — is delivered before the newer job body begins.
   - *Running but slow:* A capture operation on a job thread may stop waiting for the app thread after a bounded timeout (`WAIT_SECONDS`). The output it handed over stays queued and is delivered, in order and exactly once, when the app thread gets to it: before that execution's footer, and before any output of a newer capture session. Slowness never causes accepted output to be discarded.
   - *Delivery error while running:* If writing to `#output-log` raises an exception, the lines in that failing batch may be lost. Later output and later sessions continue to be accepted and delivered normally.
   - *Stopping or stopped:* Undeliverable output is discarded under rule 8. Every capture operation returns within its bound and raises nothing.

## 3. Acceptance Criteria

- **AC-1:** A `PANEL` job's `stdout` lines appear live in `#output-log` while the job is still running, and before `✓ Done`.
- **AC-2:** `stderr` writes reach `#output-log` styled red; `stdout` writes are unstyled.
- **AC-3:** Partial lines, multi-line writes, blank lines, zero-length writes, leading/trailing spaces, literal Rich markup tokens, separate `stdout`/`stderr` buffering, residual order (`stdout` before `stderr`), and `flush()` semantics all match rule 6.
- **AC-4:** Capture ends with the run; writes outside any open session (including from background threads after completion) are not shown; subsequent runs show only their own output.
- **AC-5:** On returned failure (`✗ Failed`) and escaping exception (`✗ Error`), complete and residual partial lines appear exactly once before the footer, exit codes are unchanged, and the next run is clean.
- **AC-6:** `rc.log()` delivery, `STDOUT`/`EXCLUSIVE` handoff, and headless echo to real streams remain unchanged.
- **AC-7:** Secondary-thread writes during a run appear exactly once; shutdown mid-run does not hang, raises nothing, returns `0` when the job body returned normally, and restores `sys.stdout`/`sys.stderr`.
- **AC-8:** Busy UI queue still delivers accepted output before the footer; takeover delivers the earlier session's output (including in-flight writes) on the app thread before the newer body begins; stale/duplicate closes are inert.
- **AC-9:** Exactly one print subscriber is registered in `FunctualizeInlineTUI.__init__` (`stdout=True, stderr=True`) and is never removed or re-added across runs.
- **AC-10:** Pre-start open/close or open-across-start does not disable capture once the app runs.
- **AC-11:** A single exception from `#output-log.write` while running drops only the failing batch and does not disable capture for later lines or later runs.
- **AC-12:** Slow live UI does not discard queued output or break FIFO order; timed-out batches and takeover writes follow a single ordered outbox path on the app thread.
- **AC-13:** Output renders into `#output-log` on the base screen even while a `ModalScreen` is open.
- **AC-14:** Stalled, stopping, unstarted, or closed event loops and scheduling exceptions (`CancelledError`, `RuntimeError`) return within `WAIT_SECONDS` without raising.

## 4. Non-Goals

- Per-run or per-thread attribution of printed text, and a session-owned output buffer.
- HTTP and MCP result delivery changes.
- Prompt routing changes.
