"""One question at a time, asked by the job and shown by whichever host is ready.

The job's thread waits here and not in a screen, so a screen can close while a
question is open. Every outcome is decided under one lock, and the first one counts:
an answer, the end of the time limit, or the stop of the run.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from functualize._primitives import prompt_answers
from functualize._types.errors import RunStopped

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize._primitives.run_control import RunControl
    from functualize._types.interactivity import PromptRequest, PromptResponse

__all__ = ["Question", "QuestionDesk", "QuestionHost"]

_WAKE_EVERY = 0.05
"""Seconds after which a waiting job looks at the clock and the stop again."""


@dataclass(eq=False, slots=True)
class Question:
    """A question that is open, or was."""

    request: PromptRequest
    deadline: float | None
    outcome: PromptResponse | None = field(default=None)


class QuestionHost(Protocol):
    """Whatever shows questions now. Called from the job's thread; must not wait."""

    def show_question(self, question: Question) -> None:
        """Show ``question`` and answer it through the desk."""
        ...

    def withdraw_question(self, question: Question) -> None:
        """``question`` is over; take it away if it is shown."""
        ...


class QuestionDesk:
    """The run's prompt collector, independent of any screen."""

    #: It draws nothing itself, so the terminal owner does not arbitrate it.
    needs_terminal = False

    def __init__(
        self, control: RunControl, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._control = control
        self._clock = clock
        self._flight = prompt_answers.SingleFlight()
        self._changed = threading.Condition()
        self._question: Question | None = None
        self._host: QuestionHost | None = None
        self._broken = False
        self._unasked: str | None = None

    @property
    def unasked(self) -> str | None:
        """The text of the first question that a broken terminal prevented."""
        return self._unasked

    # ── The job's thread ─────────────────────────────────────────────────

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Ask ``request`` and wait for the one outcome.

        Raises:
            RunStopped: The run is being cancelled, or nobody can be asked.
        """
        self._control.raise_if_stopped()
        if not self._flight.try_enter():
            return prompt_answers.no_owner(request, prompt_answers.TERMINAL_BUSY)
        try:
            return self._ask(request)
        finally:
            self._flight.leave()

    def _ask(self, request: PromptRequest) -> PromptResponse:
        prompt_answers.validate_request(request)
        limit = request.timeout
        question = Question(request, None if limit is None else self._clock() + limit)
        with self._changed:
            self._question = question
            host = self._host
        try:
            if host is not None and not self._broken:
                host.show_question(question)
            return self._wait(question)
        finally:
            with self._changed:
                self._question = None
                host = self._host
            if host is not None:
                host.withdraw_question(question)

    def _wait(self, question: Question) -> PromptResponse:
        with self._changed:
            while True:
                self._expire(question)
                if question.outcome is not None:
                    return question.outcome
                if self._control.pending:
                    break
                if self._broken:
                    self._unasked = self._unasked or question.request.question
                    self._control.stop("not_answered")
                    self._control.raise_if_stopped()
                    raise RunStopped("not_answered")
                self._changed.wait(_WAKE_EVERY)
        self._control.raise_if_stopped()
        raise RunStopped("cancelled")

    def _expire(self, question: Question) -> None:
        """Record the end of the time limit if it has passed. Needs the lock."""
        if (
            question.outcome is None
            and question.deadline is not None
            and self._clock() >= question.deadline
            and not self._control.pending
            and not self._broken
        ):
            question.outcome = prompt_answers.timed_out(question.request)
            self._changed.notify_all()

    # ── The hosts ────────────────────────────────────────────────────────

    def attach(self, host: QuestionHost) -> None:
        """``host`` is ready: it alone may answer, and it gets the open question."""
        with self._changed:
            self._host = host
            question = self._question
        if question is not None and question.outcome is None and not self._broken:
            host.show_question(question)

    def detach(self) -> None:
        """Nobody may answer until the next host is ready."""
        with self._changed:
            self._host = None

    def answer(
        self, host: QuestionHost, question: Question, response: PromptResponse
    ) -> bool:
        """Record ``response``; say whether it counts."""
        with self._changed:
            self._expire(question)
            if (
                host is not self._host
                or question is not self._question
                or question.outcome is not None
                or self._control.pending
                or self._broken
            ):
                return False
            question.outcome = response
            self._changed.notify_all()
            return True

    def terminal_broken(self) -> None:
        """No question can be asked until :meth:`terminal_repaired`."""
        with self._changed:
            if self._question is not None:
                self._expire(self._question)
            self._broken = True
            self._host = None
            self._changed.notify_all()

    def terminal_repaired(self) -> None:
        """Questions can be asked again."""
        with self._changed:
            self._broken = False
