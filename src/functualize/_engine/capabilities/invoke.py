"""Invoke capability — job-to-job invocation interface.

Defines the Invoke class (stub) and WiredInvoke (engine-connected).
The actual implementation is backed by the execution engine and wired
at runtime. This module provides the type contract.
"""

from __future__ import annotations

import concurrent.futures
import dataclasses
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, cast

from functualize._engine.capabilities.spec import CapabilitySpec
from functualize._types.outcome import Family, is_failure
from functualize._types.run_request import EmissionRecord, nested_request

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import BaseModel

    from functualize._engine.executor import JobExecutionEngine
    from functualize._gate._registry import GateRegistry
    from functualize._gate._strategy import GateStrategy
    from functualize._types.descriptors import JobDescriptor, JobResult
    from functualize._types.enums import RunStatus
    from functualize._types.run_request import RunSurface
    from functualize.job._workflow_scope import WorkflowScope

logger = logging.getLogger(__name__)


class ParallelObserver(Protocol):
    """Notified on the worker thread as each parallel job starts and ends.

    The binding between a thread and the job running on it exists only inside
    ``parallel``'s executor, and it is what per-job output attribution needs —
    so it is handed out here rather than reconstructed (it cannot be).
    """

    def claim(self, job_name: str) -> None:
        """Called on the worker thread before the job runs."""
        ...

    def release(self, job_name: str, *, status: RunStatus) -> None:
        """Called on the same thread once it has, however it ended.

        The **status**, not a verdict on it. Whether a given status counts as a
        failure is a question about the boundary being crossed, and the observer
        is the one that knows which boundary it is rendering for — so it asks
        `functualize.types.is_failure` with its own family rather than being
        told an answer computed under someone else's.
        """
        ...


DEFAULT_PARALLEL_TIMEOUT: float = 300.0
"""Seconds a batch of parallel jobs may run before the unfinished ones are
reported as :attr:`RunStatus.TIMEOUT` (T40).

Five minutes was hardcoded inside ``WiredInvoke.parallel``; it is a named
constant now because ``func builtin parallel --timeout`` has to be able to
override it and because a caller cannot reason about a number it cannot see.
"""


def _child_failed(status: RunStatus) -> bool:
    """Did an invoked child fail, as its parent sees it?

    The one answer behind the ``INVOKE_FAILURE`` hook, ``parallel``'s
    ``raise_on_failure`` and ``JobResult.raise_for_status()``: a child crosses a
    tool boundary into its parent, so it is :attr:`Family.TOOL`'s rule.
    ``SUCCESS``, ``SKIPPED`` and ``BLOCKED`` are not failures; ``TIMEOUT``,
    ``CANCELLED`` and ``UNKNOWN`` are, beside ``FAILURE`` and ``REFUSED``.
    """
    return is_failure(status, family=Family.TOOL)


def _with_metadata(result: JobResult, extra: Mapping[str, Any]) -> JobResult:
    """``result`` with ``extra`` merged over its metadata; nothing else changes.

    ``JobResult`` is frozen and gains no field for what ``invoke`` adds, so the
    additions ride the metadata — the ``_awaits_input`` keys and capture's
    ``emitted``/``writes``. One rebuild, so a field added to the result cannot
    be dropped by one of two hand-written copies.
    """
    return dataclasses.replace(result, metadata={**result.metadata, **extra})


