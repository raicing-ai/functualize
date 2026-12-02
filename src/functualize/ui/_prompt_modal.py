"""Shared prompt modal for job-owned Textual apps.

A ``PromptRequest`` rendered as a severity-styled ``ModalScreen`` that dismisses
with a ``{"value", "source"}`` result dict. Used by ``TextualApp.collect`` so
any job-owned Textual app answers ``rc.prompt_*()`` through the same modal — the
job never knows a modal is involved.

The modal draws nothing of its own: it hosts the shared
:class:`~functualize.ui._prompt_widgets.PromptView`, so an answer here means
exactly what it means in the inline CLI prompt and the TUI panel (spec B4).

Lives in ``functualize.ui`` (the ``[cli]`` extra); imports Textual at module
load, so this module is only importable when that extra is installed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from textual import on
from textual.containers import Vertical
from textual.screen import ModalScreen

from functualize._types.interactivity import (
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptSeverity,
)
from functualize.ui._prompt_widgets import PromptView

if TYPE_CHECKING:
    from textual.app import ComposeResult

__all__ = ["MODAL_CSS", "PromptModal"]


def _as_choice(choice: Any) -> PromptChoice:
    if isinstance(choice, PromptChoice):
        return choice
    if isinstance(choice, str):
        return PromptChoice(value=choice)
    return PromptChoice(
        value=str(getattr(choice, "value", choice)),
        label=getattr(choice, "label", None),
        description=getattr(choice, "description", None),
        disabled=bool(getattr(choice, "disabled", False)),
    )


class PromptModal(ModalScreen[dict[str, Any]]):
    """Modal dialog for mid-job prompts, styled by PromptSeverity.

    Overlays the app, hosts a :class:`PromptView` for the request, and dismisses
    with a result dict containing ``value`` and ``source``.
    """

    def __init__(
        self,
        question: str,
        intent: str = "text_input",
        severity: str = "info",
        choices: list[Any] | None = None,
        default: Any = None,
        context_message: str | None = None,
        context_data: dict[str, Any] | None = None,
        placeholder: str | None = None,
        help_text: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._severity = severity
        self.request = PromptRequest(
            question=question,
            intent=PromptIntent(intent),
            severity=PromptSeverity(severity),
            choices=[_as_choice(c) for c in choices] if choices else None,
            default=default,
            context_message=context_message,
            context_data=context_data,
            placeholder=placeholder,
            help_text=help_text,
        )

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-container", classes=f"severity-{self._severity}"):
            yield PromptView(self.request)

    @on(PromptView.Answered)
    def _on_answered(self, message: PromptView.Answered) -> None:
        message.stop()
        self.dismiss(
            {"value": message.response.value, "source": message.response.source}
        )


MODAL_CSS = """
PromptModal {
    align: center middle;
}

#modal-container {
    width: 60%;
    max-width: 80;
    min-width: 40;
    height: auto;
    max-height: 80%;
    padding: 1 2;
    border: heavy $accent;
    background: $surface;
}

#modal-container.severity-info { border: heavy blue; }
#modal-container.severity-warning { border: heavy yellow; }
#modal-container.severity-danger { border: heavy red; }
#modal-container.severity-success { border: heavy green; }

#modal-container PromptView { border: none; padding: 0; }
"""
