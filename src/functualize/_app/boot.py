"""Boot orchestration for FunctualizeApp.

Contains the composition root logic that wires together all peer layers:
- boot_static: Fast path for fully-explicit configuration (zero I/O)
- boot_standard: Full boot with filesystem discovery, plugin loading, config resolution
- build_resolution_chain: Classic config chain construction [CLI → Env → Files → Defaults]
- discover_config_path: Upward search for config files matching pattern
- init_observability: EventBus + MiddlewareStack initialization
- wire_children_to_pipeline: Discover, validate, and wire child projects into
  the resolution pipeline (single source of truth for child projects)
- resolve_and_register_jobs: Use resolution pipeline to discover and register jobs
- register_descriptors: Register job descriptors from providers

This module is the composition root — the only internal module allowed to
import from ALL peer layers (`_discovery`, `_config`, `_engine`, `_plugins`,
`_events`, `_primitives`, `_types`).

It must NOT import from `_cli/` or any public folder.
"""

from __future__ import annotations

import contextlib
import glob as glob_module
import logging
import os
import re
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator, Mapping

    from functualize._engine.executor import JobExecutionEngine
    from functualize._types.descriptors import JobDescriptor
    from functualize._types.persistence import RuntimeStore, StoreProfile
    from functualize._types.protocols import EngineHost, StoreSubstrate

from functualize._app.environment import detect_environment
from functualize._app.impl import build_resource_locator
from functualize._app.job_tags import with_transform_tags
from functualize._app.state import AppState
from functualize._config.chain import ResolutionChain
from functualize._config.project_dirs import (
    ProjectDirectories,
    resolve_project_directories,
)
from functualize._config.sources import CliSource, DefaultSource, EnvSource, FileSource
from functualize._discovery.pipeline import ResolutionPipeline
from functualize._discovery.providers import DirectoryScanProvider, StaticProvider
from functualize._events import HookEvent
from functualize._primitives.locator import ResourceLocator
from functualize._primitives.project_root import find_project_boundary
from functualize._types.errors import (
    RuntimeStoreCapabilityError,
    SubstrateInstallError,
)
from functualize._types.from_job import declared_dependency_names
from functualize._types.functualize_settings import (
    FUNCTUALIZE_SETTINGS,
    PLUGINS_STRICT,
    SHELL_SUDO_PASSWORD,
)
from functualize._types.job_declaration import JobDeclaration

logger = logging.getLogger(__name__)


def load_boot_dotenv(app: Any) -> str | None:
    """Load a .env file according to ``ConfigSources.dotenv``/``dotenv_path``.

    Runs at the very start of boot so the variables are visible to
    ``EnvSource`` when the resolution chain is built. Uses ``override=False``
    so values already present in the environment (including a .env loaded
    earlier by the CLI) win.

    Returns the loaded file's path, or None when nothing was loaded.
    """
    config_sources = app._config_sources
    if not config_sources.dotenv and config_sources.dotenv_path is None:
        return None

    from dotenv import load_dotenv

    if config_sources.dotenv_path is not None:
        explicit = Path(config_sources.dotenv_path)
        if explicit.is_file():
            load_dotenv(str(explicit), override=False)
            AppState.set("dotenv_path", str(explicit))
            return str(explicit)
        logger.warning("dotenv_path '%s' not found, skipping", explicit)
        return None

    cwd_env = Path.cwd() / ".env"
    if cwd_env.is_file():
        load_dotenv(str(cwd_env), override=False)
        AppState.set("dotenv_path", str(cwd_env))
        return str(cwd_env)
    return None


def init_observability(app: Any) -> None:
    """Initialize observability subsystem (idempotent).

    Sets up EventBus, MiddlewareStack, and registers framework event catalog.

    Args:
        app: The FunctualizeApp instance being booted.
    """
    if app._observability_initialized:
        return

    from functualize._app.event_wiring import install_config_event_sink
    from functualize._events.bus import EventBus as _EventBus
    from functualize._events.middleware_stack import (
        MiddlewareStack as _MiddlewareStack,
    )

    app._event_bus = _EventBus()
    app._middleware_stack = _MiddlewareStack()
    install_config_event_sink(app._event_bus)

    # The run log (`durable-run-layer`/T4). Registered here because this is the
    # cross-layer wiring point — `_events` does not know about the run store and
    # must not, which is the same reason `install_config_event_sink` lives here.
    #
    # Subscribing is what turns the log on: with nothing subscribed the bus
    # returns before it builds an event object, so a bare engine costs nothing
    # (AC-6). The subscriber buffers and writes once per run, so no file lock
    # lands on the emit path.
    from functualize._events.run_log import install_run_log as _install_run_log

    def _run_store_for_project() -> Any:
        """The run log, on the **engine's** substrate.

        Resolved through the engine rather than from the cwd, so the run log
        cannot end up in a different project — or, once a substrate is
        configurable, a different backend — from the scope records describing
        the same run. That is spec AC-4 at the one seam where an event
        subscriber, not a run, decides where to write.
        """
        from functualize._primitives.run_store import RunStore

        return RunStore(app.substrate)

    app._run_log = _install_run_log(app._event_bus, _run_store_for_project)

    # The walk log is a *second* subscriber, not a flag on the first, and
    # `_events/walk_log.py` opens with why: the run log buffers and flushes when
    # a run ends, which is exactly too late for anyone watching a walk that is
    # still going. It writes through instead, onto the scope rather than the
    # run, because a scope is advanced by several runs across a resume.
    from functualize._events.walk_log import install_walk_log as _install_walk_log

    def _store_for_project() -> Any:
        """The walk log, on the **engine's** selected store — `_run_store_for_project`'s
        reason, and the same store the walk itself writes its steps to, so an
        event and the step it describes cannot land in different backends.

        Resolved per call from the engine rather than captured at boot: the
        engine can be rebuilt around a reloaded store, and this subscriber
        outlives both it and any one walk."""
        return app._execution_engine._runtime_store

    # The return is discarded: unlike the run log, nothing calls back into
    # this subscriber — it has no buffer to flush and no run to close — and the
    # bus holds the reference that keeps it alive.
    _install_walk_log(app._event_bus, _store_for_project)

    from functualize._events._catalog_entries import (
        get_framework_event_catalog,
    )

    for metadata in get_framework_event_catalog():
        app._event_bus.register_event_metadata(metadata)

    app._observability_initialized = True


def wire_entry_point_jobs(app: Any) -> None:
    """Add the ``functualize.jobs`` provider to the resolution pipeline.

    **``boot_standard`` only — deliberately not ``boot_static``.** Reading the
    entry-point table means walking ``sys.path``, and static wiring exists to
    promise the opposite: it is the "I told you exactly where my jobs are, do
    no I/O" path, guarded by
    ``tests/core/test_static_wiring_fast_path.py``, which fails on a single
    ``listdir`` or ``stat`` during boot. Discovering jobs from installed
    packages *is* discovery, so it belongs to the discovering boot.

    The asymmetry is therefore intended, and the opposite mistake is the easy
    one to make: the first version of this wiring landed in ``boot_static``
    *alone*, where a default ``FunctualizeApp`` never looks, and the reachability
    test caught it. If a future change adds a third boot path, this belongs in
    it only if that path already does discovery.

    **Adds nothing when the group is empty**, which is the overwhelmingly
    common case: almost no installation has a job-publishing package. Reading
    the table to find that out is a cached metadata lookup, so the check costs
    less than the provider it avoids constructing -- and it keeps the pipeline
    a description of where jobs actually come from rather than a list of places
    they might. Three ordering tests assert the pipeline exhaustively, and they
    are right to: a provider that yields nothing still has to be explained.

    Added *last*, after both the directory providers and anything declared
    through ``JobSources``, so an explicitly wired job wins a name collision
    against one an installed distribution supplies. That is the direction every
    other precedence here runs, and the safer one: installing a package should
    not silently replace a job the user wrote or declared. Three ordering tests
    also pin the directory/declared-provider adjacency, which inserting this
    between them would break.

    Costs a metadata read rather than an import --
    :meth:`EntryPointProvider.list_jobs` reads the entry-point table and defers
    ``import`` to materialization -- so this does not forfeit
    warm-boot-zero-imports for anyone who installs a job-publishing package.
    Asserted in ``tests/discovery/test_entry_point_jobs.py``, because neither
    existing zero-import test would notice: both drive
    ``CachedDirectoryScanProvider`` directly rather than a composed boot.
    """
    from functualize._primitives.entry_point_groups import JOBS
    from functualize._primitives.entry_points import entry_points

    if not entry_points(group=JOBS):
        return

    from functualize._discovery.providers import EntryPointProvider

    app._resolution_pipeline.add_provider(EntryPointProvider())


def _select_runtime_store(app: Any) -> tuple[RuntimeStore, StoreSubstrate]:
    """Boot step 6.5 — select and prepare the one runtime store, uncaught.

    The one call both boot paths make. The selection itself lives in
    :mod:`functualize._app.store_selection`: ``runtime_store.url`` names a
    scheme, the factory registered under it (boot's own ``documents`` factory
    by default, see :func:`_register_builtin_store_factory`) prepares the
    store, and the store's profile is checked against what this configuration
    requires. A failure anywhere in it **aborts boot** — nothing catches it,
    which is the whole of the B2 fix. Wrapping this step in a log-and-continue
    would reintroduce the silent degradation it exists to remove.

    The substrate is selected in the same step and returned beside the
    store: the engine's freshness ledger and scope records still speak
    ``StoreSubstrate`` (D-9), and one selection serving both is what keeps
    them on one backend.
    """
    from functualize._app.store_selection import select_runtime_store

    return select_runtime_store(app)


def _register_builtin_store_factory(app: Any) -> None:
    """Register the ``documents`` store through the door plugins use.

    Runs on both boot paths before plugins load, so the default store is
    selected by the same registry lookup as any plugin's and a plugin that
    also claims ``documents`` is refused as a duplicate, never preferred.
    """
    from functualize._app.store_selection import DocumentRuntimeStoreFactory

    app.register_runtime_store_factory(DocumentRuntimeStoreFactory(app))


def _resolve_substrate_claim(app: Any) -> None:
    """Settle who supplies this app's storage: one claimant, or none.

    runtime-persistence-ports/T12, decided in TD-1. Every install and every offer made during
    plugin registration is a claim (``_app/impl.py``); this is the one site
    that sees all of them, so it is where "two claimants" is caught — an eager
    install plus an offer by the same rule as two offers.

    **Two claims refuse; neither wins.** "First wins" would be plugin load
    order deciding storage under another name, which is the accident
    ``tests/plugins/test_substrate_choice_is_not_hook_order.py`` exists to
    forbid. The refusal names every claimant so the operator knows what to
    disable.

    One offer is invoked here and its answer becomes the override that
    :func:`_select_runtime_store` reads on the next line. **Uncaught**, like
    the selection it belongs to: an offer that cannot build its substrate
    aborts boot rather than degrading to the filesystem. That is why the call
    lives here and not behind a config event — ``invoke_config_event`` logs a
    failing hook and carries on, which is right for every config hook and
    wrong for storage.
    """
    claims = getattr(app, "_substrate_claims", ())
    if not claims:
        return
    if len(claims) > 1:
        names = ", ".join(sorted(name for name, _ in claims))
        raise SubstrateInstallError(
            f"{len(claims)} plugins claim this project's storage ({names}). "
            f"A project has one backend, and choosing between them here would "
            f"make storage depend on plugin load order. Disable all but one "
            f"(plugins.disabled in config, or uninstall the others)."
        )
    _name, offer = claims[0]
    if offer is not None:
        app._substrate = offer(app)


@dataclass(frozen=True)
class RequiredCapability:
    """One capability this boot's configuration requires of its store.

    runtime-persistence-ports/T13. ``field`` is a ``StoreProfile`` attribute name, ``value`` is
    what it must read, and ``config_key`` names the setting that declared the
    requirement — carried beside the check because the refusal's reader asks
    *"which setting do I change"*, and the store cannot answer that from its
    own side.
    """

    field: str
    value: bool | str | int | None
    config_key: str
    because: str = ""


def check_required_capabilities(
    profile: StoreProfile,
    required: Mapping[str, RequiredCapability],
) -> None:
    """Raise for the first capability this configuration needs and lacks.

    runtime-persistence-ports/T13, acceptance criterion 3's second half. Runs inside boot step
    6.5, against the selected store's own profile, and a refusal aborts
    boot: there is no weaker store to fall back to, and falling back
    silently is the failure mode ``StoreProfile`` exists to make impossible.
    Fields are visited in sorted order, so which requirement refuses is a
    property of the configuration rather than of the mapping's order.
    """

    for _field, requirement in sorted(required.items()):
        actual = getattr(profile, requirement.field)
        if actual != requirement.value:
            raise RuntimeStoreCapabilityError(
                store=profile.name,
                field=requirement.field,
                config_key=requirement.config_key,
                needed=requirement.value,
                actual=actual,
                because=requirement.because,
            )


def _required_capabilities(app: Any) -> Mapping[str, RequiredCapability]:
    """The capabilities this boot's configuration requires of its store.

    The features that declare requirements land their key here — and the
    first has: registering an effect receiver declares that this
    configuration needs ``durable_outbox=True``
    (``_app/effects.receiver_requirements``), and the refusal fires the
    moment one is registered against a store that cannot serve it. Still to
    land: resume across runners (``multi_machine``), a second process on the
    store (``multi_process``) — each declared by its own feature, never
    invented here to exercise the check.
    """
    from functualize._app.effects import receiver_requirements

    return receiver_requirements(app)