@dataclass(frozen=True)
class InvokeResult:
    """Lightweight result type for job invocations via the Invoke capability.

    This is used as the return type when the full JobResult from
    functualize._engine.result is not available (e.g., in testing contexts).
    The actual Invoke implementation returns functualize._engine.result.JobResult.
    """

    success: bool
    return_value: Any = None
    exception: BaseException | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class Invoke:
    """Job-to-job invocation capability.

    Allows a job to invoke other jobs by name or function reference,
    run jobs in parallel, or introspect job schemas. The actual execution
    is delegated to the engine — this class raises NotImplementedError
    until wired.

    The engine replaces this stub with a fully-wired instance at runtime.
    ``parallel`` raises after collecting failed children by default;
    ``parallel(..., raise_on_failure=False)`` returns every result instead.
    This option belongs to ``parallel``, not to a single ``__call__``.
    """

    def __call__(
        self,
        job_or_fn: str | Callable[..., Any],
        *,
        config: BaseModel | None = None,
        awaits_input: type[BaseModel] | None = None,
        available_tools: list[str] | None = None,
        force_gate: bool = False,
        gate_strategy: GateStrategy | str | list[GateStrategy | str] | None = None,
        timeout: float | None = None,
        group_option_values: Mapping[str, Any] | None = None,
        capture: bool = False,
        **kwargs: Any,
    ) -> JobResult:
        """Invoke a job by name or function reference.

        Args:
            job_or_fn: Job name string or registered callable.
            config: Typed config (mutually exclusive with **kwargs).
            awaits_input: BaseModel subclass describing input the job needs;
                its JSON schema is attached to the result metadata for the
                caller (and drives gate resolution when gate params are set).
            available_tools: Restrict tool visibility at the gate (max 64).
            force_gate: Dispatch gate strategy even when fully resolved.
            gate_strategy: Override configured gate strategy for this invocation.
            timeout: Optional timeout in seconds.
            capture: Record what the child passes to its ``Stdout`` instead of
                writing it. The result's ``metadata["emitted"]`` holds the
                ``out.emit()`` values and ``metadata["writes"]`` the
                ``out.write()`` payloads, each a tuple in call order and as
                passed, ``None`` included; both are present (and empty when
                the child emitted nothing) under capture, and absent without
                it. Nothing the child records reaches stdout, at any
                ``--emit-format``, ``none`` included. Not transitive: a
                grandchild the child invokes without ``capture=True`` writes
                as usual. A child that times out returns ``TIMEOUT`` with what
                it recorded up to the deadline; anything later is discarded,
                and not written. The values are held by reference for as long
                as the result is kept, and are **not redacted** — secret
                masking applies to what is written, and nothing is. A control
                input: it never reaches the child as an argument.
            **kwargs: Arguments to pass to the job.

        A single invocation returns its JobResult whatever the child's
        outcome; call ``.raise_for_status()`` on it to raise
        ``JobFailedError`` when the child failed. For a batch, use
        ``parallel``; it raises on failed children by default and accepts
        ``raise_on_failure=False`` to return all results.

        Returns:
            A JobResult with status, return_value, exception, metadata.

        Raises:
            JobNotFoundError: If callable is not registered.
            ValueError: If both config and kwargs are provided.
            ValueError: If available_tools contains unregistered tool names.
            ValueError: If available_tools has more than 64 entries.
        """

        # --- Resolve job_or_fn ---
        self._resolve_job_name(job_or_fn)

        # --- Config-kwargs mutual exclusivity check ---
        if config is not None and kwargs:
            raise ValueError(
                "Cannot pass both 'config' and keyword arguments to invoke(). "
                "Use one or the other."
            )

        # --- Extract config fields as kwargs if config provided ---
        if config is not None:
            kwargs = config.model_dump()

        # --- Validate available_tools ---
        if available_tools is not None:
            if len(available_tools) > 64:
                raise ValueError(
                    f"available_tools must have at most 64 entries, "
                    f"got {len(available_tools)}"
                )
            self._validate_tool_names(available_tools)

        raise NotImplementedError(
            "Invoke capability is not wired. "
            "This instance must be replaced by the engine at runtime."
        )

    def parallel(
        self,
        jobs: Sequence[tuple[str | Callable[..., Any], dict[str, Any]]],
        *,
        timeout: float | None = None,
        raise_on_failure: bool = True,
    ) -> list[JobResult]:
        """Invoke 1-32 jobs concurrently, raising after failed children by default.

        Args:
            jobs: List of (job_or_fn, kwargs) tuples to execute concurrently.
            timeout: Seconds the batch may run before unfinished jobs are
                reported as timed out. ``None`` uses
                :data:`DEFAULT_PARALLEL_TIMEOUT`; ``<= 0`` waits indefinitely.
            raise_on_failure: Raise after collection if any child failed. Set
                to ``False`` to receive every result in input order.

        Returns:
            List of JobResult objects in the same order as input.

        Raises:
            ValueError: If more than 32 jobs are specified.
            RuntimeError: If a child failed and ``raise_on_failure`` is true.
        """
        if len(jobs) > 32:
            raise ValueError(
                f"Invoke.parallel accepts at most 32 jobs, got {len(jobs)}"
            )

        raise NotImplementedError(
            "Invoke.parallel is not wired. "
            "This instance must be replaced by the engine at runtime."
        )

    def schema(self, job_or_fn: str | Callable[..., Any]) -> JobDescriptor:
        """Retrieve the JobDescriptor for a job by name or function reference.

        Args:
            job_or_fn: Job name string or registered callable.

        Returns:
            A JobDescriptor for the referenced job.

        Raises:
            JobNotFoundError: If the callable/name is not registered.
        """
        raise NotImplementedError(
            "Invoke.schema is not wired. "
            "This instance must be replaced by the engine at runtime."
        )

    def _resolve_job_name(self, job_or_fn: str | Callable[..., Any]) -> str:
        """Resolve a job_or_fn argument to a job name string.

        If job_or_fn is a string, returns it directly.
        If job_or_fn is a callable, looks it up in the job registry's
        function-to-name mapping and returns the registered name.

        Args:
            job_or_fn: Job name string or registered callable.

        Returns:
            The resolved job name string.

        Raises:
            JobNotFoundError: If callable is not found in the registry.
        """
        from functualize._engine.errors import JobNotFoundError

        if isinstance(job_or_fn, str):
            return job_or_fn

        if callable(job_or_fn):
            # Look up the callable in the job registry's function-to-name map.
            # The stub implementation has no registry reference, so this will
            # raise JobNotFoundError. The wired engine implementation overrides
            # this behavior.
            raise JobNotFoundError(job_or_fn)

        raise TypeError(
            f"job_or_fn must be a str or callable, got {type(job_or_fn).__name__}"
        )

    def _validate_tool_names(self, tool_names: list[str]) -> None:
        """Validate that all tool names in the list are registered.

        The stub implementation has no tool registry reference, so this
        is a no-op. The wired engine implementation performs actual
        validation against the registered tool set.

        Args:
            tool_names: List of tool names to validate.

        Raises:
            ValueError: If any tool name is not registered.
        """
        # No-op in stub — the wired engine performs actual validation.
        pass


