"""Shared error types for the functualize API surface.

These errors are raised across multiple layers and are part of the
public contract for job authors and platform developers.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from functualize._types.descriptors import JobResult
    from functualize._types.gate_resolution import CandidateEvaluation
    from functualize._types.protocols import AgentCapability


class JobFailedError(Exception):
    """A checked job result whose status says the job did not succeed."""

    def __init__(self, result: JobResult) -> None:
        self.result = result
        self.job_name = result.job_name
        self.status = result.status
        self.exception = result.exception
        message = f"job '{self.job_name}' did not succeed ({self.status.value})"
        if self.exception is not None:
            message += f": {type(self.exception).__name__}: {self.exception}"
        super().__init__(message)


class AsyncJobError(TypeError):
    """A job is an async function, which the synchronous kernel cannot run.

    Its own type so a process boundary can print the message without frames:
    it says what to change in the job, and a traceback through the framework
    would bury that.
    """

    def __init__(self, job_name: str) -> None:
        self.job_name = job_name
        super().__init__(
            f"Job '{job_name}' is an async function, and functualize runs jobs "
            f"synchronously, so its body would never run. Make the job a normal "
            f"`def` and call the async code inside it with `asyncio.run(...)`."
        )


class RunStopped(BaseException):  # noqa: N818 - a signal like KeyboardInterrupt
    """Raised in a job whose run was stopped from the terminal.

    Not an ``Exception``, so ``except Exception`` lets it through. Catch it only
    to clean up, then raise it again.

    Attributes:
        reason: ``cancelled`` when a person cancelled the run, ``not_answered``
            when the run needed an answer and nobody could be asked.
    """

    def __init__(
        self, reason: Literal["cancelled", "not_answered"] = "cancelled"
    ) -> None:
        self.reason = reason
        super().__init__(
            "the run was cancelled"
            if reason == "cancelled"
            else "the run needed an answer, and nobody could be asked"
        )


class RecursionLimitError(Exception):
    """Raised when invoke_depth reaches max_invoke_depth.

    Attributes:
        depth: The current invoke depth when the limit was hit.
        max_depth: The configured maximum invoke depth.
        job_name: The name of the job that would have exceeded the limit.
    """

    def __init__(self, depth: int, max_depth: int, job_name: str) -> None:
        self.depth = depth
        self.max_depth = max_depth
        self.job_name = job_name
        super().__init__(
            f"Recursion limit reached: invoke_depth={depth} at "
            f"max_invoke_depth={max_depth} while invoking '{job_name}'"
        )


class WorkflowDepthExceededError(Exception):
    """A workflow nested deeper than `general.max_workflow_depth` allows.

    `durable-run-layer`/T12, inherited decision C9. A separate limit from
    `max_invoke_depth`, because they bound different things: that one counts
    *any* nested call, while this counts **workflows inside workflows** — each
    of which owns a scope, a set of step records, an epilogue slot and a lease.
    A run can legitimately invoke deeply without nesting a single workflow.

    Unbounded nesting is not a hypothetical: a workflow that names itself as a
    step type-checks, boots, and produces one scope per level until the disk
    or the recursion limit runs out — and every one of those scopes is a record
    somebody has to clean up.

    **No new exit code.** It is an ordinary refusal and reaches a caller through
    the outcome module's existing failure family, so there is one exit-code
    vocabulary rather than two.
    """

    def __init__(self, scope_id: str, depth: int, limit: int) -> None:
        super().__init__(
            f"Workflow nesting is {depth} deep at '{scope_id}', and the limit "
            f"is {limit}. Raise `general.max_workflow_depth` if this nesting "
            f"is intended, or flatten the graph."
        )
        self.scope_id = scope_id
        self.depth = depth
        self.limit = limit


class JobDependencyError(Exception):
    """Raised at boot when a job's ``Deps`` cannot be validated (§A.4):
    an unknown/unregistered dependency reference, or a dependency cycle.

    Attributes:
        message: Human-readable description of the problem.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class WorkflowDeclarationError(Exception):
    """Raised at boot when a ``@workflow`` graph cannot be validated (§A.7):
    a `Step` referencing an unknown job, or a cycle among nested workflows.

    Structural problems provable from the declaration alone (duplicate node
    names, edges to nowhere) raise at decoration time instead — this is for
    what only the live registry can settle.

    Attributes:
        message: Human-readable description of the problem.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class FromStepUnavailableError(Exception):
    """A walk-local node value cannot be supplied to a declared reader."""

    def __init__(
        self,
        *,
        node: str,
        parameter: str,
        reader: str,
        scope_id: str | None,
        reason: str,
    ) -> None:
        self.node = node
        self.parameter = parameter
        self.reader = reader
        self.scope_id = scope_id
        self.reason = reason
        scope = scope_id if scope_id is not None else "outside a walk"
        super().__init__(
            f"{reader} parameter '{parameter}' cannot read "
            f"FromStep('{node}') in {scope}: {reason}"
        )


class GroupOptionsConflictError(Exception):
    """Raised at discovery when two modules bind ``GroupOptions`` to one group.

    A group's flags must have exactly one declaration: the flags are inherited
    by every descendant job, so two competing declarations would make
    ``func deploy --env prod …`` mean different things depending on scan
    order. Mirrors the job name-conflict check.

    Attributes:
        group: The contested dotted group path.
        existing: Path of the module that already declared it.
        conflicting: Path of the module that tried to redeclare it.
    """

    def __init__(self, group: str, existing: str, conflicting: str) -> None:
        self.group = group
        self.existing = existing
        self.conflicting = conflicting
        super().__init__(
            f"Group {group!r} has more than one GroupOptions declaration: "
            f"{existing!r} and {conflicting!r}. A group's flags must be "
            "declared exactly once — merge them into a single class."
        )


class OrphanedPluginMetadataError(Exception):
    """Raised at boot when a job carries ``__functualize_ext_*`` metadata whose
    plugin is not loaded, and ``plugins.strict`` is enabled (§A.6).

    Attributes:
        orphans: List of ``(job_name, namespace)`` pairs with no owning plugin.
    """

    def __init__(self, orphans: list[tuple[str, str]]) -> None:
        self.orphans = orphans
        detail = ", ".join(f"{job}:{ns}" for job, ns in orphans)
        super().__init__(
            "Orphaned plugin metadata (no matching loaded plugin) under "
            f"plugins.strict: {detail}"
        )


class GateResolutionError(Exception):
    """Raised when all gate strategies fail to resolve input.

    Attributes:
        gate_name: The name of the gate that failed resolution.
        strategies_attempted: The number of strategies that were tried.
        last_error: Description of the last error encountered.
        evaluations: One :class:`CandidateEvaluation
            <functualize._types.gate_resolution.CandidateEvaluation>` per rung
            the ladder ran, in ladder order — the structured form of
            ``last_error``, carried so the walk can record every rung's
            outcome as candidates rather than only the folded text.
    """

    def __init__(
        self,
        gate_name: str,
        strategies_attempted: int,
        last_error: str,
        *,
        evaluations: tuple[CandidateEvaluation, ...] = (),
    ) -> None:
        self.gate_name = gate_name
        self.strategies_attempted = strategies_attempted
        self.last_error = last_error
        self.evaluations = evaluations
        super().__init__(
            f"Gate '{gate_name}': all {strategies_attempted} strategies failed. "
            f"Last error: {last_error}"
        )


class InputRequestNotOpenError(Exception):
    """Raised when a candidate is appended to a request that is not open.

    The refusal is what makes a recorded answer final: appending to an
    ``accepted`` or ``consumed`` request would overwrite the answer the walk
    already acted on, which is exactly the silent replacement the candidate
    model exists to prevent. Nothing from the refused unit is applied, so the
    refusal is a repeatable state a caller can report and a human can act on.

    Attributes:
        request_id: The request that was not open.
        status: The status it was in instead — ``accepted``, ``consumed`` or
            another terminal spelling, so the caller can name which answer
            would have been replaced.
    """

    def __init__(self, request_id: str, status: str) -> None:
        self.request_id = request_id
        self.status = status
        super().__init__(
            f"Input request {request_id!r} is {status!r}, not open — a recorded "
            "answer is never overwritten."
        )


class JobNotFoundError(Exception):
    """Raised when a callable is not found in the job registry.

    Attributes:
        fn_or_name: The function reference or name string that was not found.
    """

    def __init__(
        self,
        fn_or_name: str | Callable[..., Any],
        *,
        message: str | None = None,
    ) -> None:
        """``message`` overrides the derived text when the name does not say it.

        The derived text answers "which name was not found". For a name two
        declarations both claim, that is the wrong answer: the name is not a
        typo, nothing was registered under it, and the reason lives in the
        discovery finding, which already names every definition and its file.
        A caller that has that text passes it here rather than formatting a
        second, worse one.
        """
        self.fn_or_name = fn_or_name
        if callable(fn_or_name) and not isinstance(fn_or_name, str):
            name = getattr(fn_or_name, "__qualname__", None) or getattr(
                fn_or_name, "__name__", repr(fn_or_name)
            )
            msg = f"Callable '{name}' is not registered in the job registry"
        else:
            msg = f"Job '{fn_or_name}' is not registered"
        super().__init__(msg if message is None else message)


class JobMaterializationError(Exception):
    """Raised when a lazily-registered job's module cannot be imported.

    Raised at first use (invocation or CLI dispatch) of a job whose
    registration deferred the module import. Chains the original
    ImportError/AttributeError as __cause__.

    Attributes:
        job_name: The registered job name being materialized.
        module_path: Dotted module path that failed to import/resolve.
        source_file: Source file recorded in the descriptor, if any.
    """

    def __init__(
        self, job_name: str, module_path: str, source_file: str | None = None
    ) -> None:
        self.job_name = job_name
        self.module_path = module_path
        self.source_file = source_file
        location = f" ({source_file})" if source_file else ""
        super().__init__(
            f"Job '{job_name}': failed to import module '{module_path}'{location}"
        )


class AmbiguousJobError(Exception):
    """Raised when a bare job name matches multiple registered jobs.

    Attributes:
        name: The ambiguous bare name.
        candidates: List of qualified names that match.
    """

    def __init__(self, name: str, candidates: list[str]) -> None:
        self.name = name
        self.candidates = candidates
        super().__init__(
            f"Ambiguous job name '{name}'. "
            f"Candidates: {candidates}. Use the qualified form."
        )


class GateNotFoundError(Exception):
    """Raised when a scope is addressed and the gate reference matches none of its gates."""

    def __init__(self, gate: str, *, scope_id: str, known: Sequence[str]) -> None:
        self.gate = gate
        self.scope_id = scope_id
        self.known = tuple(sorted(known))
        super().__init__(
            f"Workflow '{scope_id}' has no gate '{gate}'. "
            f"Gates: {', '.join(self.known) or 'none'}. "
            "Run `func builtin workflow list` to see what is waiting."
        )


class ScopeStoreUnreadableError(Exception):
    """Raised when the workflow scope store exists but cannot be honoured.

    A version mismatch or corrupt content. **Never** degrades to "no scopes":
    the scope store is the only record of an in-flight run, including a human's
    recorded gate answers, so an unreadable one is a refusal, not an empty list.
    That is a deliberate divergence from the derived state store beside it,
    whose discard-on-mismatch rule is correct for a cache and wrong here.

    The file is **left where it is**. Refusing has to be a repeatable state: if
    the read moved the file aside, the next run would find nothing, read it as
    "no scopes", and start the workflow over silently — the exact failure this
    error exists to prevent. It moves only when a human asks, at
    ``func builtin data clear --scopes``, which the message names.

    Attributes:
        where: A human-readable account of the document that could not be read
            — a path under the filesystem substrate, a table row elsewhere. A
            description rather than a `Path`, because the store no longer knows
            it is talking to a filesystem and a substrate over a database has no
            path to name.
        scope_count: How many scopes were visible in it, or None if it could
            not be parsed at all.
        found_version: The format version on disk, when that is the cause.
        expected_version: The format version this build understands.

    ``scope_count`` is a **count, never content**. Scope records hold gate
    payloads and step return values, which may be secrets — the same reason run
    history stores ``args_hash`` and never argument values.
    """

    def __init__(
        self,
        where: str,
        *,
        scope_count: int | None = None,
        found_version: int | None = None,
        expected_version: int,
    ) -> None:
        self.where = where
        self.scope_count = scope_count
        self.found_version = found_version
        self.expected_version = expected_version
        super().__init__(self._message())

    def _message(self) -> str:
        if self.found_version is not None:
            cause = (
                f"found version {self.found_version}, expected {self.expected_version}"
            )
        else:
            cause = "its contents could not be parsed"
        if self.scope_count is None:
            holds = "It may hold workflow scopes, including recorded gate input."
        else:
            plural = "" if self.scope_count == 1 else "s"
            holds = (
                f"It holds {self.scope_count} workflow scope{plural}, "
                "including any recorded gate input."
            )
        return (
            f"{self.where} cannot be read ({cause}).\n"
            f"       {holds}\n"
            "\n"
            "  The file has been left where it is. To move it aside and "
            "start fresh:\n"
            "      func builtin data clear --scopes"
        )


class TerminalUnavailable(Exception):  # noqa: N818 — reads as a state, not an error
    """Raised when a job needs an interactive terminal but none is available.

    A job that declares ``tty: TTY`` (a hard requirement) owns the terminal for
    the duration of ``tty.run(app)``. In contexts that cannot grant terminal
    ownership — MCP, CI, piped/redirected I/O, background execution — the job is
    refused with this error (pre-flight where the router can see the
    ``requires_tty`` marker; at ``tty.run`` time otherwise), naming the fix.

    Attributes:
        job_name: The job that required a terminal, if known.
    """

    def __init__(
        self, message: str | None = None, *, job_name: str | None = None
    ) -> None:
        self.job_name = job_name
        super().__init__(
            message
            or "This job needs an interactive terminal (it declares `tty: TTY`)."
        )


class ScopeCancelledError(Exception):
    """Raised when a walk is asked to advance a scope that was cancelled.

    ``cancel_workflow``'s own description has always said *"Cancelled scopes
    are not resumable"* and nothing enforced it: the string ``cancelled``
    appeared zero times across the executor, the walker and the runner, so
    invoking the workflow job against a cancelled scope walked it to completion
    and overwrote the status. The promise was documentation, not a rule.

    Enforced in ``WorkflowRunner.prelude`` rather than at each calling surface,
    because a check a caller can skip by not calling it is not a rule either —
    the same reasoning that puts the gate-tool policy at the MCP execute funnel.

    Terminal means terminal: there is no ``--force`` and no un-cancel. The
    recovery is a fresh run, which the message names.

    Attributes:
        scope_id: The cancelled scope.
        workflow: The workflow it belongs to, when known — a caller starting
            fresh needs the job name, not just the id it cannot reuse.
    """

    def __init__(self, scope_id: str, *, workflow: str | None = None) -> None:
        self.scope_id = scope_id
        self.workflow = workflow
        start = (
            f"Start a fresh run with: {workflow}" if workflow else "Start a fresh run"
        )
        super().__init__(
            f"Workflow scope '{scope_id}' was cancelled and cannot be resumed. {start}."
        )


class NotifierUnavailableError(Exception):
    """Raised at validation when a `Notify` has no notifier to deliver it.

    A refusal, not a degradation, and the reason is sharper here than for an
    agent step: the point of a notification is that somebody finds out. A
    declaration that quietly delivered nowhere would be indistinguishable from
    one that worked, until the day it mattered.

    Raised **before the walk**, in `WorkflowRunner.prelude`, so it fires when
    nothing has happened yet. Discovering at the end of a long run that its
    "page the on-call on failure" was never deliverable is the one moment the
    fault is least recoverable.

    Attributes:
        to: The declared target, so the message names *which* notification.
            Reported as written; nothing here interprets it.
        provider: The notifier the declaration named, or None when it named
            none and one could not be identified.
        registered: The notifier names that *are* registered, sorted.
        hint: How to make it available, as the install clause from
            ``_engine.notify_providers.NOTIFY_PROVIDERS``. Empty for a core
            name — core registers no notifier by default, so a missing ``log``
            is a registration nobody made, not a package to install.
    """

    def __init__(
        self,
        to: str,
        provider: str | None = None,
        *,
        registered: Sequence[str] = (),
        hint: str = "",
    ) -> None:
        self.to = to
        self.provider = provider
        self.registered = tuple(registered)
        self.hint = hint
        super().__init__(self._message())

    def _message(self) -> str:
        # Three situations, for `AgentExecutorUnavailableError`'s reason: one
        # sentence covering "named one that is missing" and "named none" prints
        # a contradiction on the case a user is most likely to hit.
        if self.provider is not None:
            wanted = f"names notifier {self.provider!r}, which is not registered"
            known = (
                f" (registered: {', '.join(self.registered)})"
                if self.registered
                else " (no notifier is registered at all)"
            )
        elif self.registered:
            wanted = (
                f"names no notifier and {len(self.registered)} are registered, "
                "so which one should deliver it cannot be identified"
            )
            known = f" (registered: {', '.join(self.registered)})"
        else:
            wanted = "has no notifier registered for it"
            known = " (no notifier is registered at all)"
        remedy = f" {self.hint.capitalize()}." if self.hint else ""
        return (
            f"The notification to {self.to!r} {wanted}{known}.{remedy} "
            "Register one with app.extensions.register_notifier, or remove the "
            "Notify — a notification nobody delivers is worse than none."
        )


class AgentExecutorUnavailableError(Exception):
    """Raised at validation when an agent step has no executor to run it.

    A refusal, not a degradation. The walk never starts, and the step is
    **not** handed to a human instead: swapping who answers changes the
    program, and a step declared as an agent's work was declared that way for a
    reason. It is also not substituted with another executor — an executor the
    step did not name cannot honour what the step declared.

    Raised before the walk rather than at the node, so that nothing has
    happened yet when it fires.

    Attributes:
        step_name: The agent step that could not be serviced.
        executor: The executor the step named, or None when it named none and
            no executor is registered at all.
        registered: The executor names that *are* registered, sorted.
        hint: How to make it available, as the install clause from
            ``_engine.agent_providers.EXECUTOR_PROVIDERS``. Empty for a core
            name — a core executor that is missing is a registry built by hand,
            not a package waiting to be installed.
    """

    def __init__(
        self,
        step_name: str,
        executor: str | None = None,
        *,
        registered: Sequence[str] = (),
        hint: str = "",
    ) -> None:
        self.step_name = step_name
        self.executor = executor
        self.registered = tuple(registered)
        self.hint = hint
        super().__init__(self._message())

    def _message(self) -> str:
        # Three situations, not two. Naming an executor that is not registered
        # is one; naming none is the other two, and they need different
        # sentences. One sentence covered both and produced "has no executor
        # registered for it (registered: ai, cli-prompt)" — a contradiction in
        # eleven words, on the case a user is most likely to hit (asp M-1).
        if self.executor is not None:
            wanted = f"names executor {self.executor!r}, which is not registered"
            known = (
                f" (registered: {', '.join(self.registered)})"
                if self.registered
                else " (no executor is registered at all)"
            )
        elif self.registered:
            # `resolve` returns the sole executor when exactly one is
            # registered, so reaching here with a non-empty list means two or
            # more — and picking between them is what nothing may do.
            wanted = (
                f"names no executor and {len(self.registered)} are registered, "
                "so which one should service it cannot be identified"
            )
            known = f" (registered: {', '.join(self.registered)})"
        else:
            wanted = "has no executor registered for it"
            known = " (no executor is registered at all)"
        remedy = f" {self.hint.capitalize()}." if self.hint else ""
        return (
            f"Agent step {self.step_name!r} {wanted}{known}.{remedy} "
            "The step is refused — it is never answered by prompting a human "
            "instead."
        )


class AgentCapabilityRefusedError(Exception):
    """Raised at validation when an executor cannot honour what a step requires.

    The engine refuses rather than running with the constraint unenforced:
    running anyway is the silent degradation an agent step exists to avoid —
    the workflow would appear to have restricted something it left wide open.

    Raised before the walk starts, so no step has run and no step record
    exists to reconcile.

    Attributes:
        step_name: The agent step whose requirement cannot be honoured.
        executor: The registered executor that was chosen for it.
        capability: The required capability that executor does not declare.
        declared: The capabilities the executor does declare, sorted.
    """

    def __init__(
        self,
        step_name: str,
        *,
        executor: str,
        capability: AgentCapability,
        declared: Sequence[AgentCapability] = (),
    ) -> None:
        self.step_name = step_name
        self.executor = executor
        self.capability = capability
        self.declared = tuple(declared)
        super().__init__(self._message())

    def _message(self) -> str:
        declared = (
            ", ".join(sorted(str(cap) for cap in self.declared)) or "no capabilities"
        )
        return (
            f"Agent step {self.step_name!r} requires "
            f"{str(self.capability)!r}, which executor {self.executor!r} does "
            f"not declare (it declares: {declared}). The step is refused — "
            "running it would leave the constraint unenforced."
        )


class SubstrateInstallError(Exception):
    """A plugin could not install the project's configured substrate.

    Substrate installation is the one ``APP_READY`` failure that aborts boot:
    continuing would silently fall back to a different backend and split the
    project's persisted documents across substrates.
    """


class SubstrateUnreadableError(Exception):
    """A stored document exists but its bytes could not be turned into a mapping.

    **Raised, never swallowed.** Whether that is fatal is the *store's*
    decision, not storage's: ``fresh_format`` degrades to an empty envelope
    because its content is recomputable, and ``scope_format`` refuses because a
    scope is the only trace of an in-flight run — see
    :class:`ScopeStoreUnreadableError`, which is what a store raises once it has
    decided. A substrate that chose between those would be taking a decision
    about *meaning* it has no standing to take.

    The document is **left where it is**, for the same reason
    :class:`ScopeStoreUnreadableError` leaves its file: a refusal has to be a
    repeatable state.

    Attributes:
        key: The document name that could not be read. A key, not a path — a
            substrate over SQLite or S3 has no path to report.
    """

    def __init__(self, key: str, detail: str) -> None:
        self.key = key
        super().__init__(f"Cannot read {key!r}: {detail}")


class CrossAggregateRefusedError(Exception):
    """A transaction spanned two aggregates on a store that cannot commit two.

    runtime-persistence-ports/T8, acceptance criterion 2. Raised **before the unit's second
    aggregate is written**: a store declaring
    ``cross_aggregate_atomicity=False`` refuses a spanning unit rather than
    applying it in parts, because a partial apply is defect B3 under a new
    name — half a transition that no backend rolled back. For a buffered batch
    that is on commit, and nothing the unit carried reaches a document, so the
    refusal is a repeatable state a caller can retry one aggregate at a time.

    A claim is the exception, and it is why ``landed`` exists. ``claim``
    commits on the spot — it is the port's one writer that answers with a
    value read back — so a unit that claimed ``scope-a`` and then reached for
    ``scope-b`` has already *written* ``scope-a`` when the refusal is raised at
    the crossing call. That write cannot be rolled back here, and the message
    says so rather than promising nothing landed: a caller retrying blindly
    would take a second lease it did not need, and the scope it holds is the
    one it has to release first.

    Attributes:
        aggregates: The aggregate ids the refused unit spanned, sorted. Two
            for the shape the criterion names; more when a unit touched more,
            and every one is named because "which half survived" is the first
            question an operator asks.
        landed: The aggregates whose writes were already on disk when the
            refusal was raised, sorted. Empty for a buffered batch — the shape
            the criterion names, where the answer really is that nothing
            applied — and non-empty only for a claim that committed first,
            which must be released rather than retried.
    """

    def __init__(
        self, aggregates: Sequence[str], *, landed: Sequence[str] = ()
    ) -> None:
        self.aggregates = tuple(aggregates)
        self.landed = tuple(landed)
        if self.landed:
            outcome = (
                f"Refused before the rest was written, but "
                f"{', '.join(self.landed)} had already committed — a claim "
                f"writes on the spot, so that scope holds a lease and cannot "
                f"be rolled back here: release it rather than retrying it, and "
                f"retry the remainder as one unit per aggregate."
            )
        else:
            outcome = (
                "Refused on commit with nothing applied; retry as one unit "
                "per aggregate."
            )
        super().__init__(
            f"This store declares cross_aggregate_atomicity=False, so one "
            f"unit cannot span {len(self.aggregates)} aggregates "
            f"({', '.join(self.aggregates)}). {outcome}"
        )


class RuntimeStoreSelectionError(Exception):
    """Boot step 6.5 cannot select one runtime store from the configuration.

    Raised for a scheme no registered factory serves, for two factories
    claiming one scheme, and when nothing is configured but a registered
    backend holds runtime data the default store would not see. **Uncaught**:
    boot aborts rather than coming up on a store nobody chose. The message
    names the setting to change and the remedy, because the reader's next
    question is always which line of configuration to edit.
    """


class RuntimeStoreCapabilityError(Exception):
    """A required capability is absent from the selected store's profile.

    runtime-persistence-ports/T13, acceptance criterion 3. Raised at selection time, in boot
    step 6.5, before the engine is built: boot refuses rather than degrading
    to a weaker store, because a silent downgrade is the failure mode
    :class:`~functualize._types.persistence.StoreProfile` exists to make
    impossible.

    The message names the **store**, the **field** and the **config key**,
    because the reader's question on hitting this refusal is always "which
    setting do I change" — an error that cannot answer it sends the reader
    grepping for who declared the requirement.

    Attributes:
        store: The profile name of the store that was selected.
        field: The ``StoreProfile`` field the requirement reads.
        config_key: The configuration key that declared the requirement —
            the setting to change, or the store to reselect.
        needed: The value the requirement needs.
        actual: The value the selected store declares.
        because: Why the requirement exists, in the declarer's words.
    """

    def __init__(
        self,
        *,
        store: str,
        field: str,
        config_key: str,
        needed: bool | str | int | None,
        actual: bool | str | int | None,
        because: str = "",
    ) -> None:
        self.store = store
        self.field = field
        self.config_key = config_key
        self.needed = needed
        self.actual = actual
        self.because = because
        reason = f" ({because})" if because else ""
        super().__init__(
            f"Store {store!r} cannot serve this configuration: {config_key} "
            f"requires {field}={needed!r}{reason}, and the store declares "
            f"{field}={actual!r}. Change {config_key} or select a store "
            f"that has the capability — boot refuses rather than degrading "
            f"to a weaker store."
        )


class IllegalTransition(Exception):  # noqa: N818 — names a refused move, not an error
    """A state change the machine's transition table does not name.

    `runtime-schema-migrations`/T2, from the machines in
    `contributor/reference/runtime-persistence-data-model.md` §1. The tables are data and
    the refusal belongs where a write was about to happen, so the caller that
    raises this is the transition check at `_primitives/transitions.py` (T4,
    wave 1) and the two store writers behind it (T6). Nothing raises it in this
    wave: the error type is what has to exist before they can.

    The message carries all three facts — machine, current, target — because the
    reader's question is always *which pair*, and a refusal that cannot answer it
    sends the reader back to the table by hand.

    Attributes:
        machine: The machine whose table refused the move (`"scope"`, `"run"`,
            `"attempt"`, `"input_request"`).
        current: The state the record is in, or ``None`` when it does not exist
            yet — the absent record an insert would create.
        target: The state the caller asked for.
    """

    def __init__(self, machine: str, current: str | None, target: str) -> None:
        self.machine = machine
        self.current = current
        self.target = target
        where = "an absent record" if current is None else repr(current)
        super().__init__(f"{machine}: {where} -> {target!r} is not a legal transition")

    def __reduce__(self) -> tuple[type[IllegalTransition], tuple[str, str | None, str]]:
        """Rebuild from the three facts, not from the rendered message.

        `BaseException.__reduce__` reconstructs by calling the class with
        ``self.args`` — which here is the one rendered message — and this
        constructor takes three facts, so the default would raise `TypeError` on
        a round trip. Naming the constructor's arguments is the whole fix.
        """
        return (type(self), (self.machine, self.current, self.target))


class DecisionFailure(StrEnum):
    """Why a decision provider produced no candidate.

    Five kinds, because each asks the operator something different: configure
    the provider, wait, change the request, check the network, or report a
    provider defect. The value is what a failed rung's detail carries.
    """

    NOT_CONFIGURED = "not_configured"
    RATE_LIMITED = "rate_limited"
    REFUSED = "refused"
    UNREACHABLE = "unreachable"
    MALFORMED = "malformed"


#: The longest ``detail`` a ``DecisionUnavailableError`` keeps. A provider's
#: error body is unbounded and is quoted into a gate's blocked reason.
_DECISION_DETAIL_LIMIT = 300


class DecisionUnavailableError(Exception):
    """A decision provider could not propose a candidate.

    Raised by ``DecisionProvider.choose`` (``_types/decision.py``) instead of
    returning a result. It is a report, not a retry signal: a provider never
    sleeps or retries, so ``retry_after`` is carried exactly as the service
    sent it for the caller to act on.

    The message is ``"<provider> <kind>[ HTTP <status>][ retry after <n> s]:
    <detail>"`` — the string a failed rung carries into ``blocked_reason``.

    Attributes:
        kind: Which of the five failures this is.
        provider: The provider's name.
        status: The HTTP status, when there was one.
        retry_after: Seconds, for ``RATE_LIMITED`` only, as the service sent it.
        detail: Clipped to 300 characters on construction, so the clip holds
            for every caller. Never contains the credential.
    """

    kind: DecisionFailure
    provider: str
    status: int | None
    retry_after: float | None
    detail: str

    def __init__(
        self,
        *,
        kind: DecisionFailure,
        provider: str,
        detail: str,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        self.kind = kind
        self.provider = provider
        self.status = status
        self.retry_after = retry_after
        self.detail = detail[:_DECISION_DETAIL_LIMIT]
        super().__init__(self._message())

    def _message(self) -> str:
        message = f"{self.provider} {self.kind.value}"
        if self.status is not None:
            message += f" HTTP {self.status}"
        if self.retry_after is not None:
            seconds = float(self.retry_after)
            rendered = str(int(seconds)) if seconds.is_integer() else str(seconds)
            message += f" retry after {rendered} s"
        return f"{message}: {self.detail}"

    def __reduce__(
        self,
    ) -> tuple[partial[DecisionUnavailableError], tuple[()]]:
        """Rebuild from the five attributes, not from the rendered message.

        The constructor is keyword-only, so ``BaseException.__reduce__`` —
        which calls the class with ``self.args`` positionally — would raise
        `TypeError` on a copy or a pickle round trip, as `IllegalTransition`
        records above.
        """
        return (
            partial(
                type(self),
                kind=self.kind,
                provider=self.provider,
                detail=self.detail,
                status=self.status,
                retry_after=self.retry_after,
            ),
            (),
        )
