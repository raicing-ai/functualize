"""Workflow-graph validation against the live registry (§A.7).

Lives in ``_engine`` rather than ``_app`` because the *engine* must run it:
boot is not the only door. `register_dynamic_job` never called the boot
validator, so a dynamically registered workflow reached a live walk unchecked
— the same "guard on N entry points" shape SG closed for the job graph. A
guard belongs on the thing every path needs, and every walk needs a validated
declaration.

Keeping it here also keeps the layering honest: `_engine` may not import
`_app` (the composition root sits above the peer layers), which lint-imports
caught the moment the executor reached for it.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from typing import Any

from functualize._primitives.async_functions import is_async_function

logger = logging.getLogger(__name__)


def _workflow_ancestors(declaration: Any) -> dict[str, set[str]]:
    """Every node ordered before each reader in a declaration."""
    from functualize._primitives.graph import descendants

    successors: dict[str, list[str]] = {node.name: [] for node in declaration.nodes}
    for node in declaration.nodes:
        for target in declaration.successors(node.name):
            successors.setdefault(node.name, []).append(target)
            successors.setdefault(target, [])
    return {name: set(descendants(successors, [name])) for name in successors}


def _validate_workflow_from_job_refs(
    registered: dict[str, Any], nesting: dict[str, list[str]], resolve: Any
) -> None:
    """A workflow step may only consume values its graph already ordered.

    Outside a workflow a ``FromJob`` reference *is* the dependency edge, and
    resolving it may run the upstream. Inside one that would be wrong: the
    graph already declares the order and the walk already recorded the value,
    so running the upstream again would execute it outside the scope, twice,
    and defeat the walk's determinism.

    So inside a workflow the reference is a **read**, and reaching for a node
    the graph never ordered is a bug in the graph. Caught here rather than
    mid-walk, when a scope is already open and half its steps have run.
    """
    from functualize._types.errors import WorkflowDeclarationError
    from functualize._types.from_job import from_job_refs

    for workflow_name, step_names in nesting.items():
        entry = registered.get(workflow_name)
        declaration = getattr(
            getattr(entry, "function", None), "__functualize_workflow__", None
        )
        if declaration is None:
            continue

        ancestors_by_node = _workflow_ancestors(declaration)
        in_graph = set(ancestors_by_node)
        for step_name in step_names:
            step_fn = getattr(registered.get(step_name), "function", None)
            if step_fn is None:
                continue
            ancestors = ancestors_by_node.get(step_name, set())
            for param, ref in from_job_refs(step_fn).items():
                if not ref.run:
                    continue  # a read-only reference orders nothing
                target = resolve(ref.job, workflow_name)
                short = target.rsplit(".", 1)[-1]
                if short in ancestors or target in ancestors:
                    continue
                if short in in_graph or target in in_graph:
                    raise WorkflowDeclarationError(
                        f"Step '{step_name}' of workflow '{workflow_name}' consumes "
                        f"'{target}' via FromJob (parameter '{param}'), but the graph "
                        f"does not order '{target}' before it. Add an edge, or use "
                        f"FromJob(..., run=False) to read a value without ordering."
                    )
                raise WorkflowDeclarationError(
                    f"Step '{step_name}' of workflow '{workflow_name}' consumes "
                    f"'{target}' via FromJob (parameter '{param}'), which is not a "
                    f"node in the graph. Inside a workflow the graph declares the "
                    f"order; add '{target}' as a Step, or use "
                    f"FromJob(..., run=False) to read a recorded value."
                )

            # The same rule for `Deps` naming a node of this graph (Part I
            # cell D×W). A dependency says "before"; if the graph says "after"
            # the two declarations contradict each other, and the run resolved
            # it by executing the node twice — once as a dependency, once as a
            # node. Deps on jobs *outside* the graph are untouched: they are
            # ordinary dependencies and keep following their own `Exec.run`.
            step_declaration = getattr(step_fn, "__functualize_job__", None)
            step_deps = getattr(step_declaration, "deps", None)
            for ref in getattr(step_deps, "refs", ()) or ():
                target = resolve(getattr(ref, "target", ref), workflow_name)
                short = target.rsplit(".", 1)[-1]
                if short in ancestors or target in ancestors:
                    continue
                if short in in_graph or target in in_graph:
                    raise WorkflowDeclarationError(
                        f"Step '{step_name}' of workflow '{workflow_name}' declares "
                        f"Deps('{target}'), and '{target}' is also a node of this "
                        f"graph, but the graph does not order it before "
                        f"'{step_name}'. The dependency says 'before' and the graph "
                        f"says 'after'. Add an edge "
                        f"'{target}' -> '{step_name}', or remove one of the two."
                    )


def _validate_workflow_from_step_refs(
    registered: dict[str, Any], nesting: dict[str, list[str]], resolve: Any
) -> None:
    """A walk read must name a node already ordered before its reader."""
    from functualize._primitives.parameter_contract import invalid_from_step_contracts
    from functualize._types.errors import WorkflowDeclarationError
    from functualize._types.from_job import (
        FromStep,
        from_step_refs,
        mixed_source_params,
    )
    from functualize._types.workflow import Gate, Step

    for workflow_name in nesting:
        workflow_fn = getattr(registered.get(workflow_name), "function", None)
        declaration = getattr(workflow_fn, "__functualize_workflow__", None)
        if declaration is None:
            continue
        ancestors_by_node = _workflow_ancestors(declaration)
        in_graph = set(ancestors_by_node)

        def check_signature(
            function: Any,
            reader: str,
            before: set[str],
            workflow_name: str = workflow_name,
            in_graph: set[str] = in_graph,
        ) -> None:
            for contract in invalid_from_step_contracts(function):
                reason = contract.reject_reason or (
                    f"Parameter '{contract.name}' combines FromStep() with PromptIfMissing()"
                )
                raise WorkflowDeclarationError(
                    f"Workflow '{workflow_name}' reader '{reader}' parameter "
                    f"'{contract.name}' combines FromStep and PromptIfMissing: {reason}"
                )
            for parameter in mixed_source_params(function):
                raise WorkflowDeclarationError(
                    f"Workflow '{workflow_name}' reader '{reader}' parameter "
                    f"'{parameter}' declares both FromJob and FromStep"
                )
            for parameter, source in from_step_refs(function).items():
                node = source.ref.name
                if node not in in_graph:
                    why = "is not a node in this workflow"
                elif node not in before:
                    why = f"is not ordered before reader '{reader}'"
                else:
                    continue
                raise WorkflowDeclarationError(
                    f"Workflow '{workflow_name}' reader '{reader}' parameter "
                    f"'{parameter}' reads FromStep('{node}'), but {why}"
                )

        for node in declaration.nodes:
            before = ancestors_by_node.get(node.name, set())
            if isinstance(node, Step):
                target = resolve(node.job, workflow_name)
                function = getattr(registered.get(target), "function", None)
                if function is not None:
                    check_signature(function, node.name, before)
            elif isinstance(node, Gate):
                for tool in node.tool_specs():
                    for parameter, value in tool.bound.items():
                        if not isinstance(value, FromStep):
                            continue
                        target = value.name
                        if target not in in_graph:
                            why = "is not a node in this workflow"
                        elif target not in before:
                            why = f"is not ordered before reader '{node.name}'"
                        else:
                            continue
                        raise WorkflowDeclarationError(
                            f"Workflow '{workflow_name}' Gate '{node.name}' "
                            f"tool '{tool.name}' reader '{node.name}' "
                            f"parameter '{parameter}' reads FromStep('{target}'), "
                            f"but {why}"
                        )
        check_signature(workflow_fn, workflow_name, in_graph)


def validate_workflow_declarations(app: Any = None, *, registry: Any = None) -> None:
    """Resolve every ``@workflow`` graph against the registry (§A.7).

    Two checks that need the live registry, and so cannot run at decoration
    time: every `Step` must reference a registered job, and workflows that
    nest one another (a `Step` pointing at another workflow job) must not form
    a cycle. Both raise ``WorkflowDeclarationError`` at boot rather than
    halfway through a walk, when a scope is already open.

    Accepts either an app or a bare ``registry`` mapping. The registry form is
    what lets the *engine* run this before a walk, which matters because boot
    is not the only door: `register_dynamic_job` never called this, so a
    dynamically registered workflow was never checked at all. That is the same
    "guard on N entry points" shape SG closed for the job graph — a guard
    belongs on the thing every path needs, and every walk needs a validated
    declaration.
    """
    from functualize._primitives.graph import GraphCycleError, topological_order
    from functualize._types.errors import WorkflowDeclarationError
    from functualize._types.naming import resolve_name
    from functualize._types.workflow import Step

    registered: dict[str, Any] = (
        registry if registry is not None else app.job_registry._registered_jobs
    )

    func_to_name: dict[int, str] = {}
    for name, entry in registered.items():
        fn = getattr(entry, "function", None)
        if fn is not None:
            func_to_name[id(fn)] = name

    def _resolve(ref: Any, owner: str) -> str:
        """One Step reference resolved to a registered job name.

        Identity is tried first because a *cold* boot has the real function
        here and that is the most precise answer available. Everything after
        it defers to `resolve_name`, the single naming policy — this used to
        carry its own exact-then-leaf matching, which made it the sixth
        implementation of "what job does this name mean" and, once names
        became canonical, the one that could not find `travel-plan` from a
        Step written as `travel_plan`.
        """
        if callable(ref) and not isinstance(ref, str):
            mapped = func_to_name.get(id(ref))
            if mapped is not None:
                return mapped
            candidate = getattr(ref, "__name__", None) or repr(ref)
        else:
            candidate = ref

        try:
            return resolve_name(str(candidate), registered)
        except LookupError as exc:
            detail = f" {exc}." if "ambiguous" in str(exc) else ""
            raise WorkflowDeclarationError(
                f"Workflow '{owner}' has a Step referencing unknown job "
                f"'{candidate}'.{detail}"
            ) from exc

    # workflow job name -> the workflow jobs it nests via Step refs
    nesting: dict[str, list[str]] = {}
    workflow_names: set[str] = set()

    for name, entry in registered.items():
        fn = getattr(entry, "function", None)
        declaration = getattr(fn, "__functualize_workflow__", None)
        if declaration is None:
            continue
        workflow_names.add(name)
        nesting[name] = [_resolve(ref, name) for ref in declaration.step_refs()]
        for node in declaration.nodes:
            if not isinstance(node, Step) or not node.effecting:
                continue
            target = _resolve(node.job, name)
            step_fn = getattr(registered[target], "function", None)
            if getattr(step_fn, "__functualize_workflow__", None) is not None:
                raise WorkflowDeclarationError(
                    f"Effecting step '{node.name}' of workflow '{name}' "
                    "cannot run a workflow job"
                )

    _validate_workflow_from_job_refs(registered, nesting, _resolve)
    _validate_workflow_from_step_refs(registered, nesting, _resolve)

    if not workflow_names:
        return

    # Only workflow-to-workflow edges can form the cycle this guards against;
    # ordinary jobs terminate a chain and are already cycle-checked as deps.
    graph = {
        name: [t for t in targets if t in workflow_names]
        for name, targets in nesting.items()
    }
    try:
        topological_order(graph)
    except GraphCycleError as exc:
        cycle = getattr(exc, "cycle", None)
        raise WorkflowDeclarationError(
            f"Workflow nesting cycle: {' -> '.join(cycle)}"
            if cycle
            else "Workflow nesting cycle detected."
        ) from exc


def first_async_step(declaration: Any, registered: Mapping[str, Any]) -> str | None:
    """The first `Step` whose loaded job function is async, or None.

    Lets the engine refuse the workflow before any step has had an effect. A
    step named by string whose module is not imported yet is skipped, not
    imported: a branch may never reach it, and it is refused if one does.
    """
    from functualize._types.naming import resolve_name

    if declaration is None:
        return None
    for ref in declaration.step_refs():
        if callable(ref):
            function, name = ref, getattr(ref, "__name__", repr(ref))
        else:
            try:
                name = resolve_name(str(ref), registered)
            except LookupError:
                continue  # an unknown step is the declaration check's to report
            function = getattr(registered[name], "function", None)
        if is_async_function(function):
            return str(name)
    return None


# ----------------------------------------------------------------------
# Source identity (`durable-run-layer`/T11)
# ----------------------------------------------------------------------


def graph_digest(declaration: Any) -> str:
    """A stable digest of a workflow's **graph**, not of its file.

    Decision K3, and the reason is risk R-g: a digest of the *source file*
    refuses a resume whenever anything in that file changes — a docstring, an
    unrelated job, a reformat. That is not a safety property, it is a
    permanent annoyance that trains people to bypass the check. What actually
    invalidates a parked walk is the **graph**: its nodes, its edges, where it
    starts.

    So the digest is over `WorkflowShape.to_dict()` — the same projection the
    discovery cache stores — serialised with sorted keys so a dict's iteration
    order cannot change the answer.

    Returns `""` for anything that is not a workflow, so a caller can compare
    unconditionally: two empty digests are equal, which is the right answer for
    a scope that never had a graph.
    """
    shape = getattr(declaration, "shape", None)
    if shape is None:
        return ""
    try:
        payload = shape().to_dict()
    except Exception:  # noqa: BLE001 - a digest is never worth failing a run
        logger.debug("could not project a workflow shape", exc_info=True)
        return ""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()[:16]


class WorkflowGraphChangedError(Exception):
    """A parked walk's graph is not the graph that is loaded now.

    Resuming would replay step records against a different shape: a node that
    no longer exists, an edge that now leads somewhere else, a gate whose
    answer no longer has a step to feed. The records are still there and the
    scope is still readable — only *advancing* it is refused.

    Names both digests, because the first question is always "what changed",
    and the answer "your workflow" is not one.
    """

    def __init__(self, scope_id: str, recorded: str, current: str) -> None:
        super().__init__(
            f"Workflow scope '{scope_id}' was recorded against graph "
            f"{recorded} and the loaded workflow is {current}. Resuming would "
            f"replay its steps against a different shape. Cancel the scope, or "
            f"restore the graph it was started with."
        )
        self.scope_id = scope_id
        self.recorded = recorded
        self.current = current


#: How deep a workflow may nest inside other workflows before it is refused.
#:
#: Distinct from `max_invoke_depth`, which bounds *any* nested call. This bounds
#: **workflows inside workflows**, and each of those costs a scope, a set of
#: step records, an epilogue slot and a lease. A run can invoke deeply without
#: nesting a single workflow, so one limit cannot serve both.
DEFAULT_MAX_WORKFLOW_DEPTH = 5


def workflow_depth(scope_id: str) -> int:
    """How many workflows deep ``scope_id`` sits. A top-level scope is 0.

    Read from the id because that is where the nesting already lives: a nested
    workflow's scope is `f"{parent}::{step}"` (`workflow_orchestrator`), so the
    separators *are* the depth. Deriving it from the string rather than
    threading a counter through the walk means the two cannot disagree — and
    a resumed walk in a fresh process has the id and nothing else.
    """
    return scope_id.count("::")


def check_workflow_depth(scope_id: str, limit: int | None = None) -> None:
    """Refuse a workflow nested deeper than ``limit``.

    Raises:
        WorkflowDepthExceededError: The nesting exceeds the limit. An ordinary
            refusal — it reaches a caller through the outcome module's existing
            failure family, so there is no second exit-code vocabulary.
    """
    from functualize._types.errors import WorkflowDepthExceededError

    ceiling = DEFAULT_MAX_WORKFLOW_DEPTH if limit is None else limit
    depth = workflow_depth(scope_id)
    if depth > ceiling:
        raise WorkflowDepthExceededError(scope_id, depth, ceiling)