def _drain_outbox(app: Any, store: RuntimeStore) -> None:
    """Deliver, once, what earlier processes left committed in the outbox.

    The end of both boot paths. A dispatcher is built only when receivers are
    registered and the selected store's profile declares the outbox — every
    other combination was refused or skipped at step 6.5 — and this one
    synchronous drain is the whole of the outbox tier's boot work: an intent
    committed by a process that died before delivering it is delivered here,
    by the next process that starts with a receiver for its topic.

    **Caught, unlike step 6.5.** A receiver's failure is already data (the
    dispatcher reschedules it); what reaches here is the queue itself failing
    — a locked or unreadable outbox. The intents stay committed and the next
    drain delivers them, so refusing to start would cost the run and save
    nothing; it is logged as a warning instead.
    """
    from functualize._app.effects import drain

    try:
        report = drain(app, store)
    except Exception as exc:  # noqa: BLE001 — undelivered intents wait, committed
        logger.warning(
            "outbox: boot drain could not read the queue; committed intents "
            "wait for the next drain: %s: %s",
            type(exc).__name__,
            exc,
        )
        return
    if report is not None and (report.delivered or report.failed):
        logger.info(
            "outbox: boot drain delivered %d, rescheduled %d",
            report.delivered,
            report.failed,
        )


def build_engine(
    host: EngineHost,
    *,
    runtime_store: RuntimeStore,
    substrate: StoreSubstrate,
) -> JobExecutionEngine:
    """Construct the engine, complete, for the host that owns it.

    The **one** construction site. ``boot_static`` and ``boot_standard`` each
    carried a near-identical twenty-line block — the same arguments, the same
    twenty-line comment, and the only difference the local alias of two
    imports — so an engine argument added to one and missed in the other
    survived every gate there is. This module is the composition root, so it
    may read the app's own fields; the engine only ever receives the
    :class:`~functualize._types.protocols.EngineHost` port of them.

    The engine **receives** its storage here rather than discovering it
    (runtime-persistence-ports/T11 made that the shape; T12 deleted the resolution it used to
    keep as a fallback): ``runtime_store`` is the store step 6.5 selected, and
    ``substrate`` is the same step's substrate — still needed separately
    because the freshness ledger and scope records speak it (D-9). Both are
    keyword-only and required, so an engine cannot be built here without a
    storage decision — nor anywhere else: `tests/engine/test_engine_receives_its_store.py`
    holds the other half, that an engine built *elsewhere* without one is a
    `TypeError` at the call rather than a resolution.

    Args:
        host: The app the engine belongs to, as the engine's port.
        runtime_store: The selected and prepared runtime store.
        substrate: The substrate the store was selected over.

    Returns:
        The engine, ready to execute.
    """
    from functualize._app.vault_reader import LocalVaultReaderFactory
    from functualize._config.chain import ResolutionChain
    from functualize._config.job_config import JobConfigView, resolve_job_config
    from functualize._config.resolved_field import resolve_job_fields
    from functualize._engine.executor import JobExecutionEngine

    app: Any = host

    def _setting_value(name: str) -> Any:
        return resolve_declared_setting(app, name)

    def _config_view_factory(
        *, section_prefix: str, scope: Literal["group", "job"] = "job"
    ) -> Any:
        chain = getattr(app, "_resolution_chain", None) or ResolutionChain([])
        return JobConfigView(
            resolution_chain=chain,
            default_section_prefix=section_prefix,
            scope=scope,
        )

    def _field_resolver(
        config_class: type,
        job_name: str,
        *,
        scope: Literal["group", "job"] = "job",
        cli_values: dict[str, Any] | None = None,
        evaluate_defaults: bool = False,
        strict_sources: bool = False,
    ) -> list[Any]:
        view = _config_view_factory(section_prefix=job_name, scope=scope)
        return resolve_job_fields(
            config_class=config_class,
            job_name=job_name,
            config_view=view,
            cli_values=cli_values,
            scope=scope,
            evaluate_defaults=evaluate_defaults,
            strict_sources=strict_sources,
        )

    engine = JobExecutionEngine(
        di_registry=app._di_registry,
        hook_registry=app._hook_registry,
        middleware_chain=app._execution_middleware_chain,
        event_bus=app._event_bus,
        max_invoke_depth=app._execution_config.max_invoke_depth,
        plugin_config_registry=app.plugin_config_registry,
        host=host,
        settings_resolver=_setting_value,
        gate_registry=app._gate_registry,
        # Landed on another branch (agent-step-port) while this construction
        # site was being consolidated, so it reached `boot.py`'s two inline
        # calls and not this one. Taking the seal's side of that merge without
        # this line would have dropped agent-step dispatch silently — the
        # engine would build, boot, and refuse every `AgentStep` as unknown.
        agent_step_registry=app._agent_step_registry,
        notifier_registry=app._notifier_registry,
        config_view_factory=_config_view_factory,
        config_resolver=resolve_job_config,
        field_resolver=_field_resolver,
        runtime_store=runtime_store,
        substrate=substrate,
        # The reader behind an injected `Vault`. Built here because the vault
        # source is `_config`'s and the engine may not import it; it reads the
        # app's live chain per invocation, so a `refresh()` is observed.
        vault_reader_factory=LocalVaultReaderFactory(
            app, publisher=build_vault_publisher(app)
        ),
    )
    return engine


def boot_static(app: Any, perf_timeline: Any) -> None:
    """Static wiring fast path — zero filesystem I/O.

    Used when all configuration is explicitly provided. Skips:
    - Directory scanning / module importing
    - Config file discovery
    - Entry-point plugin discovery
    - Filesystem walks for resource location

    Dotenv loading is honored when ``ConfigSources.dotenv`` requests it
    (the only filesystem I/O on this path).

    Target: <5ms cold-start.

    Args:
        app: The FunctualizeApp instance being booted.
        perf_timeline: PerfTimeline for marking boot phases.
    """
    from functualize._config.registry import ProviderRegistry
    from functualize._discovery.registry import JobRegistry
    from functualize._events import HookRegistry
    from functualize._plugins.loader import PluginLoader
    from functualize._primitives.di import DIRegistry

    # Dotenv is the one I/O exception on this path: an explicit
    # ConfigSources(dotenv=True) (e.g. env_only()) is a direct request to
    # load .env before EnvSource resolves.
    load_boot_dotenv(app)

    # Core infrastructure (no filesystem)
    perf_timeline.mark("boot.core_infra.start")
    app._hook_registry = HookRegistry()
    app._di_registry = DIRegistry()

    app.job_registry = JobRegistry(
        hook_registry=app._hook_registry,
        app=app,
    )
    # Empty PluginLoader (no entry-point group to scan)
    app.plugin_loader = PluginLoader("")

    # Gate resolution registry
    from functualize._gate._registry import GateRegistry as _GateRegistry
    from functualize._gate._resolver import ResolveResolver as _ResolveResolver
    from functualize._gate._strategy import GateStrategy as _GateStrategy
    from functualize._gate.prompt_strategy import (
        register_prompt_gate_strategy as _register_prompt_gate_strategy,
    )

    app._gate_registry = _GateRegistry()
    app._gate_registry.register_strategy(
        _GateStrategy.RESOLVE.value, _ResolveResolver()
    )

    # Agent step executors (the agent-step port). Registered, never discovered:
    # built here so it exists before the engine is constructed, and populated
    # through the same `app.extensions.register_agent_step_executor` door a plugin uses.
    from functualize._engine.agent_step import AgentStepRegistry as _AgentStepRegistry

    app._agent_step_registry = _AgentStepRegistry()

    # Notifiers (`workflow-graph-semantics`/T6). Same door, same reason, and
    # core registers **nothing** into it — a default registration makes the
    # refusal unreachable, and a workflow whose "page the on-call on failure"
    # quietly became a debug line is worse than one that refuses to start.
    from functualize._engine.notify import NotifierRegistry as _NotifierRegistry

    app._notifier_registry = _NotifierRegistry()

    # Observability subsystem (lazy-initialized)
    app._observability_initialized = False
    app._event_bus = None
    app._run_log = None
    app._middleware_stack = None

    # Plugin system registries
    from functualize._engine.middleware import ExecutionMiddlewareChain
    from functualize._plugins.config import PluginConfigRegistry

    app.plugin_config_registry = PluginConfigRegistry()
    app._execution_middleware_chain = ExecutionMiddlewareChain()
    app._middleware_registry = app._execution_middleware_chain
    app._scope_registry = {}
    app._plugin_commands_list = []
    app._plugin_command_names = {}
    app._plugin_commands = app._plugin_command_names
    app._plugin_sub_groups = {}
    app._cli_command_cache = None
    app._surfaces = []
    app._surface_stack = []
    app._plugin_name_index = {}

    # The collector resolver is injected here rather than imported inside
    # `_gate`: `_gate` and `_engine` are peers, and this module is the one
    # place allowed to know both.
    from functualize._engine.surface_routing import active_collector

    _register_prompt_gate_strategy(app, collector_factory=active_collector)

    # Core's own agent step executor — the one that asks a person. Registered
    # through the public door a plugin uses, so there is no second way in, and
    # registered in *both* boot paths for the same reason the gate strategy is:
    # a bare app has exactly one executor, and an `AgentStep` naming none
    # resolves to it.

    # **No default executor** (spec §5, US-3, §3.5; design doc §F, and the
    # maintainer's decision of 2026-09-10). Core used to register its own
    # `cli-prompt` executor here, in both boot paths — and because
    # `AgentStepRegistry.resolve` gives an unnamed step "the single registered
    # one", that registration *was* the default. So on a bare install the most
    # natural declaration an author can write,
    #
    #     AgentStep(name="draft", instructions="Write the migration")
    #
    # was performed by asking that author to write the migration. The spec
    # forbids exactly that, four times over: "it does not fall back to prompting
    # a human — a fallback that changes who answers is a different program."
    #
    # With nothing registered, `resolve` raises `AgentExecutorUnavailableError`
    # and names the package to install, which is the refusal the feature is
    # built on. A plugin that registers exactly one executor still supplies it
    # to unnamed steps; that is a plugin the operator chose to install.

    # Initialize observability early so EventBus is available for the engine
    init_observability(app)

    # Resolution pipeline with StaticProvider (zero I/O)
    app._resolution_pipeline = ResolutionPipeline()
    app._jobs_memo = None
    wire_declared_job_sources(app)

    perf_timeline.mark("boot.core_infra.end")

    # Use explicit config resolution chain directly (no file discovery)
    app._resolution_chain = app._config_sources.config_resolution_chain
    app._config_path = ""
    # No file discovery here, so nothing consumes the environment — but
    # active_environment() must still answer on this path.
    app._environment, app._environment_source = detect_environment()
    # ResourceLocator not needed — no filesystem operations
    app._resource_locator = ResourceLocator()

    # Minimal ProviderRegistry (no discovery)
    app.config_registry = ProviderRegistry()

    # Observability already initialized during engine setup (idempotent)

    _register_builtin_store_factory(app)

    # Load explicit plugins (no entry-point discovery, no file discovery)
    explicit_plugins = app._plugin_sources.explicit_plugins or []
    disabled = set(app._plugin_sources.disabled or [])
    for plugin in explicit_plugins:
        plugin_name = getattr(plugin, "name", None)
        if plugin_name and plugin_name in disabled:
            continue
        # Named while it registers, so a storage claim it makes is refused
        # under the plugin's name rather than its callable's qualname.
        app._registering_plugin = plugin_name or repr(plugin)
        try:
            plugin(app)
        except SubstrateInstallError:
            # A storage claim that fails has no safe default: logging and
            # continuing would boot on the filesystem in silence.
            raise
        except Exception as exc:
            plugin_name = plugin_name or repr(plugin)
            logger.warning(
                f"Explicit plugin '{plugin_name}' raised during registration: {exc}"
            )
            continue
        finally:
            app._registering_plugin = None
        if plugin_name:
            app._plugin_name_index[plugin_name] = plugin
            app.plugin_loader._loaded_instances.append(plugin)

    # Child projects are not wired in static mode; keep the attribute present
    # so diagnostics/provenance can read an empty list uniformly.
    app.child_projects = []

    # Domain registry (empty in static mode — no entry-point scanning)
    from functualize._plugins.domain_registry import DomainRegistry

    app._domain_registry = DomainRegistry()

    # Step 6.5 — select and prepare the runtime store. Uncaught on purpose:
    # a store that cannot be prepared aborts boot (the B2 fix), and this
    # must not change what an APP_READY hook means — hooks further down are
    # still caught by their own loop. Sits after config resolution and the
    # explicit plugins, before job registration, which is what decides a
    # storage plugin here: an override installed at registration time is seen,
    # and one installed at APP_READY is not — it arrives after the engine
    # exists and is refused loudly (runtime-persistence-ports/T12, pinned in
    # tests/engine/test_engine_receives_its_store.py).
    store, substrate = _select_runtime_store(app)

    # Step 6.6 — build the engine WITH its storage: it receives the store
    # and the substrate rather than discovering them.
    app._execution_engine = build_engine(app, runtime_store=store, substrate=substrate)

    # Register jobs from static provider
    all_descriptors = app._resolution_pipeline.resolve_all()
    if all_descriptors:
        register_descriptors(app, all_descriptors)

    # Validate plugin extension metadata against loaded plugins (§A.6)
    validate_plugin_ext_metadata(app)

    # Resolve @job(deps=...) refs and reject unknown refs / cycles (§A.4)
    validate_job_deps(app)

    # Resolve @workflow Step refs and reject nesting cycles (§A.7)
    validate_workflow_declarations(app)

    # Fire APP_READY hooks
    for hook in app._hook_registry._global_hooks.get(HookEvent.APP_READY, []):
        try:
            hook(app)
        except SubstrateInstallError:
            raise
        except Exception as exc:
            hook_name = getattr(hook, "__name__", repr(hook))
            logger.warning(f"APP_READY hook {hook_name!r} raised: {exc}")

    # Validate DI bindings
    report_unsupported_parameters(app)
    report_unsatisfiable_jobs(app)

    # Freeze DI registry
    app._di_registry.freeze()
    with contextlib.suppress(Exception):
        app.event_bus.emit(
            "lifecycle.registry.frozen",
            resource="di_registry",
            app=app,
        )

    # Outbox: deliver what earlier processes left committed. Last, after the
    # registry is frozen, so the drain runs on the app as booted — the same
    # order a job would see it in.
    _drain_outbox(app, store)

    perf_timeline.mark("boot.total.end")


