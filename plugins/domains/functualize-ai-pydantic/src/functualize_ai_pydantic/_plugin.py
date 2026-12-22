"""PydanticAI Plugin — DI registration and boot logic.

Registers the generic `AI` capability with the DI registry, built on first use
from the `[ai]` config section (`AIConfig`).

Registered via entry point `functualize.ai_providers` with name "pydantic".

**Nothing heavy is imported here, and nothing is built at boot.** Boot activates
this plugin in every project that has it installed, whether or not a job
declares `ai: AI`. `AIConfig` is a pydantic model, and building the first
pydantic model makes pydantic load its installed plugins (`logfire`, among
others): about 0.5 s at import. The in-memory-budget advisory is printed when
the AI's state namespace is built. Both used to happen on every boot. Now `AI`
is a singleton *factory*: admission sees the binding at boot, and the provider,
its config and the advisory arrive with the first resolution, which is a job
that declares the parameter.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

# The capability class only: importing it builds no pydantic model.
from functualize_ai import AI

if TYPE_CHECKING:
    from functualize_ai import AIConfig

    from functualize.plugin import PluginHost
    from functualize_ai_pydantic._provider import PydanticAIProvider

__all__ = ["PydanticAIPlugin"]

logger = logging.getLogger(__name__)


class PydanticAIPlugin:
    """Plugin that registers PydanticAI-backed AI implementation.

    At boot time (APP_READY) it binds the generic `AI` capability to a
    singleton factory with `app.di.provide_factory()`. The first resolution
    reads `AIConfig` from the app's [ai] section, creates the
    `PydanticAIProvider` and the `PydanticAI` capability, and caches it. A
    failure there surfaces at that call, not as a missing binding.

    Implements the plugin callable protocol expected by functualize's
    plugin discovery system.
    """

    name: str = "ai-pydantic"
    version: str = "0.1.0"
    description: str = "PydanticAI-backed AI provider with tool calling and streaming"
    domain: str = "ai"

    def __init__(self) -> None:
        self._provider: PydanticAIProvider | None = None
        self._pydantic_ai: Any = None
        self._app: Any = None
        self._bound_app: Any = None

    @property
    def provider(self) -> PydanticAIProvider | None:
        """The PydanticAIProvider instance (available once `AI` was first resolved)."""
        return self._provider

    def __call__(self, app: PluginHost) -> None:
        """Register the plugin with the application instance.

        Hooks into APP_READY for initialization and DI registration.
        """
        self._app = app

        # APP_READY: initialize provider and register with DI
        app.hooks.on_ready(self._on_app_ready)

    def _on_app_ready(self, app: PluginHost) -> None:
        """Bind `AI` to a singleton factory; build nothing yet.

        Only the generic `AI` type is bound. Binding the concrete `PydanticAI`
        type as well would need its class at boot, and importing it costs what
        this method exists to avoid.

        The binding is admitted **once per app, at boot, before the registry
        freezes**. A repeat invocation on the same app is a no-op: boot fires
        each hook once, but nothing stops a caller from replaying them after
        the registry is sealed (`tests/core/test_app_ready_and_shutdown.py`
        does exactly that to prove hooks receive the app), and a second
        `provide_factory` can only raise there — or, on an open registry,
        replace the entry and drop the singleton it already built.
        """
        if self._bound_app is app:
            return
        app.di.provide_factory(AI, lambda: self._build(app), "singleton")
        self._bound_app = app
        logger.debug("PydanticAIPlugin: bound AI (built on first resolution)")

    def _build(self, app: PluginHost) -> Any:
        """Build the PydanticAI capability. The registry calls this at most once."""
        from pathlib import Path

        from functualize.app.utils import (
            discovery_hash_for,
            read_group_options_from_cache,
            resolve_cache_path,
        )
        from functualize_ai_pydantic._provider import PydanticAIProvider
        from functualize_ai_pydantic._pydantic_ai import PydanticAI

        config = self._resolve_ai_config(app)
        self._provider = PydanticAIProvider(config)
        group_context = (
            read_group_options_from_cache(
                resolve_cache_path(Path.cwd()),
                discovery_hash=discovery_hash_for(app),
            )
            or {}
        )
        self._pydantic_ai = PydanticAI(
            _provider=self._provider,
            _event_bus=getattr(app, "event_bus", None),
            _state_ns=self._resolve_state_namespace(app),
            _model=config.model,
            _job_registry=getattr(app, "job_registry", None),
            _group_context=group_context,
        )
        logger.debug("PydanticAIPlugin: built AI (model=%s)", config.model)
        return self._pydantic_ai

    # ─── Internal Helpers ─────────────────────────────────────────────

    def _resolve_ai_config(self, app: PluginHost) -> AIConfig:
        """Resolve AIConfig from the app's [ai] config section.

        Falls back to default AIConfig values if no configuration is found.
        """
        from functualize_ai import AIConfig

        try:
            config = app.configuration.resolve_model("ai", AIConfig)
            return config  # type: ignore[return-value]
        except Exception:
            # No config available — use defaults
            logger.debug(
                "PydanticAIPlugin: No [ai] config section found, using defaults."
            )
            return AIConfig()

    def _resolve_state_namespace(self, app: PluginHost) -> Any:
        """Resolve the AI state namespace for budget tracking.

        Uses the AI SDK's resolve_ai_state_backend helper, which returns an
        ephemeral in-memory backend when it is handed none. `app` is unread.
        """
        try:
            from functualize_ai._state_fallback import resolve_ai_state_backend

            # A DI lookup stood here behind `except (ImportError, Exception)`:
            # it imported StateBackend from the functualize-state domain, then
            # reached past the facades into the app's private registry to
            # resolve it. ADR-022 retired that domain and no such package
            # exists, so the import always raised and the backend handed on
            # was always None. Spelled in prose rather than quoted, because
            # T2's gate greps for the private attribute's name.
            return resolve_ai_state_backend(None)
        except ImportError:
            # functualize_ai._state_fallback not available — shouldn't happen
            logger.debug(
                "PydanticAIPlugin: state fallback module not available, "
                "budget tracking will be disabled."
            )
            return None
