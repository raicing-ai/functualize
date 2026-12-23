"""Plugin loader for discovering and loading plugins via entry points and files.

Contains plugin discovery, dependency sorting (topological sort), validation,
and registration logic.

Security Note:
    File plugins (loaded from local .functualize/plugins/ directories) execute
    arbitrary Python code from the local filesystem at the same trust level as
    any local .py file. They are NOT sandboxed or cryptographically verified.

Only imports from _types/, _primitives/, _events/, and Python stdlib.
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from functualize._plugins.config import PluginConfigRegistry
from functualize._plugins.file_source import FilePluginSource
from functualize._plugins.metadata import (
    _validate_metadata,
)
from functualize._primitives.entry_point_groups import PLUGINS
from functualize._primitives.entry_points import entry_points
from functualize._types.errors import SubstrateInstallError

if TYPE_CHECKING:
    from importlib.metadata import EntryPoint

    from functualize._events import EventBus

logger = logging.getLogger(__name__)

__all__ = [
    "RETIRED_DISTRIBUTIONS",
    "CircularDependencyError",
    "MissingDependencyError",
    "PluginLoader",
    "topological_sort",
]

RETIRED_DISTRIBUTIONS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "functualize-inline": (
            "functualize-inline is retired; its prompts are built into "
            "functualize[cli]. Run `pip uninstall functualize-inline`."
        ),
    }
)
"""Distributions whose ``functualize.plugins`` entry points are never loaded.

Keyed by normalised distribution name; the value is the one line logged when an
installed copy is skipped. ``functualize-inline`` (<= 0.4.0) registers a prompt
collector whose fallback calls ``input()``: left loaded beside a core that draws
its own prompts, it would answer whenever no host owns the terminal and could
block a piped run. Immutable, and permanent only until ``1.0.0`` — the 1.0
cleanup deletes this mapping with the last supported upgrade path from the
plugin.
"""


def _retired_message(ep: Any) -> str | None:
    """Return the retirement line for ``ep``'s distribution, or ``None``."""
    dist = getattr(ep, "dist", None)
    name = getattr(dist, "name", None) if dist is not None else None
    if not name:
        return None
    return RETIRED_DISTRIBUTIONS.get(re.sub(r"[-_.]+", "-", str(name)).lower())


# --- Dependency Resolution Errors ---


class CircularDependencyError(Exception):
    """Raised when a circular dependency is detected among plugins."""

    def __init__(self, cycle: list[str]) -> None:
        self.cycle = cycle
        super().__init__(f"Circular dependency detected: {' -> '.join(cycle)}")


class MissingDependencyError(Exception):
    """Raised when a plugin depends on a plugin that is not available."""

    def __init__(self, plugin_name: str, missing: str) -> None:
        self.plugin_name = plugin_name
        self.missing = missing
        super().__init__(
            f"Plugin '{plugin_name}' depends on '{missing}' which is not available"
        )


# --- Plugin Metadata Protocol ---


@runtime_checkable
class PluginMetadata(Protocol):
    """Protocol that plugins must satisfy to be loaded.

    Attributes:
        name: Plugin name, maximum 64 characters.
        version: Plugin version conforming to PEP 440.
        description: Plugin description, maximum 256 characters.
    """

    name: str
    version: str
    description: str


@runtime_checkable
class PluginWithConfigResolved(Protocol):
    """Protocol for plugins that want post-resolution notification."""

    def on_config_resolved(self, config: Any) -> None:
        """Called after config resolution with the validated config instance."""
        ...


# --- Validation Helpers ---


def _has_config_declaration(plugin: Any) -> bool:
    """Check if a plugin declares config requirements.

    A plugin is config-declaring if it has both `config_model` and
    `config_section` attributes, where `config_model` is a type (class)
    and `config_section` is a string.
    """
    if not hasattr(plugin, "config_model") or not hasattr(plugin, "config_section"):
        return False
    return isinstance(plugin.config_section, str) and isinstance(
        plugin.config_model, type
    )


def _resolve_plugin_config(plugin: Any, app: Any) -> Any:
    """Resolve a plugin's config model through the app's Resolution_Chain.

    Uses the same `app.configuration.resolve_model()` mechanism used by the framework
    for job configs, ensuring identical resolution semantics.

    Args:
        plugin: Plugin object with `config_model` and `config_section` attributes.
        app: The application instance with `resolve_model()` method.

    Returns:
        A validated instance of the plugin's config model.
    """
    section: str = plugin.config_section
    model_cls: type[Any] = plugin.config_model
    return app.configuration.resolve_model(section, model_cls)


