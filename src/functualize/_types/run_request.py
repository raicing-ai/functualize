"""The request a run is made from.

One object, built at the door, frozen before it travels. Every entry surface
constructs one; :meth:`functualize._engine.executor.JobExecutionEngine.run`
consumes one. Nothing else is a legal way to ask for a job to be executed.

Stdlib-only by contract: this module sits at the bottom of the layer graph
(``_types``) and must remain importable before any part of the framework has
booted. The import-linter contracts in ``pyproject.toml`` enforce it; the test
in ``tests/types/test_run_request.py`` enforces it a second way, by reading the
source, so a violation fails even when the linter is not run.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from dataclasses import replace as _dc_replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, Protocol, get_args


class InputCollectorPort(Protocol):
    """A run-owned input endpoint; concrete prompts live outside this layer."""

    def collect(self, request: Any) -> Any: ...


class RunControlPort(Protocol):
    """How a host stops the run it started; the engine only obeys it."""

    run_id: str | None
    saved: str | None

    @property
    def reason(self) -> Literal["cancelled", "not_answered"] | None: ...

    @property
    def unanswered(self) -> bool: ...

    def call(self, function: Callable[..., Any], kwargs: Mapping[str, Any]) -> Any: ...

    def checkpoint(self) -> None: ...


class RunTreePort(Protocol):
    """What a forced stop reaches: a run and every run it started."""

    def may_save(self) -> bool: ...

    def wait_if_frozen(self) -> None: ...

    def start(self, begin: Callable[[], Any], label: str) -> Any: ...


RunSurface = Literal[
    "func.job",
    "func.group",
    "func.single-file",
    "app.cli",
    "app.execute",
    "func.builtin",
    "tui.inline",
    "tui.shell",
    "mcp.tool",
    "mcp.run-job",
    "mcp.async",
    "http",
    "lambda",
    "invoke",
    "invoke.parallel",
    "app.parallel",
    "event.job-submit",
    "engine.step",
    "engine.dependency",
]

RUN_SURFACES: Final[frozenset[str]] = frozenset(get_args(RunSurface))

PromptAuthority = Literal["terminal", "headless", "inherit"]
"""Who decides whether a run at this door may collect from a terminal.

``terminal``: a root door a person may be sitting at. ``headless``: a root door
whose caller is out of process, so an incidental server TTY grants nothing.
``inherit``: a nested door, whose authority is its parent run's, carried on the
request.
"""

"""Every legal value of :attr:`RunRequest.surface`.

