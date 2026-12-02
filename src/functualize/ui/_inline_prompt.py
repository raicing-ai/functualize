"""The direct CLI's prompt collector — an inline Textual prompt per question.

When ``func <job>`` owns the terminal and no live zone is wanted (spec B2 H1),
each prompt is a short-lived Textual app run with ``app.run(inline=True)``: it
draws a :class:`~functualize.ui._prompt_widgets.PromptView` under the cursor,
closes after the answer, and leaves one summary line in the scrollback. No
full-screen takeover and no ``input()``.

Textual's inline driver writes to ``sys.__stderr__``, so stdout never carries a
prompt glyph — which is what lets ``--emit-format json`` keep asking (spec B5).

The plain presentation answers instead — same values, plain text on stderr — when
a widget cannot be drawn safely:

- ``TERM=dumb`` (spec B5, Q5 → a);
- stdin or stderr is not a TTY;
- the prompt comes from a thread other than the main one (Textual installs
  signal handlers and cannot start off the main thread).

A second prompt while one is open (a job prompting from two threads) is refused
as *busy* through ``prompt_answers.no_owner`` — never stacked or nested (B6).

:func:`inline_prompt_session` attaches the collector for one run's window and
detaches it in ``finally`` (B7).
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading
from typing import TYPE_CHECKING, Any, ClassVar

from textual.app import App

from functualize._primitives import prompt_answers
from functualize._primitives.plain_prompt import PlainPrompter
from functualize._types.interactivity import PromptIntent
from functualize.ui._prompt_widgets import PromptView

if TYPE_CHECKING:
    from collections.abc import Iterator

    from textual.app import ComposeResult

    from functualize._types.interactivity import PromptRequest, PromptResponse
    from functualize._types.run_request import RunRequest

__all__ = ["InlinePromptCollector", "inline_prompt_session"]


class _InlinePromptApp(App["PromptResponse"]):
    """One prompt, inline: exits with the view's answer or the timeout."""

    CSS: ClassVar[str] = """
    Screen { height: auto; background: transparent; }
    """

    def __init__(self, request: PromptRequest) -> None:
        super().__init__()
        self.request = request

    def compose(self) -> ComposeResult:
        yield PromptView(self.request)

    def on_mount(self) -> None:
        if self.request.timeout is not None:
            self.set_timer(self.request.timeout, self._time_out)

    def on_prompt_view_answered(self, message: PromptView.Answered) -> None:
        self.exit(message.response)

    def _time_out(self) -> None:
        self.exit(prompt_answers.timed_out(self.request))


def _is_tty(stream: Any) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, OSError, ValueError):
        return False


class InlinePromptCollector:
    """``PromptCollector`` for a direct CLI run that owns the terminal (H1).

    Terminal-dependent, and it presents on stderr: the router offers it only to
    a run whose grant allows a terminal, and under a machine format only because
    it shows ``prompt_output`` is stderr (ADR-048).
    """

    needs_terminal = True

    def __init__(self) -> None:
        self._flight = prompt_answers.SingleFlight()

    @property
    def prompt_output(self) -> Any:
        """Where the prompt draws: stderr, never the run's document stream."""
        return sys.stderr

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Ask ``request`` inline, or plainly when a widget cannot be drawn."""
        if not self._flight.try_enter():
            return prompt_answers.no_owner(request, prompt_answers.TERMINAL_BUSY)
        try:
            if self.can_draw():
                return self._ask_inline(request)
            return PlainPrompter(stdout=sys.stderr).ask(request)
        finally:
            self._flight.leave()

    @staticmethod
    def can_draw() -> bool:
        """Whether a Textual widget may be drawn for a prompt right now."""
        return (
            os.environ.get("TERM", "") != "dumb"
            and threading.current_thread() is threading.main_thread()
            and _is_tty(sys.stdin)
            and _is_tty(sys.stderr)
        )

    def _ask_inline(self, request: PromptRequest) -> PromptResponse:
        app = _InlinePromptApp(request)
        try:
            response = app.run(inline=True)
        except KeyboardInterrupt:
            response = None
        if response is None:
            response = prompt_answers.cancelled()
        _summarise(request, response)
        return response


def _summarise(request: PromptRequest, response: PromptResponse) -> None:
    """Leave the question and its answer in the scrollback (on stderr)."""
    if response.was_cancelled:
        shown = "(cancelled)"
    elif request.intent is PromptIntent.SECRET_INPUT:
        shown = "********"
    elif isinstance(response.value, bool):
        shown = "yes" if response.value else "no"
    elif isinstance(response.value, list):
        shown = ", ".join(str(v) for v in response.value) or "(none)"
    else:
        shown = "" if response.value is None else str(response.value)
    if response.was_timeout:
        shown = f"{shown} (timed out)".strip()
    with contextlib.suppress(OSError, ValueError):
        sys.stderr.write(f"{request.question} {shown}\n")
        sys.stderr.flush()


@contextlib.contextmanager
def inline_prompt_session(
    app: Any, *, request: RunRequest
) -> Iterator[InlinePromptCollector]:
    """Attach the direct CLI's inline collector to ``app`` for one run's window.

    The collector is pushed onto ``app``'s surface stack bound to ``request``'s
    lineage, so it answers that run's prompts (and its gate prompts) — never an
    unrelated concurrent run's — until the window ends; it is popped in
    ``finally``, error or not. A job-owned app started by ``tty.run`` inside the
    window is pushed on top and answers while it is mounted.

    Args:
        app: The application whose surface stack to push onto.
        request: The run's request with its interaction grant resolved
            (``functualize.app.utils.with_interaction``); the same object is
            the one to run.

    Example::

        from functualize.app.utils import with_interaction
        from functualize.ui import inline_prompt_session

        request = with_interaction(run_request)  # the run's own request
        with inline_prompt_session(app, request=request):
            app.execute(request)
    """
    collector = InlinePromptCollector()
    grant = request.interaction
    app.push_surface(collector, lineage=grant.lineage if grant is not None else None)
    try:
        yield collector
    finally:
        app.pop_surface(collector)
