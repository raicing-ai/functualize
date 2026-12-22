"""functualize-ai-pydantic — PydanticAI-backed AI implementation plugin.

Provides a full-featured AI implementation backed by PydanticAI and LiteLLM,
supporting tool calling, streaming, structured output, and multi-model access.

Registered via entry point `functualize.ai_providers` with name "pydantic".

**Exports resolve on first access** (PEP 562). Boot loads this package for every
project that has it installed, through the entry point above, whether or not a
job uses AI. Importing the provider, the capability or the translator builds
pydantic models, and building the first one makes pydantic load its installed
plugins (`logfire`, among others): hundreds of milliseconds on every `func` run.
Only the plugin class is imported eagerly, and it defers the rest to first use.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from functualize_ai_pydantic._plugin import PydanticAIPlugin

if TYPE_CHECKING:
    from functualize_ai_pydantic._provider import PydanticAIProvider
    from functualize_ai_pydantic._pydantic_ai import PydanticAI
    from functualize_ai_pydantic._tool_translator import ToolScopeTranslator

__all__ = [
    "PydanticAI",
    "PydanticAIPlugin",
    "PydanticAIProvider",
    "ToolScopeTranslator",
]

_LAZY = {
    "PydanticAI": "functualize_ai_pydantic._pydantic_ai",
    "PydanticAIProvider": "functualize_ai_pydantic._provider",
    "ToolScopeTranslator": "functualize_ai_pydantic._tool_translator",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