class WiredInvoke(Invoke):
    """Engine-connected Invoke capability with full execution wiring.

    Connects function-ref resolution to the job registry, wires gate
    parameters through to the gate resolution system, propagates
    invoke_depth and scope_id, and attaches awaits_input schema metadata
    to the result.

    This class is instantiated per-invocation by the execution engine's
    DI resolution and replaces the stub Invoke.

    Args:
        execution_engine: The JobExecutionEngine for job lookup and execution.
        gate_registry: The GateRegistry for gate resolution dispatch.
        invoke_depth: Current recursion depth of the parent context.
        max_invoke_depth: Maximum allowed recursion depth.
        workflow_scope: The WorkflowScope to propagate to child executions.
        cwd: Working directory propagated to child executions.
    """

    def __init__(
        self,
        execution_engine: JobExecutionEngine,
        gate_registry: GateRegistry | None = None,
        invoke_depth: int = 0,
        max_invoke_depth: int = 10,
        parallel_item_surface: RunSurface = "invoke.parallel",
        parent_request: Any = None,
        parent_run_id: str | None = None,
        workflow_scope: WorkflowScope | None = None,
        cwd: Path | None = None,
        run_context: Any | None = None,
        caps: dict[type, Any] | None = None,
    ) -> None:
        self._engine = execution_engine
        self._gate_registry = gate_registry
        self._invoke_depth = invoke_depth
        self._max_invoke_depth = max_invoke_depth
        # Which door the *items* of a `parallel()` batch came through. A job
        # calling `rc.invoke_parallel` fans out from inside a run, so its items
        # are `invoke.parallel`; `app.execute_parallel` — the seam for callers
        # that are not themselves jobs, `func builtin parallel` above all — is
        # the user launching those jobs, so its items are `app.parallel`.
        #
        # Depth cannot tell the two apart: a top-level job's RunContext and a
        # standalone `WiredInvoke` both sit at depth 0, so both put their items
        # at depth 1. That is what made `func builtin parallel a b` invisible to
        # `func builtin history` (STATUS #5) with no depth rule able to fix it.
        self._parallel_item_surface: RunSurface = parallel_item_surface
        # The request that asked for the run this capability belongs to. Its
        # delivery inputs travel to every child; see `JobExecutionEngine._nested`.
        self._parent_request: Any = parent_request
        #: The run that owns this capability — the parent of everything it
        #: invokes, including a parallel batch's items.
        self._parent_run_id: str | None = parent_run_id
        self._workflow_scope = workflow_scope
        self._cwd = cwd
        #: The run context this capability belongs to, for the INVOKE_* hooks.
        #:
        #: Two doors build a `WiredInvoke` and only one of them has a
        #: RunContext to hand: `rc._get_invoke()` passes itself, while the DI
        #: factory runs *during* parameter resolution, where the RunContext may
        #: not exist yet — a job writing `def j(inv: Invoke, rc: RunContext)`
        #: resolves `inv` first. So the DI door passes the live `caps` map and
        #: the lookup happens when a hook fires, by which time the map is
        #: filled. `TTY.ctx` resolves the same fact the same way and for the
        #: same reason; this was the one capability that captured it eagerly,
        #: so every INVOKE_START/END/FAILURE hook reached through a `inv:
        #: Invoke` parameter received `None` as its parent.
        self._explicit_rc = run_context
        self._caps = caps

    @property
    def _rc(self) -> Any | None:
        """The RunContext for this execution, or None outside a job."""
        if self._explicit_rc is not None:
            return self._explicit_rc
        if self._caps is None:
            return None
        from functualize._engine.capabilities.runcontext import RunContext

        return self._caps.get(RunContext)

    def _child_run_tags(self) -> dict[str, str | None]:
        """The start tags of a child that begins now.

        This run's own start tags, with the tags laid over them that the job
        passed on with ``rc.tag(..., children=True)``.
        """
        from functualize._engine.recording.live_tags import LiveTags

        tags = dict(getattr(self._parent_request, "run_tags", None) or {})
        live = self._caps.get(LiveTags) if self._caps is not None else None
        if live is not None:
            tags.update(live.passed_on())
        return tags

    def __call__(
        self,
        job_or_fn: str | Callable[..., Any],
        *,
        config: BaseModel | None = None,
        awaits_input: type[BaseModel] | None = None,
        available_tools: list[str] | None = None,
        force_gate: bool = False,
        gate_strategy: GateStrategy | str | list[GateStrategy | str] | None = None,
        timeout: float | None = None,
        group_option_values: Mapping[str, Any] | None = None,
        capture: bool = False,
        **kwargs: Any,
    ) -> JobResult:
        """Invoke a job by name or function reference (engine-wired).

        Performs full validation, function-ref resolution via job registry,
        gate dispatch, depth tracking, and scope propagation before
        delegating execution to the engine. When ``awaits_input`` is set,
        the model's JSON schema is attached to the result metadata.
        """
        from functualize._events.hooks import HookEvent
        from functualize._types.errors import JobNotFoundError, RecursionLimitError

        # --- Resolve job_or_fn ---
        job_name = self._resolve_job_name(job_or_fn)

        # --- Config-kwargs mutual exclusivity check ---
        if config is not None and kwargs:
            raise ValueError(
                "Cannot pass both 'config' and keyword arguments to invoke(). "
                "Use one or the other."
            )

        # --- Extract config fields as kwargs if config provided ---
        if config is not None:
            kwargs = config.model_dump()

        # --- Validate available_tools ---
        if available_tools is not None:
            if len(available_tools) > 64:
                raise ValueError(
                    f"available_tools must have at most 64 entries, "
                    f"got {len(available_tools)}"
                )
            self._validate_tool_names(available_tools)

        # --- Validate timeout ---
        if timeout is not None and timeout < 0.1:
            raise ValueError(f"Timeout must be at least 0.1 seconds, got {timeout}")

        # --- Check invoke_depth against max_invoke_depth ---
        if self._invoke_depth >= self._max_invoke_depth:
            raise RecursionLimitError(
                self._invoke_depth, self._max_invoke_depth, job_name
            )

        # --- Look up registered job ---
        try:
            registered_job = self._engine.get_job(job_name)
        except (KeyError, JobNotFoundError) as exc:
            # C5: a strictly colliding name is declared, not mistyped. It has
            # no registration to look up, so this is the only place the
            # caller can learn why — and the finding's message, naming both
            # definitions and both files, is the answer. Every other unknown
            # name keeps the failure it raised.
            message = self._strict_collision_message(job_name)
            if message is None:
                raise
            raise JobNotFoundError(job_name, message=message) from exc
        # From here the resolved name is the one of record. `job_name` is
        # whatever the caller typed; hooks, gate context and the state store
        # all describe the job that *ran*, and an observer cannot correlate
        # `child_job` with a scope keyed `child-job`.
        job_name = registered_job.name
        child_depth = self._invoke_depth + 1

        # --- Gate dispatch: if force_gate or gate_strategy specified ---
        if (
            (force_gate or gate_strategy is not None)
            and self._gate_registry is not None
            and awaits_input is not None
        ):
            # Use awaits_input as the model class for gate resolution
            try:
                resolved = self._gate_registry.resolve_gate(
                    awaits_input,
                    force_gate=force_gate,
                    gate_strategy=gate_strategy,
                    resolved_fields=kwargs if kwargs else None,
                    workflow_context={
                        "job_name": job_name,
                        "invoke_depth": child_depth,
                        "scope_id": (
                            self._workflow_scope.scope_id
                            if self._workflow_scope
                            else None
                        ),
                    },
                    gate_name=job_name,
                    run_request=self._parent_request,
                )
            except Exception:
                # Gate resolution errors propagate to caller
                raise

            # Use what the gate resolved. This was discarded: the call ran
            # purely for its side effects and the child job then executed with
            # the *original* kwargs, so a gate that successfully collected
            # input threw the answer away and the job never saw it. An
            # explicitly-passed argument still wins — a caller naming a value
            # is not overridden by a gate that filled the same field.
            if resolved is not None:
                for field, value in resolved.model_dump().items():
                    kwargs.setdefault(field, value)

        # --- Fire INVOKE_START hook ---
        hook_registry = self._engine._hook_registry
        hooks = hook_registry._global_hooks.get(HookEvent.INVOKE_START, [])
        for hook in hooks:
            try:
                hook(self._rc, job_name, kwargs, child_depth)
            except Exception as e:
                logger.error(f"INVOKE_START hook raised: {e}")

        # --- Execute child job via engine ---
        parent_scope = self._workflow_scope
        # The child's `Stdout` appends here instead of writing (`_make_stdout`);
        # `nested_request` resets it a hop further down, so it is not transitive.
        record = EmissionRecord() if capture else None
        child_tags = self._child_run_tags()
        # What the parent receives. Filled at the deadline when the child times
        # out — the thread cannot be stopped, and what it records afterwards
        # is discarded — otherwise once the child has returned.
        captured: dict[str, Any] | None = None

        def _captured(source: EmissionRecord) -> dict[str, Any]:
            nonlocal captured
            if captured is None:
                captured = {
                    "emitted": tuple(source.emitted),
                    "writes": tuple(source.writes),
                }
            return captured

        def _do_execute() -> JobResult:
            # Surface `invoke` (contracts §5). parent_scope is carried
            # unchanged: a child joins the parent's workflow scope.
            return self._engine.run(
                nested_request(
                    self._parent_request,
                    job_name=job_name,
                    surface="invoke",
                    kwargs=kwargs,
                    # `None` means **inherit** — the behaviour every call had
                    # before this parameter existed, and what a call that says
                    # nothing still gets. A mapping overrides for this one call
                    # (AC-7, AC-8; STATUS #17). It is a *control input*, so it
                    # rides its own field rather than `kwargs`, where it would
                    # arrive at the child as a job argument literally named
                    # `group_option_values`.
                    group_option_values=group_option_values,
                    parent_scope=parent_scope,
                    run_tags=child_tags,
                    invoke_depth=child_depth,
                    parent_run_id=self._parent_run_id,
                    cwd=self._cwd,
                    job_directory=registered_job.job_directory,
                    capture=record,
                    input_collector=(
                        self._parent_request.input_collector
                        if (
                            self._parent_request is not None
                            and self._parent_request.input_collector is not None
                            and parent_scope is self._parent_request.parent_scope
                        )
                        else None
                    ),
                )
            )

        if timeout is not None:
            result = self._execute_with_timeout(
                _do_execute,
                job_name,
                timeout,
                on_timeout=(
                    (lambda: _captured(record)) if record is not None else None
                ),
            )
        else:
            result = _do_execute()

        # --- Handle awaits_input metadata ---
        if awaits_input is not None:
            result = _with_metadata(
                result,
                {
                    "_awaits_input": True,
                    "_input_schema": awaits_input.model_json_schema(),
                    "_available_tools": available_tools,
                },
            )

        # --- Handle capture metadata ---
        if record is not None:
            result = _with_metadata(result, _captured(record))

        # --- Fire INVOKE_FAILURE hook ---
        # The hook, `parallel` and `raise_for_status()` ask one question, so a
        # child that timed out or was cancelled is a failure to all three. A
        # hand-kept tuple here let a refused child, and later a timed-out one,
        # pass the hook silently while the parent's own check raised.
        if _child_failed(result.status):
            failure_hooks = hook_registry._global_hooks.get(
                HookEvent.INVOKE_FAILURE, []
            )
            for hook in failure_hooks:
                try:
                    hook(self._rc, job_name, child_depth, result)
                except Exception as e:
                    logger.error(f"INVOKE_FAILURE hook raised: {e}")

        # --- Fire INVOKE_END hook ---
        end_hooks = hook_registry._global_hooks.get(HookEvent.INVOKE_END, [])
        for hook in end_hooks:
            try:
                hook(self._rc, job_name, child_depth, result)
            except Exception as e:
                logger.error(f"INVOKE_END hook raised: {e}")

        # Re-raise BaseException subclasses that are not regular Exceptions
        if (
            result.exception is not None
            and isinstance(result.exception, BaseException)
            and not isinstance(result.exception, Exception)
        ):
            raise result.exception

        return result

    def parallel(
        self,
        jobs: Sequence[tuple[str | Callable[..., Any], dict[str, Any]]],
        *,
        timeout: float | None = None,
        observer: ParallelObserver | None = None,
        raise_on_failure: bool = True,
    ) -> list[JobResult]:
        """Invoke 1-32 jobs concurrently, raising after failed children by default.

        Resolves function references to job names and executes each job
        with independent context via the engine.

        Args:
            jobs: ``(job_or_fn, kwargs)`` pairs, at most 32.
            timeout: Seconds the batch may run before unfinished jobs are
                reported as :attr:`RunStatus.TIMEOUT`. ``None`` uses
                :data:`DEFAULT_PARALLEL_TIMEOUT`; ``<= 0`` waits indefinitely.
            observer: Notified **on the worker thread**, around each job. Only
                this method knows which thread is running which job, and that
                binding is the whole basis of per-job output attribution
                (``func builtin parallel --output grouped|prefixed``); a caller
                cannot reconstruct it from the returned results.
            raise_on_failure: Raise after collection when a child has a failed
                tool status — the statuses ``JobResult.raise_for_status()``
                raises for. Set to ``False`` to receive all ordered results and
                check each with ``raise_for_status()``.

        Returns:
            One JobResult per input, in input order, when no child failed or
            ``raise_on_failure`` is false.

        Raises:
            RuntimeError: Names every failed position, job and status; chains
                the first failed child's exception when available.
        """
        results = _ParallelBatch(self).run(jobs, timeout=timeout, observer=observer)
        if raise_on_failure:
            failed = [
                (index, result)
                for index, result in enumerate(results, start=1)
                if _child_failed(result.status)
            ]
            if failed:
                details = ", ".join(
                    f"#{index} {result.job_name or str(jobs[index - 1][0])!r} "
                    f"({result.status.value})"
                    for index, result in failed
                )
                cause = next(
                    (result.exception for _, result in failed if result.exception),
                    None,
                )
                raise RuntimeError(f"Parallel batch failed: {details}") from cause
        return results

    def schema(self, job_or_fn: str | Callable[..., Any]) -> JobDescriptor:
        """Retrieve the JobDescriptor for a job by name or function reference."""
        job_name = self._resolve_job_name(job_or_fn)
        # The descriptor belongs to the host: asked for, not reached through.
        host = self._engine.host
        if host is not None:
            descriptor = host.get_descriptor(job_name)
            if descriptor is not None:
                return descriptor
        # Fallback: construct a minimal descriptor from RegisteredJob
        registered_job = self._engine.get_job(job_name)
        from functualize._types.descriptors import JobDescriptor as _JobDescriptor

        return _JobDescriptor(
            name=registered_job.name,
            group=registered_job.group,
            function=registered_job.function,
            docstring=registered_job.function.__doc__,
            parameters=[],
            source=registered_job.module_path,
            metadata={},
            module_path=registered_job.module_path,
            source_file="",
            source_mtime=0.0,
            content_hash="",
        )

    def _lazy_descriptor(self, name: str, fn: Any) -> Any | None:
        """The ``JobDescriptor`` behind a still-lazy entry, without importing it.

        A ``LazyJobFunction`` wraps the descriptor it was registered from, so
        its fields (``source_file``, ``python_name``, ``owner_class``) are
        readable without materializing the entry. The engine host's descriptor
        lookup is the same non-materializing read and stands in when the entry
        does not carry its own descriptor. Returns ``None`` when neither yields
        one; the caller then treats the entry as having no comparable site.
        """
        descriptor = getattr(fn, "descriptor", None)
        if descriptor is not None:
            return descriptor
        host = getattr(self._engine, "host", None)
        if host is None:
            return None
        get_descriptor = getattr(host, "get_descriptor", None)
        return get_descriptor(name) if get_descriptor is not None else None

    def _resolve_job_name(self, job_or_fn: str | Callable[..., Any]) -> str:
        """Resolve job_or_fn using the engine's job registry.

        If job_or_fn is a string, returns it directly.
        If job_or_fn is a callable, looks it up in the engine's registered
        jobs by matching function references.
        """
        from functualize._engine.errors import JobNotFoundError

        if isinstance(job_or_fn, str):
            return job_or_fn

        if callable(job_or_fn):
            # Search the engine's registered jobs for this callable
            for name, entry in self._engine._registered_jobs.items():
                if entry.function is job_or_fn:
                    return name
                # Also check if the callable has __wrapped__ pointing to
                # the registered function (decorator chains)
                original = getattr(entry.function, "__wrapped__", None)
                if original is not None and original is job_or_fn:
                    return name
                # Check the reverse: caller's function may be wrapped
                caller_original = getattr(job_or_fn, "__wrapped__", None)
                if caller_original is not None and caller_original is entry.function:
                    return name

            # Lazy fallback, two passes over lazy entries only (live
            # registrations keep strict identity above). A lazy entry whose
            # descriptor names a real file is matched by definition site, never
            # by module/qualname; only a lazy entry with no filesystem source
            # (a discovery provenance marker) takes the module/qualname pass.
            # The one-way rule — a real-source entry never falls through to the
            # module pass after a site miss — is what stops one file's lazy job
            # from resolving another same-named file's entry (UC-4). Neither
            # pass materializes an entry: the descriptor fields it reads are
            # present on a still-lazy registration.
            from functualize._primitives.job_identity import (
                callable_site,
                descriptor_site,
                real_source_path,
            )
            from functualize._types.errors import AmbiguousJobError

            fn_site = callable_site(job_or_fn)
            fn_module = getattr(job_or_fn, "__module__", None)
            fn_qualname = getattr(job_or_fn, "__qualname__", None)
            fn_label = str(fn_qualname or getattr(job_or_fn, "__name__", job_or_fn))

            site_matches: list[str] = []
            module_matches: list[str] = []
            for name, entry in self._engine._registered_jobs.items():
                fn = entry.function
                if not getattr(fn, "__functualize_lazy__", False):
                    continue
                descriptor = self._lazy_descriptor(name, fn)
                if (
                    descriptor is not None
                    and real_source_path(descriptor.source_file) is not None
                ):
                    # Real filesystem source: site pass only. A site miss is a
                    # miss — never a module/qualname match (the one-way rule).
                    if fn_site is not None and descriptor_site(descriptor) == fn_site:
                        site_matches.append(name)
                    continue
                # Source-less lazy entry: module/qualname pass (entry points).
                if (
                    fn_module
                    and fn_qualname
                    and fn.__module__ == fn_module
                    and fn.__qualname__ == fn_qualname
                ):
                    module_matches.append(name)

            # Site pass first: real-file lazy entries.
            if len(site_matches) == 1:
                return site_matches[0]
            if len(site_matches) > 1:
                raise AmbiguousJobError(fn_label, sorted(site_matches))
            # Module/qualname pass, reachable only for source-less entries.
            if len(module_matches) == 1:
                return module_matches[0]
            if len(module_matches) > 1:
                raise AmbiguousJobError(fn_label, sorted(module_matches))
            raise JobNotFoundError(job_or_fn)

        raise TypeError(
            f"job_or_fn must be a str or callable, got {type(job_or_fn).__name__}"
        )

    def _strict_collision_message(self, job_name: str) -> str | None:
        """Discovery's refusal for a name no claimant registered, or ``None``.

        A strict collision — a class job and at least one other definition
        claiming the same name — registers neither claimant, so the engine
        registry has nothing under the name at all. The finding already names
        every definition and its file, and that text is the contract; a bare
        "not found in engine registry" would send the caller hunting for a
        typo in a name they declared.

        Reached by attribute access rather than import: ``_engine`` and
        ``_discovery`` are peers, and reading the finding's own message here
        is cheaper than a port member that only this one refusal would use.
        """
        host = getattr(self._engine, "host", None)
        pipeline = getattr(host, "_resolution_pipeline", None)
        findings: list[Any] = []
        for entry in getattr(pipeline, "_providers", ()) or ():
            provider = getattr(entry, "provider", entry)
            findings.extend(getattr(provider, "discovery_failures", ()) or ())
        findings.extend(getattr(pipeline, "collisions", ()) or ())
        for finding in findings:
            detail = getattr(finding, "collision", None)
            if getattr(detail, "canonical_name", None) != job_name:
                continue
            if not (getattr(detail, "claimants", ()) or ()):
                continue
            message = str(getattr(finding, "message", "") or "")
            if message:
                return message
        return None

    def _execute_with_timeout(
        self,
        execute_fn: Callable[[], Any],
        job_name: str,
        timeout: float,
        *,
        on_timeout: Callable[[], object] | None = None,
    ) -> JobResult:
        """Execute a job with a timeout.

        ``on_timeout`` runs at the deadline, before this waits for the worker
        thread to finish — it is the only moment that is still "up to the
        timeout".
        """
        from functualize._types.descriptors import JobResult as _JobResult
        from functualize._types.enums import RunStatus

        start_time = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(execute_fn)
            try:
                return cast("JobResult", future.result(timeout=timeout))
            except concurrent.futures.TimeoutError:
                elapsed_ms = (time.perf_counter() - start_time) * 1000
                if on_timeout is not None:
                    on_timeout()
                return _JobResult(
                    status=RunStatus.TIMEOUT,
                    duration_ms=elapsed_ms,
                    return_value=None,
                    exception=TimeoutError(
                        f"Job '{job_name}' exceeded timeout of {timeout}s"
                    ),
                    job_name=job_name,
                )


