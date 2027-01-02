"""The job-facing group vault read, composed over the existing vault source.

``Vault.read(group, field)`` is a port defined in ``_types``; the engine injects
it and the config layer owns the source that answers it. Those two are peer
layers and may not import each other, so the adapter lives here, in the
composition root, and the engine is handed a :class:`LocalVaultReaderFactory`
at its one construction site (``boot.build_engine``).

**One lookup, not two.** The read is a single
``VaultSource.get(field, group, scope="group")`` call. That method already walks
``VaultIdentity.lookup_candidates`` -- active environment exact group through
nearest ancestors, then the shared slot in the same order -- and already treats
the first *stored* candidate as authoritative even when it cannot be opened
(ADR-023 §1). Re-walking the candidates here would be a second copy of that
policy, free to drift from the one config resolution uses.

**Never the chain's** ``resolve``. The chain would continue to the environment,
the config files and the defaults on a miss, which is right for config and is
exactly the substitution an explicit secret read must not make. Only the vault
source is asked; ``None`` from it becomes :class:`VaultEntryMissingError`.

**Which source.** The app's current resolution chain, read per invocation, so a
``refresh()`` that rebuilt the chain is observed. A chain without a vault
source -- an explicit chain from ``twelve_factor()``/``env_only()`` or a static
app's own chain -- gets the same source boot would have built, from
``build_vault_source``; with no vault file that is ``None``, which is a miss.

Imports of ``_config.vault*`` stay inside the read: ``_config.vault`` imports
``cryptography`` at module level, and this module is imported on every boot to
build the factory. A run that never reads the vault never pays for it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from functualize._primitives.vault_identity import VaultIdentity
from functualize._types.redaction import Secret

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize._config.vault_source import VaultSource
    from functualize._types.protocols import Vault, VaultPushResult

__all__ = ["LocalVaultReaderFactory"]


class LocalVaultReaderFactory:
    """Opens a :class:`~functualize._types.protocols.Vault` over one app.

    Holds the app, never a source: the source is looked up when a job reads,
    so a chain rebuilt after boot is the one consulted.
    """

    def __init__(
        self,
        app: Any,
        *,
        publisher: Callable[..., VaultPushResult] | None = None,
    ) -> None:
        self._app = app
        self._publisher = publisher

    def open(self) -> Vault:
        """A reader for one invocation."""
        return _LocalVaultReader(self._app, publisher=self._publisher)


class _LocalVaultReader:
    """One invocation's ``Vault``. Resolves its source on first read."""

    def __init__(
        self,
        app: Any,
        *,
        publisher: Callable[..., VaultPushResult] | None = None,
    ) -> None:
        self._app = app
        self._publisher = publisher
        self._source: VaultSource | None = None
        self._resolved = False

    def read(self, group: str, field: str) -> Secret:
        """Return the first stored group candidate's value, wrapped.

        Raises:
            VaultEntryMissingError: No candidate is stored, or there is no
                vault file.
            VaultEntryUnreadableError: The first stored candidate cannot be
                opened with the available key. Propagated from the source.
            VaultDecryptionError: The first stored candidate will not
                authenticate. Propagated from the source.
            TypeError: ``group`` or ``field`` is not a string.
            ValueError: ``group`` or ``field`` is empty.
        """
        if not isinstance(group, str) or not isinstance(field, str):
            raise TypeError(
                "Vault.read takes a group address and a field name, both str; "
                f"got {type(group).__name__} and {type(field).__name__}"
            )
        # Validated before the vault is consulted, so malformed input is an
        # input error on every machine -- not a "missing" on one with no vault
        # file and an error on one with.
        # The entry is stored under the canonical spelling, so that is what is
        # asked for; errors keep the spelling the job used.
        wanted = VaultIdentity.for_group(group, field)

        from functualize._config.vault import VaultEntryMissingError

        source = self._vault_source()
        value = (
            None
            if source is None
            else source.get(wanted.field, wanted.target, scope="group")
        )
        if value is None:
            raise VaultEntryMissingError(group, field)
        # Wrapped before it crosses the boundary: from here on every rendering
        # of it is the mask.
        return Secret(value)

    def push(
        self,
        group: str,
        field: str,
        value: Secret | str,
        *,
        replace: bool = False,
    ) -> VaultPushResult:
        """Publish one group secret to its declared active-environment destination."""
        if not isinstance(group, str) or not isinstance(field, str):
            raise TypeError(
                "Vault.push takes a group address and a field name, both str; "
                f"got {type(group).__name__} and {type(field).__name__}"
            )
        if not isinstance(value, (Secret, str)):
            raise TypeError(
                f"Vault.push value must be a Secret or str; got {type(value).__name__}"
            )
        wanted = VaultIdentity.for_group(group, field)
        raw_value = value.get_secret_value() if isinstance(value, Secret) else value
        publisher = self._publisher
        if publisher is None:
            from functualize._app.boot import build_vault_publisher

            publisher = build_vault_publisher(self._app)
            self._publisher = publisher
        result = publisher(
            group=wanted.target,
            field=wanted.field,
            value=raw_value,
            replace=replace,
        )
        # Allow a subsequent read in the same invocation to see a newly created vault.
        self._resolved = False
        return result

    def _vault_source(self) -> VaultSource | None:
        """The app's vault source: the live chain's, else the one boot builds."""
        if self._resolved:
            return self._source
        from functualize._config.vault_source import VaultSource

        chain = getattr(self._app, "_resolution_chain", None)
        found: VaultSource | None = next(
            (s for s in getattr(chain, "sources", ()) if isinstance(s, VaultSource)),
            None,
        )
        if found is None:
            # Local, not top-level: `boot` imports this module to build the
            # factory, so a top-level import back into `boot` is a cycle.
            from functualize._app.boot import build_vault_source

            found = build_vault_source(self._app)
        self._source = found
        self._resolved = True
        return found