def boot_standard(app: Any, perf_timeline: Any) -> None:
    """Standard boot path — full filesystem discovery.

    Args:
        app: The FunctualizeApp instance being booted.
        perf_timeline: PerfTimeline for marking boot phases.
    """
    # 0. Dotenv first — variables must be in os.environ before EnvSource
    # joins the resolution chain.
    load_boot_dotenv(app)

    # Refuse malformed selected tags before job or plugin imports. Resolving
    # here also fixes the defaults for this app's lifetime after dotenv loads.
    from functualize._config.run_tags import resolve_run_tags

    app._run_tag_defaults = resolve_run_tags(app.settings.layers)

    # Imports + resource locator (measures lazy import cost)
    perf_timeline.mark("boot.imports.start")

    from functualize._app.impl import build_cached_provider as _build_cached_provider
    from functualize._config.providers.toml import TomlFormatProvider
    from functualize._config.registry import ProviderRegistry
    from functualize._discovery.registry import JobRegistry
    from functualize._events import HookRegistry
    from functualize._events.hooks import ConfigHookEvent
    from functualize._plugins.config import PluginConfigRegistry
    from functualize._plugins.loader import PluginLoader
    from functualize._primitives.di import DIRegistry

    # 0.5 Settle where this project keeps its runtime state, once, before
    #     anything keys on the answer.
    #
    #     `resolve_fresh_location` reads the mode off the filesystem — a
    #     `.functualize/` found walking upward means a declared project, its
    #     absence means standalone — and creating that directory is what
    #     switches between the two. Step 6.5 asks the same question through the
    #     store's substrate, so a state directory that appears *mid-boot* moves
    #     the answer under every asker that already asked: the discovery cache
    #     is then written where the first answer said and looked for on the next
    #     boot where the second one says. Measured on
    #     `tests/integration/test_lazy_true_engine_materialization.py`: the
    #     first boot wrote the cache to the platform cache, the second looked
    #     under `.functualize/`, found nothing, and re-imported every job module
    #     — a "warm" boot that materialized the whole registry, which is the
    #     property those tests exist to defend.
    #
    #     Settling it here and deriving the cache's project root from it (see
    #     the cached-provider wiring below) makes boot answer the question once.
    #     Only this path needs it: `boot_static` wires no directory discovery,
    #     so it has no cache location to key on the answer.
    from functualize._primitives.fresh_format import resolve_fresh_location

    _fresh_path, _fresh_mode, project_state_dir = resolve_fresh_location(app.fresh_root)
    cache_project_root = (
        project_state_dir.parent
        if project_state_dir is not None
        else Path.cwd().resolve()
    )

    # Wire ResourceLocator based on mode detection (standalone vs declared)
    app._resource_locator = build_resource_locator()

    perf_timeline.mark("boot.imports.end")

    # 1. Core infrastructure
    perf_timeline.mark("boot.core_infra.start")
    app._hook_registry = HookRegistry()
    app._di_registry = DIRegistry()

    app.job_registry = JobRegistry(
        hook_registry=app._hook_registry,
        app=app,
    )
    app.plugin_loader = PluginLoader(app._plugin_sources.entry_point_group)

    # Gate resolution registry
    from functualize._gate._registry import GateRegistry as _GateRegistry
    from functualize._gate._resolver import ResolveResolver as _ResolveResolver
    from functualize._gate._strategy import GateStrategy as _GateStrategy
    from functualize._gate.prompt_strategy import (
        register_prompt_gate_strategy as _register_prompt_gate_strategy,
    )

    app._gate_registry = _GateRegistry()
    app._gate_registry.register_strategy(
        _GateStrategy.RESOLVE.value, _ResolveResolver()
    )

    # Agent step executors (the agent-step port). Registered, never discovered:
    # built here so it exists before the engine is constructed, and populated
    # through the same `app.extensions.register_agent_step_executor` door a plugin uses.
    from functualize._engine.agent_step import AgentStepRegistry as _AgentStepRegistry

    app._agent_step_registry = _AgentStepRegistry()

    # Notifiers (`workflow-graph-semantics`/T6). Same door, same reason, and
    # core registers **nothing** into it — a default registration makes the
    # refusal unreachable, and a workflow whose "page the on-call on failure"
    # quietly became a debug line is worse than one that refuses to start.
    from functualize._engine.notify import NotifierRegistry as _NotifierRegistry

    app._notifier_registry = _NotifierRegistry()

    # Observability subsystem (lazy-initialized)
    app._observability_initialized = False
    app._event_bus = None
    app._middleware_stack = None

    # Plugin system registries
    from functualize._engine.middleware import ExecutionMiddlewareChain

    app.plugin_config_registry = PluginConfigRegistry()
    app._execution_middleware_chain = ExecutionMiddlewareChain()
    app._middleware_registry = app._execution_middleware_chain
    app._scope_registry = {}
    app._plugin_commands_list = []
    app._plugin_command_names = {}
    app._plugin_commands = app._plugin_command_names
    app._plugin_sub_groups = {}
    app._cli_command_cache = None
    app._surfaces = []
    app._surface_stack = []
    app._plugin_name_index = {}

    # The collector resolver is injected here rather than imported inside
    # `_gate`: `_gate` and `_engine` are peers, and this module is the one
    # place allowed to know both.
    from functualize._engine.surface_routing import active_collector

    _register_prompt_gate_strategy(app, collector_factory=active_collector)

    # Core's own agent step executor — the one that asks a person. Registered
    # through the public door a plugin uses, so there is no second way in, and
    # registered in *both* boot paths for the same reason the gate strategy is:
    # a bare app has exactly one executor, and an `AgentStep` naming none
    # resolves to it.

    # **No default executor** (spec §5, US-3, §3.5; design doc §F, and the
    # maintainer's decision of 2026-09-10). Core used to register its own
    # `cli-prompt` executor here, in both boot paths — and because
    # `AgentStepRegistry.resolve` gives an unnamed step "the single registered
    # one", that registration *was* the default. So on a bare install the most
    # natural declaration an author can write,
    #
    #     AgentStep(name="draft", instructions="Write the migration")
    #
    # was performed by asking that author to write the migration. The spec
    # forbids exactly that, four times over: "it does not fall back to prompting
    # a human — a fallback that changes who answers is a different program."
    #
    # With nothing registered, `resolve` raises `AgentExecutorUnavailableError`
    # and names the package to install, which is the refusal the feature is
    # built on. A plugin that registers exactly one executor still supplies it
    # to unnamed steps; that is a plugin the operator chose to install.

    # Initialize observability early so EventBus is available for the engine
    init_observability(app)
    app.event_bus.subscribe("interactivity.job.submit", app._on_job_submit_event)

    # Resolution pipeline for Provider/Transform architecture
    app._resolution_pipeline = ResolutionPipeline()
    app._jobs_memo = None

    # Wire jobs_directories to pipeline as the appropriate provider.
    if app._jobs_directories:
        # Build the file-level and job-level filters from discovery_config
        pre_filter = None
        job_filter = None
        # The fingerprint is computed for *every* boot, not only when a config
        # is present. A boot that has just dropped its `exclude_patterns` must
        # still invalidate the cache written while they were active, and
        # `discovery_hash_from_config(None)` is the all-defaults digest, so the
        # two directions agree.
        from functualize._discovery.filter_factory import discovery_hash_from_config

        discovery_hash = discovery_hash_from_config(
            getattr(app, "_discovery_config", None)
        )
        if getattr(app, "_discovery_config", None) is not None:
            from functualize._discovery.filter_factory import (
                build_job_filter_from_config,
                build_pre_filter_from_config,
            )

            # Every scan root, not just the first. `exclude_patterns` is
            # matched relative to whichever root contains the candidate file, so
            # an exclusion applies to every configured directory (ADR-011).
            # Passing only the first left files under the others admitted
            # unjudged, and made the cache digest incomplete: the root is not a
            # DiscoveryConfig field, so reordering `jobs_directories` changed
            # what the cache should hold while the fingerprint stayed equal.
            # Resolved, not as written. `GlobExcludePreFilter` matches a
            # candidate against whichever root contains it, and the candidates
            # arrive absolute — so a *relative* root (the natural way to write
            # one: `directories=["jobs"]`) contains nothing, the match never
            # fires, and every `exclude_patterns` entry is silently ignored.
            # Probed: relative root admits `skipme.py`, absolute root excludes
            # it, same config. `func --exclude` was never affected because the
            # CLI resolves its roots before this point; a library-mode host
            # writing the obvious thing was.
            #
            # It also makes the cache digest describe one directory rather than
            # two spellings of it, so a run under one spelling can no longer
            # serve stale results to the other.
            scan_roots = [Path(d).resolve() for d in app._jobs_directories]
            base_dir = scan_roots[0]
            pre_filter = build_pre_filter_from_config(
                app._discovery_config, base_dir, scan_roots
            )
            job_filter = build_job_filter_from_config(app._discovery_config)

        if app._lazy_boot:
            app._cached_provider = _build_cached_provider(
                app._jobs_directories,
                # Settled in step 0.5, not re-derived here: the mode this reads
                # is the one the boot started in, and step 6.5's resolution must
                # not be able to move it between the write below and the read on
                # the next boot.
                project_root=cache_project_root,
                pre_filter=pre_filter,
                job_filter=job_filter,
                discovery_hash=discovery_hash,
            )
            app._resolution_pipeline.add_provider(app._cached_provider)
        else:
            # Retained, not only added: the eager registration step registers
            # *this* provider's descriptors. It used to reach for a second
            # directory scanner instead, which took no discovery filter and
            # ran in addition to this one — so every job module was imported
            # twice whenever any other provider existed, and every filter this
            # object carries was discarded.
            app._eager_provider = DirectoryScanProvider(
                app._jobs_directories,
                pre_filter=pre_filter,
                job_filter=job_filter,
                project_root=app._project_root
                if getattr(app, "_project_root", None) is not None
                else None,
            )
            app._resolution_pipeline.add_provider(app._eager_provider)

    wire_declared_job_sources(app)

    wire_entry_point_jobs(app)

    perf_timeline.mark("boot.core_infra.end")

    # 2. Initialize ProviderRegistry with the one built-in format (ADR-007).
    #    TOML is the only format registered by default. ``IniFormatProvider``
    #    remains in-tree and importable, but registering it on
    #    ``app.config_registry`` after construction is too late — the
    #    resolution chain is built from this registry a few steps below, and
    #    never re-reads it. A plugin is the escape hatch: boot loads plugins
    #    before it builds the chain, precisely so they can register formats.
    #    See ADR-007, "The escape hatch is a plugin, not a post-construction
    #    call".
    perf_timeline.mark("boot.provider_registry.start")
    app.config_registry = ProviderRegistry()
    app.config_registry.register_format_provider(TomlFormatProvider())
    perf_timeline.mark("boot.provider_registry.end")

    # 3. Initialize observability BEFORE plugin loading
    perf_timeline.mark("boot.observability.start")
    # init_observability already called during engine setup (idempotent)
    perf_timeline.mark("boot.observability.end")

    # 3.5 Read the project's declared directories, once, before anything that
    #     needs them runs. Steps 4 and 4b both want configuration and both run
    #     before the resolution chain exists (step 6) — deliberately, so a
    #     plugin can register a config *format provider* first (ADR-007). So
    #     the value has to come from a read that does not go through the chain.
    #
    #     This used to be the plugin loader's own business, and it could not
    #     work: `_resolve_plugin_directories` asked `app._resolution_chain`,
    #     which does not exist yet here, and fell through to a hard-coded
    #     `Path.cwd() / ".functualize" / "plugins"`. Resolution is a decision
    #     about the project, which makes it the composition root's to make.
    perf_timeline.mark("boot.project_dirs.start")
    app._project_directories = resolve_project_directories(
        Path.cwd(),
        ambient_directory=app._plugin_sources.ambient_directory,
    )
    _warn_about_empty_declared_plugin_directories(app._project_directories)
    perf_timeline.mark("boot.project_dirs.end")

    # 4a. Discover domain SDKs (functualize.domains) and select one provider
    #     per domain — `[<section>] provider`, else the single installed one.
    #     Before step 4, not after: the selection is what the loader activates.
    #     It ran after the loader, and nothing handed it over, so a selected
    #     provider was reported by `func domains list` and never called — every
    #     `ai: AI` / `tasks: Tasks` parameter was refused.
    perf_timeline.mark("boot.domains.start")
    from functualize._plugins.domain_registry import boot_domain_registry

    app._domain_registry = boot_domain_registry(
        app, config=app._project_directories.merged
    )
    perf_timeline.mark("boot.domains.end")

    # 4. Load plugins EARLY (so they can register providers). The built-in
    #    documents store registers first, through the same door they use.
    _register_builtin_store_factory(app)
    perf_timeline.mark("boot.plugins.start")
    disabled_plugins = set(
        name.lower() for name in (app._plugin_sources.disabled or [])
    )
    app.plugin_loader.load_all(
        app,
        event_bus=app._event_bus,
        perf_timeline=perf_timeline,
        disabled=disabled_plugins or None,
        directories=app._project_directories.plugin_directories,
        # `boot_static` has always honoured these; this path used to drop them
        # silently, so `PluginSources(explicit_plugins=[p])` did nothing at all
        # unless jobs, config and plugins were *all* explicit (the condition
        # `is_fully_explicit` tests). Handing an object in is an instruction,
        # not a hint.
        explicit=app._plugin_sources.explicit_plugins or None,
        # The providers step 4a selected, activated like any plugin.
        domain_providers=app._domain_registry.active_entry_points(),
    )
    perf_timeline.mark("boot.plugins.end")

    # 5. Discover dedicated config entry points
    perf_timeline.mark("boot.config_entry_points.start")
    app.config_registry.discover_entry_points()
    perf_timeline.mark("boot.config_entry_points.end")

    # 5b. Child projects are wired into the resolution pipeline later
    # (wire_children_to_pipeline), which also records app.child_projects.
    app.child_projects = []

    # 6. Build ResourceLocator + ResolutionChain
    perf_timeline.mark("boot.config_resolution.start")
    # Resolved on every path: the active environment is a property of the
    # process, not of whether this app happens to resolve config from files.
    app._environment, app._environment_source = detect_environment()
    if app._config_sources.config_resolution_chain is not None:
        # Explicit chain provided (e.g., from twelve_factor() or env_only())
        app._config_path = ""
        app._resolution_chain = app._config_sources.config_resolution_chain
    else:
        # Default path: discover config files and build the classic chain
        # Files that look like config but no provider can read. Kept on the
        # app so `builtin info` can name them: they never anchor and never
        # reach FileSource, so this walk is the only thing that sees them.
        unreadable: list[str] = []
        app._config_path = discover_config_path(
            app._config_file_regex,
            app.name,
            extensions=app.config_registry.list_format_providers().keys(),
            unreadable=unreadable,
        )
        app._unreadable_config_files = unreadable
        for candidate in unreadable:
            # Warn at boot, not only in `builtin info`. The operator who needs
            # this most is the one running a job and getting the model default,
            # who has no reason to suspect the config file they wrote is being
            # ignored and no reason to go looking for a diagnostic command.
            logger.warning(
                "Ignoring %s: no config format provider is registered for %s. "
                "Convert it to TOML, or register a provider from a plugin — "
                "plugins load before the resolution chain is built, which "
                "registering on `app.config_registry` afterwards is too late "
                "to do (ADR-007).",
                candidate,
                Path(candidate).suffix or "(no extension)",
            )
        AppState.set("config_directory", app._config_path)
        # Through `_build_resolution_chain`, not directly: boot and `refresh()`
        # must produce the same chain, and the way to guarantee that is for
        # there to be one call site rather than two kept equal by a comment.
        # They drifted twice that way -- once on `environment`, once on
        # `remote_source`.
        from functualize._app.impl import _build_resolution_chain

        app._resolution_chain = _build_resolution_chain(app)
    perf_timeline.mark("boot.config_resolution.end")

    # 7. Fire AFTER_CONFIG_INIT hook
    app.hook_registry.invoke_config_event(
        ConfigHookEvent.AFTER_CONFIG_INIT, app._resolution_chain
    )

    # 7a. Nothing is wired into the engine here. Its config dependency and its
    #     invoke-depth limit are read *through* the host, so a refresh that
    #     rebuilds the chain in place is visible to it without anyone reaching
    #     in — which is what this step used to do, at runtime, mid-flight.

    # 7b. Resolve max_invoke_depth from config
    _resolve_max_invoke_depth(app)

    # 7c. Discover, validate, and wire children into the resolution pipeline
    perf_timeline.mark("boot.children.start")
    wire_children_to_pipeline(app)
    perf_timeline.mark("boot.children.end")

    # Step 6.5 — select and prepare the runtime store. Uncaught on purpose:
    # a store that cannot be prepared aborts boot (the B2 fix), and this
    # must not change what an APP_READY hook means — hooks further down are
    # still caught by their own loop. The window is ADR-027's: after config
    # resolves (and after the plugins that may install a substrate at
    # registration time), before job registration — the store exists before
    # the engine, which is the last moment a storage plugin can be honoured.
    # An install after this point is refused rather than half applied
    # (runtime-persistence-ports/T12).
    store, substrate = _select_runtime_store(app)

    # Step 6.6 — build the engine WITH its storage: it receives the store
    # and the substrate rather than discovering them.
    app._execution_engine = build_engine(app, runtime_store=store, substrate=substrate)

    # 8. Discover and register jobs via resolution pipeline
    perf_timeline.mark("boot.job_registration.start")
    resolve_and_register_jobs(app)
    perf_timeline.mark("boot.job_registration.end")

    # 8a. Two modules claiming one group's flags stop the run, rendered.
    report_group_options_conflicts(app)

    # 8b. Validate plugin extension metadata against loaded plugins (§A.6)
    validate_plugin_ext_metadata(app)

    # 8c. Resolve @job(deps=...) refs and reject unknown refs / cycles (§A.4)
    validate_job_deps(app)

    # 8d. Resolve @workflow Step refs and reject nesting cycles (§A.7)
    validate_workflow_declarations(app)

    # 8e. Validate no user name claims the reserved ``builtin`` subtree (§A.4)
    _validate_builtin_reservation(app)

    # 8f. Tell the user about plugin commands a job displaces.
    _warn_shadowed_plugin_commands(app)

    # 9. Fire APP_READY hook — all boot steps complete
    perf_timeline.mark("boot.app_ready_hooks.start")
    for hook in app._hook_registry._global_hooks.get(HookEvent.APP_READY, []):
        hook_name = getattr(hook, "__name__", None) or repr(hook)
        # Use the bound method's class name for perf marks
        if hasattr(hook, "__self__"):
            cls_name = type(hook.__self__).__name__
            phase_label = f"boot.app_ready.{cls_name}"
        else:
            phase_label = f"boot.app_ready.{hook_name}"
        perf_timeline.mark(f"{phase_label}.start")
        try:
            hook(app)
        except SubstrateInstallError:
            raise
        except Exception as exc:
            logger.warning(f"APP_READY hook {hook_name!r} raised: {exc}")
        perf_timeline.mark(f"{phase_label}.end")
    perf_timeline.mark("boot.app_ready_hooks.end")

    # 9b. Validate DI bindings
    perf_timeline.mark("boot.di_validation.start")
    report_unsupported_parameters(app)
    report_unsatisfiable_jobs(app)
    perf_timeline.mark("boot.di_validation.end")

    # 10. Freeze DI registry and emit REGISTRY_FROZEN event
    perf_timeline.mark("boot.freeze.start")
    app._di_registry.freeze()
    with contextlib.suppress(Exception):
        app.event_bus.emit(
            "lifecycle.registry.frozen",
            resource="di_registry",
            app=app,
        )
    perf_timeline.mark("boot.freeze.end")

    # Outbox: deliver what earlier processes left committed. Last, after the
    # registry is frozen, so the drain runs on the app as booted — the same
    # order a job would see it in.
    _drain_outbox(app, store)

    perf_timeline.mark("boot.total.end")


