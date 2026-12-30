"""Job execution engine — single execution path for all entry points.

Provides JobExecutionEngine which handles the complete execution lifecycle:
RunContext-equivalent context creation, DI resolution, hook invocation,
middleware wrapping, and structured result capture.

Only imports from `_types/`, `_primitives/`, `_events/`, and stdlib.
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import logging
import sys
import time
import types
import weakref
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Literal,
    Union,
    cast,
    get_args,
    get_origin,
)

from pydantic import ValidationError

from functualize._engine.context import ExecutionContext
from functualize._engine.dependency_runner import DependencyRunner
from functualize._engine.input_preparation import (
    InputPreparationService,
    PreparationFinding,
    PreparationOutcome,
    PreparedInputValues,
    PreparedTokenError,
)
from functualize._engine.missing_value import MissingValueError
from functualize._engine.recording.live_tags import LiveTags
from functualize._engine.recording.run_recorder import RunRecorder
from functualize._engine.recording.run_tags import run_tag_entries, valued_tags
from functualize._engine.resolution import ResolutionPlan, build_resolution_plan
from functualize._engine.workflow_orchestrator import WorkflowOrchestrator
from functualize._engine.workflow_validation import first_async_step
from functualize._events import EventBus, HookEvent, HookRegistry
from functualize._events.run_log import pop_run, push_run
from functualize._primitives import DIRegistry, MissingProviderError
from functualize._primitives.argument_binding import ArgumentBinder, BindRefusal
from functualize._primitives.async_functions import (
    is_async_function,
    is_unstarted_async,
)
from functualize._primitives.capability_names import INJECTED_PARAM_TYPE_NAMES
from functualize._primitives.parameter_contract import build_contracts
from functualize._types import AmbiguousJobError, JobResult, RunStatus
from functualize._types import run_request as _rr
from functualize._types.annotations import resolved_hints
from functualize._types.errors import AsyncJobError, RunStopped
from functualize._types.functualize_settings import SHELL_PROGRAM, SHELL_SUDO_PASSWORD
from functualize._types.outcome import RAISED_BY_JOB
from functualize._types.parameter_contract import Verdict
from functualize._types.redaction import redacted_snapshot

NoneType = type(None)

if TYPE_CHECKING:
    from functualize._engine.middleware import ExecutionMiddlewareChain
    from functualize._engine.result import RegisteredJob
    from functualize._types.descriptors import JobDescriptor
    from functualize._types.group_options import GroupOptions
    from functualize._types.interactivity import PromptCollector
    from functualize._types.persistence import RuntimeStore
    from functualize._types.protocols import (
        EngineHost,
        StoreSubstrate,
        VaultReaderFactory,
    )
    from functualize._types.run_request import RunControlPort, RunRequest

logger = logging.getLogger(__name__)


def _per_invocation_types() -> set[type]:
    """The capability types the engine instantiates per invocation.

    Derived from the capability registry (ADR-014), not restated here. It was
    restated here, and there were two lists — the resolution plan's ("is this
    parameter resolvable?") and the resolver's ("instantiate it") — so a type
    present in one but not the other resolved to nothing, with no error.

    Returns a fresh mutable set because both callers add the dynamic
    ``JobConfigView`` type to it.
    """
    from functualize._engine.capabilities.registry import PER_INVOCATION_TYPES

    return set(PER_INVOCATION_TYPES)


def _injection_annotation(annotation: Any) -> tuple[Any, str | None, bool]:
    """Unwrap a live annotation for resolving a contract-declared injection."""
    from functualize._primitives.di import Provide

    optional = False
    if get_origin(annotation) in (Union, types.UnionType):
        args = [arg for arg in get_args(annotation) if arg is not NoneType]
        if len(args) == 1 and len(get_args(annotation)) == 2:
            annotation, optional = args[0], True
    qualifier = None
    if get_origin(annotation) is Annotated:
        annotation, *metadata = get_args(annotation)
        qualifier = next(
            (item.qualifier for item in metadata if isinstance(item, Provide)), None
        )
    return annotation, qualifier, optional


class _MinimalConfigView:
    """Minimal config view stub for engine usage without injected factory.

    Satisfies the basic interface expected by RunContext when no
    config_view_factory is provided (test scenarios).
    """

    def __init__(self, section_prefix: str = "") -> None:
        self._prefix = section_prefix

    def get(self, key: str, default: Any = None) -> Any:
        return default

    def set_prefix(self, prefix: str) -> None:
        self._prefix = prefix


def _result_failure(result: Any) -> BaseException | None:
    """The exception a JobResult represents, or None if it succeeded.

    The lifecycle swallows a job's exception into the result, so retry has to
    read failure off the result rather than wait for a raise that never comes.
    """
    if getattr(result, "status", None) is RunStatus.SUCCESS:
        return None
    exception = getattr(result, "exception", None)
    if isinstance(exception, BaseException):
        return exception
    return RuntimeError(f"job failed with status {getattr(result, 'status', None)}")


def _failure_to_retry(
    context: ExecutionContext,
) -> Callable[[Any], BaseException | None]:
    """How retry reads a result. A run that was stopped never starts again."""

    def failure_of(result: Any) -> BaseException | None:
        control = context.request.control if context.request else None
        if control is not None and control.reason is not None:
            return None
        return _result_failure(result)

    return failure_of


def _may_save(request: RunRequest) -> bool:
    """Whether the run may still be saved; not once ``func`` is being killed."""
    return request.tree is None or request.tree.may_save()


def _call_recording_escape(
    job_name: str,
    function: Callable[..., Any],
    call_kwargs: dict[str, Any],
    escaped: list[BaseException],
    control: RunControlPort | None = None,
) -> Any:
    """Call the job function, remembering any exception that leaves the call.

    This is the one place a job body runs, so it is the one place that *knows*
    an exception is the job's own. Everything around it — execution
    middleware, hooks, the engine — raises into the same ``except`` in
    :meth:`JobExecutionEngine._execute_with_lifecycle`, where the exception
    alone cannot say where it came from. A list rather than one slot because a
    middleware may call the job more than once.

    ``control`` is the host's way to stop the job; it may interrupt this call
    and nothing else.
    """
    try:
        if control is None:
            result = function(**call_kwargs)
        else:
            result = control.call(function, call_kwargs)
        if is_unstarted_async(result):
            # A decorator that forwards the call hides an async function from
            # the check before the run. Closing the coroutine keeps Python's
            # "never awaited" warning from following the real error.
            if inspect.iscoroutine(result):
                result.close()
            raise AsyncJobError(job_name)
        return result
    except BaseException as exc:
        escaped.append(exc)
        raise


def _mark_raised_by_job(
    metadata: dict[str, Any],
    exception: BaseException,
    escaped: list[BaseException],
) -> None:
    """Set ``RAISED_BY_JOB`` iff ``exception`` is one the job call let escape.

    Identity, not equality or type: a middleware that substitutes its own
    exception, or raises one of the same class, is not the job. Otherwise the
    key is *removed*, so a value carried in from ``RunContext`` metadata cannot
    claim a failure the job did not raise.
    """
    if any(exception is e for e in escaped):
        metadata[RAISED_BY_JOB] = True
    else:
        metadata.pop(RAISED_BY_JOB, None)


class JobExecutionEngine:
    """Executes jobs with full lifecycle: DI resolution, hooks, middleware.

    This is the single execution path shared by CLI invocations, rc.invoke(),
    and the standalone CLI. All entry points delegate here.

    The engine:
    1. Builds an ExecutionContext for the invocation
    2. Resolves DI parameters from the registry + per-invocation capabilities
    3. Fires lifecycle hooks (pre-execute, before_job, after_success/failure, teardown)
    4. Wraps execution in middleware chain
    5. Returns a structured JobResult

    Args:
        di_registry: The application's DI registry for type resolution.
        hook_registry: Hook registry for lifecycle event dispatch.
        middleware_chain: Middleware chain for job execution wrapping.
        event_bus: EventBus for structured event emission.
        max_invoke_depth: Maximum recursion depth for nested invokes. Only
            consulted when no host is given — a host answers for itself.
        host: The app this engine belongs to, as the narrow port declared in
            ``functualize._types.protocols.EngineHost``. Everything the engine
            needs from outside comes through it, read live rather than copied
            into a field a later boot step has to remember to update. None
            means the engine was built without an app (embedding, unit tests);
            every host-backed accessor then answers as absent — except
            :attr:`fresh_root`, which has no honest absent answer and raises.
        fresh_root: Where this project's derived state lives, for an engine
            built with *no* host. Ignored when a host is given: the host
            answers that question, and a second answer is how the kernel came
            to ask the operating system three different ways.
        runtime_store: The runtime store ``_app`` selected at boot step 6.5
            (runtime-persistence-ports/T11) — the engine receives its storage, it does not
            discover it.
        substrate: The substrate that store was selected over. The freshness
            ledger and the scope records still speak ``StoreSubstrate``
            (D-9), so it arrives beside the store rather than inside it.

        ``runtime_store`` and ``substrate`` are keyword-only and neither has a
        default: construction without storage is not merely unused, it is
        impossible (runtime-persistence-ports spec AC-4). An engine built outside a boot — an
        embedding, a unit test — names the two objects it wants, and there is
        no third answer for it to fall back on. Before T12 this class resolved
        a missing substrate itself, lazily, out of the host it was given and an
        upward walk for ``.functualize/``; that discovery is deleted.
    """

    def __init__(
        self,
        di_registry: DIRegistry,
        hook_registry: HookRegistry,
        middleware_chain: ExecutionMiddlewareChain,
        event_bus: EventBus,
        max_invoke_depth: int = 10,
        plugin_config_registry: Any = None,
        host: EngineHost | None = None,
        fresh_root: Path | None = None,
        gate_registry: Any = None,
        agent_step_registry: Any = None,
        notifier_registry: Any = None,
        config_view_factory: Callable[..., Any] | None = None,
        config_resolver: Callable[..., Any] | None = None,
        settings_resolver: Callable[[str], Any] | None = None,
        field_resolver: Callable[..., Any] | None = None,
        *,
        runtime_store: RuntimeStore,
        substrate: StoreSubstrate,
        vault_reader_factory: VaultReaderFactory | None = None,
    ) -> None:
        self._di_registry = di_registry
        self._hook_registry = hook_registry
        self._middleware_chain = middleware_chain
        self._event_bus = event_bus
        self._max_invoke_depth = max_invoke_depth
        self._plugin_config_registry = plugin_config_registry
        self._host = host
        self._explicit_state_root = fresh_root
        self._gate_registry = gate_registry
        self._agent_step_registry = agent_step_registry
        self._notifier_registry = notifier_registry
        self._registered_jobs: dict[str, RegisteredJob] = {}
        self._resolution_plan_cache: weakref.WeakKeyDictionary[
            Callable[..., Any], ResolutionPlan
        ] = weakref.WeakKeyDictionary()
        self._hostless_contract_cache: weakref.WeakKeyDictionary[
            Callable[..., Any], tuple[Any, ...]
        ] = weakref.WeakKeyDictionary()
        # Callable → ((param_name, GroupOptions subclass), ...); usually
        # empty, and the empty answer is what most executions look up (S6a).
        # The class is `Any` because the detection is structural rather than an
        # `issubclass` against the real base (see group_options_detection): the
        # engine must not import `_types.group_options` to answer this.
        self._group_options_cache: weakref.WeakKeyDictionary[
            Callable[..., Any], tuple[tuple[str, Any], ...]
        ] = weakref.WeakKeyDictionary()
        from functualize._engine.freshness_key import FreshnessKeys

        self._freshness_keys = FreshnessKeys(self)
        self._config_view_factory = config_view_factory
        self._config_resolver = config_resolver
        self._settings_resolver = settings_resolver
        self._argument_binder = ArgumentBinder()
        self._input_preparation = InputPreparationService(
            binder=self._argument_binder,
            field_resolver=field_resolver or self._fallback_field_resolver,
        )
        # The `@workflow` prelude, which is its own subject and was ~150 lines
        # of this class (T6). Constructed here rather than lazily: it holds
        # nothing but a back-reference, so there is nothing to defer.
        self._workflow_orchestrator = WorkflowOrchestrator(self)
        # Dependency scheduling, the sibling subject (T7).
        self._dependency_runner = DependencyRunner(self)
        self._workflow_state_store: Any = None
        #: The store boot step 6.5 selected and prepared. Received, never
        #: discovered: runtime-persistence-ports/T12 removed the engine's last path to storage
        #: nobody handed it, and this attribute is the whole of what the engine
        #: knows about where documents live. The walk's claim reads it since
        #: runtime-persistence-ports/T14 (R-14.1, via the orchestrator); the remaining recorder
        #: moments — `step_completed`, `suspended`, `resumed` — still have no
        #: caller, which is runtime-outbox's recorded gap, not this ticket's.
        self._runtime_store = runtime_store
        #: The substrate that store was selected over, handed in beside it —
        #: where this project's documents live, **the one this engine got**.
        #: The freshness ledger and the scope records still speak
        #: ``StoreSubstrate`` (D-9) and read this, rather than walking back
        #: through a store to ask where it came from; ``app.substrate`` reads
        #: it too. A plain field: runtime-persistence-ports/T12 deleted the property that used to
        #: resolve it lazily (installed override, else an upward walk, cached on
        #: first read — so a *read* picked the answer and hook order decided
        #: storage). Whether a storage plugin was honoured is decided at boot
        #: step 6.5, before this object exists; the engine is not a second
        #: decider and has no path to a store it was not given.
        self.substrate: StoreSubstrate = substrate
        #: Opens the reader behind an injected ``Vault`` (F6). Handed in by the
        #: composition root, because the vault source lives in ``_config`` and
        #: this layer may not import it; the engine carries the port and no
        #: vault policy. None for an engine built outside ``build_engine``,
        #: where a ``Vault`` request is a resolution failure.
        self._vault_reader_factory = vault_reader_factory
        #: Scopes this process has already built, by id, so two runs
        #: naming one scope share it rather than racing on the file.
        self._scopes: dict[str, Any] = {}
        self._preflight_pipeline: Any = None
        self._job_graph: Any = None
        self._exec_policy_impl: Any = None
        self._workflows_validated_token: tuple[int, int] | None = None
        self._live_step_values: dict[str, dict[str, Any]] = {}
        # Cache the config view type for isinstance/identity checks
        self._config_view_type: type | None = None
        if config_view_factory is not None:
            _probe = config_view_factory(section_prefix="__type_probe__")
            if _probe is not None:
                self._config_view_type = type(_probe)

    @property
    def host(self) -> EngineHost | None:
        """The app this engine was built for, or None when it had none.

        Read-only and final: the host is a constructor argument, and there is
        no supported way to change it after the engine exists. A caller that
        finds None is looking at an engine built without an app — embedding, or
        a unit test — and must ask its own question instead.
        """
        return self._host

    @property
    def vault_reader_factory(self) -> VaultReaderFactory | None:
        """The factory an injected ``Vault`` is opened from, or None.

        Read-only, like :attr:`host`: it is a constructor argument and nothing
        replaces it afterwards.
        """
        return self._vault_reader_factory

    @property
    def fresh_root(self) -> Path:
        """Where this project's derived run state (fingerprints, history,
        workflow scopes) lives — the host's answer, or the explicit one.

        One question with one answer. The kernel used to ask the operating
        system in three places and one of them answered differently, which is
        how a run's fingerprints could land outside the project they belonged
        to; and it is why the durable run layer could not simply be added, since
        it needs to know where a project's run state is.

        Raises:
            RuntimeError: when the engine has neither a host nor an explicit
                root. Inventing the process working directory here is exactly
                the defect this replaces, and a plausible-looking answer would
                hide it.
        """
        host = self._host
        if host is not None:
            return host.fresh_root
        if self._explicit_state_root is not None:
            return self._explicit_state_root
        raise RuntimeError(
            "this engine was built without a host and without fresh_root, so "
            "it does not know where this project's state lives; construct it "
            "with _app.boot.build_engine(app), or pass fresh_root explicitly"
        )

    @property
    def max_invoke_depth(self) -> int:
        """The deepest chain of nested ``invoke()`` calls allowed.

        The host's answer when there is one, because the limit is resolved from
        configuration *after* the app exists — this used to be a private field
        the boot path wrote into once it knew. Falls back to the constructor's
        value when there is no host to ask.
        """
        host = self._host
        if host is not None:
            return host.max_invoke_depth
        return self._max_invoke_depth

    def register_job(self, entry: RegisteredJob) -> None:
        """Register a job entry for programmatic lookup."""
        self._registered_jobs[entry.name] = entry
        # The graph is derived from this mapping; a new entry can add edges
        # or resolve a previously unknown reference, so the built graph is
        # stale until it is rebuilt (and revalidated).
        self._job_graph = None

    def materialize_job(self, name: str) -> RegisteredJob:
        """Look up a job and guarantee its function is the real callable.

        Same lookup semantics as get_job(); public entry point for callers
        (e.g. the CLI) that need a live function and config_class.

        Raises:
            KeyError: If the job name is not registered.
            AmbiguousJobError: If a bare name matches multiple jobs.
            JobMaterializationError: If the deferred module import fails.
            DIValidationError: If the materialized function has
                unsatisfiable DI bindings.
        """
        return self.get_job(name)

    def resolve_config_model(self, job_name: str) -> Any | None:
        """Resolve a job's config model to a validated instance, without running it.

        The read-only half of what :meth:`execute` does before it invokes the
        job — the full ladder (default < config file < env < …), through the
        same ``_config_resolver`` execution uses, so ``func builtin env`` and
        ``func builtin info --job`` show the values a run would actually see.

        Returns ``None`` when the job declares no config model. Propagates
        ``ValidationError`` when a required field is unresolved: a caller
        asking "what is this job's config?" is better told it is incomplete
        than handed a half-built object.
        """
        entry = self.materialize_job(job_name)
        config_class = entry.config_class
        if config_class is None:
            return None
        section, scope = self.config_section_for(job_name)
        config_view = self._make_config_view(section, scope=scope)
        if self._config_resolver is not None:
            return self._config_resolver(
                config_class=config_class,
                job_name=section,
                config_view=config_view,
                cli_values={},
            )
        return config_class()

    def config_section_for(self, job_name: str) -> tuple[str, Literal["group", "job"]]:
        """The ``(section, scope)`` a run of ``job_name`` reads its config from.

        The display half of :meth:`_config_section`, for the surfaces that
        resolve a job's fields one by one rather than through
        :meth:`resolve_config_model` — ``func builtin env`` and
        ``func builtin info --job``. They used to build their own view at the
        job's own name, which is right for a function job and wrong for a class
        job, whose fields live at its group: they reported ``localhost`` and
        "REQUIRED — not set" for a run that read ``[pg]`` and the group's vault
        entry. Asking the engine is what keeps the display and the run on one
        answer.

        Materializes the job: the method name that marks a class job is only
        known once its entry is real.
        """
        entry = self.materialize_job(job_name)
        return self._config_section(job_name, entry.method_name)

    def _args_hash_for(self, context: Any) -> str:
        """The args hash for an in-flight run, including resolved group options."""
        return self._freshness_keys.for_run(context)

    def fingerprint_args_hash_for(
        self, job_name: str, group_option_values: dict[str, Any] | None = None
    ) -> str:
        """The hash a named engine-triggered run would write under."""
        return self._freshness_keys.for_job(job_name, group_option_values)

    def fingerprint_key_for(
        self,
        job_name: str,
        method: str,
        group_option_values: dict[str, Any] | None = None,
    ) -> str:
        """The fingerprint record key for an engine-triggered run."""
        from functualize._primitives.fingerprint import fingerprint_key

        args_hash = self.fingerprint_args_hash_for(job_name, group_option_values)
        return fingerprint_key(job_name, args_hash, method)

    def _ensure_materialized(self, entry: RegisteredJob) -> RegisteredJob:
        """Materialize a lazily-registered entry; no-op for live entries.

        Imports the job module (once), replaces the frozen RegisteredJob
        with one carrying the real function and detected config_class
        (never clobbering an explicit config_class), swaps the entry in
        the engine registry and all mirrors, and runs the deferred DI
        binding validation only when no admitted contracts exist (hostless use).
        """
        function: Any = entry.function
        if not getattr(function, "__functualize_lazy__", False):
            return entry

        import dataclasses

        from functualize._primitives.di import DIValidationError

        real_fn, detected_config = function.materialize()
        new_entry = dataclasses.replace(
            entry,
            function=real_fn,
            config_class=entry.config_class or detected_config,
        )

        # Swap in the engine's own registry, and tell the host to swap its
        # copy, only where the old entry still sits. The host call is the
        # contract that replaced a shared dict: the app registry and the engine
        # used to be the same object handed across the boundary, so neither
        # side owned the change and nothing could be asserted about it.
        if self._registered_jobs.get(entry.name) is entry:
            self._registered_jobs[entry.name] = new_entry
        if self._host is not None:
            self._host.replace_job(entry, new_entry)

        # Discovery admitted this job's contracts on both cold and warm boot.
        # Rechecking the registry here gives a second availability verdict for
        # a cached job, before its binder can return the admitted refusal.
        admitted = (
            self._host.admitted_contracts(entry.name)
            if self._host is not None
            else None
        )
        if not isinstance(admitted, Mapping):
            errors = self._di_binding_errors(entry.name, real_fn)
            if errors:
                raise DIValidationError(errors)

        return new_entry

    def _config_section(
        self, job_name: str, method_name: str | None
    ) -> tuple[str, Literal["group", "job"]]:
        """The ``(section, scope)`` a job's configuration comes from.

        A class job reads **one** section — its group's — however many methods
        it has: ``[pg]`` and ``PG__HOST``, the same identity
        ``func builtin vault put --group pg`` writes under (C1, D2). Reading
        ``[pg.start]`` instead would ask the author for a section per method,
        which is the shape the class does not have.

        A function job keeps its own name as the section, unchanged. The group
        is read off the registered entry because the engine never sees a
        descriptor.
        """
        if method_name is not None:
            entry = self._registered_jobs.get(job_name)
            group = entry.group if entry is not None else None
            if group:
                return group, "group"
        return job_name, "job"

    def _make_config_view(self, section_prefix: str, *, scope: str = "job") -> Any:
        """Create a config view using the injected factory.

        Uses the config_view_factory injected at construction time.
        The factory encapsulates the resolution chain and creates
        properly-scoped config views without requiring _config imports.

        If no factory is injected (e.g., in tests), returns a minimal
        stub that satisfies the ConfigView protocol.

        Args:
            section_prefix: The default section prefix for config lookups.
            scope: Whether that prefix names a group or a job — the vault
                encodes it into the storage identity and the environment
                source picks its spelling from it.

        Returns:
            A ConfigView-compatible instance.
        """
        if self._config_view_factory is not None:
            return self._config_view_factory(section_prefix=section_prefix, scope=scope)
        # Minimal stub for test scenarios without factory injection
        return _MinimalConfigView(section_prefix)

    def _live_resolution_chain(self) -> Any:
        """The host's config resolution chain, or None when there is no host.

        Asked every time rather than captured: ``refresh()`` rebuilds the chain
        in place, and the engine used to be *written into* at that moment so it
        would not keep resolving against a discarded one.
        """
        host = self._host
        if host is None:
            return None
        return host.resolution_chain()

    def validate_di_bindings(self) -> dict[str, list[Any]]:
        """Which registered jobs have unsatisfiable DI bindings, and why.

        Inspects each registered job's function signature and tries to resolve
        each class-typed parameter from the DI registry. Collects ALL errors
        rather than failing fast.

        Per-invocation types (RunContext, Log, etc.) are excluded, as are
        ``Optional[T]`` (resolves to None gracefully), values the caller
        supplies (``Path``, ``UUID``, an ``Enum`` — see
        ``_primitives/parameter_types.py``) and anything carrying an explicit
        CLI marker.

        Lazily-registered jobs (LazyJobFunction entries, warm-cache boot) are
        skipped here; their validation runs at materialization (first use) via
        ``_ensure_materialized``, which still raises — at that point the caller
        has asked for that job specifically.

        **Returns rather than raises.** It used to raise ``DIValidationError``
        for the whole app, which made one unsatisfiable job fatal to every
        other job *and* to ``builtin info`` and ``builtin self doctor`` — the
        two commands an operator would reach for to find out what was wrong.
        The caller decides the disposition; ``_app/boot.py`` unregisters the
        affected jobs and reports them. This is a deliberate departure from
        `CONSTITUTION.md` "Boot & Config", approved by the maintainer and
        recorded in ADR-018: the failure stays loud and early, it stops being
        contagious.

        Returns:
            Job name -> its binding errors. Empty when everything binds.
        """
        by_job: dict[str, list[Any]] = {}

        for name, entry in self._registered_jobs.items():
            if getattr(entry.function, "__functualize_lazy__", False):
                continue
            errors = self._di_binding_errors(name, entry.function)
            if errors:
                by_job[name] = errors

        return by_job

    def _di_binding_errors(self, name: str, func: Callable[..., Any]) -> list[Any]:
        """Collect DI binding errors for a single job function.

        The per-job body of validate_di_bindings, extracted so the same
        validation can run deferred at materialization time.
        """
        from typing import get_type_hints

        from functualize._primitives.di import (
            AmbiguousProviderError,
            MissingProviderError,
            ResolutionError,
        )
        from functualize._primitives.parameter_types import (
            has_explicit_cli_marker,
            is_cli_value_type,
        )

        errors: list[ResolutionError] = []

        # Per-invocation types handled by the engine, not the DI registry —
        # the one list (see _primitives/capability_names).
        per_invocation_type_names = INJECTED_PARAM_TYPE_NAMES

        sig = inspect.signature(func)

        try:
            hints = get_type_hints(func, include_extras=True)
        except Exception:
            hints = {}

        for param_name, param in sig.parameters.items():
            if param_name in ("self", "cls"):
                continue
            if param.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ):
                continue

            annotation = hints.get(param_name, param.annotation)

            if annotation is inspect.Parameter.empty:
                continue

            if isinstance(annotation, str):
                continue

            # Handle Optional[T]
            inner_type, _, is_optional = _injection_annotation(annotation)
            if is_optional:
                # Optional params always resolve to None if no provider — skip
                continue

            # FromJob is supplied by the upstream result, never the registry.
            from functualize._types.from_job import FromJob

            if any(
                isinstance(meta, FromJob)
                for meta in (
                    get_args(annotation)[1:]
                    if get_origin(annotation) is Annotated
                    else ()
                )
            ):
                continue

            # Extract qualifier from Annotated
            base_type, qualifier, _ = _injection_annotation(annotation)

            # Caller values are not registry dependencies.
            if has_explicit_cli_marker(annotation) or is_cli_value_type(annotation):
                continue

            # Skip non-class types (int, str, etc.)
            if not isinstance(base_type, type):
                continue

            # Skip per-invocation types
            if base_type.__name__ in per_invocation_type_names:
                continue

            # Skip builtin types (int, str, float, bool, etc.)
            if base_type.__module__ == "builtins":
                continue

            # Skip Pydantic models (config types resolved via config chain)
            try:
                from pydantic import BaseModel as _PydanticBaseModel

                if issubclass(base_type, _PydanticBaseModel):
                    continue
            except ImportError:
                pass

            # Try resolving from DI registry
            try:
                self._di_registry.resolve(
                    base_type,
                    qualifier=qualifier,
                )
            except MissingProviderError as e:
                e.relabel(job_name=name, param_name=param_name)
                errors.append(e)
            except AmbiguousProviderError as e:
                e.job_name = name
                errors.append(e)
            except Exception as e:
                err = ResolutionError(
                    f"Factory error for {base_type.__name__} in job '{name}': {e}"
                )
                err.__cause__ = e
                errors.append(err)

        return errors

    def get_job(self, name: str) -> RegisteredJob:
        """Look up a registered job by qualified name, with fallback.

        Delegates to :func:`~functualize._types.naming.resolve_name`, the one
        naming policy — exact match, then normalized match (so ``invoke(
        "build_wheel")`` reaches the registered ``build-wheel``), then leaf
        match (so a bare name finds ``build.compile-it``).

        This used to carry its own lookup, which made it the *fifth*
        implementation of "what job does this name mean". The others were
        consolidated into `JobGraph`; this one was reachable only through
        `rc.invoke`, so it drifted quietly — it could not resolve a Python
        spelling, and a caller who typed one got a bare KeyError.

        Args:
            name: The registered job name (qualified, bare, or in the Python
                spelling of either).

        Returns:
            The RegisteredJob metadata.

        Raises:
            KeyError: If the job name is not registered and no fallback match.
            AmbiguousJobError: If a bare name matches multiple qualified names.
        """
        from functualize._types.naming import resolve_name

        if name in self._registered_jobs:
            return self._ensure_materialized(self._registered_jobs[name])

        try:
            resolved = resolve_name(name, self._registered_jobs)
        except LookupError as exc:
            if "ambiguous" in str(exc):
                matches = [
                    qualified
                    for qualified in self._registered_jobs
                    if qualified.rsplit(".", 1)[-1] == name.rsplit(".", 1)[-1]
                ]
                raise AmbiguousJobError(name, matches) from exc
            raise KeyError(f"Job '{name}' not found in engine registry") from exc

        return self._ensure_materialized(self._registered_jobs[resolved])

    def run(self, request: RunRequest) -> JobResult:
        """Resolve, materialize, and execute the job named by ``request``.

        The one entry the framework has. Every surface builds a
        :class:`RunRequest` and arrives here; nothing outside this module holds
        a job function in order to execute it. There is no second entry taking
        a name *and* a function — that signature is what let eight call sites
        each resolve a name their own way, and it was deleted here (T11) rather
        than deprecated.

        Two pieces of work moved in from the click adapters, because they are
        the same work whichever door was used:

        * **The config-model split.** A ``Stdin`` marker never sits on a config
          model's field, so config values are held out of stdin resolution and
          merged back afterwards. Both halves reach the lifecycle in one dict
          either way; the split exists only to scope the step below.
        * **Stdin resolution.** For console surfaces only
          (:data:`~functualize._types.run_request.SURFACE_POLICY`), which is
          what "it lived in the click adapters" used to mean implicitly.

        History is written here, on *every* way out of the lifecycle — the
        normal return, a validation failure, a blocked pre-flight, a failed
        dependency — from one place rather than five. Instrumenting five return
        points by hand is how one of them ends up forgotten and a whole class
        of run silently stops being recorded.

        Only **top-level** runs are recorded, plus one exception. A workflow's
        steps, a job's dependencies, and ``rc.invoke`` children all run at
        ``invoke_depth + 1``; recording them would bury the handful of things
        the user actually launched under the internals of one of them, and a
        200-record ring would evict real history within a single deep workflow.

        The exception is a **parallel batch's items** (spec AC-18, STATUS #5).
        ``func builtin parallel a b`` is the user launching `a` and `b`, and
        neither appeared in ``func builtin history`` because
        ``Invoke.parallel`` runs each item one level down — mechanically nested,
        but not nested *work*. Depth alone cannot tell the two apart, so the
        surface is what distinguishes them; the rule now lives at read time
        in `app/_run_view._is_a_launch`, because both of its inputs are in
        the run record.
        """
        return self.run_prepared(request)

    def _active_generation(self, explicit_generation: Any) -> Any:
        if explicit_generation is not None:
            return explicit_generation
        return getattr(self.host, "catalog_generation", None)

    def prepare_request(
        self,
        request: RunRequest,
        *,
        generation: Any = None,
    ) -> PreparationOutcome:
        """Prepare and validate inputs once for ``request`` (staged Task 3.3 seam)."""
        job = self.get_job(request.job_name)
        contracts = self._contracts_for_job(request.job_name, job.function)
        kwargs = self._request_kwargs(request, job)
        section, scope = self._config_section(request.job_name, job.method_name)
        group_configs: dict[str, tuple[type, Mapping[str, Any]]] = {
            str(cls.__group_path__): (cls, {})
            for _, cls in self._group_options_params(job.function)
        }
        effective_gen = self._active_generation(generation)
        return self._input_preparation.prepare(
            job_name=request.job_name,
            function=job.function,
            contracts=contracts,
            kwargs=kwargs,
            group_option_values=request.group_option_values or {},
            surface=request.surface,
            config_class=job.config_class,
            config_section=section,
            config_scope=scope,
            group_configs=group_configs,
            input_collector=cast("PromptCollector | None", request.input_collector),
            generation=effective_gen,
            # Typed vault and inline-declaration refusals raise for the CLI
            # doors and for direct application callers, who keep the typed
            # exception (owner decision R5); wire surfaces keep their envelopes.
            strict_sources=(
                _rr.SURFACE_POLICY[request.surface].owns_stdin
                or request.surface == "app.execute"
            ),
        )

    def run_prepared(
        self,
        request: RunRequest,
        *,
        generation: Any = None,
        prepared_outcome: PreparationOutcome | None = None,
    ) -> JobResult:
        """Execute ``request`` through the shared input-preparation gate (Q2)."""
        job = self.get_job(request.job_name)
        declaration = getattr(job.function, "__functualize_workflow__", None)
        if (
            prepared_outcome is None
            and declaration is not None
            and request.workflow_scope_id
        ):
            from functualize._types.persistence import EPILOGUE_STEP_KEY

            recorded = self._runtime_store.workflows.step(
                request.workflow_scope_id, EPILOGUE_STEP_KEY
            )
            if recorded is not None:
                return JobResult(
                    status=RunStatus.SUCCESS,
                    return_value=recorded.result,
                    duration_ms=0.0,
                    job_name=request.job_name,
                    metadata={
                        "workflow_scope": request.workflow_scope_id,
                        "workflow_status": "completed",
                    },
                )
        effective_gen = self._active_generation(generation)
        outcome = (
            prepared_outcome
            if prepared_outcome is not None
            else self.prepare_request(request, generation=effective_gen)
        )
        if not outcome.ready or outcome.token is None:
            self._input_preparation.dispose(outcome.token)
            if outcome.cancelled:
                return JobResult(
                    status=RunStatus.CANCELLED,
                    return_value=None,
                    duration_ms=0.0,
                    job_name=request.job_name,
                    metadata={
                        "preparation_findings": [f.to_dict() for f in outcome.findings],
                        "input_provenance": [p.to_dict() for p in outcome.provenance],
                    },
                )
            first = outcome.findings[0] if outcome.findings else None
            exc = (
                BindRefusal(first.field or request.job_name, first.message)
                if first is not None
                else BindRefusal(request.job_name, "Invalid inputs")
            )
            context = ExecutionContext(
                job_name=request.job_name,
                function=job.function,
                call_kwargs={},
                invoke_depth=request.invoke_depth,
                cwd=request.cwd,
                job_directory=request.job_directory,
                start_time=time.perf_counter(),
                config_class=job.config_class,
                parent_scope=request.parent_scope,
                request=request,
                method_name=job.method_name,
            )
            context.metadata["preparation_findings"] = [
                f.to_dict() for f in outcome.findings
            ]
            context.metadata["input_provenance"] = [
                p.to_dict() for p in outcome.provenance
            ]
            return self._failure_before_execution(context, request.job_name, exc)
        try:
            with self._input_preparation.use(
                outcome.token,
                job_name=request.job_name,
                generation=self._active_generation(generation),
            ) as prepared_values:
                return self._execute_registered(
                    job, request, prepared_values=prepared_values
                )
        except PreparedTokenError as exc:
            finding = PreparationFinding(
                code="prepared_token_invalid",
                owner=request.job_name,
                scope="job",
                field=None,
                source="token",
                message=str(exc),
            )
            return JobResult(
                status=RunStatus.INVALID,
                return_value=None,
                duration_ms=0.0,
                job_name=request.job_name,
                exception=exc,
                metadata={
                    "preparation_findings": [finding.to_dict()],
                    "input_provenance": [p.to_dict() for p in outcome.provenance],
                },
            )

    def _execute_registered(
        self,
        job: RegisteredJob,
        request: RunRequest,
        *,
        prepared_values: PreparedInputValues | None = None,
    ) -> JobResult:
        owns_scope = request.parent_scope is None and not request.workflow_scope_id
        # The run's interaction grant: explicit request, ambient only lowers.
        request = _rr.resolve_interaction(request, ambient=_rr.current_interaction())
        request = self._ensure_scope(request)
        kwargs = (
            dict(prepared_values.kwargs)
            if prepared_values is not None
            else self._request_kwargs(request, job)
        )
        run_id = self._open_run_record(request, kwargs)
        control = request.control
        if control is not None:
            control.run_id = run_id
        live_tags = self._live_tags(request.job_name, run_id)
        push_run(run_id)
        closed = False
        outcome = "failed"
        try:
            with _rr.interaction_scope(request.interaction):
                result = self._execute_lifecycle(
                    request.job_name,
                    job.function,
                    request=request,
                    run_id=run_id,
                    kwargs=kwargs,
                    invoke_depth=request.invoke_depth,
                    cwd=request.cwd,
                    job_directory=request.job_directory,
                    config_class=job.config_class,
                    method_name=job.method_name,
                    parent_scope=request.parent_scope,
                    workflow_scope_id=request.workflow_scope_id,
                    run_dependencies=request.run_dependencies,
                    force_fresh=request.force_fresh,
                    force=request.force,
                    group_option_values=(
                        dict(request.group_option_values)
                        if request.group_option_values is not None
                        else None
                    ),
                    _prepared_values=prepared_values,
                    _use_prepared_steps=prepared_values is not None,
                    _live_tags=live_tags,
                )
            if _may_save(request):
                live_tags.finish()
                saved = self._close_run_record(run_id, result)
                if control is not None and saved:
                    control.saved = result.status.value.lower()
            closed = True
            outcome = "completed" if result.status is RunStatus.SUCCESS else "failed"
        finally:
            pop_run(run_id)
            may_save = _may_save(request)
            # The log's single write, at the end of the run that owns it — the
            # buffering is what keeps a file lock off the emit path.
            if may_save:
                self._flush_run_log(run_id)
            if may_save and not closed:
                live_tags.finish()
                self._close_run_record_failed(run_id)
            if may_save and owns_scope:
                self._close_scope(request, outcome)
        return result

    def _ensure_scope(self, request: RunRequest) -> RunRequest:
        """Give this run a scope if it arrived without one.

        **Here, because this is where every run passes.** `app.execute` used to
        do it, and the CLI does not go through `app.execute` — it calls
        `engine.run()` directly (`app/adapters/click_params.py`). So a job
        launched from the command line had no scope at all, which was invisible
        while `rc.state` silently handed out a private dict and became a hard
        failure the moment state was made durable. That is the entrypoint
        divergence this whole roadmap exists to close, found by a test that ran
        the same job through two doors.

        A nested run keeps whatever its parent gave it: a workflow step, a
        dependency and an `rc.invoke` child all share the run's scope, and a
        parallel item shares the object while `nested_request` withholds the
        *id* so it does not share step records.
        """
        if request.parent_scope is not None:
            return request
        try:
            scope = self._scope_for(request)
        except Exception:  # noqa: BLE001 - a missing scope must not kill a run
            logger.debug("could not build a workflow scope", exc_info=True)
            return request
        return request.replace(parent_scope=scope, workflow_scope_id=scope.scope_id)

    def _scope_for(self, request: RunRequest) -> Any:
        """The scope named by the request, reused if this process has it.

        Reuse is what makes two runs with the same ``workflow_scope_id`` share
        state in-process; the store is durable either way, so a third process
        naming the same id reads the same records off disk.
        """
        from functualize._engine.capabilities.state import ScopeBackedStateStore
        from functualize._engine.capabilities.workflow_scope import WorkflowScope
        from functualize._engine.workflow_runner import new_scope_id

        # `new_scope_id`, not a second generator. There were two — `app.execute`
        # minted `<job>-<hex8>` and the workflow runner minted `<hex16>` — so
        # the id a user was told to resume with depended on which door started
        # the run. One generator, one shape.
        scope_id = request.workflow_scope_id or new_scope_id(request.job_name)
        existing = self._scopes.get(scope_id)
        if existing is not None:
            return existing
        # The host owns which scopes exist and announces new ones. Only when
        # there is no host — a bare engine in a test — does the engine build
        # one itself, and then it is the same durable shape.
        host_scope = getattr(self.host, "scope_for", None)
        if host_scope is not None:
            scope = host_scope(scope_id)
            self._scopes[scope_id] = scope
            return scope
        scopes = self._scope_store()
        scope = WorkflowScope(
            scope_id, state_store=ScopeBackedStateStore(scopes, scope_id)
        )
        self._scopes[scope_id] = scope
        return scope

    def _admitted_job(self, name: str) -> JobDescriptor | None:
        """The host's description of a job, or None: a run never fails over it."""
        try:
            return self._host.admitted_job(name) if self._host is not None else None
        except Exception:  # noqa: BLE001 - an observation is never worth a run
            logger.debug("could not read the tags of %s", name, exc_info=True)
            return None

    def _open_run_record(
        self, request: RunRequest, kwargs: dict[str, Any]
    ) -> str | None:
        """Record this run as started; return its id, or None if unrecordable.

        **Every** run through this entry, including the nested and parallel ones
        the history ring excludes — that difference is the point of having both.
        The ring answers *"what did I ask for"* and is capped at 200 so a deep
        workflow cannot evict a user's own launches. The run log answers *"what
        happened in this project"*, and a child with no record makes the tree
        unanswerable.

        Best-effort and silent: a store that
        cannot be written must not turn a job that ran fine into a visible
        failure. Returning `None` is how the close half learns to do nothing.
        """
        try:
            from functualize._primitives.fingerprint import compute_args_hash
            from functualize._primitives.run_store import RunStore, runner_identity

            store = RunStore(self.substrate)
            args_hash = compute_args_hash(call_args=self._hashable(kwargs))
            scope_id = request.workflow_scope_id or getattr(
                request.parent_scope, "scope_id", None
            )
            job = self._admitted_job(request.job_name)
            run_id = store.open_run(
                {
                    "job": request.job_name,
                    "group": job.group if job is not None else None,
                    # AC-2: which surface started this run, answerable from the
                    # record rather than inferred from what else is in it.
                    "surface": request.surface,
                    "args_hash": args_hash,
                    # **"The scope this run ran in"**, for every run — review
                    # F6 asked whether this should instead be null for a
                    # non-workflow job. It should not, and the reason is that
                    # `_ensure_scope` runs immediately above: every run now has
                    # a scope, so a null here would mean "I did not look",
                    # not "there was none".
                    #
                    # The reader's obligation, which is the part worth writing
                    # down: **a scope id here may have no record on disk.** A
                    # run that never touched state leaves none — nothing is
                    # minted just so it can be marked finished, because that is
                    # how the file grew in the first place
                    # (`scope-record-lifecycle`). So resolving this id yields
                    # "no records", which is an answer, not an error.
                    #
                    # Falls back to the scope *object* because `nested_request`
                    # deliberately withholds the scope **id** from a child — so
                    # the child does not share the parent's step records and
                    # gates — while still handing it the scope itself for
                    # state. `_ensure_scope` therefore returns early and
                    # `workflow_scope_id` stays None, which left every nested
                    # run's record reading `scope_id: null`: a run tree with no
                    # way to say which scope its branches ran in. Reading the
                    # object here fixes the *record* without touching what the
                    # id controls during execution.
                    "scope_id": scope_id,
                    "parent_run_id": request.parent_run_id,
                    "invoke_depth": request.invoke_depth,
                    "group_option_values": (
                        dict(request.group_option_values)
                        if request.group_option_values is not None
                        else {}
                    ),
                    "force": request.force,
                    # `run_tags` is what 0.5.1 reads; `tags` holds all of them.
                    "run_tags": valued_tags(request.run_tags),
                    "tags": run_tag_entries(job, request.run_tags),
                    "runner": runner_identity(),
                }
            )
        except Exception:  # noqa: BLE001 - an observation is never worth a run
            logger.debug("could not open a run record", exc_info=True)
            return None
        # The document runtime port shares this RunStore, so its open is
        # already recorded. A relational runtime store needs the same run id
        # and immutable tags mirrored into its runs/attempts aggregate.
        if (
            self._runtime_store is not None
            and self._runtime_store.profile.name != "documents"
        ):
            try:
                with self._runtime_store.transaction() as tx:
                    tx.runs.start_attempt(
                        RunRecorder().started(
                            job=request.job_name,
                            surface=request.surface,
                            now=datetime.now(UTC),
                            run_id=run_id,
                            run_tags=valued_tags(request.run_tags),
                            scope_id=scope_id,
                            parent_run_id=request.parent_run_id,
                            invoke_depth=request.invoke_depth,
                            args_hash=args_hash,
                        )
                    )
            except Exception:  # noqa: BLE001 - observations remain best-effort
                logger.debug("could not mirror a run record", exc_info=True)
        return run_id

    def _live_tags(self, job_name: str, run_id: str | None) -> LiveTags:
        """An empty set of live tags for a run. Without a run log it only warns."""
        from functualize._primitives.run_store import RunStore

        try:
            log = RunStore(self.substrate)
        except Exception:  # noqa: BLE001 - an observation is never worth a run
            log = None
        job_logger = logging.getLogger(f"functualize.job.{job_name}")
        return LiveTags(log, run_id, logger=job_logger)

    def _close_scope(self, request: RunRequest, outcome: str) -> None:
        """Mark a scope this run minted as finished, and seal its store.

        **Why here.** A plain job that calls `rc.state.set(...)` wrote a record
        with ``status: "running"`` and nothing ever changed it, so
        `purge_scopes` refused it (`app/_workflow_control.py:442`), the age
        filter refused it for having no timestamps, and `list_scopes` hid it.
        The record was immortal *and* invisible — `scopes.json` reached 2,188
        records on this project with no way to drain it
        (as confirmed by external review).

        This is the same `finally` that closes the run record, for the same
        reason: the lifecycle has raising paths `run()` does not catch, and a
        run that leaves by raising must not leave a record behind claiming to
        be in progress.

        **Only a scope still ``running`` is closed, and that guard is the whole
        safety argument.** A workflow that stopped at a gate has status
        ``blocked``; overwriting it would both lose the resume point and seal
        the store the resumed walk needs to write to. Anything the walk already
        decided — ``blocked``, ``completed``, ``failed``, ``cancelled`` — is
        left exactly as it is. This method finishes runs nobody else finishes;
        it does not adjudicate the ones that finish themselves.

        Best-effort and silent, like the run-record half: an observation is
        never worth failing a run that did its work.
        """
        scope = request.parent_scope
        if scope is None:
            return
        scope_id = getattr(scope, "scope_id", None)
        if scope_id is None:
            return
        try:
            scopes = self._scope_store()
            record = scopes.get_scope(scope_id)
            if record is None:
                # Nothing was ever written for this scope — a run that touched
                # no state. There is no record to finish, and creating one just
                # to mark it finished is how the file grew in the first place.
                return
            if record.get("status") != "running":
                return
            scopes.set_scope_status(scope_id, outcome)
            if not getattr(scope, "closed", False):
                scope.close()
        except Exception:  # noqa: BLE001 - an observation is never worth a run
            logger.debug("could not close the run's scope", exc_info=True)

    def _flush_run_log(self, run_id: str | None) -> None:
        """Write this run's buffered events, if anything is collecting them.

        `None` when no subscriber was installed — a bare engine in a test, or
        an app booted without observability. That is AC-6: the log costs
        nothing when nothing is listening.
        """
        subscriber = getattr(self.host, "run_log", None) if self.host else None
        if subscriber is not None:
            subscriber.close_run(run_id)

    def _close_run_record_failed(self, run_id: str | None) -> None:
        """Close a record whose run left `engine.run()` by raising.

        Separate from :meth:`_close_run_record` because there is no
        ``JobResult`` to read a status from — the lifecycle did not return one.
        Silent for the same reason as its sibling: an observation is never
        worth a run.
        """
        if run_id is None:
            return
        try:
            from functualize._primitives.run_store import RunStore

            store = RunStore(self.substrate)
            store.close_run(run_id, "failure")
            self._finish_runtime_attempt(run_id, "failure")
        except Exception:  # noqa: BLE001 - an observation is never worth a run
            logger.debug("could not close a run record", exc_info=True)

    def _close_run_record(self, run_id: str | None, result: JobResult) -> bool:
        """Mark the run finished, and say whether that worked.

        Silent for the same reason as opening it.
        """
        if run_id is None:
            return False
        try:
            from functualize._primitives.run_store import RunStore

            store = RunStore(self.substrate)
            status = result.status.value.lower()
            store.close_run(run_id, status)
            self._finish_runtime_attempt(run_id, status)
        except Exception:  # noqa: BLE001 - an observation is never worth a run
            logger.debug("could not close run record %s", run_id, exc_info=True)
            return False
        return True

    def _finish_runtime_attempt(self, run_id: str, status: str) -> None:
        """Mirror the terminal attempt when the runtime store is relational."""
        if (
            self._runtime_store is None
            or self._runtime_store.profile.name == "documents"
        ):
            return
        with self._runtime_store.transaction() as tx:
            tx.runs.finish_attempt(
                RunRecorder().finished(
                    run_id=run_id, attempt_no=1, status=status, now=datetime.now(UTC)
                )
            )

    def _request_kwargs(
        self, request: RunRequest, job: RegisteredJob
    ) -> dict[str, Any]:
        """The kwargs the lifecycle receives, with stdin resolved (T11).

        A non-console surface returns the request's kwargs untouched. That is
        not an optimisation: an HTTP or Lambda caller that omits a
        ``Stdin``-marked parameter must get the parameter's default, and the
        server process's stdin is usually ``/dev/null`` — not a tty, so
        ``resolve_stdin_params``' own guard would read it and hand the job an
        empty string instead.

        This used to hold a job's **config-model fields** out of the resolution
        and merge them back afterwards, justified by a claim in this docstring
        that a ``Stdin`` marker never sits on a config model's field. The claim
        was never asserted, and it is false: a job can declare
        ``data: Annotated[str, Stdin()]`` beside a config model carrying a
        ``data`` field, and nothing refuses it. Measured on the three cases the
        split could possibly distinguish — no value, an explicit value, an
        explicit ``None`` — it changed the answer exactly once, and in the wrong
        direction: an explicit ``None`` on a colliding name reached the config
        model and failed validation, instead of being dropped so the pipe could
        supply it. Inert where it was defended, wrong where it was not, so it is
        deleted rather than asserted (rre F7).
        """
        kwargs = dict(request.kwargs)
        # A subscript, not a membership test. `not in CONSOLE_SURFACES`
        # answered `False` for a door nobody had classified, which is the
        # majority answer given silently; `SURFACE_POLICY[...]` raises instead
        # (rre F6).
        if not _rr.SURFACE_POLICY[request.surface].owns_stdin:
            return kwargs

        from functualize._engine.stdin_reader import (
            resolve_stdin_params,
            stdin_markers_for,
            streaming_stdin_params,
        )

        markers = stdin_markers_for(job.function)
        if not markers:
            return kwargs

        resolved = resolve_stdin_params(
            markers,
            {pname: kwargs.get(pname) for pname in markers},
            streaming_stdin_params(job.function, markers),
        )
        kwargs.update(resolved)
        for pname in markers:
            # A marked parameter that stdin did not supply and the caller left
            # as None is dropped, not passed: the job's own default has to win,
            # and an explicit ``None`` would override it.
            if pname not in resolved and kwargs.get(pname) is None:
                kwargs.pop(pname, None)
        return kwargs

    @staticmethod
    def _hashable(kwargs: dict[str, Any]) -> dict[str, Any]:
        """A JSON-safe view of ``kwargs`` for hashing only.

        Non-serializable arguments (a DI capability, a live object) become
        their type name — the hash need only be stable and collision-resistant
        for "the same call", not reversible, and it is never stored.
        """
        safe: dict[str, Any] = {}
        for key, value in kwargs.items():
            if isinstance(value, (str, int, float, bool, type(None))):
                safe[key] = value
            else:
                safe[key] = f"<{type(value).__name__}>"
        return safe

    def _execute_lifecycle(
        self,
        job_name: str,
        function: Callable[..., Any],
        *,
        kwargs: dict[str, Any],
        invoke_depth: int = 0,
        cwd: Path | None = None,
        job_directory: Path | None = None,
        config_class: type | None = None,
        method_name: str | None = None,
        parent_scope: Any | None = None,
        workflow_scope_id: str | None = None,
        run_dependencies: bool = True,
        force_fresh: bool = False,
        force: bool = False,
        group_option_values: dict[str, Any] | None = None,
        request: RunRequest | None = None,
        run_id: str | None = None,
        _prepared_values: PreparedInputValues | None = None,
        _use_prepared_steps: bool = False,
        _live_tags: LiveTags | None = None,
    ) -> JobResult:
        """Execute a job with full lifecycle.

        Creates ExecutionContext, resolves DI parameters, invokes hooks,
        wraps middleware, and returns structured result.

        Args:
            job_name: Registered job name.
            function: The job callable.
            kwargs: Arguments passed (Python values, no string coercion).
            invoke_depth: Current recursion depth.
            cwd: Working directory. `None` means "the run named none", and
                `RunContext.cwd` then answers with the **project root the
                host knows** — not the process's working directory, which is
                what it used to return and is a different directory whenever
                the two disagree (T5).
            job_directory: Directory containing the job source file.
            config_class: Optional Pydantic model for config validation.
            method_name: For a class job, the method this run executes. Its
                receiver is the config instance resolved below, never an
                argument — so it is bound here, not passed in ``kwargs``.
            parent_scope: WorkflowScope to propagate to child context.
            workflow_scope_id: For a `@workflow` job, the scope to resume.
                Omitted, each invocation walks a fresh scope (§A.7).
            group_option_values: Flat ``{field: raw_value}`` map of group flags
                given mid-path on the command line (S6a). The non-CLI layers
                resolve without it, so a programmatic ``invoke()`` omits it.

        Returns:
            JobResult with status, duration, return value, metadata.
        """
        # Materialize lazy functions BEFORE any signature introspection so
        # resolution-plan/validator caches key on the real function and the
        # ExecutionContext carries it. Callers that fetched the entry from a
        # bypassing registry (e.g. app.execute via JobRegistry) land here.
        if getattr(function, "__functualize_lazy__", False):
            entry = self._registered_jobs.get(job_name)
            if entry is not None and entry.function is function:
                entry = self._ensure_materialized(entry)
                function = entry.function
                if config_class is None:
                    config_class = entry.config_class
            else:
                lazy_fn: Any = function
                real_fn, detected_config = lazy_fn.materialize()
                errors = self._di_binding_errors(job_name, real_fn)
                if errors:
                    from functualize._primitives.di import DIValidationError

                    raise DIValidationError(errors)
                function = real_fn
                if config_class is None:
                    config_class = detected_config

        start_time = time.perf_counter()

        # Build execution context. Constructed *above* the workflow prelude, not
        # below it, because a `@workflow` job can be refused before the prelude
        # walks — and that refusal fires AFTER_FAILURE, which needs a context to
        # hand the hook. The prelude itself does not read `context`, so its
        # position here is inert for every path that reaches the walk.
        context = ExecutionContext(
            job_name=job_name,
            function=function,
            call_kwargs=dict(kwargs),
            invoke_depth=invoke_depth,
            cwd=cwd,
            job_directory=job_directory,
            start_time=start_time,
            config_class=config_class,
            parent_scope=parent_scope,
            request=request,
            run_id=run_id,
            method_name=method_name,
            capabilities={LiveTags: _live_tags} if _live_tags is not None else {},
        )

        declaration = getattr(function, "__functualize_workflow__", None)

        # Refused at run time rather than at discovery: an async helper beside
        # the job that calls it must not cost the file its other jobs.
        async_name = (
            job_name
            if is_async_function(function)
            else first_async_step(declaration, self._registered_jobs)
        )
        if async_name is not None:
            return self._failure_before_execution(
                context, job_name, AsyncJobError(async_name)
            )

        contracts = self._contracts_for_job(job_name, function)
        if _prepared_values is not None:
            context.call_kwargs = dict(_prepared_values.kwargs)
        else:
            # Model fields are config inputs (contracts.md §1), hostless engines too.
            config_names = {
                contract.name
                for contract in contracts
                if contract.verdict is Verdict.CONFIG_FIELD
            } | set(getattr(config_class, "model_fields", None) or ())
            config_values = {
                name: value
                for name, value in context.call_kwargs.items()
                if name in config_names
            }
            raw_values = {
                name: value
                for name, value in context.call_kwargs.items()
                if name not in config_names
            }
            try:
                context.call_kwargs = self._argument_binder.bind(
                    function,
                    contracts,
                    raw_values,
                    surface=request.surface if request is not None else "app.execute",
                )
                context.call_kwargs.update(config_values)
            except BindRefusal as refusal:
                return self._failure_before_execution(context, job_name, refusal)

        # The @workflow prelude (§A.7): walk the declared graph first, and run
        # the body only if it reached END. A blocked or failed walk returns
        # here, before DI resolution and before any hook fires — the body is
        # the job, and the job has not been reached yet.
        workflow_runner = None
        if declaration is not None:
            workflow_runner, early = self._workflow_orchestrator.prelude(
                job_name,
                declaration,
                scope_id=workflow_scope_id,
                invoke_depth=invoke_depth,
                start_time=start_time,
                request=request,
                run_id=run_id,
                use_prepared_steps=_use_prepared_steps,
            )
            if early is not None:
                return early

        # Resolve DI parameters
        try:
            di_kwargs, per_invocation_caps = self._resolve_di_parameters(
                function, context, contracts
            )
            context.capabilities = per_invocation_caps
            # Only inject DI params not already provided by caller
            for param_name, value in di_kwargs.items():
                if param_name not in context.call_kwargs:
                    context.call_kwargs[param_name] = value
                    context.injected.add(param_name)
        except MissingProviderError:
            raise

        # Ensure RunContext is always available in capabilities for middleware
        from functualize._engine.capabilities.runcontext import RunContext

        if RunContext not in (context.capabilities or {}):
            if context.capabilities is None:
                context.capabilities = {}
            section, scope = self._config_section(job_name, method_name)
            job_config = self._make_config_view(section, scope=scope)
            rc = RunContext(
                name=job_name,
                config=job_config,
                logger=logging.getLogger(f"functualize.job.{job_name}"),
                plugin_configs=(
                    self._plugin_config_registry.get_all()
                    if self._plugin_config_registry is not None
                    else None
                ),
                cwd=cwd,
                job_directory=job_directory,
                _invoke_depth=invoke_depth,
                _parent_request=request,
                _run_id=run_id,
                _max_invoke_depth=self.max_invoke_depth,
                _execution_engine=self,
                _di_registry=self._di_registry,
                _workflow_scope=parent_scope,
                _caps=context.capabilities,
            )
            context.capabilities[RunContext] = rc

        # Resolve config before PRE_EXECUTE hooks. Config
        # resolution used to sit outside it, which meant a missing required
        # config field escaped `execute()` as a raised exception instead of a
        # FAILURE result. The CLI renders `result.exception` as a field-level
        # error panel and can only do that for a *returned* JobResult, so the
        # most common user error was the one that printed a raw traceback.
        try:
            # One documented sequence for both paths (contributor/reference/
            # execution-lifecycle.md, pinned by tests/engine/test_lifecycle_order).
            # A prepared submission hands the two resolvers its already-validated
            # models instead of resolving again (one read per invocation).
            if config_class is not None:
                self._resolve_config_model(
                    function, context, config_class, job_name, _prepared_values
                )

            # After the job's own config: a GroupOptions parameter is never the
            # job's config class (see _primitives/group_options_detection), so
            # the two never contend for the same parameter.
            self._resolve_group_options(
                function, context, group_option_values, _prepared_values
            )

            # What the job was *actually* given, after config resolution and
            # coercion — the only honest answer to "why did this step do that",
            # and the thing a workflow step record has to carry. Secrets are
            # masked here rather than at the reader: this lands in fresh.json
            # and is handed to external agents over MCP.
            context.metadata["resolved_inputs"] = redacted_snapshot(context.call_kwargs)
            if _prepared_values is not None:
                context.metadata["input_provenance"] = [
                    p.to_dict() for p in _prepared_values.provenance
                ]
        except (ValidationError, MissingValueError) as validation_error:
            # `MissingValueError` joins `ValidationError` here rather than
            # escaping (T45): it is raised *from* config resolution when no
            # surface could answer, so it is the same failure by a clearer
            # name. Letting it propagate would break the invariant this handler
            # exists for — every config failure comes back as a FAILURE
            # JobResult the CLI can render, never a raw traceback.
            # On validation failure: fire AFTER_FAILURE hook, return FAILURE
            # without invoking PRE_EXECUTE hooks or executing the function
            return self._failure_before_execution(context, job_name, validation_error)

        # Dependencies (§D.1) run before pre-flight, not after: a dep may
        # regenerate a file that this job fingerprints, so checking staleness
        # first would compare against sources the dep is about to change. Same
        # ordering make uses — build prerequisites, then compare timestamps.
        if run_dependencies:
            dep_failure = self._dependency_runner.run_for(
                job_name, function, context, invoke_depth, workflow_scope_id
            )
            if dep_failure is not None:
                return dep_failure

        # Inject `FromJob` values after the upstreams have run, before the
        # pre-flight decision — a guard may be a callable reading one.
        self._inject_from_job(job_name, function, context, workflow_scope_id)

        from functualize._engine.walk_reads import inject_from_step, step_records
        from functualize._types.errors import FromStepUnavailableError
        from functualize._types.from_job import from_step_refs

        if from_step_refs(function):
            records = (
                step_records(self._runtime_store, workflow_scope_id)
                if workflow_scope_id is not None
                else {}
            )
            live = (
                self._live_step_values.get(workflow_scope_id, {})
                if workflow_scope_id is not None
                else {}
            )
            try:
                inject_from_step(
                    job_name, function, context, workflow_scope_id, records, live
                )
            except FromStepUnavailableError as error:
                return self._failure_before_execution(context, job_name, error)

        # Pre-flight (§D.2/§D.3): guards and file staleness decide whether the
        # body runs at all. Placed after config resolution because a guard may
        # be a callable taking the resolved config, and before PRE_EXECUTE
        # because a skipped job must not fire hooks that assume it ran.
        if self._run_mode_skip(job_name, function, context):
            duration_ms = (time.perf_counter() - start_time) * 1000
            metadata = dict(context.metadata)
            metadata["skip_reason"] = "already ran this session (Exec.run)"
            return JobResult(
                status=RunStatus.SKIPPED,
                return_value=None,
                duration_ms=duration_ms,
                metadata=metadata,
                job_name=job_name,
            )

        from functualize._engine.guards import GuardState

        preflight_decision = self._preflight_check(job_name, function, context)

        # Fill in the `Sources` capability, if the job asked for one. This sits
        # before the force branch below on purpose: that branch discards the
        # decision, and discarding it after binding would hand a job an empty
        # source map on exactly the runs a `FromJob` dependent triggers.
        self._bind_preflight_capabilities(context, preflight_decision)

        # Three overrides, and they are not the same claim.
        #
        # `force_fresh` comes from the workflow walker, for a `FromJob`
        # dependent that needs this job's *value* when the recorded one cannot
        # be reused. Freshness answers "are the outputs on disk current?" — it
        # says nothing about a return value that was never storable, so
        # honouring it there would hand the dependent nothing. It overrides
        # **only** SKIP_FRESH: a platform mismatch, a satisfied `status` guard
        # or a gate awaiting input all still stand, because wanting a value is
        # not a reason to run somewhere the job does not belong.
        #
        # `force` comes from a person typing `--force`, which is the stronger
        # claim "run anyway" — so it also overrides a satisfied `status` guard,
        # matching Taskfile's `-f`. Neither overrides a failing `Precondition`
        # (still exit 3) or a gate (still exit 5): those say the declared
        # conditions for running were not met, and `--force` does not change
        # what is true about the world. Neither touches the `Exec.run` skip
        # above, which is intra-run de-duplication rather than a freshness
        # claim.
        #
        # `decides` is the third, and the only one a job declares about itself:
        # `Fingerprint(decides=True)` says "when I am fresh, enter my body and
        # let me decide" — a job that caches its own artifact wants to hand it
        # back rather than have the framework skip it into silence. It is the
        # same claim as `force_fresh` with a different trigger, so it is read
        # here rather than at the early return below, and it carries the same
        # scope: SKIP_FRESH only. A platform mismatch, a satisfied `status`
        # guard, a failing `Precondition` and a gate all still stand.
        if preflight_decision is not None:
            _state = preflight_decision.verdict.state
            _cache = getattr(
                getattr(function, "__functualize_job__", None), "cache", None
            )
            _decides = bool(getattr(_cache, "decides", False))
            if (
                (force_fresh and _state is GuardState.SKIP_FRESH)
                or (
                    force
                    and _state in (GuardState.SKIP_FRESH, GuardState.SKIP_SATISFIED)
                )
                or (_decides and _state is GuardState.SKIP_FRESH)
            ):
                preflight_decision = None
        if preflight_decision is not None and not preflight_decision.should_run:
            return self._preflight_result(
                job_name, context, preflight_decision, start_time
            )

        # Fire pre-execute hooks
        self._event_bus.emit(
            "job.execute.start",
            resource=job_name,
            job_name=job_name,
            invoke_depth=invoke_depth,
        )

        # Mark execution phase on perf timeline (only for top-level invocations)
        from functualize._events.perf import perf_timeline

        if invoke_depth == 0:
            perf_timeline.mark(f"execution.{job_name}.start")

        # Execute with lifecycle. The finally is the engine-owned unwind for
        # sh.defer() (§B.5): it covers success, failure, Ctrl+C
        # (KeyboardInterrupt propagates) — the cases a user-level try/finally
        # in job code cannot be trusted to cover.
        try:
            result: JobResult = self._exec_policy().call(
                lambda: self._execute_with_lifecycle(context),
                getattr(getattr(function, "__functualize_job__", None), "exec", None),
                job_name=job_name,
                failure_of=_failure_to_retry(context),
            )
        finally:
            self._run_deferred_shells(context)

        if invoke_depth == 0:
            perf_timeline.mark(f"execution.{job_name}.end")

        if workflow_runner is not None:
            # Body-once-per-scope (§A.7): record what it returned so replaying
            # a finished scope answers with the same value instead of running
            # the body again.
            workflow_runner.record_body(
                result.return_value,
                status="success" if result.status is RunStatus.SUCCESS else "failed",
            )
            result.metadata["workflow_scope"] = workflow_runner.scope_id

        # Record staleness only for a run that actually succeeded: writing a
        # fingerprint after a failure would mark the job current and skip the
        # retry the user is about to make.
        if preflight_decision is not None and result.status is RunStatus.SUCCESS:
            declaration = getattr(function, "__functualize_job__", None)
            if declaration is not None:
                self._preflight().record(
                    job_name,
                    declaration,
                    key=preflight_decision.key,
                    return_value=result.return_value,
                )

        return result

    def _state_store(self) -> Any:
        """The **freshness ledger**, resolved the way `func builtin data` does.

        Built lazily and cached: most jobs never touch it. What is deferred is
        the store object, not the answer inside it — the substrate was decided
        at boot and handed in at construction (runtime-persistence-ports/T12), so nothing here
        walks the filesystem.

        Fingerprints and the session precondition cache only. Scope records are
        :meth:`_scope_store` — since `store-substrate`/T3 this object no longer
        forwards to that one, so asking the wrong store is a type error rather
        than a silent reach through a facade.
        """
        if self._workflow_state_store is None:
            from functualize._primitives.fresh_store import FreshStore

            self._workflow_state_store = FreshStore(self.substrate)
        return self._workflow_state_store

    def _scope_store(self) -> Any:
        """The **scope records**, on the same substrate as the ledger.

        A method rather than a second cached attribute, for the ordinary
        reason: `ScopeStore` is cheap to build, the substrate it needs arrived
        at construction rather than being resolved here, and one fewer piece of
        engine state is one fewer thing with a lifetime.

        **Not for correctness.** The first version of this said sharing one
        instance would make a parent's fence apply to a child's scope. That was
        true before `durable-run-layer`/T6 keyed the hold per scope and is not
        true now — measured: caching this store fails nothing across
        `tests/workflow/`, `test_fenced_writes.py` and the nested-workflow
        end-to-end tests. Left as a method anyway, but without a safety claim
        the code does not make.
        """
        from functualize._primitives.scope_store import ScopeStore

        return ScopeStore(self.substrate)

    def _failure_before_execution(
        self,
        context: ExecutionContext,
        job_name: str,
        error: BaseException,
    ) -> JobResult:
        """Return an early refusal without firing PRE_EXECUTE or running the body.

        AFTER_FAILURE and job.execute.end still fire. A BindRefusal is INVALID;
        config resolution errors remain FAILURE. Neither escapes to the caller.
        """
        duration_ms = context.elapsed_ms

        # Build RunContext for hooks (same pattern as _execute_with_lifecycle)
        from functualize._engine.capabilities.runcontext import (
            RunContext as _RunContext,
        )

        rc_for_hooks = (
            context.capabilities.get(_RunContext, context)
            if context.capabilities
            else context
        )
        self._hook_registry.invoke(
            HookEvent.AFTER_FAILURE,
            job_name,
            rc_for_hooks,
            exception=error,
        )

        status = (
            RunStatus.INVALID if isinstance(error, BindRefusal) else RunStatus.FAILURE
        )
        self._event_bus.emit(
            "job.execute.end",
            resource=job_name,
            job_name=job_name,
            duration_ms=duration_ms,
            status=status.value,
        )

        return JobResult(
            status=status,
            return_value=None,
            duration_ms=duration_ms,
            metadata=dict(context.metadata),
            exception=error,
            job_name=job_name,
        )

    def _validate_workflows_once(self) -> None:
        """Run workflow validation once per registry generation.

        Keyed on the registry's size and the graph object's identity: a new
        registration replaces the graph (`register_job` invalidates it), so a
        job added after the last validation forces another pass. Cheap enough
        to be unconditional, and unconditional is the point — a check that
        runs only on some paths is not a check.
        """
        token = (len(self._registered_jobs), id(self._job_graph))
        if getattr(self, "_workflows_validated_token", None) == token:
            return

        from functualize._engine.workflow_validation import (
            validate_workflow_declarations,
        )

        validate_workflow_declarations(registry=self._registered_jobs)
        self._workflows_validated_token = token

    def _contracts_for_job(
        self, job_name: str, function: Callable[..., Any]
    ) -> tuple[Any, ...]:
        """Read admission from the host; classify hostless jobs only once."""
        if self._host is not None:
            admitted = self._host.admitted_contracts(job_name)
            if isinstance(admitted, Mapping):
                return tuple(admitted.values())
        try:
            return self._hostless_contract_cache[function]
        except KeyError:
            pass
        except TypeError:
            return build_contracts(function)
        contracts = build_contracts(function)
        with contextlib.suppress(TypeError):
            self._hostless_contract_cache[function] = contracts
        return contracts

    def _get_resolution_plan(
        self, function: Callable[..., Any], contracts: tuple[Any, ...] | None = None
    ) -> ResolutionPlan:
        """Get or build a contract-fed plan, cached by callable identity."""
        try:
            return self._resolution_plan_cache[function]
        except (KeyError, TypeError):
            pass
        if contracts is None:
            contracts = self._contracts_for_job("", function)
        plan = build_resolution_plan(contracts)
        with contextlib.suppress(TypeError):
            self._resolution_plan_cache[function] = plan
        return plan

    def _resolve_di_parameters(
        self,
        function: Callable[..., Any],
        context: ExecutionContext,
        contracts: tuple[Any, ...] | None = None,
    ) -> tuple[dict[str, Any], dict[type, Any]]:
        """Resolve DI-annotated parameters for a job function invocation.

        Uses the cached ResolutionPlan to determine which parameters should
        be resolved from the DI registry.

        Args:
            function: The job callable.
            context: The execution context.

        Returns:
            Tuple of (resolved_kwargs, per_invocation_capabilities).

        Raises:
            MissingProviderError: If a required parameter type has no provider.
        """
        plan = self._get_resolution_plan(function, contracts)
        resolved: dict[str, Any] = {}
        # Starts from what the run already has (its live tags), and is the one map
        # that its `RunContext` and its capabilities share.
        per_invocation_caps: dict[type, Any] = dict(context.capabilities or {})
        hints = resolved_hints(function)
        signature = inspect.signature(function)

        _config_view_type = self._config_view_type
        per_invocation_type_set = _per_invocation_types()
        if _config_view_type is not None:
            per_invocation_type_set.add(_config_view_type)

        for binding in plan.params:
            if binding.source == "skip":
                continue

            if binding.source == "runcontext":
                # RunContext is created per-invocation and injected
                from functualize._engine.capabilities.runcontext import RunContext

                # Build a config view using the injected factory
                section, scope = self._config_section(
                    context.job_name, context.method_name
                )
                job_config = self._make_config_view(section, scope=scope)

                rc = RunContext(
                    name=context.job_name,
                    config=job_config,
                    logger=logging.getLogger(f"functualize.job.{context.job_name}"),
                    plugin_configs=(
                        self._plugin_config_registry.get_all()
                        if self._plugin_config_registry is not None
                        else None
                    ),
                    cwd=context.cwd,
                    job_directory=context.job_directory,
                    _invoke_depth=context.invoke_depth,
                    _max_invoke_depth=self.max_invoke_depth,
                    _execution_engine=self,
                    _di_registry=self._di_registry,
                    _workflow_scope=context.parent_scope,
                    _caps=per_invocation_caps,
                    # **This** is the RunContext a job's `rc:` parameter gets —
                    # the one at :1151 is the fallback for a context that DI did
                    # not fill. Both need the run's identity, and only this one
                    # was given it at first: `rc.invoke` children came out with
                    # `parent_run_id=None` while the fallback path looked
                    # correct, which is the shape of bug that survives a test
                    # written against the wrong path.
                    _parent_request=context.request,
                    _run_id=context.run_id,
                )
                resolved[binding.name] = rc
                per_invocation_caps[RunContext] = rc
                continue

            if binding.source in ("di", "capability"):
                parameter = signature.parameters.get(binding.name)
                if parameter is None:
                    continue
                annotation, _, is_optional = _injection_annotation(
                    hints.get(binding.name, parameter.annotation)
                )
                if binding.source == "capability":
                    capability_type = next(
                        (
                            type_
                            for type_ in per_invocation_type_set
                            if type_.__name__ == binding.annotation
                        ),
                        None,
                    )
                    if capability_type is None:
                        continue
                    annotation = capability_type
                    # An OPTIONAL tty (tty: TTY | None) degrades to None when
                    # terminal ownership cannot be granted, so an adaptive job
                    # (`if tty is not None`) falls through to its live/plain
                    # path instead of getting a handle whose run() would raise.
                    # A required tty (tty: TTY) is always injected — the body
                    # may assume it, and tty.run refuses at the floor. Guarded
                    # on is_optional (rare) to keep the common path import-free.
                    if is_optional:
                        from functualize._engine.capabilities.tty import (
                            TTY as _TTY,
                        )
                        from functualize._engine.capabilities.tty import (
                            terminal_available,
                        )

                        if annotation is _TTY and not terminal_available():
                            resolved[binding.name] = None
                            continue

                    # Create fresh per-invocation instance
                    if annotation not in per_invocation_caps:
                        instance = self._create_per_invocation_cap(
                            annotation, context, per_invocation_caps
                        )
                        per_invocation_caps[annotation] = instance
                    resolved[binding.name] = per_invocation_caps[annotation]
                    continue

                # Per-invocation capabilities take precedence over DI registry
                if annotation in per_invocation_caps and binding.qualifier is None:
                    resolved[binding.name] = per_invocation_caps[annotation]
                    continue

                # Try resolving from the DI registry
                try:
                    instance = self._di_registry.resolve(
                        annotation,
                        qualifier=binding.qualifier,
                        caps=per_invocation_caps,
                    )
                    resolved[binding.name] = instance
                except MissingProviderError:
                    if is_optional:
                        resolved[binding.name] = None
                    else:
                        raise

        return resolved, per_invocation_caps

    def _create_per_invocation_cap(
        self,
        type_: type,
        context: ExecutionContext,
        caps: dict[type, Any],
    ) -> Any:
        """Create a fresh per-invocation capability instance.

        A lookup in the capability registry, not a ladder over concrete types.
        It was a 129-line ``if/elif`` chain ending in a bare ``type_()``
        fallback, so a capability whose branch was never added was constructed
        with no arguments — which either worked by accident or produced an
        inert object, and never said which. Every branch is now a
        ``CapabilitySpec.factory`` written beside its capability (ADR-014).

        Args:
            type_: The capability type to create.
            context: The current execution context.
            caps: Already-created per-invocation capabilities.

        Returns:
            A new instance of the capability type.

        Raises:
            KeyError: If ``type_`` is not in the registry. Deliberately loud:
                the old silent fallback is the failure this replaced.
        """
        from functualize._engine.capabilities.registry import (
            SPEC_BY_TYPE,
            CapabilityContext,
        )

        # The one type resolved by *identity against a runtime value* rather
        # than statically: the config-view class is discovered at boot, so it
        # cannot be a key in a registry written at import time.
        if self._config_view_type is not None and type_ is self._config_view_type:
            section, scope = self._config_section(context.job_name, context.method_name)
            return self._make_config_view(section, scope=scope)

        spec = SPEC_BY_TYPE.get(type_)
        if spec is None or spec.factory is None:
            raise KeyError(
                f"no capability factory for {type_!r}. Declare a CapabilitySpec "
                f"beside the capability and add its name to "
                f"_primitives/capability_names.INJECTED_PARAM_TYPE_NAMES; see "
                f"contributor/adr/014-capability-registry.md."
            )
        return spec.factory(CapabilityContext(engine=self, context=context, caps=caps))

    def _run_deferred_shells(self, context: ExecutionContext) -> None:
        """Unwind ``sh.defer()`` registrations for this invocation (§B.5).

        Owned by the engine because it owns job lifecycle. Never raises — a
        cleanup failure must not replace the job's own result or exception.
        """
        caps = context.capabilities
        if not caps:
            return
        from functualize._types.shell import Shell

        shell = caps.get(Shell)
        run_deferred = getattr(shell, "run_deferred", None)
        if run_deferred is None:
            return
        try:
            run_deferred()
        except Exception:
            logger.warning("Deferred shell unwind failed", exc_info=True)

    def _resolve_prompt_capability(self, request: Any = None) -> Any:
        """A ``Prompt`` bound to the active collector, or ``None``.

        ``None`` when nothing can collect — which is the non-interactive
        answer, and is what turns a would-be hang into a typed error at the
        call site (see ``_engine/missing_value``).
        """
        from functualize._engine.capabilities.prompt import Prompt as _Prompt

        host = self._host
        collector = host.collector(request) if host is not None else None
        if collector is None:
            return None
        return _Prompt(_provider=collector)

    def _resolve_shell_sinks(
        self,
    ) -> tuple[Callable[[str], None] | None, Callable[[str], None] | None]:
        """Bind the Shell's two channels to the active surface (S6b T-S6b-3).

        Returns ``(echo_sink, output_sink)``:

        * **echo** — the command line being run. Diagnostic, so it shares
          ``log()``'s destination: **stderr** when piped. Sending it to stdout
          would interleave "$ git status" into a caller's data stream.
        * **output** — live output under ``stream=True``. Data, so it goes to
          **stdout** when piped (§C.1), which is what makes
          ``func build | grep …`` work.

        A TUI surface overrides both with its panel writer; the fallback below
        is the plain/piped CLI, which is also the right answer for a job run
        under MCP or from a test.
        """
        # A plugin-provided hook on the host, not a kernel convention: nothing
        # in `src/` defines it, and a surface that wants to own the shell's
        # output installs it. Absent is the normal case.
        writer = getattr(self._host, "shell_surface_writer", None)
        if callable(writer):
            sinks = writer()
            if isinstance(sinks, tuple) and len(sinks) == 2:
                return sinks

        def _echo(text: str) -> None:
            print(text, file=sys.stderr, flush=True)

        def _out(text: str) -> None:
            sys.stdout.write(text)
            sys.stdout.flush()

        return _echo, _out

    def _resolve_shell_program(self) -> str | None:
        """Resolve ``[shell] program`` from config (None → platform default)."""
        return self._resolve_shell_setting(SHELL_PROGRAM.key)

    def _resolve_sudo_password(self) -> Any:
        """Resolve ``[shell] sudo_password`` as a ``Secret`` (§B.4/§B.6).

        Wrapped so it masks in any echo and is redacted from command displays;
        None when unset (``sh.sudo`` then requires an explicit ``password=``).
        """
        value = self._resolve_shell_setting(SHELL_SUDO_PASSWORD.key, secret=True)
        if value is None:
            return None
        from functualize._types.redaction import Secret

        return Secret(value)

    @staticmethod
    def _secrets_of(model: Any) -> frozenset[str]:
        """The secret strings carried by an already-resolved config model.

        Feeds ``WiredStdout`` so a secret cannot leak through the explicit data
        channel any more than through a command echo (schema §5). Best-effort by
        design: redaction must never be the reason a job fails, so any problem
        yields an empty set rather than raising.

        Takes the model rather than a job name on purpose. This used to resolve
        the config a *second* time, from the job name, with ``cli_values={}`` —
        so a credential passed as ``--credential`` was in the model the job
        received and absent from the set that redacts its output, and
        ``out.write(config.credential)`` printed it in full. The env tier
        masked, which is why every test passed. Only the instance the job is
        actually handed has seen every precedence tier, so only it can answer
        this. Resolving twice also duplicated any ``RemoteSource`` fetch and
        could redact a rotated-away value.
        """
        from functualize._types.redaction import collect_secret_values, is_secret_field

        if model is None:
            return frozenset()

        fields = getattr(type(model), "model_fields", None)
        if not isinstance(fields, dict):
            return frozenset()

        values: list[Any] = []
        plain: set[str] = set()
        for name, info in fields.items():
            try:
                value = getattr(model, name)
            except Exception:
                continue
            values.append(value)
            # `collect_secret_values` only sees real `Secret` instances. A field
            # marked with `json_schema_extra={"secret": True}` stays a plain
            # `str`, so without this branch the marker would mask the field in
            # `info --job` while its value flowed through `out.emit()` intact —
            # the declaration/value split this work exists to close. One
            # detector, both markers.
            if is_secret_field(info) and isinstance(value, str) and value:
                plain.add(value)
        return frozenset(collect_secret_values(values) | plain)

    def _arm_output_redaction(self, context: ExecutionContext, model: Any) -> None:
        """Tell this run's ``Stdout`` and ``Prompt`` which strings to mask.

        Called once the config model the job will receive exists. DI wiring runs
        first — a capability has to be built before the job's arguments are
        resolved — so the capability starts with an empty set and is armed here
        rather than at construction.
        """
        from functualize._engine.capabilities.prompt import Prompt
        from functualize._engine.capabilities.stdout import WiredStdout

        secrets = self._secrets_of(model)
        if not secrets or context.capabilities is None:
            return
        # `rc.prompts` is built on first use, which is after this. Put it in the
        # map now, where `rc.prompts` looks first, so it cannot start unarmed.
        context.capabilities.setdefault(Prompt, Prompt(_caps=context.capabilities))
        for cap in context.capabilities.values():
            if isinstance(cap, (WiredStdout, Prompt)):
                cap.add_secrets(secrets)

    def _resolve_shell_setting(self, key: str, *, secret: bool = False) -> str | None:
        """Resolve a non-empty string from the ``[shell]`` config section."""
        resolver = getattr(self, "_settings_resolver", None)
        if resolver is not None:
            value = resolver(f"{SHELL_PROGRAM.section}.{key}")
            return value if isinstance(value, str) and value.strip() else None
        chain = self._live_resolution_chain()
        if chain is None:
            return None
        try:
            resolved = chain.resolve(key, SHELL_PROGRAM.section, secret=secret)
        except Exception:
            return None
        value = getattr(resolved, "value", None)
        return value if isinstance(value, str) and value.strip() else None

    @property
    def job_graph(self) -> Any:
        """The dependency graph, built and validated on first use."""
        if self._job_graph is None:
            from functualize._engine.job_graph import JobGraph

            self._job_graph = JobGraph(self._registered_jobs)
        return self._job_graph

    def _declared_dep_names(self, job_name: str) -> list[str]:
        """Direct dependencies of ``job_name`` — `Deps` and `FromJob` alike."""
        names: list[str] = self.job_graph.deps_of(job_name)
        return names

    def _exec_policy(self) -> Any:
        """The `Exec` policy (timeout/retry/run), built once per engine.

        One instance because run-mode dedup is session state: a fresh policy
        per invocation would make ``Exec(run="once")`` run once *per call*.
        """
        if self._exec_policy_impl is None:
            from functualize._engine.exec_policy import ExecPolicy

            self._exec_policy_impl = ExecPolicy()
        return self._exec_policy_impl

    def _run_mode_skip(self, job_name: str, function: Any, context: Any) -> bool:
        """True when `Exec.run` says this invocation is a duplicate."""
        exec_decl = getattr(
            getattr(function, "__functualize_job__", None), "exec", None
        )
        mode = getattr(exec_decl, "run", "always") if exec_decl else "always"
        if mode == "always":
            return False

        args_hash = self._args_hash_for(context)
        cache = self._exec_policy().run_modes
        if cache.seen(job_name, mode, args_hash):
            return True
        cache.remember(job_name, mode, args_hash)
        return False

    def _inject_from_job(
        self, job_name: str, function: Any, context: Any, scope_id: str | None
    ) -> None:
        """Fill each ``FromJob`` parameter with the upstream's value (§D.5).

        Two ways to satisfy one meaning — "give me that job's result":

        * **Inside a workflow scope**, read the walk's recorded step result.
          The graph already ordered the upstream and the walk already ran it;
          running it again here would execute it outside the scope and defeat
          the memoization. Boot validation guarantees the node is an ancestor,
          so a missing record means the walk genuinely has not reached it.
        * **Outside**, read the fingerprint record. The dependency pass above
          has already ensured the upstream ran or was fresh, so by this point
          a value exists unless the upstream declared no `Fingerprint` (there
          is nowhere to record one) or its return was not serializable.

        An explicitly-passed argument always wins: a caller naming the value
        is not overridden by a cached one.
        """
        from functualize._types.from_job import from_job_refs, from_job_types

        refs = from_job_refs(function)
        if not refs:
            return

        # The declared `T` in `Annotated[T, FromJob(...)]`. The writer stored
        # JSON-compatible data without a reliable type; the consumer's
        # annotation is what rebuilds `Report` rather than `{"rows": 42}`.
        wanted = from_job_types(function)

        live = context.metadata.get("_from_job_live") or {}

        for param, ref in refs.items():
            if param in context.call_kwargs:
                continue  # caller supplied it
            if ref.name in live:
                context.call_kwargs[param] = live[ref.name]
                context.injected.add(param)
                continue
            request = getattr(context, "request", None)
            group_option_values = self._dependency_group_values(
                function, ref.name, getattr(request, "group_option_values", None)
            )
            value = self._from_job_value(
                ref, scope_id, wanted.get(param), group_option_values
            )
            if value is not None:
                context.call_kwargs[param] = value
                context.injected.add(param)

    def _live_step_value(self, scope_id: str, step: str) -> Any:
        """The in-process value for ``step`` in this walk, if it is still held.

        Only reached when the recorded value could not be carried, so this is
        the tail: a step returning a live handle. Returns None when the walk
        is not this process's — a resumed scope has records but no memory, and
        None is the honest answer there.
        """
        live = self._live_step_values.get(scope_id) or {}
        return live.get(step)

    def publish_live_step_value(self, scope_id: str, step: str, value: Any) -> None:
        """Record a step's in-process value for the duration of this walk."""
        self._live_step_values.setdefault(scope_id, {})[step] = value

    def forget_live_step_values(self, scope_id: str) -> None:
        """Drop a finished walk's in-process values."""
        self._live_step_values.pop(scope_id, None)

    def _from_job_value(
        self,
        ref: Any,
        scope_id: str | None,
        expected_type: Any = None,
        group_option_values: dict[str, Any] | None = None,
    ) -> Any:
        """The recorded value for one ``FromJob`` reference, or None.

        Reads **both** stores, and that is the shape of the question rather
        than a leftover: inside a walk the value is a step record, outside one
        it is a fingerprint. `store-substrate`/T3 made the difference visible —
        this used to be two calls on one facade.
        """
        store = self._state_store()
        if store is None:
            return None

        from functualize._primitives.fingerprint import reusable_return_value
        from functualize._primitives.walk_reads import NotCarriable, Recorded, read_node

        if scope_id is not None:
            # Inside a walk the value is the walk's own step record, read
            # through the port (ruling R-3) and handed over in the record shape
            # `reusable_return_value` reads.
            from functualize._engine.walk_reads import step_records

            records = step_records(self._runtime_store, scope_id)
            for key, record in records.items():
                if key.split("::", 1)[0] != ref.name:
                    continue
                if record.get("return_value_kind") == "missing_recovery_value":
                    raise ValueError(
                        f"effecting step {ref.name!r} was confirmed ran without a return value"
                    )
                break
            result = read_node(records, ref.name, expected_type)
            if isinstance(result, Recorded) and result.value is not None:
                return result.value
            if isinstance(result, (Recorded, NotCarriable)):
                # Preserve FromJob's live fallback for an uncarriable or None
                # result. A missing record still falls through to fingerprints.
                return self._live_step_value(scope_id, ref.name)
            if any(key.split("::", 1)[0] == ref.name for key in records):
                # A matching failed record was already part of this walk.
                # FromJob previously stopped here; falling through would read
                # an older fingerprint from another run.
                return self._live_step_value(scope_id, ref.name)

        for method in ("checksum", "timestamp", "none"):
            record = store.get_fingerprint(
                self.fingerprint_key_for(ref.name, method, group_option_values)
            )
            if record is not None:
                return reusable_return_value(
                    record, job_name=ref.name, expected_type=expected_type
                )
        return None

    def _preflight(self) -> Any:
        """The guard/fingerprint pipeline, built once per engine."""
        if self._preflight_pipeline is None:
            from functualize._engine.preflight import Preflight

            self._preflight_pipeline = Preflight(
                self._state_store(), root=self.fresh_root
            )
        return self._preflight_pipeline

    def _preflight_check(
        self, job_name: str, function: Any, context: Any
    ) -> Any | None:
        """Evaluate guards and staleness, or None when nothing is declared.

        Returning None for an undeclared job keeps the common case free: a
        plain `@job` pays no state-store read and no guard evaluation.
        """
        declaration = getattr(function, "__functualize_job__", None)
        if declaration is None:
            return None
        if (
            getattr(declaration, "guards", None) is None
            and getattr(declaration, "cache", None) is None
            and getattr(getattr(declaration, "exec", None), "platforms", None) is None
        ):
            return None

        rc = self._run_context_of(context)
        config = getattr(rc, "job_config", None) if rc is not None else None
        decision = self._preflight().check(
            job_name,
            declaration,
            config=config,
            args_hash=self._args_hash_for(context),
        )
        context.metadata["preflight"] = {
            "state": decision.verdict.state.value,
            "reason": decision.verdict.reason,
            "checks": list(decision.verdict.checks),
        }
        return decision

    @staticmethod
    def _bind_preflight_capabilities(context: Any, decision: Any) -> None:
        """Complete every capability whose spec declares a pre-flight bind.

        DI resolves before the pre-flight runs — it must, because the
        pre-flight's args hash reads ``context.injected`` — so a capability
        carrying pre-flight data is injected **empty** and completed here, the
        last point before the body is invoked at which the decision exists.

        Which capabilities those are is read from the registry rather than
        written out here. The old shape was one hard-coded call at one line:
        lose it and the capability resolves, injects, and reports nothing, with
        no error anywhere — the "wired but inert" failure
        ``contributor/guides/wiring-discipline.md`` exists for. A second
        capability of the same shape would have had to remember it again; now
        it declares it and this loop finds it.

        A job that asked for none of them costs nothing here.
        """
        from functualize._engine.capabilities.registry import CAPABILITY_SPECS

        caps = context.capabilities or {}
        if not caps:
            return
        for spec in CAPABILITY_SPECS:
            if spec.preflight_bind is None or spec.type is None:
                continue
            instance = caps.get(spec.type)
            if instance is not None:
                spec.preflight_bind(instance, decision)

    def _preflight_result(
        self, job_name: str, context: Any, decision: Any, start_time: float
    ) -> JobResult:
        """The JobResult for a job the pre-flight pipeline stopped."""
        from functualize._engine.guards import GuardState

        state = decision.verdict.state
        status = {
            # A failing `Precondition` is a refusal, not a failure: nothing
            # ran and nothing raised — the job declined to start because a
            # declared condition for running it was not met. Its own docstring
            # already says "non-zero = refuse"; this is where that becomes an
            # exit code the caller can act on (3, not 1).
            GuardState.ERROR: RunStatus.REFUSED,
            GuardState.REFUSED: RunStatus.REFUSED,
            GuardState.BLOCKED: RunStatus.BLOCKED,
        }.get(state, RunStatus.SKIPPED)

        duration_ms = (time.perf_counter() - start_time) * 1000
        self._event_bus.emit(
            "job.execute.end",
            resource=job_name,
            job_name=job_name,
            duration_ms=duration_ms,
            status=status.value.lower(),
        )
        metadata = dict(context.metadata)
        metadata["skip_reason"] = decision.verdict.reason
        return JobResult(
            status=status,
            return_value=(
                decision.recorded_value if status is RunStatus.SKIPPED else None
            ),
            duration_ms=duration_ms,
            metadata=metadata,
            job_name=job_name,
        )

    @staticmethod
    def _run_context_of(context: Any) -> Any:
        from functualize._engine.capabilities.runcontext import RunContext

        caps = getattr(context, "capabilities", None) or {}
        return caps.get(RunContext)

    def _dependency_group_values(
        self,
        parent_function: Callable[..., Any],
        dependency_name: str,
        parent_values: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        """Forward only options owned by a group both jobs actually consume."""
        if not parent_values:
            return None
        parent_fields = {
            (options.__group_path__, field)
            for _, options in self._group_options_params(parent_function)
            for field in options.model_fields
        }
        dependency = self.get_job(dependency_name)
        return {
            field: parent_values[field]
            for _, options in self._group_options_params(dependency.function)
            for field in options.model_fields
            if field in parent_values
            and (options.__group_path__, field) in parent_fields
        }

    def _group_options_params(
        self, function: Callable[..., Any]
    ) -> tuple[tuple[str, Any], ...]:
        """The ``(param_name, class)`` pairs of a function's GroupOptions params.

        Cached like the resolution plan, and for the same reason: this runs on
        every execution, and ``get_type_hints`` on a job that declares none is
        pure overhead.

        The key is the identity of a callable that outlives the run. For a
        function job that is ``function`` itself — materialization swaps the
        entry to the real function before any introspection. A class job's run
        rebinds ``context.function`` to a fresh ``functools.partial`` every
        time, so keying on *that* filed one entry per run under the id of a
        temporary, and a recycled id could hand back another job's pairs. The
        partial's ``func`` is the method as the class holds it, which is stable,
        so that is the key. Two stable keys still exist for one class job — the
        registered proxy (read by ``_resolve_group_options``) and the method
        (read through the partial by the freshness key) — which costs one extra
        introspection per method per process, not a wrong answer.
        """
        # A class job's rebind replaces `context.function` with a
        # `functools.partial`, and the freshness hash reads this through it.
        # `inspect.signature` follows a partial to its `func` and drops the
        # receiver it pre-bound, but `get_type_hints` does not — it answers
        # `{}`, so a PEP 563 annotation would go unresolved and a
        # `GroupOptions` parameter would silently vanish from the args hash.
        # `resolved_hints` deliberately swallows that failure, so nothing else
        # would notice. The same subject is the cache key, for the reason above.
        hints_subject = (
            function.func if isinstance(function, functools.partial) else function
        )
        try:
            cached = self._group_options_cache.get(hints_subject)
        except TypeError:
            cached = None
        if cached is not None:
            return cached

        from functualize._primitives.group_options_detection import (
            is_group_options_class,
        )

        sig = inspect.signature(function)
        hints = resolved_hints(hints_subject)
        found: list[tuple[str, Any]] = []
        for param_name, param in sig.parameters.items():
            annotation = hints.get(param_name, param.annotation)
            if is_group_options_class(annotation):
                found.append((param_name, annotation))

        result = tuple(found)
        with contextlib.suppress(TypeError):
            self._group_options_cache[hints_subject] = result
        return result

    def _resolve_group_options(
        self,
        function: Callable[..., Any],
        context: ExecutionContext,
        cli_values: dict[str, Any] | None,
        prepared: PreparedInputValues | None = None,
    ) -> None:
        """Build and inject each declared ``GroupOptions`` parameter (S6a).

        A ``GroupOptions`` subclass carries the flags declared by a *group*,
        not by this job, so it is resolved against the **group path** rather
        than the job name: ``class DeployOptions(GroupOptions, group="deploy")``
        reads the ``[deploy]`` config section and the ``DEPLOY__ENV`` env var.
        Everything else is the job-config ladder unchanged, which is why this
        delegates to the same ``_config_resolver``: default < config file <
        env < group-CLI (D-c — a mid-path flag beats the environment, matching
        how a job's own flag beats it).

        ``cli_values`` is the **flat** merge the dispatcher produced, nearest
        declaration already winning (§5, C-D3). Each class is handed only the
        keys it declares, so a job that injects two ancestor types sees one
        value for a field they share.

        Resolution is unconditional, not gated on ``cli_values``: a job run as
        ``invoke("deploy.web.run")`` has no CLI layer but must still see its
        group's file/env/default values, and must see the same ones the CLI
        run resolves.
        """
        declared = self._group_options_params(function)
        if not declared:
            return

        for param_name, options_class in declared:
            group_path: str = options_class.__group_path__
            if prepared is not None:
                if group_path in prepared.group_models:
                    group_instance = prepared.group_models[group_path]
                    context.call_kwargs[param_name] = group_instance
                    context.injected.add(param_name)
                    self._arm_output_redaction(context, group_instance)
                continue
            field_names = set(options_class.model_fields.keys())
            scoped_values = (
                {k: v for k, v in cli_values.items() if k in field_names}
                if cli_values
                else {}
            )
            instance = self._build_group_options(options_class, scoped_values)
            context.call_kwargs[param_name] = instance
            context.injected.add(param_name)
            self._arm_output_redaction(context, instance)

    def _fallback_field_resolver(
        self,
        model_class: type,
        owner: str,
        *,
        scope: Literal["group", "job"] = "job",
        cli_values: Mapping[str, Any] | None = None,
        evaluate_defaults: bool = False,
        strict_sources: bool = False,
    ) -> tuple[Any, ...]:
        """Resolve fields when an engine was built directly without a host resolver."""
        from types import SimpleNamespace

        from functualize._types.redaction import is_secret_field

        cli = dict(cli_values or {})
        resolved_model: Any | None = None
        if self._config_resolver is not None:
            config_view = self._make_config_view(owner, scope=scope)
            job_arg = owner.replace(".", "_") if scope == "group" else owner
            try:
                resolved_model = self._config_resolver(
                    config_class=model_class,
                    job_name=job_arg,
                    config_view=config_view,
                    cli_values=cli,
                )
            except ValidationError:
                resolved_model = None

        model_fields = getattr(model_class, "model_fields", {})
        items: list[Any] = []
        for name, field_info in model_fields.items():
            secret = is_secret_field(field_info)
            is_req = bool(field_info.is_required())
            has_factory = getattr(field_info, "default_factory", None) is not None
            if name in cli:
                items.append(
                    SimpleNamespace(
                        name=name,
                        is_set=True,
                        required=is_req,
                        secret=secret,
                        source="cli",
                        origin="cli",
                        has_default_factory=has_factory,
                        value=cli[name],
                    )
                )
            elif resolved_model is not None and hasattr(resolved_model, name):
                items.append(
                    SimpleNamespace(
                        name=name,
                        is_set=True,
                        required=is_req,
                        secret=secret,
                        source="config",
                        origin="config_resolver",
                        has_default_factory=has_factory,
                        value=getattr(resolved_model, name),
                    )
                )
            elif not is_req:
                items.append(
                    SimpleNamespace(
                        name=name,
                        is_set=True,
                        required=False,
                        secret=secret,
                        source="default",
                        origin="model default",
                        has_default_factory=has_factory,
                        value=(
                            None
                            if has_factory and not evaluate_defaults
                            else (
                                field_info.default_factory()
                                if has_factory
                                else getattr(field_info, "default", None)
                            )
                        ),
                    )
                )
            else:
                items.append(
                    SimpleNamespace(
                        name=name,
                        is_set=False,
                        required=True,
                        secret=secret,
                        source="default",
                        origin="missing",
                        has_default_factory=has_factory,
                        value=None,
                    )
                )
        return tuple(items)

    def _build_group_options(
        self, options_class: type[GroupOptions], cli_values: dict[str, Any] | None
    ) -> Any:
        """Resolve one group's options for both a run and a read-only key lookup."""
        group_path: str = options_class.__group_path__
        scoped_values = {
            name: value
            for name, value in (cli_values or {}).items()
            if name in options_class.model_fields
        }
        if self._config_resolver is None:
            return options_class(**scoped_values)
        # Env variable names flatten a dotted group path; the config view
        # retains the dots so a section such as [deploy.web] still resolves.
        return self._config_resolver(
            config_class=options_class,
            job_name=group_path.replace(".", "_"),
            config_view=self._make_config_view(group_path, scope="group"),
            cli_values=scoped_values,
        )

    def _resolve_config_model(
        self,
        function: Callable[..., Any],
        context: ExecutionContext,
        config_class: type,
        job_name: str,
        prepared: PreparedInputValues | None = None,
    ) -> None:
        """Resolve a Pydantic config model and inject into context."""
        from pydantic import BaseModel

        if prepared is not None:
            if prepared.config_model is not None:
                name = self._inject_config_instance(
                    function, context, config_class, prepared.config_model
                )
                if name is not None:
                    context.injected.add(name)
            return

        # Build a config view using the injected factory. A class job's
        # section is its group's, not its method job name — see
        # `_config_section`.
        section, scope = self._config_section(job_name, context.method_name)
        config_view = self._make_config_view(section, scope=scope)

        # Extract CLI values from call_kwargs that match config fields
        cli_values: dict[str, Any] = {}
        config_field_names = set(
            cast("type[BaseModel]", config_class).model_fields.keys()
        )
        for field_name in config_field_names:
            if field_name in context.call_kwargs:
                cli_values[field_name] = context.call_kwargs.pop(field_name)

        if self._config_resolver is not None:
            config_instance = self._config_resolver(
                config_class=config_class,
                job_name=section,
                config_view=config_view,
                cli_values=cli_values,
            )
        else:
            config_instance = config_class(**cli_values)
        name = self._inject_config_instance(
            function, context, config_class, config_instance
        )
        if name is not None:
            context.injected.add(name)

    def _inject_config_instance(
        self,
        function: Callable[..., Any],
        context: ExecutionContext,
        config_class: type,
        config_instance: Any,
    ) -> str | None:
        """Bind a resolved config model into RunContext, call kwargs, and class receiver.

        Returns the parameter it filled, for the caller to record as injected:
        `_resolve_config_model` stays the documented writer of
        `context.injected` (tests/engine/test_lifecycle_order.py).
        """
        injected: str | None = None
        from pydantic import BaseModel

        from functualize._engine.capabilities.runcontext import RunContext

        rc = context.capabilities.get(RunContext) if context.capabilities else None
        if rc is not None:
            rc.job_config = config_instance

        # This instance has seen every precedence tier, the command line
        # included; nothing earlier has. Arm output redaction from it.
        self._arm_output_redaction(context, config_instance)

        # Find the config parameter name in the function signature and inject.
        #
        # Annotations are resolved rather than read raw. Under
        # `from __future__ import annotations` (PEP 563) every annotation is a
        # string, so `isinstance(annotation, type)` below matches nothing, no
        # parameter is injected, and the job dies at call time with a
        # "missing 1 required positional argument" that names the config
        # parameter but says nothing about config. Discovery already resolves
        # hints for this exact reason; this path had been left raw.
        sig = inspect.signature(function)
        # Empty when a hint cannot be resolved (a TYPE_CHECKING-only import);
        # the loop then falls back to the raw annotation rather than failing.
        hints = resolved_hints(function)

        for param_name, param in sig.parameters.items():
            annotation = hints.get(param_name, param.annotation)
            if (
                isinstance(annotation, type)
                and issubclass(annotation, BaseModel)
                and annotation is not BaseModel
                and issubclass(annotation, config_class)
            ):
                context.call_kwargs[param_name] = config_instance
                injected = param_name
                break

        if context.method_name is not None:
            # F1 "instance per run": the instance `_config` just built from the
            # resolved values *is* the receiver. Rebinding here — the only
            # place that holds both the instance and the function — is what
            # keeps the engine from growing a second lifecycle for jobs that
            # happen to be methods. The local `function` in
            # `_execute_lifecycle` stays the proxy, which is what its argument
            # validation and group-option resolution must read; only the
            # callable that actually runs is rebound.
            context.function = functools.partial(
                getattr(context.config_class, context.method_name), config_instance
            )
        return injected

    def _execute_with_lifecycle(self, context: ExecutionContext) -> JobResult:
        """Execute a job with hooks, middleware, and instrumentation.

        Catches all exceptions to ensure hooks always fire and a
        JobResult is always returned.

        Args:
            context: The fully-resolved execution context.

        Returns:
            JobResult with status, duration, return value, exception info.
        """
        job_name = context.job_name
        function = context.function
        call_kwargs = context.call_kwargs

        # Fire PRE_EXECUTE hooks — may block execution
        decision = self._hook_registry.invoke_pre_execute(
            job_name, context, context.call_kwargs
        )
        if decision is not None and decision.action == "block":
            duration_ms = context.elapsed_ms
            self._hook_registry.invoke(HookEvent.ON_TEARDOWN, job_name, context)
            self._event_bus.emit(
                "job.execute.end",
                resource=job_name,
                job_name=job_name,
                duration_ms=duration_ms,
                status="failure",
            )
            return JobResult(
                status=RunStatus.FAILURE,
                return_value=None,
                duration_ms=duration_ms,
                metadata={**dict(context.metadata), "blocked_reason": decision.reason},
                job_name=job_name,
            )

        # Handle MODIFY decision - replace kwargs
        if (
            decision is not None
            and decision.action == "modify"
            and decision.kwargs is not None
        ):
            context.call_kwargs = decision.kwargs
            call_kwargs = decision.kwargs

        # Fire before_job hook (pass RunContext from capabilities)
        from functualize._engine.capabilities.runcontext import (
            RunContext as _RunContext,
        )

        _rc_for_hooks = (
            context.capabilities.get(_RunContext, context)
            if context.capabilities
            else context
        )
        self._hook_registry.invoke(HookEvent.BEFORE_JOB, job_name, _rc_for_hooks)

        result_value: Any = None
        exception: BaseException | None = None
        escaped: list[BaseException] = []

        control = context.request.control if context.request else None

        def _execute_job() -> Any:
            return _call_recording_escape(
                job_name, function, call_kwargs, escaped, control
            )

        try:
            if self._middleware_chain.has_middleware:
                result_value = self._middleware_chain.execute(
                    context,
                    _execute_job,
                    di_registry=self._di_registry,
                    resolution_plan_cache=self._resolution_plan_cache,
                )
            else:
                result_value = _execute_job()
            if control is not None and control.unanswered:
                # The job caught the stop. It still ran without its answer.
                raise RunStopped("not_answered")
        except BaseException as exc:
            exception = exc
            self._hook_registry.invoke(
                HookEvent.AFTER_FAILURE, job_name, _rc_for_hooks, exception=exc
            )
        else:
            self._hook_registry.invoke(
                HookEvent.AFTER_SUCCESS, job_name, _rc_for_hooks, result=result_value
            )

        # Always fire teardown
        self._event_bus.emit(
            "job.teardown.start",
            resource=job_name,
            job_name=job_name,
        )
        self._hook_registry.invoke(HookEvent.ON_TEARDOWN, job_name, _rc_for_hooks)
        teardown_duration = context.elapsed_ms
        self._event_bus.emit(
            "job.teardown.end",
            resource=job_name,
            job_name=job_name,
            duration_ms=teardown_duration,
        )

        # Emit completion event
        duration_ms = context.elapsed_ms
        self._event_bus.emit(
            "job.execute.end",
            resource=job_name,
            job_name=job_name,
            duration_ms=duration_ms,
            status="failure" if exception else "success",
        )

        # Merge RunContext metadata into result metadata
        result_metadata = dict(context.metadata)
        if hasattr(_rc_for_hooks, "_result_metadata"):
            result_metadata.update(_rc_for_hooks._result_metadata)
        if hasattr(_rc_for_hooks, "_metadata"):
            # Only merge non-framework keys from RunContext's _metadata
            for k, v in _rc_for_hooks._metadata.items():
                if k not in result_metadata:
                    result_metadata[k] = v

        if exception is not None:
            _mark_raised_by_job(result_metadata, exception, escaped)
            cancelled = (
                isinstance(exception, RunStopped) and exception.reason == "cancelled"
            )
            return JobResult(
                status=RunStatus.CANCELLED if cancelled else RunStatus.FAILURE,
                return_value=None,
                duration_ms=duration_ms,
                metadata=result_metadata,
                exception=exception,
                job_name=job_name,
            )

        return JobResult(
            status=RunStatus.SUCCESS,
            return_value=result_value,
            duration_ms=duration_ms,
            metadata=result_metadata,
            job_name=job_name,
        )
