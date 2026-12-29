"""The worker-thread bridge every in-app prompt host shares.

A job runs on a worker thread while a Textual app owns the loop. Answering its
prompt means: show a view on the loop thread, block the worker until the view
answers, and give up when the request's budget runs out. A job-owned
``TextualApp`` (its modal) and ``PromptDock`` (the TUI panel) both need exactly
that, so it lives here once.

The host supplies the drawing through :class:`PromptPresenter` — show this
request, dismiss it — and the bridge owns the threading: ``call_from_thread`` to
show, a ``threading.Event`` to wait, a dismiss on timeout, and a
:class:`~functualize._primitives.prompt_answers.SingleFlight` so a second
concurrent prompt is refused as *busy* (spec B6) instead of stacking a second
view over the first. If the app stops while a prompt is open the worker is
released with a cancel rather than left blocked for ever.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from functualize._primitives import prompt_answers

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import App

    from functualize._types.interactivity import PromptRequest, PromptResponse

__all__ = ["PromptPresenter", "ThreadedPrompt"]

_POLL_SECONDS = 0.1
"""How often a waiting worker checks that the app is still running."""


@runtime_checkable
class PromptPresenter(Protocol):
    """What a host draws for the bridge. Both methods run on the loop thread."""

    def show_prompt(
        self, request: PromptRequest, answer: Callable[[PromptResponse], None]
    ) -> None:
        """Draw ``request``; call ``answer`` once with the final response."""
        ...

    def dismiss_prompt(self) -> None:
        """Remove the view drawn by :meth:`show_prompt`, if it is still shown."""
        ...


class ThreadedPrompt:
    """Answer a prompt from a worker thread through ``presenter`` on ``app``."""

    def __init__(self, app: App[Any], presenter: PromptPresenter) -> None:
        self._app = app
        self._presenter = presenter
        self._flight = prompt_answers.SingleFlight()

    @property
    def busy(self) -> bool:
        """``True`` while a prompt is open."""
        return self._flight.busy

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Show ``request`` and block the calling worker until it resolves."""
        if not self._flight.try_enter():
            return prompt_answers.no_owner(request, prompt_answers.TERMINAL_BUSY)
        try:
            return self._collect(request)
        finally:
            self._flight.leave()

    def _collect(self, request: PromptRequest) -> PromptResponse:
        done = threading.Event()
        box: list[PromptResponse] = []

        def answer(response: PromptResponse) -> None:
            if not box:
                box.append(response)
            done.set()

        self._app.call_from_thread(self._presenter.show_prompt, request, answer)
        deadline = (
            time.monotonic() + request.timeout if request.timeout is not None else None
        )
        while not done.is_set():
            remaining = _POLL_SECONDS
            if deadline is not None:
                remaining = min(remaining, deadline - time.monotonic())
                if remaining <= 0:
                    break
            if done.wait(remaining):
                break
            if not self._app.is_running:
                return prompt_answers.cancelled()
        if box:
            return box[0]
        if self._app.is_running:
            self._app.call_from_thread(self._presenter.dismiss_prompt)
        return box[0] if box else prompt_answers.timed_out(request)