class _ParallelBatch:
    """Execute one parallel batch using a wired invocation's run context."""

    def __init__(self, invoke: WiredInvoke) -> None:
        self._invoke = invoke

    def run(
        self,
        jobs: Sequence[tuple[str | Callable[..., Any], dict[str, Any]]],
        *,
        timeout: float | None = None,
        observer: ParallelObserver | None = None,
    ) -> list[JobResult]:
        """Invoke 1-32 jobs concurrently, returning results in input order.

        Resolves function references to job names and executes each job
        with independent context via the engine.

        Args:
            jobs: ``(job_or_fn, kwargs)`` pairs, at most 32.
            timeout: Seconds the batch may run before unfinished jobs are
                reported as :attr:`RunStatus.TIMEOUT`. ``None`` uses
                :data:`DEFAULT_PARALLEL_TIMEOUT`; ``<= 0`` waits indefinitely.
            observer: Notified **on the worker thread**, around each job. Only
                this method knows which thread is running which job, and that
                binding is the whole basis of per-job output attribution
                (``func builtin parallel --output grouped|prefixed``); a caller
                cannot reconstruct it from the returned results.

        Returns:
            One JobResult per input, in input order.
        """
        from functualize._types.descriptors import JobResult as _JobResult
        from functualize._types.enums import RunStatus
        from functualize._types.errors import RecursionLimitError

        if len(jobs) == 0:
            return []

        if len(jobs) > 32:
            raise ValueError(
                f"Invoke.parallel accepts at most 32 jobs, got {len(jobs)}"
            )

        child_depth = self._invoke._invoke_depth + 1
        budget = DEFAULT_PARALLEL_TIMEOUT if timeout is None else timeout
        # Once for the batch, so that every job of it gets the same tags.
        child_tags = self._invoke._child_run_tags()

        def _execute_single(
            index: int, job_or_fn: str | Callable[..., Any], kwargs: dict[str, Any]
        ) -> tuple[int, JobResult]:
            """Execute a single job in its own thread."""
            # Resolve job name
            try:
                job_name = self._invoke._resolve_job_name(job_or_fn)
            except Exception as e:
                return (
                    index,
                    _JobResult(
                        status=RunStatus.FAILURE,
                        duration_ms=0.0,
                        return_value=None,
                        exception=e,
                        job_name=str(job_or_fn),
                    ),
                )

            # From here on the job has a name, so its output can be attributed.
            # Wrapped in try/finally rather than paired by hand: every remaining
            # return path below is an *error* path, and an observer left holding
            # a claimed thread would swallow that job's output entirely — the
            # one case where seeing the output matters most.
            if observer is not None:
                observer.claim(job_name)
            outcome: tuple[int, JobResult] | None = None
            try:
                outcome = _run(index, job_or_fn, job_name, kwargs)
                return outcome
            finally:
                if observer is not None:
                    # The **status**, not a verdict on it. Deciding here would
                    # be the engine making a delivery decision: this callback is
                    # reached only through an observer, the only observer is
                    # `_cli/parallel_output.py`, and the thing it controls is a
                    # `::error::` annotation in a CI log. An engine function
                    # whose sole purpose is to answer a CLI question.
                    #
                    # It had its own copy of the not-a-failure set, and the copy
                    # disagreed with the one `func builtin parallel` uses for
                    # its exit code — so a batch where a job paused at a gate
                    # exited 5 *and* logged no `::error::` for the job that
                    # paused. Two answers about BLOCKED inside one command,
                    # which is the divergence this feature exists to end.
                    #
                    # `None` means `_run` raised, which nothing below is
                    # supposed to do. It is reported as UNKNOWN rather than
                    # swallowed, and every family reads UNKNOWN as a failure.
                    observer.release(
                        job_name,
                        status=(
                            outcome[1].status
                            if outcome is not None
                            else RunStatus.UNKNOWN
                        ),
                    )

        def _run(
            index: int,
            job_or_fn: str | Callable[..., Any],
            job_name: str,
            kwargs: dict[str, Any],
        ) -> tuple[int, JobResult]:
            """The body of one parallel job, once its name is known."""

            # Check recursion limit
            if child_depth > self._invoke._max_invoke_depth:
                return (
                    index,
                    _JobResult(
                        status=RunStatus.FAILURE,
                        duration_ms=0.0,
                        return_value=None,
                        exception=RecursionLimitError(
                            child_depth, self._invoke._max_invoke_depth, job_name
                        ),
                        job_name=job_name,
                    ),
                )

            try:
                registered_job = self._invoke._engine.get_job(job_name)
            except Exception as e:
                return (
                    index,
                    _JobResult(
                        status=RunStatus.FAILURE,
                        duration_ms=0.0,
                        return_value=None,
                        exception=e,
                        job_name=job_name,
                    ),
                )

            try:
                # Surface `invoke.parallel` (contracts §5).
                #
                # **The scope object travels; the scope id does not.** An
                # earlier spec pinned "parallel jobs are independent — no
                # shared scope" and implemented it by passing
                # `parent_scope=None`, which conflated two things that
                # capability-duality/T3 had to separate anyway: the *id* names
                # which step records and gates a walk replays, and the *object*
                # is where the run's shared state lives. Independence is about
                # the records — two batch items must not memoize each other's
                # steps or resume into one another's gates — and it is fully
                # preserved by `nested_request` resetting `workflow_scope_id`,
                # which it does by default.
                #
                # Withholding the object as well meant a batch item had nowhere
                # to write. Under the old in-memory store that was invisible:
                # the item got a private dict, wrote to it, and the data went
                # nowhere with no error. Once state became durable the same
                # code raised instead — which is the bug becoming honest, not a
                # new one. A batch item is part of the run the user started, so
                # it stores state there.
                result = self._invoke._engine.run(
                    nested_request(
                        self._invoke._parent_request,
                        job_name=job_name,
                        surface=self._invoke._parallel_item_surface,
                        kwargs=kwargs,
                        parent_scope=self._invoke._workflow_scope,
                        run_tags=child_tags,
                        # Independent *scopes*, one parent *run*: the batch
                        # items are the children the run log most needs to
                        # place, and they run on worker threads where a
                        # ContextVar would be empty.
                        parent_run_id=self._invoke._parent_run_id,
                        invoke_depth=child_depth,
                        cwd=self._invoke._cwd,
                        job_directory=registered_job.job_directory,
                        input_collector=None,
                    )
                )
                return (index, result)
            except Exception as e:
                return (
                    index,
                    _JobResult(
                        status=RunStatus.FAILURE,
                        duration_ms=0.0,
                        return_value=None,
                        exception=e,
                        job_name=job_name,
                    ),
                )

        results: list[tuple[int, JobResult]] = []
        seen: set[int] = set()

        def _collect(idx: int, job_or_fn: Any, future: Any) -> None:
            """Record a finished future's outcome under ``idx``."""
            seen.add(idx)
            try:
                results.append(future.result())
            except Exception as exc:
                results.append(
                    (
                        idx,
                        _JobResult(
                            status=RunStatus.FAILURE,
                            duration_ms=0.0,
                            return_value=None,
                            exception=exc,
                            job_name=str(job_or_fn),
                        ),
                    )
                )

        # Not a `with` block: `ThreadPoolExecutor.__exit__` shuts down with
        # `wait=True`, so a timed-out batch would block here until the very job
        # it gave up on finished — the timeout would report correctly and then
        # not return. Shutting down with `wait=False` lets the call return on
        # time. Threads cannot be interrupted, so a job already running still
        # runs to completion in the background; that is a Python limitation,
        # not a choice, and it is why `cancel_futures` (which only stops jobs
        # that never started) is passed alongside.
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=32)
        try:
            futures: dict[
                concurrent.futures.Future[tuple[int, Any]],
                tuple[int, str | Callable[..., Any]],
            ] = {}

            for idx, (job_or_fn, kwargs) in enumerate(jobs):
                future = executor.submit(_execute_single, idx, job_or_fn, kwargs)
                futures[future] = (idx, job_or_fn)

            started = time.monotonic()
            try:
                # The timeout belongs on `as_completed`, not on `future.result()`.
                # It used to sit on the latter, inside this loop — where it could
                # never fire, because `as_completed` only ever yields futures that
                # have *already* finished. `--timeout` would have been decorative.
                for future in concurrent.futures.as_completed(
                    futures, timeout=budget if budget > 0 else None
                ):
                    idx, job_or_fn = futures[future]
                    _collect(idx, job_or_fn, future)
            except concurrent.futures.TimeoutError:
                elapsed_ms = (time.monotonic() - started) * 1000
                for future, (idx, job_or_fn) in futures.items():
                    if idx in seen:
                        continue
                    # A future can finish between the timeout firing and this
                    # sweep. Its real result is better than a timeout we would
                    # be inventing, so it is collected rather than overwritten.
                    if future.done():
                        _collect(idx, job_or_fn, future)
                        continue
                    future.cancel()
                    results.append(
                        (
                            idx,
                            _JobResult(
                                status=RunStatus.TIMEOUT,
                                duration_ms=elapsed_ms,
                                return_value=None,
                                exception=TimeoutError(
                                    f"Job '{job_or_fn}' exceeded the "
                                    f"{budget:g}s parallel timeout"
                                ),
                                job_name=str(job_or_fn),
                            ),
                        )
                    )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        results.sort(key=lambda x: x[0])
        return [r for _, r in results]


