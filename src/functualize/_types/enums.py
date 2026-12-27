"""Enum definitions for the functualize shared vocabulary.

Contains RunStatus, RunType, and JobPhase enums used across all
internal layers. Zero imports from any _-prefixed internal package.
"""

from __future__ import annotations

from enum import Enum


class RenderSurface(Enum):
    """Owner of the terminal while a job renders.

    PANEL belongs to the inline TUI, STDOUT to the released terminal's
    scrollback and live zone, and EXCLUSIVE to a job using the terminal
    directly.
    """

    PANEL = "panel"
    STDOUT = "stdout"
    EXCLUSIVE = "exclusive"


SURFACE_PREFERENCES = tuple(
    surface.value for surface in RenderSurface if surface is not RenderSurface.EXCLUSIVE
)


class RunStatus(Enum):
    """Status of a run context execution."""

    SUCCESS = "Success"
    FAILURE = "Failure"
    BLOCKED = "Blocked"
    SKIPPED = "Skipped"
    RUNNING = "Running"
    CANCELLED = "Cancelled"
    TIMEOUT = "Timeout"
    UNKNOWN = "Unknown"
    #: The job declined to run because a declared precondition for running it
    #: was not met — a `Precondition` guard failed, or a declared
    #: `Fingerprint(sources=...)` resolved to no files at all.
    #:
    #: Distinct from FAILURE (the body ran and raised), from BLOCKED (a
    #: declared pause point, resumable), and above all from SKIPPED. A skip
    #: says "nothing to do" and exits 0; a refusal says "I was asked to verify
    #: something that is not there" and exits 3. Collapsing them is how a
    #: stage certifies success having verified nothing.
    REFUSED = "Refused"
    #: The call could not be bound to the job's declaration; the body did not run.
    INVALID = "Invalid"

    @property
    def resumable(self) -> bool:
        """True when the run stopped at a declared pause point, not an error.

        A workflow that reaches a `Gate` with no input is BLOCKED, not FAILURE:
        it did everything it was asked to, and re-invoking it with the input
        deposited continues from where it stopped. Callers that treat "not
        SUCCESS" as "broken" — CI gates, `Deps` satisfaction, TUI colouring —
        need to tell the two apart.
        """
        return self is RunStatus.BLOCKED

    @property
    def terminal(self) -> bool:
        """True when the phase is over and cannot be transitioned from.

        **One definition, because there were two and they disagreed.**
        `_engine/capabilities/workflow.py` and
        `_engine/capabilities/runcontext.py` each carried a `_TERMINAL_STATES`
        frozenset; one included REFUSED and one did not. The first one's own
        comment explains why the omission matters — *"a refused step simply
        never gets `end_time` or `duration`, so it reads as still running in
        every consumer of this record"* — and its sibling had exactly that
        defect, one module away. The runcontext copy's test mirrored the
        omission and asserted agreement with it, so the two could never
        converge by failing.

        This is the **state machine's** question — may a phase transition out
        of here — and not the delivery question `functualize.types.is_failure`
        answers. The membership is the one `workflow.py` reasoned about, kept
        exactly: BLOCKED is a declared pause and `resumable` is the property
        that says so; SKIPPED is a phase a run can still move on from; RUNNING
        is the non-terminal case by definition; and UNKNOWN is deliberately
        left transitionable, because a status nobody could determine should not
        also be a state nobody can leave.
        """
        return self in {
            RunStatus.SUCCESS,
            RunStatus.FAILURE,
            RunStatus.CANCELLED,
            RunStatus.TIMEOUT,
            RunStatus.REFUSED,
            RunStatus.INVALID,
        }

    @property
    def ran(self) -> bool:
        """True when the job's body actually executed.

        SKIPPED is not a failure — a guard or an up-to-date fingerprint
        answered "no work to do", which is the point of declaring them. But it
        is not SUCCESS either: a caller that treats them alike cannot tell a
        build that ran from one that was already current, and `func why`
        exists precisely to answer that.
        """
        return self is RunStatus.SUCCESS


#: Every value `state` can take: every `RunStatus` a run can close with, plus
#: the one value a reader derives.
#:
#: **Derived from `RunStatus`, not written out.** The first version of this
#: line was a hand-written tuple and it was wrong — it guessed six values where
#: there are ten, omitting `cancelled`, `skipped`, `timeout` and `unknown`. A
#: surface enumerating it would have rejected four legal filters. That is
#: exactly the sixth-copy failure `contributor/reference/pitfalls.md` §6
#: describes, committed while writing a comment citing §6.
RUN_STATES: tuple[str, ...] = (
    *sorted(status.value.lower() for status in RunStatus),
    #: Not a `RunStatus`: no run ever *reports* being abandoned, because a run
    #: that could report it would not be abandoned. See `app/_run_view.py`.
    "abandoned",
)


class RunType(Enum):
    """Type of run context invocation."""

    JOB = "job"
    COMMAND = "command"
    RUN = "run"


class ConfigFileRole(Enum):
    """The role a discovered config file plays under the active environment.

    Config files are named ``config.<slot>.<ext>``. The ``base`` slot is
    always loaded; a slot matching the active environment is merged on top
    of it; any other slot belongs to a different environment and is not
    merged at all.
    """

    BASE = "base"
    """Always merged, regardless of the active environment."""

    OVERLAY = "overlay"
    """Slot matches the active environment — merged on top of BASE."""

    INERT = "inert"
    """Slot names a different environment — discovered, but never merged."""


class EnvironmentSource(Enum):
    """Where the active environment name came from.

    Delivery layers use this to distinguish "explicitly selected" from
    "fell back to the default", which are very different things to show a
    user staring at a config file that isn't taking effect.
    """

    FUNCTUALIZE_ENV = "FUNCTUALIZE_ENV"
    ENVIRONMENT = "ENVIRONMENT"
    ENV = "ENV"
    DEFAULT = "default"


class JobPhase(Enum):
    """Named phases within a job execution lifecycle."""

    DISCOVERY = "discovery"
    CONFIGURATION = "configuration"
    VALIDATION = "validation"
    EXECUTION = "execution"
    TEARDOWN = "teardown"


class KeyAvailability(Enum):
    """Whether a key provider can answer **without prompting a person**.

    Asked by :class:`~functualize.plugin.VaultKeyProbe`, which exists so
    diagnostic surfaces (``vault status``, ``vault inspect``) can report the
    key's state without ever raising an unlock dialog. The three values map
    exactly to the states those surfaces print: ``available`` / ``locked`` /
    ``unknown``.
    """

    UNLOCKED = "unlocked"
    """A read will not prompt — asking for the key is safe to do silently."""

    LOCKED = "locked"
    """A read may prompt or block — report it, do not attempt the read."""

    UNKNOWN = "unknown"
    """The backend cannot say (no probe support, no Secret Service, non-Linux)."""
