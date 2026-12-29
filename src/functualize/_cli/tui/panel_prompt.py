"""The inline TUI's prompt collector for a PANEL run (spec B2 H4).

A PANEL job runs on the TUI's job worker thread while the TUI owns the
terminal. Before this module the TUI attached no collector, so the job's prompt
fell to whatever was registered — a second Textual app started from the worker
thread, or ``input()`` while Textual owned the screen.

:func:`panel_prompt_window` attaches one for the run's window: a public
``functualize.ui.PromptDock`` mounted just above the output log, so the
question appears inside the TUI with its surrounding output, the job's thread
waits, and the event loop keeps running. The dock is pushed onto the app's
surface stack **independently** of the live zone — whose push degrades when the
DOM is incomplete — so a PANEL run can never fall through to the stdin rung: if
the dock cannot be mounted it answers as *no owner* instead.

The pushed collector is the dock wrapped in :class:`_PausingCollector`, a
Decorator that pauses the run's live zone while a prompt is open (spec B3: an
update made during the prompt is shown after it closes, in the same panel).

The window is mounted by this module at run time, not composed by the TUI app
class, which this feature does not grow.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import TYPE_CHECKING, Any

from textual.widget import Widget

from functualize._cli.tui.thread_marshal import needs_marshal
from functualize.ui import PromptDock

if TYPE_CHECKING:
    from collections.abc import Generator

    from functualize._cli.tui.app import FunctualizeInlineTUI
    from functualize._cli.tui.panel_live_zone import PanelLiveZone
    from functualize.plugin import PromptRequest, PromptResponse

__all__ = ["panel_prompt_window"]

logger = logging.getLogger(__name__)


class _PausingCollector:
    """Pause the run's live zone around each prompt the dock answers.

    ``needs_terminal`` is False for the same reason as the run's
    ``PanelLiveZone``: the dock draws inside the running TUI, not onto the
    terminal, so the router offers it to the run that pushed it without the
    terminal-pair check, and the dock's own single flight is the busy rule.
    """

    needs_terminal = False

    def __init__(self, dock: PromptDock, zone: PanelLiveZone | None) -> None:
        self._dock = dock
        self._zone = zone
        # Two job threads can ask at once. The dock refuses the second as busy,
        # and that refusal must not resume the zone under the first question:
        # only the last one out does.
        self._lock = threading.Lock()
        self._asking = 0

    def collect(self, request: PromptRequest) -> PromptResponse:
        zone = self._zone
        if zone is None:
            return self._dock.collect(request)
        with self._lock:
            self._asking += 1
            if self._asking == 1:
                zone.pause()
        try:
            return self._dock.collect(request)
        finally:
            with self._lock:
                self._asking -= 1
                if self._asking == 0:
                    zone.resume()


def _on_loop(app: FunctualizeInlineTUI, fn: Any) -> None:
    """Run a DOM change on the loop thread, waiting for it from a worker."""
    if needs_marshal(app):
        app.call_from_thread(fn)
    else:
        fn()


@contextlib.contextmanager
def panel_prompt_window(
    app: FunctualizeInlineTUI, zone: PanelLiveZone | None, *, lineage: object
) -> Generator[PromptDock]:
    """Attach the TUI's panel collector for one PANEL run; detach in ``finally``.

    Args:
        app: The running inline TUI.
        zone: The run's live zone, paused while a prompt is open; ``None`` when
            the zone degraded.
        lineage: The run's interaction lineage. The dock answers only that
            run's prompts (ADR-048), never a concurrent run's.
    """
    # A class, not an id: a run that was given up on can still have its dock here.
    dock = PromptDock(classes="panel-prompt")

    def _mount() -> Any:
        log = app.query_one("#output-log")
        parent = log.parent
        if not isinstance(parent, Widget):
            raise LookupError("#output-log has no widget parent to mount the dock in")
        # A run that was given up on can still have a question open. Its dock goes,
        # which cancels that question, so only this run's can be on screen.
        app.query(".panel-prompt").remove()
        return parent.mount(dock, before=log)

    try:
        _on_loop(app, _mount)
    except Exception as exc:
        # Still pushed below: an unmounted dock answers as "no owner", which is
        # the correct headless result — never the stdin rung.
        logger.warning(
            "panel_prompt_window: prompt dock unavailable (%s): %s",
            type(exc).__name__,
            exc,
        )

    collector = _PausingCollector(dock, zone)
    app._func_app.push_surface(collector, lineage=lineage)
    try:
        yield dock
    finally:
        app._func_app.pop_surface(collector)
        if dock.is_attached:
            with contextlib.suppress(Exception):
                _on_loop(app, dock.remove)