# --- Topological Sort ---


def topological_sort(plugins: list[Any]) -> list[Any]:
    """Sort plugins by dependency order using Kahn's algorithm.

    Each plugin must have a `name` attribute. Plugins with a `depends_on`
    attribute (list[str]) declare dependencies on other plugin names.

    Uses stable alphabetical ordering when multiple plugins have zero
    in-degree simultaneously, ensuring deterministic output.

    Args:
        plugins: List of loaded plugin objects (unsorted).

    Returns:
        Plugins sorted so dependencies come before dependents.

    Raises:
        MissingDependencyError: If a declared dependency is not in the list.
        CircularDependencyError: If a cycle exists.
    """
    from functualize._primitives.graph import (
        GraphCycleError,
        MissingNodeError,
        topological_order,
    )

    name_to_plugin: dict[str, Any] = {p.name: p for p in plugins}
    dependencies: dict[str, list[str]] = {
        p.name: list(getattr(p, "depends_on", []) or []) for p in plugins
    }

    # The algorithm (Kahn's, alphabetically stable) lives in _primitives so
    # plugin loading and job scheduling share one ordering guarantee; the
    # plugin-domain error vocabulary is restored here.
    try:
        sorted_names = topological_order(dependencies)
    except MissingNodeError as exc:
        raise MissingDependencyError(exc.node, exc.dependency) from None
    except GraphCycleError as exc:
        raise CircularDependencyError(exc.cycle) from None

    return [name_to_plugin[name] for name in sorted_names]


# --- Plugin Loader ---


