"""One meaning per prompt intent — what an answer, an empty answer, a cancel or a
timeout resolves to, whoever drew the prompt.

Every presentation — the plain ``input()`` prompt, the inline Textual widget, the
TUI panel dock and a job-owned app's modal — hands its raw result here instead of
deciding the value itself. Before this module each presentation carried its own
copy of these rules and they had drifted: an empty select returned a different
``source`` in two places, and one presentation could return a disabled choice.
Layouts may differ; meanings may not.

The table (prompt-routing decision B4, as amended for ``MULTI_SELECT``):

=========================  ==================================  =============================
intent                     an answer (``source="user"``)       an empty answer
=========================  ==================================  =============================
``CONFIRM_DESTRUCTIVE``    ``True`` only for a typed ``yes``   ``False``
``CONFIRM_NEUTRAL/PROCEED`` ``True`` for ``y``/``yes``          the default (``"default"``);
                                                               ``True`` with none
``SELECT``                 one **enabled** choice value        the default (``"default"``)
``MULTI_SELECT``           enabled values, in choice order     the default (``"default"``);
                           (``[]`` is select-none)             ``[]`` (``"user"``) with none
``TEXT_INPUT``             the text                            the default (``"default"``)
``SECRET_INPUT``           the text                            the default (``"default"``)
``ACKNOWLEDGE``            ``True``                            ``True``
=========================  ==================================  =============================

Cancel, Ctrl-C and EOF are :func:`cancelled` — never a guessed default. An elapsed
``request.timeout`` is :func:`timed_out`. A prompt nobody may answer — no terminal
owner, or a host already showing another prompt — is :func:`no_owner`, which
returns the default or raises :class:`InputNotAvailable` with a message naming the
job, the question, the reason and the remedy (prompt-routing decision B6; the
refusal text this feature's contracts call C3).

:class:`SingleFlight` is the busy rule's lock: one per collector instance, never
module state, so a collector refuses a second concurrent prompt instead of stacking
or nesting it.

Stdlib only, and no module-level mutable state.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from typing import Any, Final

from functualize._types.interactivity import (
    InputNotAvailable,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)

__all__ = [
    "NO_TERMINAL_OWNER",
    "SECRET_ECHO_UNAVAILABLE",
    "TERMINAL_BUSY",
    "SingleFlight",
    "answer",
    "cancelled",
    "empty",
    "enabled_values",
    "no_owner",
    "timed_out",
    "validate_request",
]

NO_TERMINAL_OWNER: Final = "no terminal owner"
"""Reason: nothing owns an interactive terminal for this run."""

TERMINAL_BUSY: Final = "terminal busy with another prompt"
"""Reason: the host owning the terminal is already showing a prompt for this run."""

SECRET_ECHO_UNAVAILABLE: Final = (
    "this terminal cannot hide secret input (echo could not be turned off), "
    "so it was not read"
)
"""Reason: a secret was asked at a terminal whose echo could not be suppressed."""

_CONFIRMS: Final = frozenset(
    {PromptIntent.CONFIRM_NEUTRAL, PromptIntent.CONFIRM_PROCEED}
)
_AFFIRMATIVE: Final = frozenset({"y", "yes"})


def enabled_values(request: PromptRequest) -> list[str]:
    """Return the values of the request's selectable choices, in choice order."""
    return [c.value for c in request.choices or [] if not c.disabled]


def validate_request(request: PromptRequest) -> None:
    """Refuse a request whose choice default cannot be selected.

    The one validation boundary for prompt requests: every presentation and
    every resolution in this module calls it before drawing, reading, waiting or
    resolving anything, so an invalid default is the same ``ValueError`` at a
    terminal, headless, on timeout, when busy and with no owner — whether or
    not the default would have been used.

    A ``SELECT`` default must be the value of an enabled choice. A
    ``MULTI_SELECT`` default must be a list whose every item is one; ``[]`` is a
    valid, explicitly empty default, distinct from an absent one. Validated from
    the request's runtime values at the call, never statically.

    Raises:
        ValueError: naming the job, the question, the default and the enabled
            values.
    """
    intent = request.intent
    default = request.default
    if default is None or intent not in (
        PromptIntent.SELECT,
        PromptIntent.MULTI_SELECT,
    ):
        return
    enabled = enabled_values(request)
    if intent is PromptIntent.SELECT:
        valid = isinstance(default, str) and default in enabled
    else:
        valid = isinstance(default, list) and all(
            isinstance(item, str) and item in enabled for item in default
        )
    if not valid:
        job = request.source_job or "<unknown job>"
        raise ValueError(
            f"Job {job!r} asks {request.question!r} with default {default!r}, "
            f"which is not an enabled choice (enabled: {', '.join(enabled)})."
        )


def _normalise(raw: object) -> str:
    return "".join(str(raw).split()).lower()


def _is_empty(raw: object) -> bool:
    if raw is None:
        return True
    return isinstance(raw, str) and raw.strip() == ""