Derived from the ``Literal`` rather than repeated, so the two cannot drift.
"""


@dataclass(frozen=True, slots=True)
class SurfacePolicy:
    """What the engine needs to know about a door, other than its name.

    Two questions, one per field, and both were **string comparisons scattered
    in the kernel**: ``request.surface not in CONSOLE_SURFACES`` and
    ``request.surface == "app.parallel"``. Conditional-on-type-code, two files
    apart, and the first of them answered *silently* — a door added to
    `RunSurface` and forgotten here simply stopped resolving stdin, with the
    parameter's default winning and nothing said.

    A policy object keyed by every surface makes the omission loud instead:
    :data:`SURFACE_POLICY` is total, the lookup is a plain subscript, and a door
    nobody classified raises `KeyError` at its first run rather than quietly
    behaving like the majority.
    """

    owns_stdin: bool
    """Whether this door's caller owns the process's stdin.

    ``Stdin``-marked parameters are resolved by ``engine.run()``
    (run-request/T11), which every surface reaches — so the engine has to know
    which callers actually have a pipe. Only a console invocation does. An HTTP
    or Lambda request that omits a ``Stdin`` parameter must get the parameter's
    default, not a read of the server process's stdin, which is typically
    ``/dev/null`` (non-tty, so the ``isatty`` guard does not save it) and would
    silently substitute an empty string. The TUI surfaces are excluded for the
    opposite reason: their stdin is a live terminal the UI owns, and reading it
    would steal the user's keystrokes.

    Before T11 this was implicit — stdin resolution lived in the click adapters,
    so only click did it. Declaring it per door keeps that true now the code has
    moved into the kernel.
    """

    records_batch_items: bool
    """Whether a run at depth > 0 through this door still reaches history.

    ``func builtin parallel a b`` is the user launching `a` and `b`, and neither
    appeared in ``func builtin history`` because ``Invoke.parallel`` runs each
    item one level down — mechanically nested, but not nested *work* (spec
    AC-18, STATUS #5). Depth alone cannot tell that apart from
    ``rc.invoke_parallel`` inside a job, which must stay out of the ring: both
    parents sit at depth 0, so both put their items at depth 1.

    So the door says which it is. ``app.execute_parallel`` — the seam for
    callers that are not jobs — stamps its items ``app.parallel`` and they are
    recorded; ``rc.invoke_parallel`` stamps ``invoke.parallel`` and they are
    not.
    """

    prompt_authority: PromptAuthority
    """Where a run at this door gets its terminal prompt eligibility.

    Read only by :func:`resolve_interaction`. No default, like the other two
    fields: a door nobody classified fails at construction rather than quietly
    taking the majority answer. ``inherit`` takes the parent's grant from the
    request, and a nested request with none is not eligible.
    """


SURFACE_POLICY: Final[Mapping[RunSurface, SurfacePolicy]] = MappingProxyType(
    {
        # The four console doors: a person at a terminal, with a pipe.
        "func.job": SurfacePolicy(
            owns_stdin=True, records_batch_items=False, prompt_authority="terminal"
        ),
        "func.group": SurfacePolicy(
            owns_stdin=True, records_batch_items=False, prompt_authority="terminal"
        ),
        "func.single-file": SurfacePolicy(
            owns_stdin=True, records_batch_items=False, prompt_authority="terminal"
        ),
        "app.cli": SurfacePolicy(
            owns_stdin=True, records_batch_items=False, prompt_authority="terminal"
        ),
        # Programmatic and embedded entry: no pipe of its own.
        "app.execute": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="terminal"
        ),
        # `func builtin ...` — a control verb rather than a job invocation.
        #
        # Deleted on 2026-09-10 as "a label nothing can produce", with the
        # condition for its return stated at the time: *"if a later door needs
        # one, it comes back together with the code that produces it."* This is
        # that. `func builtin workflow resume` reaches `guarded_execute` and was
        # labelled `app.execute`, which made a CLI-driven resume, an MCP-driven
        # one and a plain `request_for` call indistinguishable in the one field
        # whose purpose is telling them apart (rre F9).
        #
        # It does **not** own stdin, unlike the three `func.*` job doors: the
        # user is naming a control verb, not piping data into a job body, and
        # resolving `Stdin` markers here would read the terminal on a resume.
        "func.builtin": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="terminal"
        ),
        # The TUIs own a live terminal; reading it steals keystrokes.
        "tui.inline": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="terminal"
        ),
        "tui.shell": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="terminal"
        ),
        # Out-of-process callers. Their stdin is the server's, usually /dev/null.
        "mcp.tool": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="headless"
        ),
        "mcp.run-job": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="headless"
        ),
        "mcp.async": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="headless"
        ),
        "http": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="headless"
        ),
        "lambda": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="headless"
        ),
        # Nested work, deliberately out of the history ring.
        "invoke": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="inherit"
        ),
        "invoke.parallel": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="inherit"
        ),
        # The one door whose *items* are what the user launched.
        "app.parallel": SurfacePolicy(
            owns_stdin=False, records_batch_items=True, prompt_authority="inherit"
        ),
        "event.job-submit": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="headless"
        ),
        "engine.step": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="inherit"
        ),
        "engine.dependency": SurfacePolicy(
            owns_stdin=False, records_batch_items=False, prompt_authority="inherit"
        ),
    }
)
"""Every door's policy, one entry per :data:`RunSurface` member.

Total by construction and by test (`tests/types/test_run_request.py`). Look a
surface up with a plain subscript — a `KeyError` on an unclassified door is the
whole point, and is what the `frozenset` membership test it replaces could not
do.

``func.builtin`` and ``func.bare`` were declared here and in ``RunSurface`` and
**produced by nothing** — `func builtin parallel` runs its jobs through
`app.execute_parallel`, which names them `app.parallel`, and bare `func` opens
the inline TUI, which names its runs `tui.inline`. Both were removed
(maintainer's decision, 2026-09-10): a label nothing can produce is decoration,
and this feature exists to remove exactly that. If a later door needs one, it
comes back together with the code that produces it.
"""

CONSOLE_SURFACES: Final[frozenset[str]] = frozenset(
    surface for surface, policy in SURFACE_POLICY.items() if policy.owns_stdin
)
"""The surfaces whose caller owns the process's stdin.

**Derived, not written out.** It was a second hand-maintained taxonomy beside
the 18-value ``Literal``, and a third copy was re-typed in
`tests/engine/test_run_request_stdin.py`. Kept as a name because it reads well
at a call site and because tests assert against it; it is no longer a place to
forget a door.
"""

_EMPTY: Final[Mapping[str, Any]] = MappingProxyType({})

_MACHINE_FORMATS: Final[frozenset[str]] = frozenset({"json", "ndjson"})


def is_machine_format(output_format: str) -> bool:
    """Whether a run's stdout is reserved for a machine document.

    Under ``json``/``ndjson`` the run's terminal pair is stdin + **stderr**:
    prompts, the live zone and scrollback lines never touch stdout.
    """
    return output_format in _MACHINE_FORMATS


@dataclass(frozen=True, slots=True, eq=False)
class InteractionGrant:
    """A run's authority to collect from a terminal, and whose run it is.

    ``terminal`` is *eligibility*: may this run ever ask at a terminal. It is not
    ownership; the app's terminal owner decides who is asking right now.

    ``lineage`` is an opaque identity minted once at a root door and shared by
    every run nested under it. Surfaces pushed for a run's window are bound to it,
    so a run of another lineage never answers through them or draws into them. It
    is deliberately not the run id: an unrecorded run still has a lineage.

    Identity equality (``eq=False``): two grants are the same only when they are
    the same object, which is what "the same lineage" means. Never serialized and
    never parsed from a wire payload.
    """

    terminal: bool
    lineage: object = field(repr=False)


def _fresh_lineage() -> object:
    return object()


_AMBIENT: ContextVar[InteractionGrant | None] = ContextVar(
    "functualize_interaction", default=None
)


@contextmanager
def interaction_scope(grant: InteractionGrant | None) -> Iterator[None]:
    """Make ``grant`` the ambient interaction for the duration of a run.

    Set and reset by token, so nested scopes restore in LIFO order and an
    exception restores the previous value. A ``ContextVar`` is per thread and
    per asyncio task; ``asyncio.to_thread`` copies it, a ``ThreadPoolExecutor``
    worker does not, and there the explicit request is the carrier.
    """
    token = _AMBIENT.set(grant)
    try:
        yield
    finally:
        _AMBIENT.reset(token)


def current_interaction() -> InteractionGrant | None:
    """The grant of the run active in this execution context, if any.

    Consulted only by :func:`resolve_interaction` for root doors, and only to
    narrow. It never grants anything a door policy does not.
    """
    return _AMBIENT.get()


@dataclass
class EmissionRecord:
    """Where an invoked child's ``Stdout`` records instead of writing (C5).

    A live collector, deliberately not frozen: the child appends to it during
    the run. It is therefore outside ``RunRequest`` equality and the hash, and
    ``nested_request`` resets it, so capture is never transitive (B7).
    """

    emitted: list[Any] = field(default_factory=list)
    writes: list[str | bytes] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class RunRequest:
    """Everything one run needs, frozen at the door that built it.

    The job is *named*, never resolved: :meth:`JobExecutionEngine.run` performs
    the lookup, as it already does for workflow steps and dependencies. Nothing
    outside ``_engine/`` holds a job function in order to execute it.

    ``surface`` has no default. A door must name itself — the coverage audit had
    to reconstruct which door a run came from by reading code, and the run record
    (F5) cannot record what the request never carried.

    ``run_tags`` are the tags a run starts with, and they are fixed. A child gets
    the same map, with the tags laid over it that its parent passed on with
    ``rc.tag(..., children=True)``. A value of ``None`` is a name alone, such as
    ``nightly``. Names that start with ``func.`` are refused.
    """

    job_name: str
    surface: RunSurface
    kwargs: Mapping[str, Any] = field(default_factory=lambda: _EMPTY)

    # Delivery inputs — these were deposits on the app object (spec §1.2).
    prompt_gates: bool = False
    output_format: str = "auto"
    force: bool = False
    run_tags: Mapping[str, str | None] = field(default_factory=lambda: _EMPTY)

    # Execution inputs.
    group_option_values: Mapping[str, Any] | None = None
    parent_scope: Any | None = None
    workflow_scope_id: str | None = None
    invoke_depth: int = 0
    run_dependencies: bool = True
    force_fresh: bool = False
    cwd: Path | None = None
    job_directory: Path | None = None

    #: The run that launched this one, when there is one (`durable-run-layer`).
    #:
    #: Carried on the **request** rather than in a `ContextVar`, because
    #: `rc.invoke_parallel` runs its items on a `ThreadPoolExecutor` and a fresh
    #: thread starts with an empty context — the batch items are precisely the
    #: children whose parentage the run log most needs, so the mechanism that
    #: loses them there is the wrong mechanism.
    #:
    #: `nested_request` does **not** propagate it automatically: a child's
    #: parent is the run that built the request, and only that code knows its
    #: own run id. Inheriting it would make a grandchild claim its grandparent.
    parent_run_id: str | None = None

    #: Where an invoked child's Stdout records instead of writing (capture=True).
    #: Set only by WiredInvoke; reset by nested_request, so capture is not
    #: transitive. A live object, so it is outside equality and the hash.
    capture: EmissionRecord | None = field(default=None, compare=False)

    #: The run's interaction grant (terminal eligibility + lineage), resolved by
    #: :func:`resolve_interaction` at the door and again at ``engine.run``.
    #: Internal: outside equality, the hash and ``repr``; never set by
    #: :func:`request_from_envelope`; copied to children by
    #: :func:`nested_request`, which is how nested doors inherit it.
    interaction: InteractionGrant | None = field(
        default=None, compare=False, repr=False
    )

    #: A live, explicitly granted run capability, never part of identity or
    #: persisted records. Generic ``dataclasses.asdict`` is not a request codec:
    #: it walks every field (including this one), so persistence must use an
    #: explicit allowlist. No production request serializer calls ``asdict``.
    input_collector: InputCollectorPort | None = field(
        default=None, compare=False, repr=False, metadata={"persist": False}
    )

    #: The host's way to stop this run. Reset by :func:`nested_request`: a stop
    #: is raised in the run the person started, when a child returns to it.
    control: RunControlPort | None = field(
        default=None, compare=False, repr=False, metadata={"persist": False}
    )

    #: Copied to children: a forced stop also ends their commands and saves.
    tree: RunTreePort | None = field(
        default=None, compare=False, repr=False, metadata={"persist": False}
    )

    def __post_init__(self) -> None:
        if self.surface not in RUN_SURFACES:
            # Name the offender and the closed set; a door that mistypes itself
            # would otherwise travel all the way to the run record.
            raise ValueError(
                f"unknown surface {self.surface!r}; "
                f"expected one of {', '.join(sorted(RUN_SURFACES))}"
            )

    def __hash__(self) -> int:
        """Hash the scalar identity, not the payload.

        ``kwargs`` and ``group_option_values`` are ``Mapping``s, and no mapping
        the callers actually pass is hashable — a request carrying a plain dict
        would make the whole object unhashable, which is the wrong trade for a
        value object that wants to key a cache or join a set. Equality still
        compares every field, so equal requests still hash equal; unequal
        requests may collide, which is all a hash promises.
        """
        return hash(
            (
                self.job_name,
                self.surface,
                self.prompt_gates,
                self.output_format,
                self.force,
                self.workflow_scope_id,
                self.invoke_depth,
                self.run_dependencies,
                self.force_fresh,
                self.cwd,
                self.job_directory,
                self.parent_run_id,
            )
        )

    def replace(self, **changes: Any) -> RunRequest:
        """Return a copy with ``changes`` applied.

        The engine re-points a request at a dependency or a workflow step this
        way, so the surface and delivery inputs travel with it instead of being
        re-derived at the second hop.
        """
        return _dc_replace(self, **changes)


def request_from_envelope(
    payload: Mapping[str, Any],
    *,
    job_name: str,
    surface: RunSurface,
) -> RunRequest:
    """Parse a wire payload into a request — the one copy of that contract.

    The shape is an **envelope**: the job's own parameters live in a nested
    ``arguments`` object and the control inputs sit beside it, never inside::

        {"arguments": {"target": "prod"},
         "group_option_values": {"env": "staging"},
         "scope_id": "run-42",
         "force": true}

    The nesting is the fix, not decoration. A flat body meant a caller's key
    could bind to a control parameter — send ``{"scope_id": "x"}`` and you were
    choosing the workflow scope the run joined rather than passing an argument
    (**spec AC-17a**). Nested, a job parameter literally named ``scope_id``
    arrives as an argument and the scope stays a separate, deliberate choice.

    ``scope_id`` is also what makes a gated workflow **resumable over the wire**:
    start it, read the scope id back from the result metadata, answer the gate,
    send the same id again. The audit recorded that as impossible (D-6) because
    there was no field to put it in.

    **Breaking, deliberately.** Job parameters used to be the whole body; they
    are now under ``arguments``.

    **Why it lives here.** It was written twice — HTTP and Lambda held
    byte-identical copies differing only in the ``surface`` literal — and
    restated in prose twice more at MCP's two doors. One wire contract
    maintained in four places, with the breaking change documented four times
    and *three of the four citations wrong* (two said "risk R-a, spec AC-9",
    one said "spec AC-4, AC-9"; the criterion is AC-17a). A reader auditing
    AC-17a through its keeper would conclude the wire doors were uncovered.
    This module is stdlib-only and every one of those doors already imports
    ``RunRequest`` from it, so there is no layering reason for the copies to
    exist (rre F12).

    Args:
        payload: The decoded wire body.
        job_name: The job the door resolved.
        surface: The calling door — the only thing that differed between the
            two copies, and now a parameter rather than a reason to fork.

    Raises:
        ValueError: A field is present with the wrong JSON type. Each is
            reported by name, because "invalid payload" sends the caller
            hunting through a body they thought was correct.
    """
    arguments = payload.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise ValueError("'arguments' must be a JSON object")
    group_options = payload.get("group_option_values") or None
    if group_options is not None and not isinstance(group_options, dict):
        raise ValueError("'group_option_values' must be a JSON object")
    scope_id = payload.get("scope_id")
    if scope_id is not None and not isinstance(scope_id, str):
        raise ValueError("'scope_id' must be a string")
    return RunRequest(
        job_name=job_name,
        surface=surface,
        kwargs=arguments,
        group_option_values=group_options,
        workflow_scope_id=scope_id,
        force=bool(payload.get("force", False)),
    )


def nested_request(parent: RunRequest | None, **changes: Any) -> RunRequest:
    """A request for a run made *by* another run.

    The **delivery inputs travel down** — ``prompt_gates``, ``output_format``,
    ``force``. They describe how this invocation of the program behaves, not how
    one job behaves, so a workflow step, a dependency and an ``rc.invoke`` child
    all answer them the way the run the user started does.

    Everything else resets: a child's arguments, scope and dependency policy are
    its own. A caller that states one of those overrides the reset.

    Before run-request-entry these lived on the app as process-globals, so
    nesting inherited them by accident of storage. Making them per-request made
    the inheritance something the code has to *say* — and for a while it did not,
    so ``func --emit-format none outer`` silently emitted from ``outer``'s child.

    It lives here rather than on the engine because it is a fact about what a
    request *is*, and because the engine is not the only thing that builds a
    nested one: `_engine/capabilities/invoke.py` does too, and reaching into a
    private engine method to ask this question coupled a capability to the
    kernel's internals (and broke every test with a mocked engine).
    """
    if parent is None:
        return RunRequest(**changes)
    fields: dict[str, Any] = {
        "kwargs": _EMPTY,
        "group_option_values": None,
        "parent_scope": None,
        "workflow_scope_id": None,
        "run_dependencies": True,
        "force_fresh": False,
        # Reset, not inherited: a child's parent is whoever built its request,
        # and inheriting would make a grandchild claim its grandparent.
        "parent_run_id": None,
        # Reset, not inherited: capture belongs to the invocation that asked
        # for it, so a grandchild's emissions are never swallowed (B7).
        "capture": None,
        # A child must receive a deliberate grant from its own call site.
        "input_collector": None,
        "control": None,
    }
    fields.update(changes)
    return parent.replace(**fields)


def resolve_interaction(
    request: RunRequest, *, ambient: InteractionGrant | None = None
) -> RunRequest:
    """Return ``request`` carrying its resolved interaction grant.

    Trusted, pure and idempotent; the engine re-applies it at ``engine.run`` so
    a door that resolved early and the engine agree. Every rule only lowers:

    - **root door** (``terminal``/``headless`` policy): eligibility is the door
      policy, intersected with a grant the request already carries and with the
      ``ambient`` grant of a run active in this context (re-entry). The lineage is
      the carried one, else the ambient one, else fresh;
    - **nested door** (``inherit``): the grant on the request, copied by
      :func:`nested_request`. ``ambient`` is never read. No grant → not eligible;
    - anything unresolvable is not eligible.

    So no nested or re-entrant run holds more eligibility than its parent, and
    an incidental process TTY grants nothing.
    """
    policy = SURFACE_POLICY.get(request.surface)
    supplied = request.interaction
    authority = policy.prompt_authority if policy is not None else None
    if authority in ("terminal", "headless"):
        terminal = authority == "terminal"
        if supplied is not None:
            terminal = terminal and supplied.terminal
        if ambient is not None:
            terminal = terminal and ambient.terminal
        if supplied is not None:
            lineage = supplied.lineage
        elif ambient is not None:
            lineage = ambient.lineage
        else:
            lineage = _fresh_lineage()
    elif authority == "inherit" and supplied is not None:
        terminal, lineage = supplied.terminal, supplied.lineage
    else:
        terminal = False
        lineage = supplied.lineage if supplied is not None else _fresh_lineage()
    if (
        supplied is not None
        and supplied.terminal == terminal
        and supplied.lineage is lineage
    ):
        return request
    return request.replace(interaction=InteractionGrant(terminal, lineage))


__all__ = [
    "CONSOLE_SURFACES",
    "RUN_SURFACES",
    "InteractionGrant",
    "PromptAuthority",
    "RunRequest",
    "RunSurface",
    "current_interaction",
    "interaction_scope",
    "is_machine_format",
    "nested_request",
    "resolve_interaction",
]