def _warn_about_empty_declared_plugin_directories(
    project_dirs: ProjectDirectories,
) -> None:
    """Say so when a directory the project named yields nothing.

    Only for **declared** directories. An absent convention directory is the
    ordinary case for most projects and stays silent; a declaration is a
    statement of intent, so a declaration that produces nothing is worth a line.

    At `WARNING`, on a default run, for the same reason the unreadable-config
    warning in `boot_standard` is: the operator who needs this most is the one
    running a job and getting no plugin, who has no reason to suspect the
    directory they wrote is being ignored and no reason to go looking for a
    diagnostic command. Before this feature there was no message at any level —
    measured, `--log-level debug` never once printed the string
    `plugins_directories`.
    """
    for directory in project_dirs.declared_plugin_directories:
        path = Path(directory)
        if not path.is_dir():
            logger.warning(
                "Declared plugin directory does not exist: %s. "
                "Check `plugins_directories` in your project config.",
                directory,
            )
        elif not any(
            f.is_file() and not f.name.startswith("_") for f in path.glob("*.py")
        ):
            logger.warning(
                "Declared plugin directory contains no loadable plugin: %s. "
                "A file plugin is a top-level .py file whose name does not "
                "start with '_'.",
                directory,
            )


def _job_config_stop(start: Path) -> Path:
    """Where an upward job-config walk from ``start`` ends, inclusive.

    The project boundary (the nearest directory declaring ``root = true``) when
    the walk would reach it before ``~``; otherwise ``~``, as it always was.
    Both stages of job-config resolution — finding the config directory and
    layering it — stop here, so a nested root reads neither an ancestor's file
    in place of its own nor a key its own file is missing (D3 B1). A boundary
    *above* ``~`` is never reached first, so it widens nothing.
    """
    home = Path.home().resolve()
    boundary = find_project_boundary(start)
    if boundary is None:
        return home
    if start.resolve().is_relative_to(home) and not boundary.is_relative_to(home):
        return home
    return boundary


def discover_config_path(
    config_file_regex: str,
    app_name: str,
    extensions: Collection[str] | None = None,
    unreadable: list[str] | None = None,
) -> str:
    """Discover config directory by searching upward from CWD.

    Searches parent directories for files matching the given regex pattern,
    up to the project boundary (a ``root = true`` project file) or ``~``,
    whichever comes first. Falls back to ~/.config/<app_name> if no config
    file is found.

    Args:
        config_file_regex: Regex pattern for config file name matching.
        app_name: Application name (for fallback path).
        extensions: File extensions (with leading dot) that a registered
            format provider can parse. When given, a candidate must also
            carry one of them. This is what keeps the anchor and the file
            reader describing the same set of files: the reader parses a
            discovered file only if a provider handles its extension, so an
            anchor that accepted extensions nobody can parse would anchor a
            directory on a file that then contributes nothing. Passing None
            skips the check, for callers with no registry to consult.
        unreadable: Optional list, appended with every file that *looked* like
            a config file but carried an extension no provider handles. Those
            files are otherwise invisible: rejecting them here means they never
            anchor, never enter ``FileSource._discovered_paths``, and so never
            reach ``ConfigFileInfo.parsed`` either. A project whose only config
            was ``config.base.ini`` therefore ran on model defaults in total
            silence once ADR-007 made TOML the sole registered format — no
            error, no warning, and ``builtin info`` reporting "No config files
            found". Collected here rather than re-walked later, because this
            loop is already the only place that sees them and it is on the boot
            path (the docstring below explains why it counts syscalls).

    Returns:
        Path to the directory containing config files.
    """
    regex = re.compile(config_file_regex)
    known = {ext.lower() for ext in extensions} if extensions is not None else None
    current = Path.cwd().resolve()
    stop = _job_config_stop(current)

    while True:
        if current.is_dir():
            try:
                for entry in current.iterdir():
                    # Name checks before `is_file()`, deliberately. The two name
                    # tests are pure string work; `is_file()` is a stat syscall.
                    # This loop runs over every entry of every directory from the
                    # CWD up to $HOME, so with the stat first a boot paid one
                    # syscall per file in every ancestor directory — 17k stats
                    # for a CWD under a busy /tmp, before finding nothing. The
                    # predicates are pure, so the order does not change which
                    # directory is chosen.
                    if not regex.match(entry.name):
                        continue
                    if known is not None and entry.suffix.lower() not in known:
                        if unreadable is not None and entry.is_file():
                            unreadable.append(str(entry))
                        continue
                    if not entry.is_file():
                        continue
                    return str(current)
            except (PermissionError, OSError):
                pass
        if current == stop:
            break
        parent = current.parent
        if parent == current:
            break
        current = parent

    return str(Path.home() / ".config" / app_name)