class PluginLoader:
    """Discovers and loads plugins via Python entry points and file-based plugins.

    Plugins are discovered under a configurable entry point group name
    (default: "functualize.plugins"). Each plugin must satisfy the
    PluginMetadata protocol and provide a registration callable that
    receives the application instance.

    The loader supports:
    - Dependency ordering via topological sort (plugins with `depends_on`)
    - Automatic config resolution for plugins declaring `config_model`/`config_section`
    - Post-resolution notification via `on_config_resolved(config)` callback
    - Config section conflict detection
    - File-based plugin discovery from local directories
    - Plugins without config attributes are loaded without config resolution
    """

    def __init__(self, group: str = PLUGINS):
        self._group = group
        self._loaded: dict[str, str] = {}  # plugin name -> entry point name
        self._loaded_instances: list[Any] = []  # plugin instances in loading order
        # Composition, not inheritance: the on-disk plugin format is its own
        # responsibility, and this class was 595 lines against the ~500 bar.
        self._file_source = FilePluginSource()
        self._retired_logged: set[str] = set()

    @property
    def loaded_plugins(self) -> dict[str, str]:
        """Return a mapping of loaded plugin names to their entry point names."""
        return dict(self._loaded)

    @property
    def loaded_instances(self) -> list[Any]:
        """Return plugin instances in loading order."""
        return list(self._loaded_instances)

    def load_all(
        self,
        app: Any,
        event_bus: EventBus | None = None,
        perf_timeline: Any | None = None,
        disabled: set[str] | None = None,
        explicit: list[Any] | None = None,
        *,
        directories: Sequence[str] | None = None,
        domain_providers: Sequence[EntryPoint] = (),
    ) -> None:
        """Load all discovered plugins with dependency ordering and config resolution.

        The loading process follows these phases:

        Phase 1a: Discover entry points and load plugin objects, validating
                  metadata for each. Invalid plugins are skipped with warnings.

        Phase 1b: Discover file-based plugins from local plugin directories.

        Phase 1c: Add `explicit` plugins handed in by the caller.

        Merge: Entry-point plugins take precedence over file plugins; an
        explicit plugin takes precedence over both, because the caller
        constructed that object and passed it in by hand — discovery finding
        something of the same name is the weaker claim.

        Phase 2: Topological sort by `depends_on` attributes using Kahn's algorithm.

        Phase 3: Invoke `__call__(app)` in sorted order. For plugins declaring
                 `config_model` and `config_section`, resolve the config through
                 the Resolution_Chain, register it in the PluginConfigRegistry,
                 and invoke `on_config_resolved(config)` if implemented.

        Args:
            app: The application instance passed to each plugin's
                 registration callable.
            event_bus: Optional EventBus for emitting plugin lifecycle events.
            perf_timeline: Optional PerfTimeline for timing marks.
            disabled: Optional set of lowercased plugin names to skip during
                discovery. Matching is case-insensitive against entry-point names.
            explicit: Optional list of pre-instantiated plugin objects
                (``PluginSources.explicit_plugins``). Passed through the same
                metadata validation, `disabled` filter, topological sort and
                config resolution as a discovered plugin — the only difference
                is that it skips discovery.
            domain_providers: Entry points of the providers the domain registry
                selected (``DomainRegistry.active_entry_points()``). They join
                Phase 1a after this loader's own group and are loaded exactly
                like its entry points; a provider is also skipped when its
                plugin ``name`` is in ``disabled``.

        Raises:
            CircularDependencyError: If a circular dependency is detected.
            MissingDependencyError: If a declared dependency is not available.
            ValueError: If two plugins declare the same config_section.
        """
        # --- Discovery phase instrumentation ---
        if event_bus:
            with contextlib.suppress(Exception):
                event_bus.emit(
                    "plugin.discovery.start",
                    resource=self._group,
                    group=self._group,
                )

        if perf_timeline:
            perf_timeline.mark("boot.plugins.discovery.start")
        discovery_start = time.perf_counter()

        discovered = entry_points(group=self._group)
        domain_ep_ids = {id(ep) for ep in domain_providers}

        # --- Phase 1a: Load all plugin objects from entry points ---
        loaded_objects: list[Any] = []
        plugin_entry_point_names: dict[str, str] = {}  # plugin name -> ep name

        for ep in (*discovered, *domain_providers):
            # A retired distribution is never imported (RETIRED_DISTRIBUTIONS).
            retired = _retired_message(ep)
            if retired is not None:
                if retired not in self._retired_logged:
                    self._retired_logged.add(retired)
                    logger.warning(retired)
                continue

            # Skip disabled plugins before importing them
            if disabled and ep.name.lower() in disabled:
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.skip.{ep.name}")
                continue

            if event_bus:
                with contextlib.suppress(Exception):
                    event_bus.emit(
                        "plugin.load.start",
                        resource=ep.name,
                        plugin_name=ep.name,
                        entry_point=ep.name,
                    )

            if perf_timeline:
                perf_timeline.mark(f"boot.plugins.load.{ep.name}.start")
            load_start = time.perf_counter()

            try:
                plugin = ep.load()
                # If entry point resolves to a class, instantiate it.
                # Plugin classes define metadata as class attributes and
                # implement __call__(self, app) for registration.
                if isinstance(plugin, type):
                    plugin = plugin()
            except (ImportError, ModuleNotFoundError) as e:
                load_duration_ms = (time.perf_counter() - load_start) * 1000
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.load.{ep.name}.end")
                if event_bus:
                    with contextlib.suppress(Exception):
                        event_bus.emit(
                            "plugin.load.end",
                            resource=ep.name,
                            plugin_name=ep.name,
                            duration_ms=load_duration_ms,
                        )
                logger.warning(
                    f"Plugin '{ep.name}' could not be loaded due to a "
                    f"missing dependency: {e.name if e.name else e}. "
                    f"Install the plugin's dependencies to enable it."
                )
                continue
            except Exception as e:
                load_duration_ms = (time.perf_counter() - load_start) * 1000
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.load.{ep.name}.end")
                if event_bus:
                    with contextlib.suppress(Exception):
                        event_bus.emit(
                            "plugin.load.end",
                            resource=ep.name,
                            plugin_name=ep.name,
                            duration_ms=load_duration_ms,
                        )
                logger.warning(f"Plugin '{ep.name}' failed to load: {e}")
                continue

            # Validate metadata
            validation_errors = _validate_metadata(plugin, ep.name)
            if validation_errors:
                load_duration_ms = (time.perf_counter() - load_start) * 1000
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.load.{ep.name}.end")
                if event_bus:
                    with contextlib.suppress(Exception):
                        event_bus.emit(
                            "plugin.load.end",
                            resource=ep.name,
                            plugin_name=ep.name,
                            duration_ms=load_duration_ms,
                        )
                logger.warning(
                    f"Plugin entry point '{ep.name}' does not satisfy "
                    f"metadata protocol: {'; '.join(validation_errors)}"
                )
                continue

            plugin_name: str = plugin.name

            # A domain provider's entry point is named after the provider
            # ("pydantic"), not the plugin ("ai-pydantic"), so `disabled` is
            # checked against the plugin name too once it is known.
            if disabled and id(ep) in domain_ep_ids and plugin_name.lower() in disabled:
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.load.{ep.name}.end")
                    perf_timeline.mark(f"boot.plugins.skip.{plugin_name}")
                if event_bus:
                    with contextlib.suppress(Exception):
                        event_bus.emit(
                            "plugin.load.end",
                            resource=plugin_name,
                            plugin_name=plugin_name,
                            duration_ms=(time.perf_counter() - load_start) * 1000,
                        )
                continue

            # Check for duplicate names
            if plugin_name in plugin_entry_point_names:
                load_duration_ms = (time.perf_counter() - load_start) * 1000
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.load.{ep.name}.end")
                if event_bus:
                    with contextlib.suppress(Exception):
                        event_bus.emit(
                            "plugin.load.end",
                            resource=plugin_name,
                            plugin_name=plugin_name,
                            duration_ms=load_duration_ms,
                        )
                logger.warning(
                    f"Duplicate plugin name '{plugin_name}' from entry "
                    f"point '{ep.name}' (already loaded from "
                    f"'{plugin_entry_point_names[plugin_name]}'). Skipping."
                )
                continue

            load_duration_ms = (time.perf_counter() - load_start) * 1000
            if perf_timeline:
                perf_timeline.mark(f"boot.plugins.load.{ep.name}.end")
            if event_bus:
                with contextlib.suppress(Exception):
                    event_bus.emit(
                        "plugin.load.end",
                        resource=plugin_name,
                        plugin_name=plugin_name,
                        version=plugin.version,
                        duration_ms=load_duration_ms,
                    )

            # Warn on slow plugin imports (>50ms is a code smell)
            plugin_load_budget_ms = 50.0
            if load_duration_ms > plugin_load_budget_ms:
                logger.warning(
                    f"Plugin '{plugin_name}' took {load_duration_ms:.0f}ms to load "
                    f"(budget: {plugin_load_budget_ms:.0f}ms). "
                    f"Consider deferring heavy imports to __call__() or first use."
                )

            loaded_objects.append(plugin)
            plugin_entry_point_names[plugin_name] = ep.name

        discovery_duration_ms = (time.perf_counter() - discovery_start) * 1000
        if perf_timeline:
            perf_timeline.mark("boot.plugins.discovery.end")
        if event_bus:
            with contextlib.suppress(Exception):
                event_bus.emit(
                    "plugin.discovery.end",
                    resource=self._group,
                    group=self._group,
                    count=len(loaded_objects),
                    duration_ms=discovery_duration_ms,
                )

        # --- Phase 1b: File-based discovery ---
        file_plugins = self._file_source.discover(directories or ())

        # Merge: entry-point plugins take precedence on name collision
        loaded_names = {p.name for p in loaded_objects}
        for fp in file_plugins:
            if fp.name in loaded_names:
                logger.warning(
                    f"File plugin '{fp.name}' collides with entry-point "
                    f"plugin. Skipping."
                )
                continue
            # Skip disabled file-based plugins
            if disabled and fp.name.lower() in disabled:
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.skip.{fp.name}")
                continue
            loaded_objects.append(fp)
            plugin_entry_point_names[fp.name] = f"file:{fp.name}"

        # --- Phase 1c: Explicit plugins handed in by the caller ---
        for plugin in explicit or []:
            errors = _validate_metadata(plugin, repr(plugin))
            if errors:
                logger.warning(
                    f"Explicit plugin {plugin!r} does not satisfy the metadata "
                    f"protocol and was not loaded: {'; '.join(errors)}"
                )
                continue

            name: str = plugin.name
            if disabled and name.lower() in disabled:
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.skip.{name}")
                continue

            # An explicit object outranks anything discovery found under the
            # same name: replace in place so `depends_on` ordering still sees
            # exactly one plugin per name.
            existing = next(
                (i for i, p in enumerate(loaded_objects) if p.name == name), None
            )
            if existing is not None:
                logger.debug(
                    f"Explicit plugin '{name}' overrides the discovered plugin "
                    f"of the same name."
                )
                loaded_objects[existing] = plugin
            else:
                loaded_objects.append(plugin)
            plugin_entry_point_names[name] = f"explicit:{name}"

        if not loaded_objects:
            return

        # --- Phase 2: Topological sort by depends_on ---
        if perf_timeline:
            perf_timeline.mark("boot.plugins.sort.start")
        sorted_plugins = topological_sort(loaded_objects)
        if perf_timeline:
            perf_timeline.mark("boot.plugins.sort.end")

        # --- Phase 3: Invoke __call__ and resolve configs in order ---
        plugin_config_registry = self._get_config_registry(app)

        for plugin in sorted_plugins:
            plugin_name = plugin.name
            ep_name = plugin_entry_point_names[plugin_name]

            if plugin_name in self._loaded:
                continue  # Duplicate check

            # --- Plugin registration instrumentation ---
            if event_bus:
                with contextlib.suppress(Exception):
                    event_bus.emit(
                        "plugin.registration.start",
                        resource=plugin_name,
                        plugin_name=plugin_name,
                    )

            if perf_timeline:
                perf_timeline.mark(f"boot.plugins.register.{plugin_name}.start")
            registration_start = time.perf_counter()

            # Invoke the registration callable. Named while it registers, so
            # a storage claim it makes is refused under the plugin's name.
            app._registering_plugin = plugin_name
            try:
                plugin(app)
            except SubstrateInstallError:
                # Storage has no safe default: a claim that fails here must
                # abort boot, not leave it running on the filesystem.
                raise
            except Exception as e:
                registration_duration_ms = (
                    time.perf_counter() - registration_start
                ) * 1000
                if perf_timeline:
                    perf_timeline.mark(f"boot.plugins.register.{plugin_name}.end")
                if event_bus:
                    with contextlib.suppress(Exception):
                        event_bus.emit(
                            "plugin.registration.end",
                            resource=plugin_name,
                            plugin_name=plugin_name,
                            duration_ms=registration_duration_ms,
                        )
                logger.warning(
                    f"Plugin '{plugin_name}' (entry point '{ep_name}') "
                    f"raised an error during registration: {e}"
                )
                continue
            finally:
                app._registering_plugin = None

            registration_duration_ms = (time.perf_counter() - registration_start) * 1000
            if perf_timeline:
                perf_timeline.mark(f"boot.plugins.register.{plugin_name}.end")
            if event_bus:
                with contextlib.suppress(Exception):
                    event_bus.emit(
                        "plugin.registration.end",
                        resource=plugin_name,
                        plugin_name=plugin_name,
                        duration_ms=registration_duration_ms,
                    )

            self._loaded[plugin_name] = ep_name
            self._loaded_instances.append(plugin)
            logger.debug(
                f"Successfully loaded plugin '{plugin_name}' (version {plugin.version})"
            )

            # Index plugin by name for get_plugin() lookups
            if hasattr(app, "_plugin_name_index"):
                app._plugin_name_index[plugin_name] = plugin

            # Config resolution (if plugin declares config requirements)
            if _has_config_declaration(plugin):
                self._resolve_and_register_config(plugin, app, plugin_config_registry)

    def _get_config_registry(self, app: Any) -> PluginConfigRegistry:
        """Get the PluginConfigRegistry from the app, or create a fallback.

        Args:
            app: The application instance.

        Returns:
            The PluginConfigRegistry instance.
        """
        if hasattr(app, "plugin_config_registry"):
            registry: PluginConfigRegistry = app.plugin_config_registry
            return registry
        # Fallback: create and attach a registry if the app doesn't have one yet
        registry = PluginConfigRegistry()
        app.plugin_config_registry = registry
        return registry

    def _resolve_and_register_config(
        self,
        plugin: Any,
        app: Any,
        registry: PluginConfigRegistry,
    ) -> None:
        """Resolve plugin config and register it, then notify the plugin.

        Args:
            plugin: Plugin with config_model and config_section attributes.
            app: The application instance with resolve_model method.
            registry: The PluginConfigRegistry to store resolved configs.

        Raises:
            ValueError: If config_section conflicts with another plugin.
        """
        section: str = plugin.config_section
        plugin_name: str = plugin.name

        # Check for config_section conflicts
        if registry.has(section):
            raise ValueError(
                f"Plugin config section '{section}' is already registered "
                f"by another plugin. Conflicting plugin: '{plugin_name}'"
            )

        # Resolve config through the Resolution_Chain
        config_instance = _resolve_plugin_config(plugin, app)

        # Register in the config registry
        registry.register(section, config_instance, plugin_name)

        logger.debug(
            f"Resolved config for plugin '{plugin_name}' (section '{section}')"
        )

        # Post-resolution callback
        if isinstance(plugin, PluginWithConfigResolved):
            plugin.on_config_resolved(config_instance)
            logger.debug(f"Invoked on_config_resolved for plugin '{plugin_name}'")
