"""Workflow-as-job: the graph is a prelude, the body is the job (§A.7).

The unification this module implements, stated once in the proposal: *`@workflow`
is a generalized `Deps` — the graph is a richer prelude; the body is the job.*

So a workflow job executes in two phases. First the **walk**
(:mod:`functualize._engine.workflow_walker`) runs the declared graph. Only if it
reaches `END` does the decorated function's own body run, as an ordinary job
with ordinary DI. That is what makes a workflow indistinguishable from any other
job to everything downstream — which in turn is why workflows chain and nest
with no composition feature at all: `Deps(wf)` orders on it, `Step(wf)` nests it
(the nested run gets its own child scope through the normal invoke path).

**Body-once-per-scope.** Resume re-invokes the whole job, so without a record
the body would run again every time an already-finished scope was replayed. The
epilogue record is that guard, and it holds the body's return value so a replay
answers with the same value rather than a fresh one.

Each fresh invocation creates a new scope; passing an existing ``scope_id`` is
what makes an invocation a *resume* rather than a new run.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from functualize._engine.workflow_walker import WalkOutcome, WorkflowWalker
from functualize._types.errors import ScopeCancelledError
from functualize._types.persistence import EPILOGUE_STEP_KEY, RecordStep

if TYPE_CHECKING:
    from functualize._engine.agent_step import AgentStepRegistry
    from functualize._types.persistence import RuntimeStore
    from functualize._types.protocols import AgentStepResult
    from functualize._types.run_request import RunRequest
    from functualize._types.workflow import AgentStep, WorkflowDeclaration

__all__ = ["WorkflowRun", "WorkflowRunner", "new_scope_id"]


def new_scope_id(job_name: str | None = None) -> str:
    """A fresh scope identifier for one run.

    Named after the job when the caller knows it — ``deploy-8f3c1a2b`` — because
    this id is what a human is handed to resume with, and a bare hex string
    tells them nothing about which workflow they are resuming.

    **One generator.** There were two: this one minted ``<hex16>`` and
    `app.execute` minted ``<job>-<hex8>``, so the id a user was told to type
    depended on which door started the run. Two test suites each asserted a
    different shape, which is how a divergence survives.
    """
    tail = uuid.uuid4().hex[:8]
    return f"{job_name}-{tail}" if job_name else uuid.uuid4().hex[:16]


@dataclass(frozen=True)
class WorkflowRun:
    """The prelude's verdict on whether the body should run.

    Attributes:
        outcome: How the walk ended.
        scope_id: The scope this invocation ran in — the handle a resume needs.
        blocked_on: Gate name, when the walk stopped for input.
        blocked_reason: Why the gate could not be resolved, when a strategy
            ladder was tried and every rung failed. Empty for a gate waiting
            by design — the two are indistinguishable from ``blocked_on``
            alone, which is the whole point of carrying it.
        error: Failure detail, when a step raised.
        body_done: True when this scope already ran its body; ``body_value``
            holds what it returned. The body must not run a second time.
        body_value: The recorded body return value when ``body_done``.
    """

    outcome: WalkOutcome
    scope_id: str
    blocked_on: str | None = None
    error: str = ""
    body_done: bool = False
    body_value: Any = None
    blocked_reason: str = ""

    @property
    def should_run_body(self) -> bool:
        """True only when the walk reached `END` and the body has not run."""
        return self.outcome is WalkOutcome.COMPLETED and not self.body_done


class WorkflowRunner:
    """Runs a workflow job's graph and guards its epilogue body.

    Args:
        store: State store holding the scope's records.
        run_step: Executes one step job by node name, returning its value.
        scope_id: Resume an existing scope; omit to start a fresh one.
        gate_registry: Resolution dispatch for gates.
        prompt_gates: Whether a gate without an explicit strategy may be
            answered by prompting.
        agent_step_registry: The registered agent step executors. Defaults to
            an empty registry, which refuses any agent step — a walk built
            without one cannot quietly run a step with no executor behind it.
        request: The run this walk belongs to, handed to an agent step's
            executor as provenance. None is legal for a graph with no agent
            steps; a graph with one refuses at its first agent step rather than
            fabricating a request.
        runtime_store: The port the walk's claim goes through
            (runtime-persistence-ports/T14, R-14.1), handed down unchanged. Required and
            keyword-only, like every storage argument since T12's tripwire.
    """

    def __init__(
        self,
        *,
        run_step: Any,
        runtime_store: RuntimeStore,
        scope_id: str | None = None,
        gate_registry: Any = None,
        prompt_gates: bool = False,
        agent_step_registry: AgentStepRegistry | None = None,
        request: RunRequest | None = None,
        emit: Any = None,
        notifiers: Any = None,
        prepare_step: Any = None,
    ) -> None:
        self._run_step = run_step
        self._prepare_step = prepare_step
        #: The port the walk claims through, handed down unchanged (T14,
        #: R-14.1). The runner decides nothing about storage; it is the layer
        #: that carries the orchestrator's store to the walker.
        self._runtime_store = runtime_store
        #: The event bus's `emit`, handed to the walker. Passed through rather
        #: than reached for: the runner is constructed by the orchestrator,
        #: which has the engine; the walker has neither and must not acquire
        #: one to be observable.
        self._emit = emit
        #: The app's `NotifierRegistry`, or None for a runner built by hand.
        #: None means a declared `Notify` is neither checked nor delivered,
        #: which is the state every test that does not care about one is in.
        self._notifiers = notifiers
        self._scope_id = scope_id or new_scope_id()
        self._gate_registry = gate_registry
        self._prompt_gates = prompt_gates
        self._request = request
        if agent_step_registry is None:
            from functualize._engine.agent_step import AgentStepRegistry as _Registry

            agent_step_registry = _Registry()
        self._agent_step_registry = agent_step_registry

    @property
    def scope_id(self) -> str:
        return self._scope_id

    def _run_agent_step(self, step: AgentStep) -> AgentStepResult:
        """Hand one agent step to its registered executor.

        The executor was chosen during :meth:`prelude`, so this resolves the
        same step to the same executor rather than making a second decision.
        The walk's `RunRequest` travels with it: it is what tells the executor
        where the run came from, and it is the only legal way one is supplied.
        """
        return self._agent_step_registry.execute(step, request=self._request)

    def prelude(self, job_name: str, declaration: WorkflowDeclaration) -> WorkflowRun:
        """Walk the graph and decide whether the body runs.

        Raises:
            ScopeCancelledError: The scope was cancelled. Checked here, before
                the walk, because this is the one point every continuation
                passes through — the CLI, the MCP tools and the `--wf-*` flags
                all reach a walk by constructing a runner and calling this.
                Enforcing it at each surface would be three copies of a rule
                and a fourth surface away from being wrong.
            AgentExecutorUnavailableError: The graph declares an agent step
                with no executor to run it.
            NotifierUnavailableError: The graph declares a notification with no
                notifier to deliver it.
            AgentCapabilityRefusedError: An agent step requires something its
                executor cannot honour.
        """
        view = self._runtime_store.workflows.workflow(self._scope_id)
        if view is not None and view.status == "cancelled":
            raise ScopeCancelledError(
                self._scope_id, workflow=view.workflow or job_name
            )

        # Before the walk, for the same reason as the rule above — and before
        # `FrontierWalk.start` writes anything, so a refused declaration leaves
        # the store exactly as it was. Running an agent step whose executor
        # cannot honour it would enforce nothing while appearing to; refusing
        # it mid-walk would have performed the earlier nodes' side effects
        # first.
        self._agent_step_registry.check(declaration)
        # Beside the agent-step check and for its reason: a declaration nobody
        # can deliver must fail before the walk, not at the end of a run that
        # has already done its work.
        if self._notifiers is not None:
            self._notifiers.check(declaration)

        report = WorkflowWalker(
            declaration,
            self._scope_id,
            run_step=self._run_step,
            runtime_store=self._runtime_store,
            run_agent_step=self._run_agent_step,
            workflow_name=job_name,
            gate_registry=self._gate_registry,
            prompt_gates=self._prompt_gates,
            request=self._request,
            emit=self._emit,
            notifiers=self._notifiers,
            # The scope object steps share with this run: the walk passes its
            # held generation into it after the claim and clears it at release.
            scope=(self._request.parent_scope if self._request is not None else None),
            prepare_step=self._prepare_step,
        ).run()

        if report.outcome is not WalkOutcome.COMPLETED:
            return WorkflowRun(
                report.outcome,
                self._scope_id,
                blocked_on=report.blocked_on,
                error=report.error,
                blocked_reason=report.blocked_reason,
            )

        recorded = self._runtime_store.workflows.step(self._scope_id, EPILOGUE_STEP_KEY)
        if recorded is not None:
            return WorkflowRun(
                report.outcome,
                self._scope_id,
                body_done=True,
                body_value=recorded.result,
            )
        return WorkflowRun(report.outcome, self._scope_id)

    def record_body(self, return_value: Any, *, status: str = "success") -> None:
        """Record the epilogue so a replay of this scope does not re-run it."""
        # The body's value under the reserved step key, through the port — and
        # kept as given, as the epilogue always was (`reusable=True`). The
        # walk's last claim was released when it finished, so this record is
        # unfenced (generation 0), exactly as the direct write it replaces.
        now = datetime.now(UTC)
        with self._runtime_store.transaction() as tx:
            tx.workflows.record_step(
                RecordStep(
                    self._scope_id,
                    0,
                    EPILOGUE_STEP_KEY,
                    now,
                    now,
                    status=status,
                    result=return_value,
                    reusable=True,
                )
            )