def build_vault_source(app: Any) -> Any:
    """Build the vault-backed config source for this app, or None.

    Two reasons a source is built, and they are not the same reason:

    * ``remote_first()`` asked for one. Unchanged, including the refusal below.
    * **Any other preset, when this project already has a vault file.** That is
      the local lifecycle: ``vault put`` stored something, so the next ordinary
      run has to be able to read it. Without this, the value would be
      provisioned and then silently ignored on every surface but the one that
      wrote it.

    Returns None when neither holds, which is the overwhelmingly common case —
    a project that has never touched the vault.

    **The gate is a ``stat``, and the order matters.** ``_config.vault`` imports
    ``cryptography`` at module level, and ``app/config.py`` records that it is
    deliberately kept off the cold boot path for every app that never opens a
    vault. So existence is checked through ``_config.vault_paths``, which
    imports only ``_primitives``, *before* anything heavier is imported.

    Raises:
        RuntimeError: If the app asked for remote resolution and no remote
            provider is registered. **This must not degrade to the classic
            chain.** Silently resolving from local files while the caller
            believes they are reading AWS Secrets Manager is the defect
            ADR-016 exists to close; refusing is the whole point.
    """
    if not getattr(app._config_sources, "remote", False):
        return _build_dormant_vault_source(app)

    registered = app.config_registry.list_remote_providers()
    if not registered:
        msg = (
            "This app selects remote_first(), but no remote configuration "
            "provider is registered, so nothing could resolve remotely.\n\n"
            "Install a provider plugin — for example `pip install "
            "functualize-secrets-aws` — or register one through the "
            "'functualize.remote_providers' entry-point group.\n\n"
            "Refusing rather than falling back to local files: resolving from "
            "config while you believe you are reading a secret store is the "
            "failure this preset exists to prevent."
        )
        raise RuntimeError(msg)

    from functualize._config.vault import resolve_max_age, vault_path_for_project

    return _lazy_vault_source(
        app,
        vault_path_for_project(),
        max_age=resolve_max_age(getattr(app._config_sources, "vault_max_age", None)),
    )


def build_vault_publisher(app: Any) -> Any:
    """Build the lazy boot-injected publisher behind :meth:`Vault.push`.

    All ``_config.vault*`` imports live inside the returned closure so cold
    boot never imports ``cryptography`` unless a job actually calls ``push``.
    """

    def _publish(
        *,
        group: str,
        field: str,
        value: str,
        replace: bool = False,
    ) -> Any:
        from functualize._config.vault import SecretsVault, app_keyring_timeout
        from functualize._config.vault_declarations import (
            active_declaration_files,
            declarations_for,
        )
        from functualize._config.vault_key_resolver import (
            KeyAccess,
            KeyStatus,
            describe_key_failure,
            resolve_vault_key,
        )
        from functualize._config.vault_paths import (
            project_root_for,
            vault_path_for_project,
        )
        from functualize._config.vault_push import (
            PushOutcome,
            VaultPushError,
            inert_declaration_files,
            other_environment_index,
            push_value_for_job,
        )
        from functualize._config.vault_source import VaultSource
        from functualize._primitives.locator import compute_project_id

        active_env = app.configuration.active_environment()
        sources = getattr(app._resolution_chain, "sources", ())
        active_files = active_declaration_files(sources)
        inert_files = inert_declaration_files(sources)
        active_declarations = declarations_for(active_files)
        other_environments = other_environment_index(
            active_declarations, inert_files, active_env
        )
        root = project_root_for()
        vault_source = next(
            (s for s in sources if isinstance(s, VaultSource)),
            None,
        )
        vault_path = (
            vault_source._vault.path
            if vault_source is not None
            else vault_path_for_project(root)
        )
        store = SecretsVault(vault_path)
        project_id = (
            vault_path.parent.name
            if vault_source is not None
            else compute_project_id(str(root))
        )

        def _resolve_key() -> bytes:
            timeout = app_keyring_timeout(app)
            lookup = resolve_vault_key(
                project_id,
                access=KeyAccess.BOUNDED,
                timeout=timeout,
            )
            if lookup.status is not KeyStatus.FOUND or lookup.key is None:
                detail = describe_key_failure(lookup, timeout=timeout)
                raise VaultPushError(
                    detail,
                    outcome=PushOutcome.FAILED,
                    detail=detail,
                )
            return lookup.key

        return push_value_for_job(
            group=group,
            field=field,
            value=value,
            replace=replace,
            active_environment=active_env,
            providers=app.config_registry.list_remote_providers(),
            active_declarations=active_declarations,
            other_environments=other_environments,
            vault=store,
            resolve_encryption_key=_resolve_key,
        )

    return _publish


def _lazy_vault_source(app: Any, path: Path, *, max_age: Any = None) -> Any:
    """One ``VaultSource`` per app over a key that is resolved on first need.

    **Nothing is resolved here.** Boot builds the resolver and hands it over;
    the key is asked for only when a run is about to open a stored entry, so
    ``func --help``, completions and every job that reads no stored secret
    never touch the OS keyring and never wait on it. The resolver is the
    app's, not the module's: its memo is what makes many lookups in one run
    cost one wait. A missing key is no longer warned about here either — the
    source says it once, at the first declared-remote value that needed it.
    """
    from functualize._config.vault_key_resolver import VaultKeyResolver
    from functualize._config.vault_paths import project_root_for
    from functualize._config.vault_source import VaultSource
    from functualize._primitives.locator import compute_project_id

    resolver = VaultKeyResolver.for_app(compute_project_id(project_root_for()), app)
    return VaultSource(
        path, key=resolver, max_age=max_age, environment=app._environment
    )


def _build_dormant_vault_source(app: Any) -> Any:
    """A vault source for an ordinary app that has a vault, else None.

    "Dormant" because it is built only when there is something to read and
    answers nothing when there is not. An app whose project has never used the
    vault gets exactly the chain it always did, and pays one ``stat`` to
    establish that.

    No remote providers are passed: this app declares none, so there are no
    annotations to recognise and nothing a fall-through warning could name.
    ``max_age`` is ``None`` for the same reason — staleness is a statement about
    synced values, and the fix it would recommend (``vault sync``) is one this
    app cannot perform. A warning whose remedy is unavailable is noise.
    """
    from functualize._config.vault_paths import vault_path_for_project

    # Before any heavy import. `vault_paths` pulls in `_primitives` and nothing
    # else; reaching for `_config.vault` here would put `cryptography` on every
    # cold boot, which is exactly what this ordering exists to prevent.
    path = vault_path_for_project()
    if not path.exists():
        return None

    # The key is not resolved here. A run that reads a stored entry asks the
    # keyring then — regardless of terminal, behind the keyring wait — and a
    # run that reads none never asks it, so having a vault no longer costs an
    # ordinary job an unlock prompt. With no key, a *stored* entry refuses at
    # the point of use with a message naming why and the next step
    # (ADR-023 §1); nothing is warned about at boot.
    return _lazy_vault_source(app, path)


def build_resolution_chain(
    config_path: str,
    app_name: str,
    config_registry: Any,
    *,
    file_regex: str | None = None,
    environment: str | None = None,
    event_bus: Any = None,
    remote_source: Any = None,
) -> ResolutionChain:
    """Build a ResolutionChain with source precedence: CLI → Env → Files → Defaults.

    This is the "classic" resolution order — identical to what the
    `classic()` preset produces when the boot path discovers files. Passing
    ``remote_source`` slots the vault between CLI and Env, which is the only
    difference between this chain and ``remote_first()``'s.

    Args:
        config_path: Path to the directory containing config files.
        app_name: Application name (for platform user config search).
        config_registry: ProviderRegistry for FileSource format resolution.
        file_regex: A custom ``ConfigSources.file_pattern`` regex, or None
            for the default. When set, FileSource switches to regex-filtered
            discovery so custom patterns actually match files; None keeps
            the fast ``config.*`` glob path. Callers pass None when the
            app's pattern equals the ConfigSources default.
        environment: The active environment name, selecting which
            ``config.<slot>.*`` overlay wins. None disables environment
            banding (every discovered file merges in discovery order).
        event_bus: Optional EventBus, so FileSource can report which
            overlay slots matched and which were inert.
        remote_source: A vault-backed source to slot between CLI and Env, or
            None. Only ``remote_first()`` supplies one — one builder serves
            both presets so they cannot drift, which is how ``remote_first()``
            came to silently *be* ``classic()`` in the first place (ADR-016).

    Returns:
        Configured ResolutionChain instance.
    """
    # Layering stops where the chosen directory's project stops — the same
    # boundary discovery used — so a key the nested root's file lacks is not
    # taken from an ancestor's. An explicit `--config-directory` follows the
    # same rule from wherever it points (D4 (a)).
    resolver = (
        ResourceLocator()
        .search_explicit(config_path)
        .search_upward(
            start=Path(config_path), stop=_job_config_stop(Path(config_path))
        )
        .search_platform_user(app_name=app_name)
    )
    filename_regex = file_regex
    sources: list[Any] = [
        CliSource({}),
    ]
    # The vault slots between CLI and Env: a synced remote value outranks the
    # environment and the config file, while an explicit CLI argument still
    # wins. `remote_source` is None for every preset but `remote_first()`, so
    # `classic()` builds exactly the chain it always did.
    if remote_source is not None:
        sources.append(remote_source)
    sources += [
        EnvSource(),
        FileSource(
            resolver,
            config_registry.list_format_providers(),
            pattern="config.*",
            filename_regex=filename_regex,
            environment=environment,
            event_bus=event_bus,
            # Read exactly what discovery anchors on. `discover_config_path`
            # requires a `<slot>` segment, so accepting an unslotted
            # `config.toml` here would make that file count only when a
            # slotted sibling happened to anchor its directory.
            require_slot=True,
            remote_providers=tuple(config_registry.list_remote_providers()),
        ),
        DefaultSource({}),
    ]
    if remote_source is not None:
        bind = getattr(remote_source, "set_declaration_files", None)
        if bind is not None:
            bind(
                [
                    item
                    for source in sources
                    if getattr(source, "source_type", None) == "file"
                    for item in source.per_file_values
                ]
            )
    return ResolutionChain(sources)


def wire_declared_job_sources(app: Any) -> None:
    """Add ``JobSources.functions`` and ``.job_providers`` to the pipeline.

    Called by **both** boot paths, immediately after each has added whatever
    providers it derives from ``directories``, so the resulting pipeline order
    matches the order the fields are declared in ``JobSources``: directories,
    then functions, then ``job_providers``.

    Both fields were silent-drop defects, for the same reason and with the
    same symptom -- an empty job list and no diagnostic -- so both are fixed
    here, in one function, rather than in two that would drift:

    * ``functions`` reached ``StaticProvider`` only inside ``boot_static``,
      which runs only when ``is_fully_explicit()`` holds. That additionally
      requires no directories, no children, an explicit resolution chain and
      explicit plugins with an empty entry-point group, so
      ``FunctualizeApp("a", job_sources=JobSources(functions=[alpha]))``
      discovered zero jobs and said nothing.
    * ``job_providers`` was read by nothing at all on either path.

    ``job_providers`` accepts either a bare provider or a
    ``(provider, [transforms])`` pair -- the form its docstring has always
    promised. Both reach ``ResolutionPipeline.add_provider``, which is also
    what ``app.extensions.add_job_provider()`` calls, so a declared provider and an
    imperative one are indistinguishable downstream.

    Malformed entries raise here rather than being skipped: silence is what
    this function exists to end, so it must not start its own.

    Args:
        app: The FunctualizeApp instance being booted.

    Raises:
        TypeError: If a ``job_providers`` entry is neither a provider nor a
            two-element ``(provider, transforms)`` pair, or if the provider or
            transforms inside a pair fail their protocol check.
    """
    if app._job_sources.functions:
        app._resolution_pipeline.add_provider(
            StaticProvider(app._job_sources.functions)
        )
        app._jobs_memo = None

    declared = getattr(app._job_sources, "job_providers", None)
    if not declared:
        return

    for index, entry in enumerate(declared):
        if isinstance(entry, tuple):
            if len(entry) != 2:
                raise TypeError(
                    f"job_providers[{index}] is a {len(entry)}-tuple. The tuple "
                    "form is (provider, [transform, ...]) -- exactly two items."
                )
            provider, transforms = entry
            if transforms is not None and not isinstance(transforms, list):
                raise TypeError(
                    f"job_providers[{index}] pairs a provider with "
                    f"{type(transforms).__name__}. The second item is a list of "
                    "JobTransform instances."
                )
        else:
            provider, transforms = entry, None
        # add_provider does the protocol checks for both halves and raises a
        # TypeError naming the missing members, so it is left to do that here.
        app._resolution_pipeline.add_provider(provider, transforms)

    app._jobs_memo = None