def empty(request: PromptRequest) -> PromptResponse:
    """Resolve an empty answer — Enter on nothing — for ``request``'s intent."""
    validate_request(request)
    intent = request.intent
    if intent is PromptIntent.CONFIRM_DESTRUCTIVE:
        return PromptResponse(value=False, source="user")
    if intent in _CONFIRMS:
        if request.default is not None:
            return PromptResponse(value=bool(request.default), source="default")
        return PromptResponse(value=True, source="user")
    if intent is PromptIntent.MULTI_SELECT:
        # Enter accepts a declared default; with none it selects nothing. An
        # explicit select-none is an answer of ``[]``, never an empty one.
        if request.default is not None:
            return PromptResponse(value=list(request.default), source="default")
        return PromptResponse(value=[], source="user")
    if intent is PromptIntent.ACKNOWLEDGE:
        return PromptResponse(value=True, source="user")
    if intent in (PromptIntent.TEXT_INPUT, PromptIntent.SECRET_INPUT):
        if request.default is not None:
            return PromptResponse(value=request.default, source="default")
        return PromptResponse(value="", source="user")
    # SELECT: the explicit default; with none, nothing was chosen.
    return PromptResponse(value=request.default, source="default")


def answer(request: PromptRequest, raw: Any) -> PromptResponse:
    """Map a presentation's raw result to the value and source of decision B4.

    Args:
        request: The prompt that was shown.
        raw: What the user produced — typed text for confirms and text intents
            (a ``bool`` is accepted from a presentation that drew buttons), the
            chosen choice *value* for ``SELECT``, an iterable of choice values for
            ``MULTI_SELECT``. ``None`` or blank text is an empty answer.

    A ``SELECT`` value that is not an enabled choice is not an answer: it resolves
    as :func:`empty`, so no presentation can return a disabled or unknown choice.

    Raises:
        ValueError: the request is invalid (:func:`validate_request`).
    """
    validate_request(request)
    intent = request.intent
    if intent is PromptIntent.MULTI_SELECT:
        if _is_empty(raw):
            return empty(request)
        if isinstance(raw, str):
            picked = {raw} if raw.strip() else set()
        elif isinstance(raw, Iterable):
            picked = {str(v) for v in raw}
        else:
            picked = set()
        values = [v for v in enabled_values(request) if v in picked]
        return PromptResponse(value=values, source="user")
    if intent is PromptIntent.ACKNOWLEDGE:
        return PromptResponse(value=True, source="user")
    if isinstance(raw, bool) and intent in (
        PromptIntent.CONFIRM_DESTRUCTIVE,
        *_CONFIRMS,
    ):
        return PromptResponse(value=raw, source="user")
    if _is_empty(raw):
        return empty(request)
    if intent is PromptIntent.CONFIRM_DESTRUCTIVE:
        return PromptResponse(value=_normalise(raw) == "yes", source="user")
    if intent in _CONFIRMS:
        return PromptResponse(value=_normalise(raw) in _AFFIRMATIVE, source="user")
    if intent is PromptIntent.SELECT:
        value = str(raw)
        if value in enabled_values(request):
            return PromptResponse(value=value, source="user")
        return empty(request)
    return PromptResponse(value=raw, source="user")


def cancelled() -> PromptResponse:
    """Cancel key, Ctrl-C or EOF while a prompt is open: never a guessed default."""
    return PromptResponse(value=None, source="cancelled")


def timed_out(request: PromptRequest) -> PromptResponse:
    """``request.timeout`` elapsed: the request's default, labelled ``timeout``."""
    validate_request(request)
    return PromptResponse(value=request.default, source="timeout")


def no_owner(request: PromptRequest, reason: str) -> PromptResponse:
    """Resolve a prompt nobody may answer (prompt-routing B1 rung 3, B6).

    Returns the request's default with ``source="default"``, or raises
    :class:`InputNotAvailable` when the request is required with no default.

    The message names, in order, the job, the question, the ``reason``
    (:data:`NO_TERMINAL_OWNER`, :data:`TERMINAL_BUSY` or
    :data:`SECRET_ECHO_UNAVAILABLE`) and the remedy. It never
    carries the request's default, so a ``SECRET_INPUT`` default cannot leak.

    An invalid request raises ``ValueError`` first (:func:`validate_request`).
    """
    validate_request(request)
    if request.required and request.default is None:
        job = request.source_job or "<unknown job>"
        raise InputNotAvailable(
            f"Job {job!r} cannot ask {request.question!r}: {reason}. "
            "Pass default= to answer it without a terminal, "
            "or run the job at an interactive terminal "
            "(see docs/guides/interactivity.md)."
        )
    return PromptResponse(value=request.default, source="default")


class SingleFlight:
    """At most one prompt in flight per collector; a second one is refused.

    Non-blocking: :meth:`try_enter` answers at once, so a busy collector resolves
    the second request through :func:`no_owner` with :data:`TERMINAL_BUSY` rather
    than queueing it behind the first (prompt-routing B6). One instance per collector — the
    lock is instance state, never module state.
    """

    __slots__ = ("_lock",)

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def try_enter(self) -> bool:
        """Claim the slot; ``False`` when a prompt is already in flight."""
        return self._lock.acquire(blocking=False)

    def leave(self) -> None:
        """Release the slot claimed by a successful :meth:`try_enter`."""
        self._lock.release()

    @property
    def busy(self) -> bool:
        """``True`` while a prompt holds the slot."""
        return self._lock.locked()
