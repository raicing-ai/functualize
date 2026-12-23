# Panel Print Capture — Contracts

## C1. `PanelPrintCapture` (`src/functualize/_cli/tui/panel_print_capture.py`)

Public module exports:

```python
__all__ = ["PanelPrintCapture"]

WAIT_SECONDS: float = 2.0
```

Class interface:

```python
class PanelPrintCapture:
    def __init__(self, app: FunctualizeInlineTUI) -> None: ...
    def open(self) -> int: ...
    def close(self, token: int) -> None: ...
    def post_message(self, message: Any) -> bool: ...
```

Contract:

- **Not a widget.** Implements the print-target contract expected by Textual's `App.begin_capture_print` (`post_message(message)`).
- **`open() -> int`:**
  - Serialized under `self._lock`.
  - Increments monotonic integer `self._token`.
  - Flushes any residual partial lines of the previously active session into `self._pending` (`stdout` before `stderr`), moves `self._pending` into the single FIFO `self._outbox`, advances `self._handed`, sets `self._active = token`, resets `self._buffers = {False: "", True: ""}`.
  - Releases `self._lock` and calls `self._deliver_until(target)` so any earlier session's output (including output already being written on the app thread) finishes before `open()` returns (bounded by `WAIT_SECONDS` when waiting off-thread).
  - Returns the unique session token `int`.
- **`close(token: int) -> None`:**
  - Serialized under `self._lock`. If `self._active != token`, returns immediately (inert for stale, duplicate, or post-takeover closes).
  - Flushes residual partial lines (`stdout` before `stderr`), sets `self._active = None`, hands `self._pending` into `self._outbox`, advances `self._handed`.
  - Releases `self._lock` and calls `self._deliver_until(target)`.
  - Never raises.
- **`post_message(message: Any) -> bool`:**
  - Reads `text = getattr(message, "text", None)` and `stderr = bool(getattr(message, "stderr", False))`. Returns `False` if `not isinstance(text, str)`.
  - Under `self._lock`: returns `False` if `self._active is None`.
  - Splits `self._buffers[stderr] + text` on `"\n"`; keeps the trailing fragment in `self._buffers[stderr]`; appends `(stderr, line)` for each complete line to `self._pending`.
  - When `self._pending` is non-empty and `not self._scheduled`, marks `self._scheduled = True` and calls `self._app.call_later(self._drain)`. If `call_later` returns falsy or raises, clears `self._pending` and resets `self._scheduled = False`.
  - Returns `True` when accepted into the active session.
  - Never touches widgets or waits on the event loop while holding `self._lock`.
- **Single ordered delivery path (`_outbox`, `_handed`, `_done`, `_written`):**
  - `_drain()` moves `self._pending` to `self._outbox` under lock and invokes `_deliver_until(target)`.
  - `_deliver_until(target)` returns immediately when `self._done >= target`.
  - On the app thread (or when `getattr(app, "_thread_id", None) is None`), calls `_flush_on_ui()` directly.
  - Off the app thread, checks `loop = getattr(app, "_loop", None)`. If `loop is None or loop.is_closed() or not loop.is_running()`, calls `_discard_app_gone()` and returns.
  - Schedules `loop.call_soon_threadsafe(self._flush_on_ui)`; on any exception (e.g. `RuntimeError`, `CancelledError`), calls `_discard_app_gone()` and returns.
  - Waits on `self._written.wait_for(lambda: self._done >= target, WAIT_SECONDS)`. On timeout, stops waiting WITHOUT discarding queued output or disabling capture; the queued callback delivers in FIFO order when the app thread catches up.
- **`_flush_on_ui()`:**
  - Loops while `self._outbox` is non-empty: snapshots and clears `batch` under lock, releases lock, looks up `self._app.query_one("#output-log")`, and writes `Text(line, style="red" if stderr else "")` for each `(stderr, line)` in `batch`.
  - On any exception from `query_one` or `write`, drops only the failing batch (never writes to `self._app.log` or stdlib logging), keeps capture usable for subsequent lines and sessions.
  - Under lock, increments `self._done += len(batch)` and calls `self._written.notify_all()`.
- **`_discard_app_gone()`:**
  - Under lock, clears `self._pending` and `self._outbox`, sets `self._done = self._handed`, and calls `self._written.notify_all()`.
  - Never sets a permanent disabled latch.

## C2. App Lifetime Subscription (`src/functualize/_cli/tui/app.py`)

In `FunctualizeInlineTUI.__init__`, immediately after `self._func_app = func_app` (before Textual redirects process streams):

```python
self._panel_print_capture = PanelPrintCapture(self)
self.begin_capture_print(self._panel_print_capture, stdout=True, stderr=True)
```

No other call to `begin_capture_print` or `end_capture_print` exists anywhere in `src/functualize/_cli/tui/`.

## C3. Execution Bracket (`src/functualize/_cli/tui/job_execution.py`)

Inside `execute_job_sync`, inside `with _panel_live_zone(app, job_name, lineage):`:

```python
capture = getattr(app, "_panel_print_capture", None)
if capture is None:
    result = app._func_app.execute(request)
else:
    capture_token = capture.open()
    try:
        result = app._func_app.execute(request)
    finally:
        capture.close(capture_token)
```

- Runs inside `_panel_live_zone` and strictly before the `✓ Done`, `✗ Failed`, and `✗ Error` footer writes.
- Preserves execution outcome and return code unchanged.
- Keeps the edit minimal and local around `app._func_app.execute(request)` to stay cleanly rebaseable against adjacent prompt-routing work.