def wire_children_to_pipeline(app: Any) -> None:
    """Wire child projects into the resolution pipeline (single source of truth).

    For every child (from the ``children`` dict and the ``children_glob``
    pattern) this:

    1. Validates the child against the parent via ``HierarchyValidator`` —
       depth, cycles, version compatibility — collecting failures. In strict
       mode (``strict_hierarchy_validation`` = true) a failure aborts boot;
       otherwise a failed child is skipped with a warning.
    2. Adds a job provider under a ``NamespaceTransform(namespace)``. Under lazy
       boot the provider is the cache-first ``CachedDirectoryScanProvider`` (keyed
       to the child project root), so child jobs get the same zero-import warm
       boot as parent jobs; otherwise an eager ``DirectoryScanProvider``.
    3. Records a ``ChildProject`` on ``app.child_projects`` — the single source
       diagnostics (``show-info``) and completion provenance read from.

    This is the single source of truth for child projects — it replaced the
    former second discovery pass.

    Args:
        app: The FunctualizeApp instance.
    """
    from functualize._app.impl import build_cached_provider
    from functualize._discovery.hierarchy import ChildProject
    from functualize._discovery.hierarchy_validator import HierarchyValidator
    from functualize._discovery.transforms import NamespaceTransform
    from functualize._discovery.version_resolver import VersionResolver

    app.child_projects = []

    try:
        resolved = app._resolution_chain.resolve(
            "strict_hierarchy_validation", "general"
        )
        strict = str(resolved.value).lower() == "true"
    except Exception:
        strict = False

    parent_version = VersionResolver.resolve_running_version()
    context = HierarchyValidator.create_root_context(
        root_path=Path(app._config_path),
        parent_version=parent_version,
        strict=strict,
    )
    failures: list[Any] = []

    def _wire_one(namespace: str, child_path: Path) -> None:
        if not child_path.exists() or not child_path.is_dir():
            logger.warning(
                "Child project path does not exist for namespace '%s': %s",
                namespace,
                child_path,
            )
            return

        # Validate before wiring (version/depth/cycle checks).
        try:
            child_version = VersionResolver.resolve(child_path).minimum
            failure = HierarchyValidator.validate_child(
                child_namespace=namespace,
                child_path=child_path,
                context=context,
                child_version=child_version,
            )
        except Exception as exc:
            logger.warning(
                "Child project validation error for namespace '%s': %s",
                namespace,
                exc,
            )
            failure = None

        if failure is not None:
            failures.append(failure)
            logger.warning(
                "Skipping child project '%s': %s",
                namespace,
                getattr(failure, "reason", failure),
            )
            return

        jobs_dir = child_path / "jobs"
        scan_dir = str(jobs_dir) if jobs_dir.is_dir() else str(child_path)
        try:
            if app._lazy_boot:
                # `ancestor_search=False` is load-bearing. Without it
                # `find_functualize_dir` walks *upward* from the child and lands
                # on the parent's `.functualize/`, so parent and child write one
                # `cache.json` and whichever boots last erases the other's
                # entries -- the parent's cache never survived a boot. The child
                # also wrote `discovery_hash: null` into it, which made the
                # parent invalidate and rescan on every boot, forever, with a
                # warning on stderr.
                #
                # Children are discovered with no filters, so the all-defaults
                # digest is the honest fingerprint for what they write. See
                # ADR-011.
                from functualize._discovery.filter_factory import (
                    discovery_hash_from_config,
                )

                provider: Any = build_cached_provider(
                    [scan_dir],
                    project_root=child_path,
                    discovery_hash=discovery_hash_from_config(None),
                    ancestor_search=False,
                )
            else:
                provider = DirectoryScanProvider(directories=[scan_dir])
            app._resolution_pipeline.add_provider(
                provider,
                transforms=[NamespaceTransform(namespace)],
            )
        except Exception as e:
            logger.warning(
                "Failed to create provider for child namespace '%s': %s",
                namespace,
                e,
            )
            return

        app.child_projects.append(
            ChildProject(
                name=namespace,
                path=str(child_path),
                jobs_directories=[scan_dir],
                config_path=str(child_path)
                if (child_path / "config").is_dir()
                else None,
            )
        )

    if app._children:
        for namespace, path in app._children.items():
            _wire_one(namespace, Path(path))

    if app._children_glob:
        base = Path(app._config_path)
        pattern = app._children_glob
        if not os.path.isabs(pattern):
            pattern = str(base / pattern)
        for match in sorted(glob_module.glob(pattern, recursive=True)):
            dir_path = Path(match)
            if dir_path.is_dir():
                _wire_one(dir_path.name, dir_path)

    if strict and failures:
        from functualize._discovery.hierarchy_validator import (
            HierarchyValidationError,
        )

        raise HierarchyValidationError(
            f"Hierarchy validation failed for {len(failures)} child "
            f"project(s) (strict mode enabled)",
            failures=failures,
        )


def resolve_and_register_jobs(app: Any) -> None:
    """Use the resolution pipeline to discover jobs and register them.

    Args:
        app: The FunctualizeApp instance.
    """
    if app._jobs_directories:
        if app._lazy_boot:
            _register_jobs_lazy(app)
        else:
            _register_jobs_eager(app)

    # Pipeline-based registration for non-directory providers
    if app._resolution_pipeline.provider_count > (1 if app._jobs_directories else 0):
        try:
            all_descriptors = app._resolution_pipeline.resolve_all()
        except ValueError as e:
            # A duplicate job name no longer raises here — the pipeline keeps
            # the first claimant and reports the rest. What remains reachable
            # is a provider or transform of the host's own raising, which is
            # its bug and not something boot can resolve.
            logger.warning("Resolution pipeline error: %s", e)
            return

        # The directory jobs above were registered from their own provider,
        # which sees one source. A name the pipeline refuses across sources —
        # a class job's method claimed again by a second provider — must not
        # keep the registration the directory side gave it, or the shipped
        # path runs a winner the strict rule says does not exist.
        _retire_refused_names(app, _strictly_refused_names(app))

        already_registered = set(app.job_registry._registered_jobs.keys())
        new_descriptors = [
            d for d in all_descriptors if d.name not in already_registered
        ]

        if new_descriptors:
            register_descriptors(app, new_descriptors)


def _strictly_refused_names(app: Any) -> set[str]:
    """Names the last ``resolve_all`` registered to nobody (C5).

    Read off the pipeline's own collision records: the strict rule is decided
    in `_discovery/collisions.py`, and boot only acts on its verdict.
    """
    from functualize._types.discovery_report import CLASS_JOB_NAME_COLLISION

    return {
        finding.collision.canonical_name
        for finding in app._resolution_pipeline.collisions
        if finding.error_type == CLASS_JOB_NAME_COLLISION
        and finding.collision is not None
    }


def _retire_refused_names(app: Any, names: set[str]) -> None:
    """Take ``names`` back out of the registry, the engine and the command index.

    The same three places `refresh` retires a discovery generation from, so a
    refused name leaves no entry behind for `func`, `Invoke` or a listing.
    """
    if not names:
        return
    registry = app.job_registry
    registry._job_descriptors[:] = [
        d for d in registry._job_descriptors if d.name not in names
    ]
    for name in names:
        registry._registered_jobs.pop(name, None)
        app._execution_engine._registered_jobs.pop(name, None)
    registry._registered_commands = {
        key: module_path
        for key, module_path in registry._registered_commands.items()
        # Keys are "<group_or___top__>::<job name>".
        if key.split("::", 1)[-1] not in names
    }
    app._jobs_memo = None


def report_unsatisfiable_jobs(app: Any) -> None:
    """Record jobs whose dependencies cannot be resolved. Do not abort boot.

    Boot used to let ``validate_di_bindings`` raise for the whole app. One job
    with an unregistered dependency then took down *every* command on a cold
    boot — unrelated jobs, ``builtin info`` and ``builtin self doctor``
    included — as an unhandled ``DIValidationError`` traceback. Measured: five
    commands, four dead, only ``--help`` surviving. Warm boots masked it,
    because cached jobs register as lazy proxies and validation skips those, so
    it presented as intermittent.

    The failure stays loud and early for bindings without a parameter contract.
    A contract-covered parameter is already reported by
    ``report_unsupported_parameters`` on cold and warm boots; reporting it here
    too would make availability depend on a second registry check (B-2, §5.1).
    See ADR-018 for the departure from `CONSTITUTION.md` "Boot & Config".

    **The job is left registered on purpose.** Unregistering it would make the
    cold boot disagree with the warm one, where validation is skipped for lazy
    proxies and the job necessarily still exists; and the error a caller gets
    from invoking it names the job and the parameter, which is more use than
    "no such command". So the guarantee that holds on both paths is *invoking
    it explains itself*. The contract report is available on both boot paths.
    """
    from functualize._types.discovery_report import DiscoveryFailure

    # B-2 supplies the only registry input to a contract verdict; §5.1 forbids
    # a second availability report. The older validator remains only for the DI
    # errors no contract covers, B-9's three survivors: a job with no retained
    # descriptor, the classifier-crash fallback, and a factory's missing
    # dependency. D105 also makes its old Arg()/Option() remedy invalid for an
    # unconvertible class, so that wording is retired.
    covered: dict[str, tuple[Any, ...]] = {
        descriptor.name: (
            *(
                field.contract
                for field in (*descriptor.parameters, *descriptor.config_fields)
                if field.contract is not None
            ),
            *descriptor.omitted_contracts,
        )
        for descriptor in app.job_registry.get_descriptors()
    }

    def contract_covers(job_name: str, error: Any) -> bool:
        contracts = covered.get(job_name, ())
        parameter = getattr(error, "param_name", None)
        if parameter is not None:
            return any(contract.name == parameter for contract in contracts)
        type_ = getattr(error, "type_", None)
        if type_ is None:
            return False
        qualified_type = f"{type_.__module__}.{type_.__qualname__}"
        return any(
            contract.injection is not None
            and contract.injection.provider_type == qualified_type
            for contract in contracts
        )

    failures = app._execution_engine.validate_di_bindings()
    if not failures:
        return

    reported: list[DiscoveryFailure] = list(getattr(app, "_unsatisfiable_jobs", []))
    known = {f.message for f in reported}
    for job_name, errors in failures.items():
        errors = [error for error in errors if not contract_covers(job_name, error)]
        if not errors:
            continue
        entry = app.job_registry._registered_jobs.get(job_name)
        module_path = getattr(entry, "module_path", "") or "<unknown>"
        message = (
            f"Job {job_name!r} is registered but cannot run: "
            + "; ".join(str(e) for e in errors)
            + ". Register a provider for the type or correct the declaration."
        )
        if message in known:
            continue
        known.add(message)
        reported.append(
            DiscoveryFailure(
                module=module_path,
                path=module_path,
                error_type="UnsatisfiableParameter",
                message=message,
            )
        )
        logger.warning("%s", message)

    app._unsatisfiable_jobs = reported


def report_unsupported_parameters(app: Any) -> None:
    """Apply spec B-2's availability rule, and report every refused parameter.

    Each descriptor carries its parameters' contracts as discovery decided them
    from the declaration (cold) or as the cache kept them (warm) — the same
    object either way. Here, once per boot and after every plugin has
    registered its providers, :func:`admit` decides whether each
    provider-backed ``INJECTED`` parameter has a provider for **exactly** its
    ``(type, qualifier)``. The result is kept on the app for the engine door
    and is never written back to the descriptor, so the cache keeps the
    declaration's contract and availability is re-decided every boot (B-7).

    The predicate is built from the registry's exact entries, never from
    ``DIRegistry.has(T)``: that answers true for a type registered only under
    other qualifiers, which ``resolve`` then refuses as ambiguous (F-21).

    A ``REJECTED_DISCOVERY`` contract, for its shape or its missing provider,
    is reported as ``UnsupportedParameter`` with a warning naming the file, the
    job, the declaration and the remedy (B-9). The job stays registered
    (DC-1 = B), on the same channel ``report_unsatisfiable_jobs`` uses.
    """
    # EngineHost.admitted_contracts reads this store at the execution door.
    app._admitted_contracts = {}
    for descriptor in app.job_registry.get_descriptors():
        admit_job_descriptor(app, descriptor)


def admit_job_descriptor(app: Any, descriptor: Any) -> None:
    """Admit the three contract sources of one job descriptor."""
    source = descriptor.source_file or descriptor.module_path or "<unknown>"
    declared = (
        *(field.contract for field in descriptor.parameters),
        *(field.contract for field in descriptor.config_fields),
        *descriptor.omitted_contracts,
    )
    admit_contracts(app, descriptor.name, declared, source)


#: The package that provides each domain's capability, by domain name. These are
#: literals, not metadata: a refusal for "nothing installed" has to name a
#: package that, by definition, is not installed and so cannot describe itself.
#: A class outside these domains keeps the generic refusal.
_DOMAIN_PROVIDER_PACKAGES: dict[str, str] = {
    "ai": "functualize-ai-pydantic",
    "tasks": "functualize-tasks-local",
}


def _qualified_name(dotted: str) -> str | None:
    """``"pkg.Class"`` -> the ``module.qualname`` a contract keys on, if importable."""
    import importlib

    module_name, _, attr = dotted.rpartition(".")
    try:
        obj = getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError, ValueError):
        return None
    return f"{getattr(obj, '__module__', '')}.{getattr(obj, '__qualname__', '')}"


def domain_remedy(app: Any, provider_type: str) -> str | None:
    """Say what to do when a domain capability has no provider, or None.

    Decided from what boot step 4a recorded, in this order: a configured
    provider that is not installed; nothing installed; several installed and
    none chosen. A selected provider that is still missing (it failed to load)
    gets no remedy here: the loader has already said why.
    """
    registry = getattr(app, "_domain_registry", None)
    if registry is None:
        return None
    for info in registry.domains.values():
        metadata = info.metadata
        capability = metadata.capability_class
        if provider_type != capability and provider_type != _qualified_name(capability):
            continue
        key = f"[{metadata.config_section}] provider"
        installed = sorted(info.available_providers)
        configured = info.configured_provider_name
        if configured is not None and configured not in installed:
            return (
                f"`{key} = {configured!r}` names a provider that is not installed "
                f"(installed: {', '.join(installed) or 'none'})"
            )
        if not installed:
            package = _DOMAIN_PROVIDER_PACKAGES.get(metadata.name)
            if package is None:
                return None
            return f"Install {package} to provide it"
        if info.active_provider_name is None:
            return (
                f"{len(installed)} {metadata.display_name} providers are installed "
                f"({', '.join(installed)}); choose one with "
                f'`{key} = "<name>"`'
            )
        return None
    return None