# ── Registry entry (ADR-014) ───────────────────────────────────────────────


def _make_invoke(ctx: Any) -> WiredInvoke:
    """Wire Invoke to the engine with depth tracking, gates, and scope."""
    return WiredInvoke(
        execution_engine=ctx.engine,
        gate_registry=ctx.engine._gate_registry,
        # `ctx` is a CapabilityContext; the ExecutionContext — and the request
        # that asked for this run — is one hop in at `ctx.context`. Reading
        # `ctx.request` returns None and the children silently take defaults,
        # which is how `--emit-format none` stopped reaching an invoked child.
        parent_request=getattr(ctx.context, "request", None),
        # Same hop, same reason: the run that owns this capability is the parent
        # of everything it invokes. Read off the ExecutionContext rather than a
        # `ContextVar`, because `parallel` hands items to worker threads where a
        # context variable would be empty — and those items are exactly the
        # children the run log most needs to place.
        parent_run_id=getattr(ctx.context, "run_id", None),
        invoke_depth=ctx.context.invoke_depth,
        max_invoke_depth=ctx.engine.max_invoke_depth,
        workflow_scope=ctx.context.parent_scope,
        cwd=ctx.context.cwd,
        # Lazily, not `ctx.context.capabilities`: this factory runs while that
        # map is still being filled, and the RunContext may land after it.
        caps=ctx.caps,
    )


CAPABILITY = CapabilitySpec(
    name="Invoke",
    rc_accessor="_get_invoke",
    type=Invoke,
    factory=_make_invoke,
)
