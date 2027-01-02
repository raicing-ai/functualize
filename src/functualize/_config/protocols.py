"""Protocol definitions for the pluggable configuration system.

Defines the abstract interfaces that all format providers, remote providers,
and configuration sources must implement. All protocols are runtime-checkable
to support isinstance() verification during provider registration.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class FormatProvider(Protocol):
    """Protocol for configuration file format plugins.

    Implementations parse configuration files into normalized dictionaries
    and serialize dictionaries back to formatted strings. Each provider
    declares which file extensions it handles.

    Examples of format providers: TOML, YAML, INI, JSON.
    """

    def extensions(self) -> list[str]:
        """Return file extensions this provider handles (e.g., ['.toml']).

        Each extension MUST include the leading dot.
        """
        ...

    def parse(self, path: str) -> dict[str, Any]:
        """Parse a configuration file and return a normalized dictionary.

        Args:
            path: Absolute path to the configuration file.

        Returns:
            Normalized dict where values are primitives (str, int, float,
            bool, None), lists, or nested dicts of the same.

        Raises:
            FormatParseError: If the file is malformed or unreadable.
        """
        ...

    def serialize(self, data: dict[str, Any]) -> str:
        """Serialize a configuration dictionary to the provider's format.

        Args:
            data: Configuration dictionary to serialize.

        Returns:
            Formatted string representation using the format's conventional
            indentation and key ordering.
        """
        ...


@runtime_checkable
class RemoteProvider(Protocol):
    """Protocol for remote secret/configuration providers.

    Implementations fetch configuration values from external systems such as
    AWS Secrets Manager or Bitwarden. Only ``func builtin vault sync`` calls a
    provider; a job run reads the local vault and never the network (ADR-016).

    Where a provider's credentials come from is the provider's business: the
    environment, a per-value override inside the reference (``?profile=…``), or
    a local CLI session. Whatever the source, a provider never writes a
    credential to disk or into the vault, and never puts one in an exception
    message.
    """

    def identifier(self) -> str:
        """Return the provider identifier used in 'provider://reference' syntax.

        E.g., 'vault', 'aws-sm', 'infisical'.
        """
        ...

    def is_ready(self) -> bool:
        """Whether this provider can attempt a fetch at all.

        Asked before every fetch, so answer cheaply and without a network call.
        Return ``False`` only when no fetch could succeed, such as a required
        token being absent. When readiness depends on the reference (a
        per-value profile, a CLI session that may be locked), return ``True``
        and let :meth:`fetch` raise a specifically named exception: ``vault
        sync`` reports a failure by its exception class name only, so a
        ``False`` here would hide which problem it was behind one generic "not
        ready" reason.
        """
        ...

    def fetch(self, reference: str) -> str:
        """Fetch a value from the remote system.

        Args:
            reference: The key/path in the remote system
                (the part after 'provider://' in annotations).

        Returns:
            The resolved value as a string.

        Raises:
            RemoteKeyNotFoundError: If the key does not exist.
            RemoteConnectionError: If network/auth fails.
            RemoteTimeoutError: If fetch exceeds 30 seconds.

            A provider may raise its own, more specifically named exceptions
            instead. ``vault sync`` shows only the class name, never the
            message, so the name is what tells the user what went wrong.
        """
        ...


VAULT_WRITE_OUTCOMES: frozenset[str] = frozenset(
    {"refused", "conflict", "missing", "invalid_destination"}
)


def classify_write_exception(exc: BaseException) -> str:
    """Classify a provider write exception using its structural outcome marker.

    Reads ``vault_write_outcome`` from the exception instance or its class.
    Returns one of ``"refused"``, ``"conflict"``, ``"missing"``,
    ``"invalid_destination"``, or ``"failed"``. Never inspects ``str(exc)``.
    """
    outcome = getattr(exc, "vault_write_outcome", None)
    if isinstance(outcome, str) and outcome in VAULT_WRITE_OUTCOMES:
        return outcome
    return "failed"


@runtime_checkable
class WritableProvider(Protocol):
    """Optional write extension for remote secret providers.

    Checked structurally by core (``isinstance(provider, WritableProvider)``);
    read-only :class:`RemoteProvider` implementations remain valid unchanged.
    Destination placement lives inside ``reference`` in the provider's own
    grammar — core passes no container parameter.
    """

    def current(self, reference: str) -> str | None:
        """Return the current remote value, or None when absent."""
        ...

    def store(self, reference: str, value: str) -> None:
        """Update only the addressed field of an existing remote item."""
        ...

    def create(self, reference: str, value: str) -> str:
        """Create the item named by reference and return its canonical ID-based reference."""
        ...


@runtime_checkable
class ResolvedWriteProvider(WritableProvider, Protocol):
    """Optional batch operations for providers whose references can alias."""

    def current_destination(self, reference: str) -> tuple[str, str | None]:
        """Return a pinned destination reference and its current value.

        Equivalent addresses must return the same reference for the same
        field, regardless of the scope in the declared reference.
        """
        ...

    def commit_destination(
        self, reference: str, resolved_reference: str, value: str, *, write: bool
    ) -> None:
        """Check the pinned destination against the declaration's scope.

        Edit its field when `write` is true. Otherwise confirm the value is
        already there. Raise on failure so the caller can refuse local adoption.
        """
        ...


@runtime_checkable
class CreateDestinationProvider(WritableProvider, Protocol):
    """Optional creation extension that distinguishes new writes from equal-value reuse."""

    def create_destination(self, reference: str, value: str) -> tuple[str, bool]:
        """Create or match the addressed item and report whether a remote write occurred.

        Returns ``(canonical_reference, wrote)`` where ``wrote`` is ``True``
        when a remote item was created or edited and ``False`` when the
        existing item in scope already held ``value`` with zero remote writes.
        """
        ...


@runtime_checkable
class Source(Protocol):
    """Protocol for configuration value sources in the Resolution_Chain.

    Each source represents one origin of configuration values (CLI args,
    environment variables, remote providers, file-based config, defaults).
    Sources are consulted in precedence order during resolution.
    """

    @property
    def source_type(self) -> str:
        """Source type identifier (e.g., 'cli', 'env', 'remote', 'file', 'default')."""
        ...

    @property
    def source_id(self) -> str:
        """Source identifier (e.g., file path, provider name, 'environ')."""
        ...

    def get(self, key: str, section: str | None = None) -> Any | None:
        """Retrieve a value for the given key.

        Args:
            key: The configuration key name.
            section: Optional section/namespace.

        Returns:
            The value if found, None if not present in this source.
        """
        ...

    def has(self, key: str, section: str | None = None) -> bool:
        """Check if this source can provide a value for the key."""
        ...

    def keys(self, section: str) -> set[str]:
        """Return all keys available for the given section.

        Args:
            section: The section/namespace to query.

        Returns:
            Set of key names this source can provide for the section.
        """
        ...