def _with_domain_remedy(app: Any, contract: Any, result: Any) -> Any:
    """Append the domain remedy to a missing-provider refusal.

    Applied before the result is stored, so the boot report, the engine's bind
    refusal and a refused CLI command all carry the same reason.
    """
    import dataclasses

    injection = getattr(contract, "injection", None)
    provider_type = getattr(injection, "provider_type", None)
    if not provider_type or not result.reject_reason:
        return result
    remedy = domain_remedy(app, provider_type)
    if remedy is None:
        return result
    reason = f"{result.reject_reason.rstrip('.')}. {remedy}"
    return dataclasses.replace(result, reject_reason=reason)


def admit_contracts(app: Any, job_name: str, contracts: Any, source: str) -> None:
    """Admit one job's declarations, including materialized commands."""
    from functualize._primitives.parameter_contract import admit
    from functualize._types.discovery_report import DiscoveryFailure
    from functualize._types.parameter_contract import Verdict

    registry = app._di_registry
    provided = {
        (f"{type_.__module__}.{type_.__qualname__}", qualifier)
        for type_ in registry.available_types()
        for qualifier in registry.available_qualifiers(type_)
    }
    reported: list[DiscoveryFailure] = list(getattr(app, "_unsatisfiable_jobs", []))
    known = {failure.message for failure in reported}
    store = getattr(app, "_admitted_contracts", None)
    if not isinstance(store, dict):
        store = {}
        app._admitted_contracts = store
    admitted = store.setdefault(job_name, {})
    for contract in contracts:
        if contract is None or contract.name in admitted:
            continue
        result = admit(
            contract,
            lambda provider_type, qualifier: (provider_type, qualifier) in provided,
        )
        if result.verdict is Verdict.REJECTED_DISCOVERY:
            result = _with_domain_remedy(app, contract, result)
        admitted[result.name] = result
        if result.verdict is not Verdict.REJECTED_DISCOVERY:
            continue
        declaration = (
            f"{result.name}: {result.display}" if result.display else result.name
        )
        message = (
            f"{source}: job {job_name!r} parameter {declaration!r} is "
            f"refused. {result.reject_reason}."
        )
        if message in known:
            continue
        known.add(message)
        reported.append(
            DiscoveryFailure(
                module=Path(source).stem,
                path=source,
                error_type="UnsupportedParameter",
                message=message,
            )
        )
        logger.warning("%s", message)
    app._unsatisfiable_jobs = reported


#: The ``DiscoveryFailure.error_type`` a contested group path arrives under —
#: ``record_discovery_failure`` names that field after the exception's class.
_GROUP_OPTIONS_CONFLICT = "GroupOptionsConflictError"

#: Is this boot serving a command whose job is to *explain* a broken project?
#:
#: A ``ContextVar`` rather than a constructor argument, because the app boots
#: inside ``FunctualizeApp.__init__`` — there is no moment between construction
#: and boot in which a caller could set an attribute — and because this is a
#: property of the **invocation**, not of the app. A ``FunctualizeApp`` built
#: twice in one process, once for a diagnostic and once for a run, must get two
#: answers; a class attribute would give it one.
_DIAGNOSTIC_BOOT: ContextVar[bool] = ContextVar(
    "functualize_diagnostic_boot", default=False
)


@contextmanager
def diagnostic_boot() -> Iterator[None]:
    """Boot inside this block reports project-wide contradictions, not exits.

    ``func builtin why`` exists to answer *"why is my job missing?"*. When the
    answer is that two files declare ``GroupOptions`` for one group, it could
    not answer: the contradiction stopped the boot before the command ran, with
    exit 2 and an empty stdout. Same for ``builtin info`` and for
    ``builtin cache rebuild``, which is the documented way to clear a bad cache
    and died before reaching its own scan (adj M4, decision D-4).

    **Only the diagnostics.** Anything that would *run* a job stays fatal: the
    framework cannot know which declaration's flags ``func deploy --env prod``
    means, and the only alternative to stopping is serving one of them
    silently. The set is
    :data:`~functualize._cli.builtins.DIAGNOSTIC_BUILTINS`, and the caller —
    which knows what was typed — is what enters this block.
    """
    token = _DIAGNOSTIC_BOOT.set(True)
    try:
        yield
    finally:
        _DIAGNOSTIC_BOOT.reset(token)


def report_group_options_conflicts(app: Any) -> None:
    """Render a contested group path and stop the run. Do not serve either one.

    Two modules binding ``GroupOptions`` to one group is not a broken module:
    every job in the project is fine, and what cannot be answered is which
    *flags* the group's path carries — ``func deploy --env prod …`` means one
    thing per declaration, and the scan order that would pick between them is
    set-iteration order. The provider reports the conflict through
    ``discovery_failures``, the same list that answers "why is my job missing?"
    (ADR-018's surface). Boot is where that becomes a rendered error instead of
    a traceback, because boot is the one seam both entry points share: ``func``
    builds an app inside ``_handle_job``, and a project's own script builds one
    under ``CliAdapter``.

    Fatal by decision, not by accident. A discovery failure that costs one job
    is reported and the run continues (ADR-018); this one is a project-wide
    contradiction between two files, and the only two resolutions are "serve the
    wrong flags silently" and "stop". It exits with ``ExitCode.USAGE`` — the
    table's config-error code, which is also what a Pydantic ``ValidationError``
    at invocation takes (``app/adapters/cli.py:_print_validation_error``).

    **Except for the commands that exist to explain a broken project.** Inside
    :func:`diagnostic_boot`, this reports and returns instead: a rule that stops
    ``func builtin why`` is a rule that stops the answer to the question the
    conflict raises. See that function for what is and is not exempt.

    Args:
        app: The app whose providers ran discovery. Providers that do not scan
            (``StaticProvider``, a plugin's own) contribute nothing, the same
            attribute-read rule `_cli/info.py:discovery_failures` follows.
    """
    from functualize._types.exit_codes import ExitCode

    pipeline = getattr(app, "_resolution_pipeline", None)
    conflicts: list[Any] = [
        failure
        for entry in getattr(pipeline, "_providers", ()) or ()
        for failure in (
            getattr(getattr(entry, "provider", entry), "discovery_failures", ()) or ()
        )
        if getattr(failure, "error_type", None) == _GROUP_OPTIONS_CONFLICT
    ]
    if not conflicts:
        return

    if _DIAGNOSTIC_BOOT.get():
        # A diagnostic reports and keeps going. The conflict is already in
        # `discovery_failures`, which is what `builtin info` renders and what
        # `builtin why` reads — so saying it here as well would print it twice
        # for the commands whose whole output is that list. Nothing is
        # swallowed: the record is the channel.
        return

    for failure in conflicts:
        # The provider's own message is the one that names the group and both
        # declaring files, and it already carries the remedy.
        print(f"Error: {failure.message}", file=sys.stderr)
    raise SystemExit(int(ExitCode.USAGE))


def _register_jobs_eager(app: Any) -> None:
    """Register jobs from the provider boot built, importing every module now.

    ``JobSources(lazy=False)`` is the escape hatch for a host that needs its
    job modules imported at boot — for import-time side effects, and so a
    binding error surfaces at construction rather than at first use.

    It used to reach past the provider ``boot_standard`` had already built and
    added to the pipeline, and scan the directories a second time through
    ``JobRegistry.scan_and_register_headless``. Four defects came out of that
    one substitution, measured rather than inferred:

    * every job module imported **twice** whenever a second provider existed
      (2 modules -> 4 imports with ``functions=[...]`` or a child project), on
      the one path whose purpose is running import-time side effects;
    * ``_registered_commands`` keyed by the Python name (``deploy_thing``)
      where every consumer expects the canonical one (``deploy-thing``), so
      ``refresh()`` left a phantom entry behind a deleted file;
    * discovery filters ignored entirely;
    * and half-applied when a second provider was present, so the symptom
      depended on something unrelated being configured.

    Registering the provider's own descriptors removes the second scanner, and
    with it all four. The boot-time promises are kept by construction:
    ``DirectoryScanProvider`` imports each admitted module to extract
    descriptors, and sets ``function`` on them — so ``register_descriptors``
    takes its live-function branch and ``validate_di_bindings`` still validates
    at boot, since that step skips only lazy proxies.

    One promise is withdrawn deliberately: a module the configuration
    **excludes** is no longer imported, so its import-time side effects no
    longer run. That is the filter fix, not a regression.
    """
    provider = getattr(app, "_eager_provider", None)
    if provider is None:
        # Defensive: no provider was wired. Scan directly rather than boot with
        # no jobs — but through the same filters, so a fallback cannot silently
        # reintroduce the unfiltered discovery this function exists to remove.
        app.job_registry.scan_and_register_headless(
            app._jobs_directories, module_filter=admitted_module_names(app)
        )
        _sync_registry_to_engine(app)
        return

    # Re-read the disk. `list_jobs` memoizes, and this function is also the
    # registration step `FunctualizeApp.refresh()` re-runs — which exists to
    # observe a job file added, edited or deleted since boot. Without this the
    # memo would serve the pre-change state and refresh would silently do
    # nothing on this path. On the boot call the memo is empty, so the cost is
    # zero there; the pipeline's own later `list_jobs` reuses the memo this
    # call fills, which is what keeps one boot to one import per module.
    provider.invalidate()
    register_descriptors(app, with_transform_tags(app, provider.list_jobs()))


def admitted_module_names(app: Any) -> set[str] | None:
    """Module names the discovery config admits, or None when unconfigured.

    ``scan_and_register_headless`` takes a set of module names rather than a
    ``ModulePreFilter``, so this projects one onto the other. It exists for the
    two defensive scan paths that remain: without it a fallback discovers
    *unfiltered*, which is the silent-drift bug class this area already
    produced four times.

    None means "no constraint", which is what the callee already expects, so a
    project with no discovery config keeps scanning everything.
    """
    discovery_config = getattr(app, "_discovery_config", None)
    directories = getattr(app, "_jobs_directories", None)
    if discovery_config is None or not directories:
        return None

    from functualize._discovery.filter_factory import build_pre_filter_from_config
    from functualize._primitives.modules import iter_module_files

    scan_roots = [Path(d).resolve() for d in directories]
    pre_filter = build_pre_filter_from_config(
        discovery_config, scan_roots[0], scan_roots
    )
    return {
        module_file.stem
        for root in scan_roots
        for module_file in iter_module_files(root)
        if pre_filter.should_import(module_file)
    }


def _sync_registry_to_engine(app: Any) -> None:
    """Sync jobs registered in JobRegistry to the execution engine.

    After scan_and_register_headless populates the JobRegistry, this
    ensures those jobs are also available in the execution engine for
    rc.invoke() lookups.
    """
    for name, entry in app.job_registry._registered_jobs.items():
        if name not in app._execution_engine._registered_jobs:
            app._execution_engine.register_job(entry)


def adopt_descriptor_declaration(descriptor: Any, live_fn: Any) -> None:
    """Make ``descriptor.declaration`` reach the executor, not just the graph.

    Registration reads ``deps`` off the *descriptor* (see ``dependencies``
    below), but the executor reads ``cache``/``guards``/``exec`` off the
    *function* (``function.__functualize_job__``, five sites in
    ``_engine/executor.py``). For a scanned job the two cannot disagree — the
    provider derives the declaration from the decorated function — so the split
    is invisible until a descriptor is built by hand, which in practice means a
    ``JobProvider``. There, ``declaration=JobDeclaration(deps=...)`` worked
    while ``declaration=JobDeclaration(cache=...)`` silently did nothing.

    Partial honouring is the worst of the three options: the field visibly
    works, so the ignored half reads as a runtime bug rather than an
    unsupported input. This closes it by giving the function the declaration
    the decorator would have set, so the descriptor is uniformly authoritative
    and all five executor sites are reached without a lookup on the hot path.

    Fills in only — a function that already carries a declaration keeps it, so
    every scanned job is untouched.
    """
    declaration = getattr(descriptor, "declaration", None)
    if declaration is None:
        return
    if getattr(live_fn, "__functualize_job__", None) is not None:
        return
    if replace(declaration, tags=()) == JobDeclaration():
        # Only tags, which the executor does not read. A tag may come from a
        # plugin of this app, and the function outlives the app.
        return
    try:
        live_fn.__functualize_job__ = declaration
    except (AttributeError, TypeError) as exc:
        # A C function or a slotted callable takes no attributes. Say so:
        # falling back to silence is the bug this function exists to remove.
        logger.warning(
            "Job %r declares cache/guards/exec on its descriptor, but the "
            "declaration could not be attached to %r (%s). Those settings will "
            "not take effect — decorate the function with @job(...) instead.",
            getattr(descriptor, "name", "<unknown>"),
            live_fn,
            exc,
        )


