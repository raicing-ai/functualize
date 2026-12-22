"""The persistence vocabulary — capability, commands, outcomes, views, ports.

runtime-persistence-ports (waves 0–2). One module, read as a unit: ``_types/commands.py`` is
already taken by the shell's runtime command tree, and putting ``ClaimWorkflow``
beside ``CommandNode`` would collide two unrelated meanings of "command" in one
module name, so the whole persistence contract lives here.

Zero logic, values only. Every dataclass here is frozen and made of plain
values — a command is data a recorder hands to a store, not a call. The
``Protocol`` surfaces add method signatures and nothing that executes.

``RuntimeTransaction`` **accumulates**: a writer call appends a command and
issues nothing, and ``__exit__`` applies the whole batch as one unit on a
clean exit and discards it otherwise. That is acceptance criterion 1 and a
requirement, not an implementation choice: Cloudflare D1 has no interactive
transaction at all — the capability matrix measures the row ``no · real``
(``contributor/reference/substrate-capability-matrix.md``), no ``BEGIN``/
``COMMIT``, one ``batch`` request per atomic unit — so a port that streams
statements inside an open transaction is not implementable on the most
plausible remote backend. A command being a value is what makes the
accumulation possible at all.

The full port surface of ``contracts.md`` §1.5 is here: the writers and
readers at T4–T5, ``RuntimeStore`` and ``RuntimeTransaction`` at T6. Nothing
calls these ports yet — the production call paths arrive with T7–T14, so a
port existing is not yet a port being reachable.

This module lives in ``_types`` and therefore imports nothing internal, the
standard library only (import-linter contract "Types import nothing internal").
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    from pathlib import Path

    from functualize._types.gate_resolution import GateCandidate, GateDecision
    from functualize._types.protocols import StoreSubstrate

__all__ = [
    "StoreProfile",
    # Commands
    "ClaimWorkflow",
    "RenewLease",
    "ReleaseLease",
    "CompleteStep",
    "StartWalk",
    "RecordStep",
    "RecordBranch",
    "MoveScope",
    "EPILOGUE_STEP_KEY",
    "SuspendAtGate",
    "ResumeWorkflow",
    "ConsumeInput",
    "SupersedeRequest",
    "EffectIntent",
    "CancelWorkflow",
    "StateBatch",
    "StartAttempt",
    "FinishAttempt",
    # Outcomes
    "Claimed",
    "Conflict",
    "Resumed",
    "CancelResult",
    "Attempt",
    "InputRequest",
    # Views and queries
    "RunView",
    "WorkflowView",
    "StepView",
    "EventView",
    "RunTree",
    "RunQuery",
    "WorkflowQuery",
    "EffectView",
    # Ports — writers, then readers
    "RunWriter",
    "WorkflowWriter",
    "InputWriter",
    "EventWriter",
    "EffectWriter",
    "RunReader",
    "WorkflowReader",
    "InputReader",
    # The store and its transaction
    "RuntimeStore",
    "RuntimeTransaction",
    # The outbox, outside any transaction
    "EffectQueue",
    "OutboxStore",
    "EffectReceiver",
    # Selection
    "RuntimeStoreConfig",
    "PreparedStore",
    "RuntimeStoreFactory",
]


# ------------------------------------------------------------------
# Capability as data
# ------------------------------------------------------------------


@dataclass(frozen=True)
class StoreProfile:
    """What this store can actually promise. Checked at boot, never probed.

    The authority for every field's value across the eight measured backends is
    ``contributor/reference/substrate-capability-matrix.md``; nothing here is
    re-derived from vendor documentation. A feature declares what it needs and
    boot refuses rather than degrading — a silent downgrade is the failure mode
    this type exists to make impossible.
    """

    name: str
    #: Can two aggregates commit in one transaction that rolls back together?
    cross_aggregate_atomicity: bool
    #: "none" — writes are not fenced at all; "process-local" — fenced only
    #: within the object that holds the generation; "cross-process" — a stale
    #: writer cannot commit from any process. The three values are the probe's
    #: own (``tests/substrate_probe/harness.py`` keeps the same tuple); keep
    #: them identical so a probe reading and a shipped declaration are
    #: comparable without translation.
    fencing: Literal["none", "process-local", "cross-process"]
    #: Can two OS processes use this store at once without corrupting it?
    multi_process: bool
    #: Can two different machines?
    multi_machine: bool
    #: Does a committed state change and the record that it happened land
    #: together, surviving a crash between them?
    durable_outbox: bool
    #: Is there a schema version the store enforces on boot?
    versioned_migrations: bool
    #: Can a transaction hold statements open across a Python decision?
    #: Cloudflare D1 cannot: no BEGIN/COMMIT, one ``batch`` per atomic unit.
    interactive_transaction: bool
    #: Does every operation cross a network? Decides whether the engine may
    #: read-modify-write in a loop or must buffer and flush once.
    remote: bool
    #: Largest single document the backend accepts, as measured. ``None``
    #: means "nothing refused what was attempted" — the matrix's *unbounded*
    #: footnote — and is **not** a claim that no limit exists.
    max_document_bytes: int | None
    #: Does this store work with no network at all? The offline binary is the
    #: reason the binary exists (ADR-015), and today nothing states this.
    offline_capable: bool
    #: Free text for an operator: where the data is, what it costs.
    description: str = ""


# ------------------------------------------------------------------
# Commands — what a recorder hands a store. Values, never calls.
#
# Every command that mutates a scope already held carries the held
# ``generation``, so fencing is enforced in the store's predicate rather than
# remembered by a caller. ``ClaimWorkflow`` and ``ResumeWorkflow`` carry none
# because they *acquire* the generation — there is nothing to hold yet — and
# ``StartAttempt`` / ``FinishAttempt`` carry none because a run is a different
# aggregate from the scope lease, so there is no scope generation to fence it
# against.
# ------------------------------------------------------------------


@dataclass(frozen=True)
class ClaimWorkflow:
    """Take a workflow scope, fencing every later write this walk makes.

    A single-command transaction that commits on the spot, which is why
    ``claim`` is the one writer allowed to return something read back.
    """

    scope_id: str
    owner: str
    now: datetime
    lease_seconds: float
    #: Only for an explicit reclaim, where a human has decided the holder
    #: is gone.
    force: bool = False


@dataclass(frozen=True)
class RenewLease:
    """Extend the held lease without advancing its generation."""

    scope_id: str
    generation: int
    owner: str
    now: datetime
    lease_seconds: float


@dataclass(frozen=True)
class ReleaseLease:
    """Expire the held lease while preserving its generation."""

    scope_id: str
    generation: int
    now: datetime


@dataclass(frozen=True)
class CompleteStep:
    """One step's outcome, and the scope's advance to its next position.

    Mid-walk the scope stays ``running``; reaching END makes it ``completed``
    and a terminal failure makes it ``failed``. Which of those this is, is the
    engine's decision (ADR-025: the engine owns transition meaning, stores own
    durability) — the command carries the resulting scope status as a value so
    the store never has to contain the word "resume" in a conditional.
    """

    scope_id: str
    generation: int
    step_key: str
    now: datetime
    #: A loop revisits a step key; iteration distinguishes the visits and is
    #: 0 for the first pass (``_engine/loop_state`` counts from zero).
    iteration: int = 0
    #: One of the step markers — ``success``, ``failed``, ``timed_out``,
    #: ``cancelled`` — as the walk observed it.
    status: str = "success"
    #: The step's return value, opaque to the store.
    result: Any = None
    #: A branch choice made inside the step, recorded immutably when present:
    #: both fields are set together or neither is.
    decision_key: str | None = None
    chosen_target: str | None = None
    #: The scope's next position; ``None`` when the walk has no next node.
    position: str | None = None
    #: The scope's status after this step — ``running`` mid-walk,
    #: ``completed`` or ``failed`` when terminal.
    scope_status: str = "running"
    #: The classified return value, as `classify_return_value` saw it. These
    #: exist only in the legacy document today; carrying them on the command
    #: is what lets every store record the same step metadata.
    reusable: bool = False
    result_kind: str | None = None
    result_type: str | None = None
    #: The step's declared inputs, recorded as it saw them.
    inputs: Mapping[str, Any] | None = None
    #: Whether the step was declared to affect the outside world, recorded on
    #: the step rather than looked up from a possibly-changed declaration.
    effecting: bool = False
    #: Which attempt this was — an effecting step's attempts are numbered from 1.
    attempt: int = 0
    #: When this attempt began — the recovery question names it.
    started_at: datetime | None = None


@dataclass(frozen=True)
class StartWalk:
    """Ensure the scope exists, stamp it ``running``, and settle its position.

    The walk's entry write: the first entry creates the scope at the graph's
    entry node, and a resume keeps the persisted position it finds (replay
    resumes there rather than re-entering at the entry).
    """

    scope_id: str
    generation: int
    workflow: str
    #: Used only when the scope has no position yet.
    entry: str | None
    #: Recorded when the scope has none; never overwritten here.
    graph_digest: str
    now: datetime


@dataclass(frozen=True)
class RecordStep:
    """A step record that moves neither position nor status.

    The step records that are not a node completing in the frontier's sense:
    a step timed out on takeover, a failure routed to its fallback, and the
    epilogue — the workflow body's return value under `EPILOGUE_STEP_KEY`.
    """

    scope_id: str
    generation: int
    step_key: str
    now: datetime
    #: When the step finished, or ``None`` for one that never did — a step
    #: timed out on takeover is recorded by the runner that took it over, not
    #: by the one that overran. Required, so no caller drops it by omission.
    completed_at: datetime | None
    iteration: int = 0
    status: str = "success"
    result: Any = None
    reusable: bool = False
    result_kind: str | None = None
    result_type: str | None = None
    inputs: Mapping[str, Any] | None = None
    effecting: bool = False
    #: Which attempt this was — an effecting step's attempts are numbered from 1.
    attempt: int = 0
    #: When this attempt began — the recovery question names it.
    started_at: datetime | None = None


@dataclass(frozen=True)
class RecordBranch:
    """An immutable decision: a conditional choice, a failure route, a marker.

    Recording the same ``(scope, decision_key)`` with the **same** target
    again is a no-op (a replay); a **different** target raises, because the
    branch a resumed walk reads is the one it originally took.
    """

    scope_id: str
    generation: int
    decision_key: str
    chosen_target: str
    now: datetime


@dataclass(frozen=True)
class MoveScope:
    """A status-and-position move with no step record.

    The moves that are not a step completing: a nested gate blocking the
    scope, and END reached by a path that records no step of its own.
    """

    scope_id: str
    generation: int
    #: Checked against the SCOPE machine on commit.
    status: str
    position: str | None
    now: datetime


@dataclass(frozen=True)
class SuspendAtGate:
    """Open a gate request and record the scope's resulting status.

    A gate that waits moves the scope to ``blocked``. A ladder that answers
    inline leaves it ``running``; both paths create the request through the
    same transaction and the same lifecycle-checked scope writer.

    ``request_id`` is the request's own identity, minted by the recorder
    before this command is buffered — see :class:`InputWriter` for why the id
    is the caller's and never the store's. ``model`` and ``tools`` are what an
    answering agent needs to learn the question without importing the
    declaring module: the model's class name and the gate's bound tool specs.
    """

    scope_id: str
    generation: int
    gate_name: str
    request_id: str
    #: The node the scope stopped at.
    position: str
    now: datetime
    #: The input schema the gate asks with, opaque to the store.
    schema: Any = None
    #: The prompt presented to whoever answers, opaque to the store.
    prompt: Any = None
    #: The gate model's class name, for surfaces that answer without the module.
    model: str = ""
    #: The gate's bound tool specs — names, never values.
    tools: tuple[Mapping[str, Any], ...] = ()
    scope_status: str = "blocked"
    #: The run executing when the gate opened — the causal run of every
    #: answer to this request. ``None`` when no run was recorded.
    run_id: str | None = None
    #: A consumed request this one replaces — one answer must not settle a later doubt.
    supersedes: str | None = None


@dataclass(frozen=True)
class ConsumeInput:
    """Mark a request's accepted answer as used by the walk.

    Consumption has **one writer**: the walk that feeds the payload to the
    gate's consumer. A deposit records that an answer exists; this command
    records that the workflow moved on it — two different facts, which is why
    accepting a candidate does not consume it and why a surface answering a
    gate never issues this.

    Idempotent by rule: consuming a request that is already consumed is a
    no-op, so a replayed resume cannot fail for having done its work twice.
    """

    scope_id: str
    generation: int
    request_id: str
    now: datetime


@dataclass(frozen=True)
class SupersedeRequest:
    """Withdraw an accepted answer and reopen its gate under a new request.

    Reopen through the port. The accepted request moves to ``cancelled``
    (member decision D-4: ``accepted → cancelled`` is legal exactly here) and
    keeps every candidate it recorded; a new ``open`` request at the same
    generation takes the gate. Refused unless ``request_id`` is the gate's
    accepted, unconsumed request — an answer the walk has already used
    cannot be withdrawn underneath it.

    ``new_request_id`` is the recorder's, for the reason every id here is
    (see :class:`InputWriter`).
    """

    scope_id: str
    gate_name: str
    request_id: str
    new_request_id: str
    now: datetime


@dataclass(frozen=True)
class EffectIntent:
    """An effect to deliver once the transition it belongs to has committed.

    What a recorder hands :meth:`EffectWriter.append`, as a value, so the
    decision to publish is made beside the transition and the store only
    records it. ``idempotency_key`` is required here, unlike on the port: an
    intent this framework records is always one a receiver must be able to
    deduplicate, because delivery is at-least-once.
    """

    namespace: str
    topic: str
    payload: Any
    idempotency_key: str


@dataclass(frozen=True)
class ResumeWorkflow:
    """Consume an accepted input request and reclaim the scope it paused.

    Resume is a claim at a **new** generation, one transaction — today the
    deposit and the claim are two locked writes in different call frames, and
    the window between them is why this command exists. Acquisition-shaped
    like ``ClaimWorkflow``: no held generation, because it takes one.
    """

    scope_id: str
    owner: str
    gate_name: str
    now: datetime
    lease_seconds: float
    force: bool = False


@dataclass(frozen=True)
class CancelWorkflow:
    """Move a non-terminal scope to ``cancelled``.

    The state machine's guard is "holds the current generation **or**
    explicit force" — the command carries both, so an unfenced cancel (the
    defect ``app/_workflow_control.py``'s bare ``except`` hides today) has no
    shape to arrive in. A terminal scope is refused on commit; it is never
    mutated.
    """

    scope_id: str
    generation: int
    now: datetime
    force: bool = False
    reason: str = ""


@dataclass(frozen=True)
class StateBatch:
    """Upsert and delete one scope's state keys under the fence.

    Every write carries the held generation in the store's predicate, which is
    what makes a stale writer's update match zero rows structurally rather
    than by a caller remembering to check. Arguments are hashes only, never
    values — argument content is a redaction and retention decision that
    belongs to someone else.

    ``upserts`` is shallow-frozen: ``frozen=True`` pins the attribute
    binding, not the mapping's contents, and from T6 a transaction buffers
    this command until ``__exit__`` — a caller that mutated the mapping
    after handing it over would change what commits. The discipline is
    stated rather than enforced, because a zero-logic vocabulary type cannot
    deep-freeze a mapping without growing a constructor, and it binds two
    parties: a recorder hands over a mapping it will not touch again, and a
    transaction that cannot rely on that copies on append.
    """

    scope_id: str
    generation: int
    now: datetime
    upserts: Mapping[str, Any]
    deletes: Sequence[str] = ()


@dataclass(frozen=True)
class StartAttempt:
    """Open a run and its first attempt as one transition.

    ``start_attempt`` and not ``start_run``: an attempt is one execution of a
    job body, a run is the logical unit the user asked for, and a retry
    inserts the next attempt rather than overwriting — which is what makes
    "how many times did this fail before it worked" answerable. The store
    mints the run and attempt identity when ``run_id`` is absent. The engine
    supplies its run-log identity when it also records the relational run.
    This port does not hand the identity back: every writer but ``claim``
    returns ``None`` (``contracts.md`` §1.3).
    """

    job: str
    surface: str
    now: datetime
    scope_id: str | None = None
    parent_run_id: str | None = None
    invoke_depth: int = 0
    #: A hash of the arguments, never the arguments.
    args_hash: str | None = None
    run_tags: Mapping[str, str] = field(default_factory=dict)
    run_id: str | None = None


@dataclass(frozen=True)
class FinishAttempt:
    """Record how one attempt ended, and the run's outcome when terminal.

    The attempt's own outcome is final here; the run's status is derived from
    its last attempt plus its cancellation flag, and the store settles both in
    the one commit. Rendering and EventBus notification run outside the
    transaction.
    """

    run_id: str
    attempt_no: int
    status: str
    now: datetime
    failure_code: str | None = None
    #: Structured failure detail, opaque to the store.
    failure_detail: Any = None


#: The workflow body's return value is a step record under this key — the
#: epilogue. It replaces the scope record's dedicated epilogue slot, so the
#: body's outcome is a step like any other and survives on stores that have
#: no scope document at all.
EPILOGUE_STEP_KEY: Final = "__epilogue__"


# ------------------------------------------------------------------
# Outcomes — values a caller branches on. Losing a claim is an
# expected outcome of a concurrent system, not an error (ADR-025's
# vocabulary; the exception form it replaces is `LeaseHeldError`).
# ------------------------------------------------------------------


@dataclass(frozen=True)
class Claimed:
    """The claim succeeded: this walk now holds the generation."""

    scope_id: str
    generation: int
    expires_at: datetime


@dataclass(frozen=True)
class Conflict:
    """The claim was refused: someone else holds the scope.

    A value, never an exception. Names the holder and the held generation —
    the reader's question on hitting it is always *who, and how stale am I*.
    """

    scope_id: str
    held_by: str
    held_generation: int


@dataclass(frozen=True)
class Resumed:
    """The resume succeeded: the request was consumed and a new generation
    taken, so writes from the suspended walk are now fenced out."""

    scope_id: str
    generation: int
    expires_at: datetime


@dataclass(frozen=True)
class CancelResult:
    """The cancel succeeded: the scope is terminal as of ``terminal_at``."""

    scope_id: str
    generation: int
    terminal_at: datetime


@dataclass(frozen=True)
class Attempt:
    """One execution of a job body, identified inside its run.

    Vocabulary only in this wave — nothing renders it yet, and what a failed
    twice-then-succeeded run shows a user is D-6's to decide. A retry never
    mutates a terminal attempt; it inserts the next one, same ``run_id``.
    """

    run_id: str
    attempt_no: int
    status: str
    started_at: datetime
    ended_at: datetime | None = None
    failure_code: str | None = None
    failure_detail: Any = None


@dataclass(frozen=True)
class InputRequest:
    """A gate's question, and where its answer stands.

    One OPEN request per scope, gate and generation. Consumption is a write
    (``consumed``, not a silent read): a replayed read is idempotent, but the
    moment an agent rather than a human can deposit a second candidate, "was
    this answer used?" stops being benign to leave unrecorded.

    ``request_id`` is the request's identity, stable across resumes and
    carries-able by a notification that points at it. A scope-and-gate pair
    that is reopened does **not** reuse the id: the superseded request keeps
    its own, and the new request mints a new one.

    The causal identity of an answer is its request's: ``run_id`` (the run
    executing when the gate opened, ``None`` when none was recorded),
    ``scope_id`` (the workflow), ``position`` (the step — the gate's node)
    and ``generation`` (the walk attempt; every resume claims a new one).
    """

    request_id: str
    scope_id: str
    gate_name: str
    generation: int
    #: ``open``, ``accepted``, ``consumed``, ``cancelled`` or ``expired``.
    status: str
    created_at: datetime
    schema: Any = None
    prompt: Any = None
    resolved_at: datetime | None = None
    run_id: str | None = None
    position: str | None = None


# ------------------------------------------------------------------
# Views and queries — the read side. Readers are named for questions,
# not get/list/find; these are the values they answer with.
# ------------------------------------------------------------------


@dataclass(frozen=True)
class RunView:
    """A run as history sees it: identity, placement and outcome.

    Derived display states (``stalled``, ``abandoned`` and friends) are
    functions of the lease clock and are never stored or carried here.
    """

    run_id: str
    job: str
    surface: str
    status: str
    started_at: datetime
    scope_id: str | None = None
    parent_run_id: str | None = None
    invoke_depth: int = 0
    args_hash: str | None = None
    ended_at: datetime | None = None
    run_tags: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkflowView:
    """A workflow scope as a reader finds it, lease included.

    ``generation`` is ``None`` when the scope has never been claimed. The
    stored status is one of the state machine's four; everything a user
    sees beyond them is derived at render time.
    """

    scope_id: str
    workflow: str
    status: str
    position: str | None = None
    generation: int | None = None
    owner: str | None = None
    expires_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    terminal_at: datetime | None = None
    #: The graph this scope's walk was started against, written once on first
    #: entry. ``None`` when nothing recorded one.
    graph_digest: str | None = None


@dataclass(frozen=True)
class StepView:
    """One step record as a reader finds it.

    Carries the classified-return metadata the walk records on the step, so
    a resumed process can answer "was this reusable, and as what" without the
    declaration that produced it — which may have changed since it ran.
    """

    scope_id: str
    step_key: str
    iteration: int
    status: str
    result: Any = None
    reusable: bool = False
    result_kind: str | None = None
    result_type: str | None = None
    inputs: Mapping[str, Any] | None = None
    effecting: bool = False
    #: Which attempt the record belongs to, as the walk wrote it.
    attempt: int = 0
    #: When that attempt began, as the walk wrote it.
    started_at: datetime | None = None
    completed_at: datetime | None = None


@dataclass(frozen=True)
class EventView:
    """One append-only event, at its sequence number.

    Events answer "what happened after point N" — the sequence is the
    contract, and no event is ever rewritten.
    """

    seq: int
    type: str
    occurred_at: datetime
    payload: Any = None
    #: The run whose step produced this event, when one did.
    run_id: str | None = None


@dataclass(frozen=True)
class EffectView:
    """One outbox row, as a dispatcher and a receiver see it.

    ``status`` is ``pending``, ``claimed`` or ``published``
    (``_types/lifecycle.OUTBOX``). ``attempts`` counts claims, so a receiver
    handed ``attempts > 1`` knows it may have seen this effect before —
    which it must assume anyway: delivery is at-least-once, and
    ``idempotency_key`` is what a receiver deduplicates on.
    ``claim_token`` identifies the claim this view was handed under; an
    acknowledgement carrying a stale token changes nothing.
    """

    effect_id: str
    topic: str
    aggregate_type: str
    aggregate_id: str
    payload: Any
    idempotency_key: str | None
    status: str
    attempts: int
    available_at: datetime
    claimed_at: datetime | None = None
    published_at: datetime | None = None
    last_error: str | None = None
    claim_token: str | None = None


@dataclass(frozen=True)
class RunTree:
    """A run and everything it invoked, nested as it was invoked."""

    run: RunView
    children: tuple[RunTree, ...] = ()


@dataclass(frozen=True)
class RunQuery:
    """Filters for "what ran recently". ``None`` means "do not filter".

    Every tag must match for a run to be included.
    """

    job: str | None = None
    status: str | None = None
    scope_id: str | None = None
    parent_run_id: str | None = None
    limit: int | None = None
    tags: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class WorkflowQuery:
    """Filters for "what can I resume". ``None`` means "do not filter"."""

    workflow: str | None = None
    status: str | None = None
    limit: int | None = None


# ------------------------------------------------------------------
# The writer ports — what a transaction hands commands to.
#
# A writer takes a command value and returns ``None``: at the moment a
# buffered writer is called nothing has been written yet, so there is nothing
# to read back (``contracts.md`` §1.3). ``WorkflowWriter.claim`` is the one
# exception, specified as a single-command transaction that commits on the
# spot — losing a claim is an expected outcome of a concurrent system, so it
# answers with a value instead of raising.
# ------------------------------------------------------------------


@runtime_checkable
class RunWriter(Protocol):
    """The runs-and-attempts aggregate, written.

    Two commands, both issued by a recorder (``_engine/recording/``, T9): a run
    is opened once and attempts are appended to it, never mutated in place.
    """

    def start_attempt(self, cmd: StartAttempt) -> None: ...

    def finish_attempt(self, cmd: FinishAttempt) -> None: ...


@runtime_checkable
class WorkflowWriter(Protocol):
    """The workflow scope aggregate, written.

    ``claim`` is the only method in the whole writer contract that answers with
    something read back; everything else returns ``None``.
    """

    def claim(self, cmd: ClaimWorkflow) -> Claimed | Conflict: ...

    def renew(self, cmd: RenewLease) -> None: ...

    def release(self, cmd: ReleaseLease) -> None: ...

    def start(self, cmd: StartWalk) -> None: ...

    def complete_step(self, cmd: CompleteStep) -> None: ...

    def record_step(self, cmd: RecordStep) -> None: ...

    def record_branch(self, cmd: RecordBranch) -> None: ...

    def move(self, cmd: MoveScope) -> None: ...

    def suspend(self, cmd: SuspendAtGate) -> None: ...

    def resume(self, cmd: ResumeWorkflow) -> None: ...

    def cancel(self, cmd: CancelWorkflow) -> None: ...

    def write_state(self, cmd: StateBatch) -> None: ...


@runtime_checkable
class InputWriter(Protocol):
    """The inputs aggregate, appended to.

    Append-only in fact, not only in shape: a second candidate never overwrites
    the first (``contributor/reference/runtime-persistence-data-model.md`` §2.4
    — today's overwrite is the defect it
    names). The request row itself is opened by ``SuspendAtGate``; accepting a
    candidate is this port's job and consuming it is :meth:`consume`'s.

    **Store rules, which every backend binds:**

    - Appending to a request that is not ``open`` raises
      ``InputRequestNotOpenError`` and applies **nothing** from the unit — an
      answered or consumed request is never rewritten, and a refusal that
      half-applied would be.
    - An ``accepted`` candidate moves the request to ``accepted``. Consuming
      it is a separate, later write.
    - Consuming a request that is already ``consumed`` is a no-op, so a
      replayed resume is idempotent.

    **The ids are minted by the recorder, not the store.** This port
    accumulates: a writer call buffers a command and issues nothing until the
    unit commits, so a store-minted id could not be referenced by a later
    command in the same batch — nothing has been written yet to mint it in.
    The recorder mints both the request id (when the gate opens) and the
    candidate id (at submission) before anything is buffered, which is what
    lets one unit open a request, record its candidates and consume the
    accepted one by name.
    """

    def append(self, candidate: GateCandidate) -> None: ...

    def consume(self, cmd: ConsumeInput) -> None: ...

    def decide(self, decision: GateDecision) -> None:
        """Record why a request was accepted, beside the accepted candidate.

        Issued in the unit that appends the accepted candidate. One decision
        per request; a second is refused, because a decision is a fact about
        one moment and a later one would be a different request (reopen).
        """

    def supersede(self, cmd: SupersedeRequest) -> None:
        """Withdraw the gate's accepted answer and open a new request."""


@runtime_checkable
class EventWriter(Protocol):
    """The append-only event streams, appended to.

    Scope events and run events share this shape, which is why ``run_id`` is
    optional: it names the run whose step produced the event when one did. The
    store assigns ``seq`` and nothing rewrites a row, which is what makes "what
    happened after point N" answerable. A scope event may name its scope and
    held generation directly, without another write in the transaction. A
    generation of 0 is unfenced. When the scope is omitted, it is inferred
    from the transaction's single scope write. Naming both ``run_id`` and
    ``scope_id`` raises ``ValueError``.
    """

    def append(
        self,
        type: str,
        payload: Any = None,
        run_id: str | None = None,
        *,
        scope_id: str | None = None,
        generation: int = 0,
    ) -> None: ...


@runtime_checkable
class EffectWriter(Protocol):
    """The outbox, appended to — an intent to reach the outside world.

    Recording the intent is all that happens inside the transaction: claiming a
    row, calling the provider and acknowledging the result run outside it
    (``contributor/reference/runtime-persistence-data-model.md`` §4), which is
    the difference between an outbox and a
    retry loop. ``idempotency_key`` is optional because the column is unique
    only *where present*.
    """

    def append(
        self,
        namespace: str,
        topic: str,
        payload: Any = None,
        idempotency_key: str | None = None,
    ) -> None: ...


# ------------------------------------------------------------------
# The reader ports — questions, never get/list/find.
#
# A caller asks a question and a backend answers it however it can: an index, a
# document read, a network round trip. Naming them for questions is what keeps
# a caller from discovering *how* it was answered with ``hasattr``, which is how
# a port degrades back into a capability probe.
# ------------------------------------------------------------------


@runtime_checkable
class RunReader(Protocol):
    """Questions about runs and their attempts."""

    def run(self, run_id: str) -> RunView | None: ...

    def recent(self, query: RunQuery) -> Sequence[RunView]: ...

    def tree(self, root_run_id: str) -> RunTree: ...


@runtime_checkable
class WorkflowReader(Protocol):
    """Questions about scopes: what can I resume, and what happened since."""

    def workflow(self, scope_id: str) -> WorkflowView | None: ...

    def resumable(self, query: WorkflowQuery) -> Sequence[WorkflowView]: ...

    def events_after(self, scope_id: str, seq: int) -> Sequence[EventView]: ...

    def step(
        self, scope_id: str, step_key: str, iteration: int = 0
    ) -> StepView | None: ...

    def steps(self, scope_id: str) -> Sequence[StepView]: ...

    def branch(self, scope_id: str, decision_key: str) -> str | None: ...

    def branches(self, scope_id: str) -> Mapping[str, str]:
        """Every decision record of one scope, in one read.

        Raw: ``{decision_key: chosen_target}`` exactly as ``RecordBranch``
        wrote them, bookkeeping keys included — sorting records into kinds is
        the engine's, never a store's. Iterates in recording order. An unknown
        scope, or one with no records, is an empty mapping, never an error.
        """
        ...

    def state(self, scope_id: str) -> Mapping[str, Any]: ...


@runtime_checkable
class InputReader(Protocol):
    """Questions about gates waiting on an answer.

    ``open_for`` is the blocked walk asking about its own gate; ``awaiting`` is
    the workspace-wide question a human-facing surface asks ("what is waiting on
    me"). One OPEN request per scope, gate and generation is the invariant both
    read against.

    :meth:`request` and :meth:`candidates_for` are the resolution read: a
    notification or surface that holds a request id — which is the point of
    the id — asks for the request and its candidates without knowing the
    scope and gate it was opened for. The candidates come back with their
    recorded evaluations and are **never re-validated**: the outcome is a
    fact about submission time, and re-evaluating on read would make the
    record drift with the model classes instead of preserving what happened.
    """

    def open_for(self, scope_id: str) -> InputRequest | None: ...

    def awaiting(self) -> Sequence[InputRequest]: ...

    def request(self, request_id: str) -> InputRequest | None: ...

    def candidates_for(self, request_id: str) -> Sequence[GateCandidate]: ...

    def decision(self, request_id: str) -> GateDecision | None:
        """The recorded decision on this request, ``None`` while undecided."""

    def for_gate(self, scope_id: str, gate_name: str) -> InputRequest | None:
        """The newest request on this scope's gate, whatever its status."""

    # TRANSITIONAL(durable-interaction): removed when durable-interaction retires the legacy deposit
    # path — ruling R-1 (the feature's contracts, §1.4).
    def deposited_answer(self, scope_id: str, gate_name: str) -> Any | None:
        """The answer this store holds on the gate that no candidate records.

        Only a store with a legacy deposit path can hold one: a gate record
        written before requests existed, or by the legacy deposit helper,
        keeps its answer as a bare payload. Read-only, never re-validated,
        fed to replay as it was.
        """


# ------------------------------------------------------------------
# The store and its buffering transaction.
#
# One selected store, constructed once by ``_app`` after config resolves
# (ADR-027). Selection refuses rather than degrades when a required
# capability is absent — the check reads ``profile`` and raises
# ``RuntimeStoreCapabilityError`` (T13's error, not yet this module's).
# ------------------------------------------------------------------


@runtime_checkable
class RuntimeStore(Protocol):
    """One selected store. Constructed once, by ``_app``, after config resolves.

    Reads are question-shaped and always available; everything written goes
    through :meth:`transaction`, so a read never needs a unit to be open.
    ``close()`` is the lifecycle the port never had: ``SQLiteSubstrate``
    caches one connection per thread in ``threading.local()`` and nothing
    closes them, which had no answer at all while storage was discovered
    lazily inside the engine.
    """

    profile: StoreProfile

    runs: RunReader
    workflows: WorkflowReader
    inputs: InputReader

    def transaction(self) -> AbstractContextManager[RuntimeTransaction]: ...

    def close(self) -> None: ...


@runtime_checkable
class RuntimeTransaction(Protocol):
    """Everything written inside one short transition.

    A transaction NEVER wraps a job body, a prompt, an agent call or any
    network effect — user code may block or run for hours, and holding a
    unit open across it holds locks and connections for that long. A
    transaction surrounds a *transition*, and nothing else.

    **Writers accumulate; ``__exit__`` commits once.** Calling a writer
    appends a command to this transaction and issues no statement; the whole
    batch is applied as one unit when the block exits cleanly and discarded
    otherwise. Forced by the backend, not chosen for style: Cloudflare D1
    has no interactive transaction, so a streaming port is unimplementable
    there (the module docstring carries the measured citation). Locally the
    same batch is one ``BEGIN``/``COMMIT``; on D1 it is one ``batch``
    request; on a store declaring ``cross_aggregate_atomicity=False`` it is
    a documented refusal raised on commit with nothing applied — applied in
    parts would be defect B3 under a new name.
    """

    runs: RunWriter
    workflows: WorkflowWriter
    inputs: InputWriter
    events: EventWriter
    effects: EffectWriter


# ------------------------------------------------------------------
# The outbox, read and acknowledged outside any transaction.
#
# A transition records an intent (``EffectWriter``, inside its unit); the
# dispatcher claims due intents, hands each to a receiver, and acknowledges
# it — three short writes of their own, none of them around the receiver
# call (``contributor/reference/runtime-persistence-data-model.md`` §4).
# Delivery is AT-LEAST-ONCE with consumer dedup: a dispatcher that dies
# between the receiver and the acknowledgement leaves a claim that expires
# and is delivered again.
# ------------------------------------------------------------------


@runtime_checkable
class EffectQueue(Protocol):
    """The outbox's claim-and-acknowledge side."""

    def claim(
        self,
        topics: Sequence[str],
        *,
        now: datetime,
        lease_seconds: float,
        limit: int,
    ) -> Sequence[EffectView]:
        """Atomically take up to ``limit`` due intents for ``topics``.

        Due means ``pending`` with ``available_at <= now``, or ``claimed``
        under a lease that has expired. Each returned view carries a fresh
        ``claim_token`` and its incremented ``attempts``.
        """
        ...

    def published(self, effect: EffectView, *, now: datetime) -> None:
        """Acknowledge delivery; a stale ``claim_token`` changes nothing."""

    def failed(self, effect: EffectView, *, error: str, retry_at: datetime) -> None:
        """Return the intent to ``pending`` with its error and next try."""

    def effect(self, effect_id: str) -> EffectView | None:
        """One outbox row by id, whatever its status."""


@runtime_checkable
class OutboxStore(RuntimeStore, Protocol):
    """A runtime store with an outbox — every store whose profile declares
    ``durable_outbox=True``, and only those. Boot refuses a store whose
    profile and type disagree, so the capability has one meaning."""

    effects: EffectQueue


@runtime_checkable
class EffectReceiver(Protocol):
    """What consumes one outbox topic.

    ``receive`` may be called more than once for the same intent — after a
    crash, or after it raised — so it deduplicates on
    ``effect.idempotency_key`` before acting. Raising reschedules the intent;
    returning acknowledges it.
    """

    topic: str

    def receive(self, effect: EffectView) -> None: ...


# ------------------------------------------------------------------
# Selection — how boot step 6.5 obtains the one store.
#
# A backend registers a factory under a URL scheme
# (``PluginHost.register_runtime_store_factory``); boot resolves
# ``runtime_store.url``, looks the scheme up and calls ``prepare`` uncaught.
# Boot registers the built-in ``documents`` factory itself, so every store,
# the default included, arrives by the same door. No logic lives here.
# ------------------------------------------------------------------


@dataclass(frozen=True)
class RuntimeStoreConfig:
    """What boot resolved for the store: the URL and where the project lives."""

    #: The configured URL; ``"documents:"`` when nothing is configured.
    url: str
    #: The part before ``":"`` — the registry key.
    scheme: str
    #: ``app.fresh_root``, so a relative path cannot follow a later chdir.
    project_root: Path
    #: The setting a refusal names, so its reader knows what to change.
    config_key: str = "runtime_store.url"


@dataclass(frozen=True)
class PreparedStore:
    """What a factory hands boot: the store, and the substrate for derived data."""

    store: RuntimeStore
    #: Where ``fresh`` and ``shell-history`` live when this store is selected;
    #: ``None`` means the project's default substrate. Lets one SQLite file
    #: carry both.
    substrate: StoreSubstrate | None


@runtime_checkable
class RuntimeStoreFactory(Protocol):
    """A backend boot can select by URL scheme.

    ``profile`` is declared before :meth:`prepare` runs, so a refusal on a
    missing capability needs no I/O.
    """

    scheme: str
    profile: StoreProfile

    def prepare(self, config: RuntimeStoreConfig) -> PreparedStore:
        """Open, migrate, health-check. Raise to abort boot; never degrade."""
        ...

    def unselected_data(self, project_root: Path) -> str | None:
        """A sentence naming runtime data this backend holds, or ``None``.

        Asked only when nothing is configured: a backend that holds data the
        default store would not see refuses boot rather than strand it.
        """
        ...
