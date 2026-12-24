"""Route Textual's process print events to the inline TUI output panel.

Registers one stable print target for the lifetime of ``FunctualizeInlineTUI``
so starting or ending a job run never mutates Textual's print-subscriber set.
Each PANEL execution opens an integer capture session before running the job
body and closes it in a ``finally`` block before writing the status footer.

All accepted lines move through one FIFO ``_outbox`` drained on the app thread,
preserving ordering across live coalesced drains, bounded worker waits, and
takeovers. Transient unavailability (before the app starts, during a single
panel write error, or while shutting down) never permanently disables capture.
"""

from __future__ import annotations

import contextlib
import sys
import threading
from collections import deque
from typing import TYPE_CHECKING, Any

from rich.text import Text

if TYPE_CHECKING:
    from functualize._cli.tui.app import FunctualizeInlineTUI

__all__ = ["PanelPrintCapture"]

#: Maximum time a job thread waits for the app thread to flush accepted output.
WAIT_SECONDS: float = 2.0


def _report_capture_failure(operation: str, exc: Exception) -> None:
    """Report a capture failure to ``sys.__stderr__`` without re-entering capture.

    Writes to the original stderr stream rather than ``app.log`` or ``sys.stderr``
    so diagnostics never require UI availability and cannot re-enter
    ``post_message``.
    """
    stream = sys.__stderr__
    if stream is not None:
        with contextlib.suppress(OSError, ValueError):
            stream.write(f"TUI could not {operation} ({type(exc).__name__}).\n")


class PanelPrintCapture:
    """One stable Textual print target with per-execution capture sessions."""

    def __init__(self, app: FunctualizeInlineTUI) -> None:
        self._app = app
        self._lock = threading.Lock()
        self._written = threading.Condition(self._lock)
        self._token = 0
        self._active: int | None = None
        self._buffers: dict[bool, str] = {False: "", True: ""}
        self._pending: deque[tuple[bool, str]] = deque()
        self._outbox: deque[tuple[bool, str]] = deque()
        self._handed = 0
        self._done = 0
        self._scheduled = False

    def open(self) -> int:
        """Start a new capture session, flushing any prior active session first."""
        with self._lock:
            self._token += 1
            token = self._token
            self._finish_locked()
            target = self._hand_over_locked()
            self._active = token
            self._buffers = {False: "", True: ""}
        self._deliver_until(target)
        return token

    def close(self, token: int) -> None:
        """End the active capture session if it matches ``token`` and flush output."""
        with self._lock:
            if self._active != token:
                return
            self._finish_locked()
            self._active = None
            target = self._hand_over_locked()
        self._deliver_until(target)

    def post_message(self, message: Any) -> bool:
        """Accept a Textual print event into the active capture session."""
        text = getattr(message, "text", None)
        stderr = bool(getattr(message, "stderr", False))
        if not isinstance(text, str):
            return False
        with self._lock:
            if self._active is None:
                return False
            accumulated = self._buffers[stderr] + text
            parts = accumulated.split("\n")
            self._buffers[stderr] = parts.pop()
            for line in parts:
                self._pending.append((stderr, line))
            if self._pending and not self._scheduled:
                self._scheduled = True
                try:
                    scheduled = bool(self._app.call_later(self._drain))
                except Exception as exc:
                    # Event loop unavailable or closing; drop unschedulable lines
                    # without disabling capture for future sessions.
                    _report_capture_failure("schedule panel print drain", exc)
                    scheduled = False
                if not scheduled:
                    self._pending.clear()
                    self._scheduled = False
            return True

    def _finish_locked(self) -> None:
        """Flush residual partial lines (stdout before stderr) into ``_pending``."""
        for stderr in (False, True):
            partial = self._buffers[stderr]
            if partial:
                self._pending.append((stderr, partial))
            self._buffers[stderr] = ""

    def _hand_over_locked(self) -> int:
        """Move pending lines to the FIFO outbox; return the sequence to flush."""
        self._scheduled = False
        while self._pending:
            self._outbox.append(self._pending.popleft())
            self._handed += 1
        return self._handed

    def _drain(self) -> None:
        """Drain coalesced live lines onto the single ordered outbox."""
        with self._lock:
            target = self._hand_over_locked()
        self._deliver_until(target)

    def _deliver_until(self, target: int) -> None:
        """Ensure output up to ``target`` is flushed in order on the app thread."""
        with self._lock:
            if self._done >= target:
                return
        app_thread = getattr(self._app, "_thread_id", None)
        if app_thread is None or threading.get_ident() == app_thread:
            self._flush_on_ui()
            return
        loop = getattr(self._app, "_loop", None)
        if loop is None or loop.is_closed() or not loop.is_running():
            self._discard_app_gone()
            return
        try:
            loop.call_soon_threadsafe(self._flush_on_ui)
        except Exception as exc:
            # Scheduling can fail with RuntimeError or CancelledError during shutdown.
            _report_capture_failure("schedule panel print flush", exc)
            self._discard_app_gone()
            return
        with self._lock:
            # Bounded wait: on timeout leave output queued in the outbox so the
            # app thread writes it in order when it catches up.
            self._written.wait_for(lambda: self._done >= target, WAIT_SECONDS)

    def _flush_on_ui(self) -> None:
        """Write queued batches to ``#output-log`` on the app thread."""
        while True:
            with self._lock:
                if not self._outbox:
                    return
                batch = list(self._outbox)
                self._outbox.clear()
            try:
                output: Any = self._app.query_one("#output-log")
                for stderr, line in batch:
                    output.write(Text(line, style="red" if stderr else ""))
            except Exception as exc:
                # Panel unavailable or write failed for this batch: report to the
                # original stderr stream without touching app.log or captured
                # stderr, and keep capture usable for later output and sessions.
                _report_capture_failure("write panel print output", exc)
            with self._lock:
                self._done += len(batch)
                self._written.notify_all()

    def _discard_app_gone(self) -> None:
        """Drop undeliverable queued output when the app loop is unavailable."""
        with self._lock:
            self._pending.clear()
            self._outbox.clear()
            self._done = self._handed
            self._written.notify_all()
