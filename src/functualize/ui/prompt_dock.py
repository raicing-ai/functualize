"""PromptDock — a prompt collector that draws inside any Textual layout.

A modal covers the screen; a dock answers in place. Mount a ``PromptDock``
wherever a prompt should appear — under a log, above a status bar — and hand it
to whatever routes prompts (push it onto the app's surface stack, or delegate a
``TextualApp.collect`` to it). While idle it takes no space; a prompt from a
worker thread mounts the shared :class:`~functualize.ui._prompt_widgets.PromptView`
inside it, focuses it, and when the prompt resolves removes it and gives focus
back to whatever had it.

The inline TUI answers a PANEL job's prompts with one (spec B2 H4). It shares the
worker-thread bridge with ``TextualApp``: the job's thread blocks until the view
answers, the request's timeout elapses (the default, labelled ``timeout``), or the
app stops (a cancel); a second concurrent prompt is refused as busy.

Example::

    from functualize.ui import PromptDock, TextualApp

    class DockedApp(TextualApp[None]):
        def compose(self):
            self.dock = PromptDock()
            yield RichLog()
            yield self.dock

        def collect(self, request):          # answer in the dock, not a modal
            return self.dock.collect(request)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from textual.widget import Widget

from functualize._primitives import prompt_answers
from functualize.ui._prompt_widgets import PromptView
from functualize.ui._threaded_prompt import ThreadedPrompt

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize._types.interactivity import PromptRequest, PromptResponse

__all__ = ["PromptDock"]


class PromptDock(Widget):
    """A :class:`PromptCollector` widget; hidden while no prompt is open.

    ``collect`` must be called from a thread other than the app's loop (a job's
    worker thread); it blocks that thread until the prompt resolves.
    """

    DEFAULT_CSS = """
    PromptDock { height: auto; display: none; }
    PromptDock.-open { display: block; }
    """

    def __init__(
        self,
        *,
        name: str | None = None,
        id: str | None = None,  # noqa: A002 — Textual's own keyword
        classes: str | None = None,
    ) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self._bridge: ThreadedPrompt | None = None
        self._answer: Callable[[PromptResponse], None] | None = None
        self._return_focus: Widget | None = None

    def on_mount(self) -> None:
        self._bridge = ThreadedPrompt(self.app, self)

    def on_unmount(self) -> None:
        """Release a job thread still waiting here: its question is gone."""
        answer, self._answer = self._answer, None
        if answer is not None:
            answer(prompt_answers.cancelled())

    # ── PromptCollector ──────────────────────────────────────────────────

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Ask in the dock; block the calling worker thread until resolved.

        Not mounted, the dock cannot draw: the prompt has no terminal owner (the
        default, or ``InputNotAvailable`` when required with none).
        """
        bridge = self._bridge
        if bridge is None or not self.is_attached:
            return prompt_answers.no_owner(request, prompt_answers.NO_TERMINAL_OWNER)
        return bridge.collect(request)

    # ── PromptPresenter (loop thread) ────────────────────────────────────

    def show_prompt(
        self, request: PromptRequest, answer: Callable[[PromptResponse], None]
    ) -> None:
        """Mount a view for ``request`` and focus it."""
        if not self.is_attached:  # removed after ``collect`` checked
            answer(prompt_answers.cancelled())
            return
        self._answer = answer
        self._return_focus = self.app.focused
        self.add_class("-open")
        self.mount(PromptView(request))

    def dismiss_prompt(self) -> None:
        """Remove the open view, if any, and give focus back."""
        self._answer = None
        self._close()

    def on_prompt_view_answered(self, message: PromptView.Answered) -> None:
        message.stop()
        answer, self._answer = self._answer, None
        self._close()
        if answer is not None:
            answer(message.response)

    def _close(self) -> None:
        for view in self.query(PromptView):
            view.remove()
        self.remove_class("-open")
        target: Any = self._return_focus
        self._return_focus = None
        if target is not None and target.is_attached:
            target.focus()