def catalog_definition(descriptor: JobDescriptor) -> dict[str, Any]:
    """Compare admitted metadata without cache timestamps or lazy bindings."""
    definition = descriptor.to_dict()
    definition.pop("source_mtime", None)
    if not descriptor.source_file or descriptor.source_file == "<dynamic>":
        definition["in_memory_function"] = descriptor.function
    return definition


def register_descriptors(app: Any, descriptors: list[Any]) -> None:
    """Register job descriptors in the registry for programmatic access.

    Registers in both the job registry (for discovery/listing) and the
    execution engine (for rc.invoke() lookups).

    Descriptors that carry a live function (cold-boot scan, static
    providers) register it directly with a detected config_class —
    identical behavior and boot-time DI validation to the eager path.
    Cache-only descriptors (warm boot, function=None) register a
    LazyJobFunction proxy: NO module import happens here; the engine
    materializes the entry on first use.

    A class job (`descriptor.owner_class` set) takes one path for both
    boot shapes: its function is the method's proxy (cold: the live one,
    warm: the lazy one that materializes to it), and its config class is
    the job class itself — never detected from a signature.

    Args:
        app: The FunctualizeApp instance.
        descriptors: List of JobDescriptor instances to register.
    """
    from functualize._discovery.lazy_wrapper import (
        LazyJobFunction,
        _detect_config_class,
    )
    from functualize._engine.result import RegisteredJob

    advance_generation = False
    for descriptor in descriptors:
        live_fn = getattr(descriptor, "function", None)
        # A class job registers its method's proxy, cold or warm, and takes no
        # other path: its config class is the class itself (never a
        # signature-detected model) and its receiver is that class's method.
        # This arm comes first so `adopt_descriptor_declaration` and
        # `_detect_config_class` are unreachable for a class job rather than
        # merely unnecessary. `method_name` is the descriptor's `python_name`
        # — `JobDescriptor` needs no field of its own for it.
        if descriptor.owner_class is not None:
            fn: Any = live_fn if live_fn is not None else LazyJobFunction(descriptor)
            config_class = getattr(fn, "job_class", None)
            method_name = descriptor.python_name
        elif live_fn is not None and callable(live_fn):
            fn = live_fn
            adopt_descriptor_declaration(descriptor, live_fn)
            config_class = _detect_config_class(live_fn)
            method_name = None
        else:
            fn = LazyJobFunction(descriptor)
            config_class = None
            method_name = None
        entry = RegisteredJob(
            name=descriptor.name,
            function=fn,
            config_class=config_class,
            group=descriptor.group,
            module_path=descriptor.module_path,
            method_name=method_name,
            # From the descriptor, which survives a warm boot; `live_fn` is
            # None there, so reading deps off the function would lose them.
            dependencies=declared_dependency_names(
                getattr(descriptor, "declaration", None),
                live_fn,
                getattr(descriptor, "from_job_deps", ()),
            ),
        )
        if not advance_generation and not getattr(app, "_refreshing_catalog", False):
            # From the registry this function writes, not the app facade: it
            # registers over the two registries alone (boot and its tests).
            previous = next(
                (
                    known
                    for known in reversed(app.job_registry._job_descriptors)
                    if known.name == descriptor.name
                ),
                None,
            )
            advance_generation = previous is None or catalog_definition(
                previous
            ) != catalog_definition(descriptor)
        app.job_registry._registered_jobs[descriptor.name] = entry
        app.job_registry._job_descriptors.append(descriptor)

        # Also register in execution engine for rc.invoke() lookups
        app._execution_engine.register_job(entry)

        group_key = descriptor.group if descriptor.group else "__top__"
        registry_key = f"{group_key}::{descriptor.name}"
        app.job_registry._registered_commands[registry_key] = (
            descriptor.module_path or ""
        )

    if advance_generation:
        app._catalog_generation = getattr(app, "_catalog_generation", 0) + 1


def validate_job_deps(app: Any) -> None:
    """Resolve every job's dependency refs and reject unknown refs and cycles.

    Delegates to :class:`~functualize._engine.job_graph.JobGraph`, which is the
    same object the executor consults, so a graph that validates here cannot
    fail differently at run time. It used to be a second implementation with a
    second resolver, and the two disagreed: a callable reference to a *grouped*
    job validated as ``build.compile_it`` and executed as bare ``compile_it``.

    This is now a convenience entry point rather than the only guard. Building
    the graph validates it, and nothing can run a dependency without building
    it — so jobs registered through `register_dynamic_job` or `register_module`,
    which never reach this function, are checked all the same.
    """
    app._execution_engine.job_graph.validate()


def _resolve_plugins_strict(app: Any) -> bool:
    """Resolve the ``plugins.strict`` boolean from config (default False)."""
    try:
        value = app.settings.get(PLUGINS_STRICT.name)
    except Exception:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def resolve_declared_setting(app: Any, name: str) -> Any:
    """Read the app snapshot, with the stored vault value for a secret setting.

    Vault lookup remains deferred until a consumer asks for the secret. Boot
    installs this callable in the engine; it never opens the keyring simply
    because a vault exists or because unrelated settings were resolved.
    """
    schema = app._config_sources.settings or FUNCTUALIZE_SETTINGS
    setting = schema.setting(name)
    if setting is None:
        return None
    snapshot = app.settings
    value = snapshot.get(name)
    if name != SHELL_SUDO_PASSWORD.name:
        return value
    if snapshot.provenance.get(name) == "cli":
        return value
    chain = getattr(app, "_resolution_chain", None)
    if chain is None:
        return value
    for source in chain.sources:
        if getattr(source, "source_id", None) == "vault":
            stored = source.get(setting.key, setting.section)
            if stored is not None:
                return stored
    return value


def validate_plugin_ext_metadata(app: Any) -> None:
    """Flag ``__functualize_ext_*`` job metadata with no loaded owning plugin (§A.6).

    A loaded plugin "owns" namespace ``N`` if its ``name`` equals ``N`` or ``N``
    appears in its optional ``functualize_ext_namespaces`` attribute. Orphaned
    metadata warns by default and raises ``OrphanedPluginMetadataError`` when
    ``plugins.strict`` is enabled.
    """
    from functualize._types.errors import OrphanedPluginMetadataError

    owned: set[str] = set()
    for plugin in app.plugin_loader.loaded_instances:
        name = getattr(plugin, "name", None)
        if isinstance(name, str) and name:
            owned.add(name)
        for ns in getattr(plugin, "functualize_ext_namespaces", ()) or ():
            if isinstance(ns, str) and ns:
                owned.add(ns)

    orphans: list[tuple[str, str]] = []
    for descriptor in app.job_registry._job_descriptors:
        metadata = getattr(descriptor, "metadata", None)
        if not isinstance(metadata, dict):
            continue
        plugins_meta = metadata.get("plugins")
        if not isinstance(plugins_meta, dict):
            continue
        for namespace in plugins_meta:
            if namespace not in owned:
                orphans.append((descriptor.name, namespace))

    if not orphans:
        return

    if _resolve_plugins_strict(app):
        raise OrphanedPluginMetadataError(orphans)
    for job_name, namespace in orphans:
        logger.warning(
            "Job '%s' carries plugin metadata '__functualize_ext_%s__' but no "
            "loaded plugin owns namespace '%s'. Enable the plugin or remove the "
            "decorator; set plugins.strict = true to make this an error.",
            job_name,
            namespace,
            namespace,
        )


def _resolve_max_invoke_depth(app: Any) -> None:
    """Resolve max_invoke_depth from config and record it on the app.

    Recorded on the *app* rather than written into the engine: the engine reads
    the limit from its host, so the resolved value has one home and no writer
    has to know the engine exists.

    Args:
        app: The FunctualizeApp instance.
    """
    try:
        resolved = app._resolution_chain.resolve("max_invoke_depth", "general")
        depth = int(resolved.value)
        if depth > 0:
            app._resolved_max_invoke_depth = depth
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    except Exception as exc:
        # Resolution chain may raise MissingKeyError from functualize._config.errors
        if "MissingKeyError" in type(exc).__name__ or "not found" in str(exc).lower():
            pass
        else:
            raise


def _warn_shadowed_plugin_commands(app: Any) -> None:
    """Warn once, at boot, about plugin commands a job's name displaces.

    A job wins the path and the plugin command becomes unreachable. That is the
    documented precedence and not an error — so this warns rather than raising,
    and it is the *user's* problem to know about: they installed a plugin whose
    command they can no longer run, and nothing else would tell them.

    It used to be a ``logger.debug`` inside the CLI's group dispatch, which is
    to say invisible, which is how three surfaces came to disagree about
    precedence without anyone noticing. Boot is the right place because it fires
    once per app rather than once per listing.
    """
    try:
        from functualize._primitives.command_paths import job_path, plugin_path

        occupied = {
            job_path(getattr(entry, "group", None), name)
            for name, entry in getattr(app.job_registry, "_registered_jobs", {}).items()
        }
        conflicts = [
            (path, getattr(cmd, "name", ""))
            for cmd in getattr(app, "_plugin_commands_list", [])
            if (
                path := plugin_path(
                    getattr(cmd, "namespace", None), str(getattr(cmd, "name", ""))
                )
            )
            in occupied
        ]
    except Exception as exc:  # pragma: no cover - never block boot on a warning
        logger.debug("shadow check skipped: %s", exc)
        return

    for path, name in conflicts:
        logger.warning(
            "Plugin command %r is unreachable: the job %r already occupies that "
            "path, and a job wins. Rename one of them to run the plugin command.",
            name,
            path,
        )


def _validate_builtin_reservation(app: Any) -> None:
    """Reject user names claiming a reserved part of the command tree.

    Two reservations, one pass, because both fail the same way — the name is
    unreachable, and the run should not get as far as dispatch before that is
    discovered:

    - **The ``builtin`` subtree** is first-party only.
    - **Names starting with a shell sigil** (``!``, ``?``) can never be typed
      into the shell's input bar as themselves: the bar dispatches on the first
      character, so ``!deploy`` selects the shell mode and runs ``deploy`` as an
      external program. Reserving them at boot beats a job that exists on the
      CLI and is invisible in the shell.

    Covers job names, job groups, **and plugin commands/namespaces** — the last
    of these was previously only claimed by this docstring, not checked.

    Raises:
        ValueError: a registered job name, job group, plugin command or plugin
            namespace claims a reserved name.
    """
    from functualize._types.naming import BUILTIN_SEGMENT, RESERVED_SIGILS

    violations: list[str] = []

    def _check(label: str, value: str | None) -> None:
        if not value:
            return
        if value == BUILTIN_SEGMENT or value.startswith(BUILTIN_SEGMENT + "."):
            violations.append(f"  {label} claims the reserved name {BUILTIN_SEGMENT!r}")
        # Any segment of a dotted name, not just the first: `ops.!x` is as
        # untypeable as `!x` once the shell drills into `ops`.
        for segment in value.split("."):
            if segment and segment[0] in RESERVED_SIGILS:
                violations.append(
                    f"  {label} starts with the reserved shell sigil {segment[0]!r}"
                )

    for name, entry in getattr(app.job_registry, "_registered_jobs", {}).items():
        _check(f"job name {name!r}", name)
        group = getattr(entry, "group", None)
        if group:
            _check(f"group {group!r} of job {name!r}", group)

    for cmd in getattr(app, "_plugin_commands_list", []):
        cmd_name = getattr(cmd, "name", None)
        namespace = getattr(cmd, "namespace", None)
        _check(f"plugin command {cmd_name!r}", cmd_name)
        if namespace:
            _check(f"namespace {namespace!r} of plugin command {cmd_name!r}", namespace)

    if violations:
        raise ValueError(
            f"Reserved name(s) claimed by {len(violations)} registered name(s):\n"
            + "\n".join(violations)
            + "\n\nThe 'builtin' subtree is first-party only, and names starting "
            f"with {', '.join(repr(s) for s in sorted(RESERVED_SIGILS))} are "
            "reserved for the shell's input modes — rename the job, group, "
            "command, or namespace."
        )


def _register_jobs_lazy(app: Any) -> None:
    """Register jobs from the cached provider (cold and warm boot path).

    The CachedDirectoryScanProvider built during boot_standard handles both
    cases: cold boot imports every module and persists the cache; warm boot
    serves validated descriptors without imports, re-importing only stale
    modules.

    Args:
        app: The FunctualizeApp instance.
    """
    provider = getattr(app, "_cached_provider", None)
    if provider is None:
        # No cached provider was wired (defensive) — fall back to eager scan,
        # through the same filters. Scanning unfiltered here would mean a
        # fallback silently discovering modules the configuration excludes,
        # which is the drift this area has already produced four times.
        app.job_registry.scan_and_register_headless(
            app._jobs_directories, module_filter=admitted_module_names(app)
        )
        _sync_registry_to_engine(app)
        return

    register_descriptors(app, with_transform_tags(app, provider.list_jobs()))


# Re-exported: the implementation moved to `_engine` so the executor can run
# it before a walk without `_engine` importing `_app`. Boot still validates
# eagerly, which is what turns a bad declaration into a startup error rather
# than a first-run one.
from functualize._engine.workflow_validation import (  # noqa: E402
    validate_workflow_declarations,
)

__all__ = [*globals().get("__all__", []), "validate_workflow_declarations"]
