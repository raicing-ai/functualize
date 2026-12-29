"""PromptView — the one Textual presentation of a ``PromptRequest``.

One widget draws every ``PromptIntent`` and is hosted three ways: in a
short-lived inline app by the direct CLI, inside the TUI's panel by
``PromptDock``, and inside ``PromptModal`` for a job-owned ``TextualApp``. Each
host only listens for :class:`PromptView.Answered`; none decides a value. The
values come from :mod:`functualize._primitives.prompt_answers`, the table the
plain prompt shares, so a layout can change without a meaning changing.

Keys: ``Enter`` answers (or toggles a ``MULTI_SELECT`` row; the *Confirm* button
submits), ``Escape`` and ``Ctrl+C`` cancel — never a guessed default — and so does
``Ctrl+D`` on an empty field, the end of input at a plain prompt. The question
wraps and choice lists scroll, so the view answers normally at 40 columns. A
``SECRET_INPUT`` is a password field and its default is never drawn.

Imports Textual at module load: part of ``functualize.ui`` (the ``[cli]`` extra).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, ClassVar

from textual import events, on
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Input, OptionList, SelectionList, Static
from textual.widgets.option_list import Option
from textual.widgets.selection_list import Selection

from functualize._primitives import prompt_answers
from functualize._types.interactivity import (
    PromptIntent,
    PromptRequest,
    PromptResponse,
    PromptSeverity,
)

if TYPE_CHECKING:
    from textual.app import ComposeResult

__all__ = ["PromptView"]

_ICONS: dict[PromptSeverity, str] = {
    PromptSeverity.INFO: "?",
    PromptSeverity.WARNING: "!",
    PromptSeverity.DANGER: "⚠",
    PromptSeverity.SUCCESS: "✓",
}

_CONFIRMS = (PromptIntent.CONFIRM_NEUTRAL, PromptIntent.CONFIRM_PROCEED)


class PromptView(Widget):
    """Render one :class:`PromptRequest` and post its :class:`PromptResponse`.

    Posts :class:`PromptView.Answered` exactly once — for an answer, an empty
    answer, or a cancel. A host that times the prompt out removes the view; the
    view itself never invents a timeout.
    """

    DEFAULT_CSS = """
    PromptView {
        height: auto;
        width: 1fr;
        padding: 0 1;
        border: round $accent;
    }
    PromptView.severity-danger { border: round $error; }
    PromptView.severity-warning { border: round $warning; }
    PromptView > Vertical { height: auto; }
    PromptView .prompt-question { width: 1fr; text-style: bold; }
    PromptView .prompt-note { width: 1fr; color: $text-muted; }
    PromptView OptionList, PromptView SelectionList { height: auto; max-height: 10; }
    PromptView Input { width: 1fr; }
    PromptView Button { margin-top: 1; }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("ctrl+c", "cancel", "Cancel", show=False, priority=True),
        Binding("ctrl+d", "end_of_input", "Cancel", show=False, priority=True),
    ]

    class Answered(Message):
        """The prompt resolved; ``response`` is final."""

        def __init__(self, view: PromptView, response: PromptResponse) -> None:
            super().__init__()
            self.view = view
            self.response = response

    def __init__(
        self,
        request: PromptRequest,
        *,
        id: str | None = None,  # noqa: A002 — Textual's own keyword
        classes: str | None = None,
    ) -> None:
        severity = f"severity-{request.severity.value}"
        super().__init__(
            id=id, classes=f"{classes} {severity}" if classes else severity
        )
        self.request = request
        self._answered = False

    # ── layout ───────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        request = self.request
        with Vertical():
            icon = _ICONS.get(request.severity, "?")
            yield Static(
                f"{icon} {request.question}", classes="prompt-question", markup=False
            )
            if request.context_message:
                yield Static(
                    request.context_message, classes="prompt-note", markup=False
                )
            if request.context_data:
                yield Static(
                    _format_context(request.context_data),
                    classes="prompt-note",
                    markup=False,
                )
            if request.help_text:
                yield Static(request.help_text, classes="prompt-note", markup=False)
            yield from self._compose_input()

    def _compose_input(self) -> ComposeResult:
        request = self.request
        intent = request.intent
        if intent is PromptIntent.CONFIRM_DESTRUCTIVE:
            yield Static(
                'Type "yes" to confirm; anything else declines.',
                classes="prompt-note",
                markup=False,
            )
            yield Input(placeholder="yes", id="prompt-input")
        elif intent in _CONFIRMS:
            hint = "[y/N]" if request.default is False else "[Y/n]"
            yield Static(f"{hint}  Enter accepts", classes="prompt-note", markup=False)
            yield Input(placeholder="y/n", id="prompt-input")
        elif intent is PromptIntent.SELECT:
            yield OptionList(
                *(
                    Option(_choice_label(c), id=c.value, disabled=c.disabled)
                    for c in request.choices or []
                ),
                id="prompt-options",
                markup=False,
            )
        elif intent is PromptIntent.MULTI_SELECT:
            # The declared default is drawn ticked, so confirming it unchanged
            # accepts it, as Enter does in the plain presentation.
            ticked: set[str] = (
                set(request.default) if isinstance(request.default, list) else set()
            )
            yield SelectionList[str](
                *(
                    Selection(
                        _choice_label(c),
                        c.value,
                        c.value in ticked,
                        disabled=c.disabled,
                    )
                    for c in request.choices or []
                ),
                id="prompt-selection",
            )
            yield Static(
                "Space or Enter toggles; Tab to Confirm.",
                classes="prompt-note",
                markup=False,
            )
            yield Button("Confirm", id="prompt-confirm", variant="primary")
        elif intent is PromptIntent.ACKNOWLEDGE:
            yield Button("Continue", id="prompt-ok", variant="primary")
        elif intent is PromptIntent.SECRET_INPUT:
            yield Input(
                placeholder=request.placeholder or "",
                password=True,
                id="prompt-input",
            )
        else:
            placeholder = request.placeholder or (
                f"default: {request.default}" if request.default is not None else ""
            )
            yield Input(placeholder=placeholder, id="prompt-input")

    def on_mount(self) -> None:
        options = self.query(OptionList)
        if options and self.request.intent is PromptIntent.SELECT:
            option_list = options.first()
            enabled = prompt_answers.enabled_values(self.request)
            start = (
                self.request.default
                if self.request.default in enabled
                else (enabled[0] if enabled else None)
            )
            if start is not None:
                option_list.highlighted = option_list.get_option_index(str(start))
        focusable = self.query(
            "#prompt-input, #prompt-options, #prompt-selection, #prompt-ok"
        )
        if focusable:
            focusable.first().focus()

    # ── keys ─────────────────────────────────────────────────────────────

    async def on_key(self, event: events.Key) -> None:
        """Keep the prompt's keys away from a host that dispatches keys itself.

        A key the focused input does not consume itself bubbles up to the app,
        and Textual runs the focused widget's bindings (Enter on an option list,
        Tab, this view's Escape) only if nothing on the way prevented it. A host
        with its own key dispatcher — the inline TUI's ``on_key`` — would take
        Enter and the arrows first. So while the view has focus it resolves the
        key through the binding chain itself and stops it here. Priority
        bindings already ran before the key reached the view.
        """
        event.stop()
        event.prevent_default()
        await self.app._check_bindings(event.key)

    # ── answers ──────────────────────────────────────────────────────────

    def resolve(self, response: PromptResponse) -> None:
        """Post ``response`` once; later calls are ignored."""
        if self._answered:
            return
        self._answered = True
        self.post_message(self.Answered(self, response))

    @on(Input.Submitted, "#prompt-input")
    def _on_input(self, event: Input.Submitted) -> None:
        event.stop()
        self.resolve(prompt_answers.answer(self.request, event.value))

    @on(OptionList.OptionSelected, "#prompt-options")
    def _on_option(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        picked = event.option.id
        if picked == self.request.default:
            # The highlighted default, accepted: the table's empty answer.
            self.resolve(prompt_answers.empty(self.request))
        else:
            self.resolve(prompt_answers.answer(self.request, picked))

    @on(Button.Pressed, "#prompt-confirm")
    def _on_confirm(self, event: Button.Pressed) -> None:
        event.stop()
        selection = self.query_one("#prompt-selection", SelectionList)
        picked = list(selection.selected)
        default = self.request.default
        if isinstance(default, list) and set(picked) == set(default):
            # The drawn default, accepted unchanged: the table's empty answer.
            self.resolve(prompt_answers.empty(self.request))
        elif not picked:
            # This view's select-none: Confirm with nothing ticked. ADR-048
            # leaves the select-none action to each presentation.
            self.resolve(PromptResponse(value=[], source="user"))
        else:
            self.resolve(prompt_answers.answer(self.request, picked))

    @on(Button.Pressed, "#prompt-ok")
    def _on_ok(self, event: Button.Pressed) -> None:
        event.stop()
        self.resolve(prompt_answers.answer(self.request, True))

    def action_cancel(self) -> None:
        """Escape / Ctrl+C: cancelled, never a guessed default."""
        self.resolve(prompt_answers.cancelled())

    def action_end_of_input(self) -> None:
        """Ctrl+D: end of input on an empty field cancels, as at a plain prompt.

        With text in the field it keeps the field's own meaning, deleting the
        character to the right, so only an empty answer is ended this way.
        """
        inputs = self.query("#prompt-input")
        field = inputs.first() if inputs else None
        if isinstance(field, Input) and field.value:
            field.action_delete_right()
            return
        self.action_cancel()


def _choice_label(choice: Any) -> str:
    label = choice.label or choice.value
    return f"{label} — {choice.description}" if choice.description else str(label)


def _format_context(data: dict[str, Any]) -> str:
    lines = []
    for key, value in data.items():
        shown = (
            json.dumps(value, default=str, ensure_ascii=False)
            if isinstance(value, (dict, list))
            else value
        )
        lines.append(f"{key}: {shown}")
    return "\n".join(lines)
