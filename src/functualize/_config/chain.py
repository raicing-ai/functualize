"""ResolutionChain orchestrator for the pluggable configuration system.

Consults an ordered list of Sources to resolve configuration values with
defined precedence. The first source providing a non-None value wins.
Records provenance metadata (source_type, source_id, key) for each
resolved value and supports introspection of alternatives from
lower-priority sources.

Only imports from `_types/`, `_events/`, and Python stdlib.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from functualize._config.errors import MissingKeyError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from functualize._events import EventBus
    from functualize._types import Source


@dataclass(frozen=True)
class ResolvedValue:
    """A resolved configuration value with provenance metadata.

    Attributes:
        value: The resolved configuration value.
        source_type: Type of source that provided the value
            (e.g., 'cli', 'env', 'remote', 'file', 'default').
        source_id: Identifier of the source (e.g., file path,
            'environ', provider name).
        key: The configuration key that was resolved.
        alternatives: Values from lower-priority sources that also
            provide this key. Each entry is (source_type, source_id, value).
    """

    value: Any
    source_type: str
    source_id: str
    key: str
    alternatives: list[tuple[str, str, Any]] = field(default_factory=list)


def _serves_only_secrets(source: Any) -> bool:
    """Whether a source declares that it may fill only secret fields.

    An optional attribute rather than a ``Source`` protocol member: ordinary
    sources, including third-party ones, have nothing to say about it.
    """
    return getattr(source, "secrets_only", False) is True


class ResolutionChain:
    """Orchestrates value resolution across ordered sources.

    Sources are consulted in precedence order (index 0 = highest priority).
    The first source that provides a non-None value wins. All consulted
    sources are recorded for introspection.

    Example:
        chain = ResolutionChain([cli_source, env_source, file_source])
        resolved = chain.resolve("port", section="database")
        print(resolved.value, resolved.source_type)
    """

    def __init__(
        self,
        sources: list[Source],
        event_bus: EventBus | None = None,
    ) -> None:
        """Initialize with an ordered list of sources.

        Args:
            sources: List of Source implementations in precedence order.
                Index 0 is the highest-priority source.
            event_bus: Optional EventBus for emitting resolution events.
        """
        self._sources = sources
        self._event_bus = event_bus

    @property
    def sources(self) -> list[Source]:
        """Return the ordered list of sources."""
        return list(self._sources)

    def _emit(self, event_name: str, **payload: Any) -> None:
        """Emit a structured event if an event bus is configured."""
        if self._event_bus is not None:
            resource = payload.pop("resource", "")
            self._event_bus.emit(event_name, resource=resource, **payload)

    def resolve(
        self,
        key: str,
        section: str | None = None,
        *,
        scope: Literal["group", "job"] = "job",
        secret: bool | None = None,
    ) -> ResolvedValue:
        """Resolve a key by consulting sources in precedence order.

        The first source providing a non-None value wins. Alternatives
        from lower-priority sources are collected after the winning source
        is found.

        Args:
            key: The configuration key to resolve.
            section: Optional section/namespace for the key.
            scope: Whether ``section`` names a group or a job. The chain is
                provider-neutral: it forwards the scope to every source, and
                each source decides whether its lookup spelling depends on it.
            secret: Whether the field being filled is declared secret, or None
                when the caller has no declaration. The vault is consulted
                only for True, so a stored secret never reaches a value that
                would be printed. The default is the safe side.

        Returns:
            ResolvedValue with the winning value and provenance metadata.

        Raises:
            MissingKeyError: If no source provides a value for the key.
        """
        return self._walk(key, section, scope, secret)

    def _walk(
        self,
        key: str,
        section: str | None,
        scope: Literal["group", "job"],
        secret: bool | None,
    ) -> ResolvedValue:
        """Consult every source in order and record provenance.

        Shared by :meth:`resolve` and :meth:`introspect`, whose bodies were
        identical. One body means the fall-through notification below cannot
        exist on one path and be missing from the other.
        """
        winner_value: Any = None
        winner_source_type: str | None = None
        winner_source_id: str | None = None
        alternatives: list[tuple[str, str, Any]] = []
        silent: list[Any] = []
        found = False

        for source in self._sources:
            if not secret and _serves_only_secrets(source):
                # Worth saying only if this source would have won.
                if not found:
                    self._notify_withheld(source, key, section, scope, secret)
                continue
            value = source.get(key, section, scope=scope)
            if value is None:
                silent.append(source)
                continue
            if not found:
                winner_value = value
                winner_source_type = source.source_type
                winner_source_id = source.source_id
                found = True
            else:
                alternatives.append((source.source_type, source.source_id, value))

        if not found:
            consulted = [source.source_id for source in self._sources]
            raise MissingKeyError(key=key, consulted_sources=consulted)

        assert winner_source_type is not None
        assert winner_source_id is not None

        resolved = ResolvedValue(
            value=winner_value,
            source_type=winner_source_type,
            source_id=winner_source_id,
            key=key,
            alternatives=alternatives,
        )
        self._notify_fallthrough(silent, resolved, section, scope)
        return resolved

    @staticmethod
    def _notify_withheld(
        source: Any,
        key: str,
        section: str | None,
        scope: Literal["group", "job"],
        secret: bool | None,
    ) -> None:
        """Tell a secrets-only source it was passed over for a plain value.

        Opt-in and duck-typed like :meth:`_notify_fallthrough`: the source
        decides whether it held anything worth a warning.
        """
        notify = getattr(source, "note_withheld", None)
        if notify is not None:
            notify(key, section, scope=scope, declared=secret is not None)

    @staticmethod
    def _notify_fallthrough(
        silent: list[Any],
        resolved: ResolvedValue,
        section: str | None,
        scope: Literal["group", "job"] = "job",
    ) -> None:
        """Tell a source that answered nothing which source answered instead.

        Opt-in and duck-typed: a source participates by defining
        ``note_fallthrough(resolved, section, *, scope)``. Only ``VaultSource``
        does, because only it has cause to speak — a key it does not hold may
        be a secret that was *meant* to arrive from a remote store and did not
        (ADR-016). The chain stays generic and still knows nothing about
        vaults.

        Nothing is notified when no source answered at all: the caller
        already receives a :class:`MissingKeyError`, which is louder than any
        warning this could emit.
        """
        for source in silent:
            notify = getattr(source, "note_fallthrough", None)
            if notify is not None:
                notify(resolved, section, scope=scope)

    def resolve_section(
        self,
        section: str,
        *,
        scope: Literal["group", "job"] = "job",
        fields: Mapping[str, bool] | None = None,
    ) -> dict[str, ResolvedValue]:
        """Resolve all keys in a section by querying each source.

        Gathers all keys that any source has for the given section,
        then resolves each key through the full resolution chain.

        Args:
            section: The section/namespace to resolve.
            scope: Whether ``section`` names a group or a job.
            fields: The fields the caller declares, each with whether it is
                secret. A name missing here counts as plain, so the vault
                neither fills it nor adds it to the result.

        Returns:
            Dict mapping key names to their ResolvedValue instances.
        """
        declared = fields or {}
        all_keys: set[str] = set()
        for source in self._sources:
            keys = source.keys(section, scope=scope)
            if _serves_only_secrets(source):
                keys = keys & declared.keys()
            all_keys.update(keys)

        self._emit(
            "config.resolution.start",
            resource=section,
            section=section,
            field_count=len(all_keys),
        )
        start = time.perf_counter()

        results: dict[str, ResolvedValue] = {}
        for key in sorted(all_keys):
            with contextlib.suppress(MissingKeyError):
                results[key] = self.resolve(
                    key, section, scope=scope, secret=declared.get(key)
                )

        duration_ms = (time.perf_counter() - start) * 1000
        self._emit(
            "config.resolution.end",
            resource=section,
            section=section,
            duration_ms=duration_ms,
            sources_consulted=len(self._sources),
        )

        return results

    def introspect(
        self,
        key: str,
        section: str | None = None,
        *,
        scope: Literal["group", "job"] = "job",
        secret: bool | None = None,
    ) -> ResolvedValue:
        """Resolve a key and always gather all alternatives.

        Same as resolve but explicitly gathers values from all sources,
        including those after the winning source.

        Args:
            key: The configuration key to inspect.
            section: Optional section/namespace for the key.
            scope: Whether ``section`` names a group or a job.
            secret: Whether the field is declared secret; see :meth:`resolve`.

        Returns:
            ResolvedValue with the winning value and all alternatives
            from lower-priority sources.

        Raises:
            MissingKeyError: If no source provides a value for the key.
        """
        return self._walk(key, section, scope, secret)
