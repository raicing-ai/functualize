"""Core orchestration for explicit two-way push to remote secret providers.

Lives in ``_config/`` so both the public seam (``functualize.app.vault``) and
internal job capabilities (``_app/``) can reuse the exact same plan-and-execute
flow without crossing layer boundaries.

Every dataclass here carries metadata only — never plaintext secret values or
encryption keys. Provider exception message text is never inspected or echoed:
only the provider identifier, structural outcome marker, and exception class
name reach a plan or report.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import secrets
import stat
import tempfile
import tomllib
from dataclasses import dataclass
from dataclasses import replace as replace_entry
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from functualize._config.manifest import SourceAnnotation, parse_annotation
from functualize._config.protocols import (
    CreateDestinationProvider,
    RemoteProvider,
    ResolvedWriteProvider,
    WritableProvider,
    classify_write_exception,
)
from functualize._config.roles import parse_slot
from functualize._config.vault import (
    SecretsVault,
    VaultConcurrentModificationError,
    VaultDecryptionError,
    VaultError,
    VaultOrigin,
    VaultValueVersion,
)
from functualize._config.vault_declarations import (
    VaultDeclarationError,
    VaultSecretDeclaration,
    parse_vault_declarations,
)
from functualize._primitives.vault_identity import VaultIdentity
from functualize._types.enums import ConfigFileRole
from functualize._types.naming import normalize_name
from functualize._types.protocols import VaultPushResult

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from functualize._config.vault_declarations import _IdentityResolver

__all__ = [
    "PushEntryResult",
    "PushOutcome",
    "PushPlan",
    "PushPlanEntry",
    "PushReport",
    "PushState",
    "VaultPublishDestination",
    "VaultPushError",
    "execute_push",
    "inert_declaration_files",
    "other_environment_index",
    "plan_push",
    "publish_destinations_for",
    "push_value_for_job",
]


class PushState(StrEnum):
    """Planned state of one vault entry before any write runs."""

    NEW = "new"
    SAME = "same"
    DIFFERS = "differs"
    NO_DESTINATION = "no destination"
    NO_DECLARATION = "no declaration"
    OTHER_ENVIRONMENT = "declared for another environment"
    CHAIN = "chain: name one address with --to"
    INVALID_DESTINATION = "invalid destination"
    NOT_WRITABLE = "not writable"
    MISSING = "missing"
    REFUSED = "refused"
    CONFLICT = "conflict"
    FAILED = "failed"


class PushOutcome(StrEnum):
    """Terminal outcome reported for one entry after execution."""

    PUSHED = "pushed"
    UNCHANGED = "unchanged"
    REPLACED = "replaced"
    DIFFERS = "differs"
    REFUSED = "refused"
    CONFLICT = "conflict"
    MISSING = "missing"
    INVALID_DESTINATION = "invalid destination"
    OTHER_ENVIRONMENT = "declared for another environment"
    NOT_WRITABLE = "not writable"
    NO_DECLARATION = "no declaration"
    NO_DESTINATION = "no destination"
    CHAIN = "chain: name one address with --to"
    FAILED = "failed"
    SKIPPED = "skipped"


_OK_OUTCOMES: frozenset[PushOutcome] = frozenset(
    {
        PushOutcome.PUSHED,
        PushOutcome.UNCHANGED,
        PushOutcome.REPLACED,
        PushOutcome.NO_DESTINATION,
    }
)

_MARKER_TO_STATE: dict[str, PushState] = {
    "refused": PushState.REFUSED,
    "conflict": PushState.CONFLICT,
    "missing": PushState.MISSING,
    "invalid_destination": PushState.INVALID_DESTINATION,
}

_MARKER_TO_OUTCOME: dict[str, PushOutcome] = {
    "refused": PushOutcome.REFUSED,
    "conflict": PushOutcome.CONFLICT,
    "missing": PushOutcome.MISSING,
    "invalid_destination": PushOutcome.INVALID_DESTINATION,
}

_STATE_TO_OUTCOME: dict[PushState, PushOutcome] = {
    PushState.NO_DESTINATION: PushOutcome.NO_DESTINATION,
    PushState.NO_DECLARATION: PushOutcome.NO_DECLARATION,
    PushState.OTHER_ENVIRONMENT: PushOutcome.OTHER_ENVIRONMENT,
    PushState.CHAIN: PushOutcome.CHAIN,
    PushState.INVALID_DESTINATION: PushOutcome.INVALID_DESTINATION,
    PushState.NOT_WRITABLE: PushOutcome.NOT_WRITABLE,
    PushState.MISSING: PushOutcome.MISSING,
    PushState.REFUSED: PushOutcome.REFUSED,
    PushState.CONFLICT: PushOutcome.CONFLICT,
    PushState.FAILED: PushOutcome.FAILED,
}


class VaultPushError(VaultError):
    """Metadata-only failure raised by :meth:`Vault.push`. Never carries values."""

    def __init__(
        self,
        message: str,
        *,
        outcome: PushOutcome,
        destination: str | None = None,
        provider: str | None = None,
        error_type: str | None = None,
        declared_environments: tuple[str, ...] = (),
        chain_addresses: tuple[str, ...] = (),
        detail: str | None = None,
        remote_outcome: PushOutcome | None = None,
        local_conflict: bool = False,
    ) -> None:
        super().__init__(message)
        self.outcome = outcome
        self.destination = destination
        self.provider = provider
        self.error_type = error_type
        self.declared_environments = declared_environments
        self.chain_addresses = chain_addresses
        self.detail = detail
        self.remote_outcome = remote_outcome
        self.local_conflict = local_conflict


@dataclass(frozen=True)
class VaultPublishDestination:
    """One active-environment ``[[vault_secret]]`` block matching a group address."""

    identity: VaultIdentity
    group: str
    field: str
    environment: str
    source: str
    destinations: tuple[str, ...]
    location: str
    undeclared: bool = False


@dataclass(frozen=True)
class PushPlanEntry:
    """Metadata-only plan entry for one local vault secret."""

    identity: VaultIdentity
    storage_key: str
    origin: VaultOrigin | None
    state: PushState
    provider: str | None = None
    reference: str | None = None
    destination: str | None = None
    chain_addresses: tuple[str, ...] = ()
    declared_environments: tuple[str, ...] = ()
    create: bool = False
    undeclared: bool = False
    local_conflict: bool = False
    error_type: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class PushPlan:
    """Command-style plan produced by :func:`plan_push` before any write."""

    environment: str
    entries: tuple[PushPlanEntry, ...]
    all_mode: bool = False
    destination_conflict: bool = False

    @property
    def has_differs(self) -> bool:
        """Whether any entry in this plan differs from its remote value."""
        return any(entry.state is PushState.DIFFERS for entry in self.entries)


@dataclass(frozen=True)
class PushEntryResult:
    """Metadata-only outcome for one entry after :func:`execute_push`."""

    identity: VaultIdentity
    destination: str | None
    provider: str | None
    outcome: PushOutcome
    adopted: bool = False
    synced_at: str | None = None
    remote_outcome: PushOutcome | None = None
    local_conflict: bool = False
    chain_addresses: tuple[str, ...] = ()
    declared_environments: tuple[str, ...] = ()
    declaration_path: str | None = None
    declaration_block: str | None = None
    declaration_written: bool | None = None
    declaration_error: str | None = None
    error_type: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class PushReport:
    """Metadata-only aggregate report returned by :func:`execute_push`."""

    environment: str
    results: tuple[PushEntryResult, ...]
    aborted: bool = False

    @property
    def ok(self) -> bool:
        """Whether execution completed without abort or failure outcomes."""
        return not self.aborted and all(
            result.outcome in _OK_OUTCOMES and result.declaration_error is None
            for result in self.results
        )


@dataclass(frozen=True)
class _PlanCandidate:
    identity: VaultIdentity
    storage_key: str
    origin: VaultOrigin | None
    provider: WritableProvider
    provider_id: str
    reference: str
    destination: str
    local_value: str


@dataclass(frozen=True)
class _PreparedEntry:
    entry: PushPlanEntry
    provider: WritableProvider
    provider_id: str
    reference: str
    resolved_reference: str
    destination: str
    fresh_state: PushState
    local_value: str
    local_version: VaultValueVersion


def _conflicting_destinations(
    items: Iterable[tuple[tuple[str, str], str]],
) -> set[tuple[str, str]]:
    """Return ``(provider_id, reference)`` keys mapped to differing local values."""
    by_dest: dict[tuple[str, str], set[str]] = {}
    for dest_key, local_value in items:
        by_dest.setdefault(dest_key, set()).add(local_value)
    return {dest_key for dest_key, values in by_dest.items() if len(values) > 1}


def _compare_destination(
    provider: WritableProvider, reference: str, *, all_mode: bool
) -> tuple[str, str | None]:
    if all_mode and isinstance(provider, ResolvedWriteProvider):
        return provider.current_destination(reference)
    return reference, provider.current(reference)


def inert_declaration_files(
    sources: Iterable[Any],
) -> list[tuple[str, Mapping[str, Any]]]:
    """Collect ``(path, config)`` pairs from inert overlay file sources."""
    files: list[tuple[str, Mapping[str, Any]]] = []
    for source in sources:
        if getattr(source, "source_type", None) != "file":
            continue
        infos = getattr(source, "file_infos", None)
        if infos is None:
            continue
        inert_paths = {info.path for info in infos if info.role is ConfigFileRole.INERT}
        if not inert_paths:
            continue
        files.extend(item for item in source.per_file_values if item[0] in inert_paths)
    return files


def _canonical_slot_key(
    identity: VaultIdentity,
    *,
    undeclared: bool,
    resolve_identity: _IdentityResolver | None,
) -> tuple[str, str, str]:
    if resolve_identity is not None:
        if identity.scope == "job" and "." in identity.target:
            group_name, job_name = identity.target.rsplit(".", 1)
            group: str | None = group_name
            job: str | None = job_name
        elif identity.scope == "job":
            group, job = None, identity.target
        else:
            group, job = identity.target, None
        try:
            validated = resolve_identity(
                group=group,
                job=job,
                field=identity.field,
                undeclared=undeclared,
            )
            return (validated.scope, validated.target, validated.field)
        except ValueError:
            pass
    return (identity.scope, identity.target, identity.field)


def other_environment_index(
    active_declarations: Mapping[str, VaultSecretDeclaration],
    inert_files: Iterable[tuple[str, Mapping[str, Any]]],
    active_environment: str,
    *,
    resolve_identity: _IdentityResolver | None = None,
) -> dict[tuple[str, str, str], tuple[str, ...]]:
    """Map ``(scope, target, field)`` to environments declaring it outside active."""
    active_slot = active_environment.strip().casefold()
    found: dict[tuple[str, str, str], set[str]] = {}

    for key in active_declarations:
        decoded = VaultIdentity.decode(key)
        env = decoded.environment
        if env is not None and env != active_slot:
            slot_key: tuple[str, str, str] = (
                decoded.scope,
                decoded.target,
                decoded.field,
            )
            found.setdefault(slot_key, set()).add(env)

    for path, config in inert_files:
        try:
            declarations = parse_vault_declarations([(path, config)])
        except VaultDeclarationError:
            continue
        for declaration in declarations:
            env = declaration.identity.environment
            if env is None or env == active_slot:
                continue
            slot_key = _canonical_slot_key(
                declaration.identity,
                undeclared=declaration.undeclared,
                resolve_identity=resolve_identity,
            )
            found.setdefault(slot_key, set()).add(env)

    return {slot_key: tuple(sorted(envs)) for slot_key, envs in found.items()}


def _format_annotation(annotation: SourceAnnotation) -> str:
    return f"{annotation.provider}://{annotation.reference}"


def _parse_single_to(to: str) -> SourceAnnotation | None:
    try:
        parsed = parse_annotation(to.strip())
    except ValueError:
        return None
    if not parsed or len(parsed) != 1:
        return None
    return parsed[0]


def _resolve_destination(
    declaration: VaultSecretDeclaration,
    to: str | None,
) -> SourceAnnotation | PushPlanEntry:
    """Resolve the single address to push to, or return a partial error descriptor."""
    chain = declaration.chain
    chain_addrs = tuple(_format_annotation(item) for item in chain)
    if len(chain) > 1:
        if to is None:
            return PushPlanEntry(
                identity=declaration.identity,
                storage_key="",
                origin=None,
                state=PushState.CHAIN,
                chain_addresses=chain_addrs,
                detail="chain: name one address with --to",
            )
        selected = _parse_single_to(to)
        allowed = {(item.provider, item.reference) for item in chain}
        if selected is None or (selected.provider, selected.reference) not in allowed:
            return PushPlanEntry(
                identity=declaration.identity,
                storage_key="",
                origin=None,
                state=PushState.INVALID_DESTINATION,
                chain_addresses=chain_addrs,
                detail="destination is not in the declared fallback chain",
            )
        return selected

    only = chain[0]
    if to is not None:
        selected = _parse_single_to(to)
        if selected is None or (selected.provider, selected.reference) != (
            only.provider,
            only.reference,
        ):
            return PushPlanEntry(
                identity=declaration.identity,
                storage_key="",
                origin=None,
                state=PushState.INVALID_DESTINATION,
                destination=_format_annotation(only),
                detail="destination does not match the declared address",
            )
    return only


def _check_ready(
    provider: RemoteProvider, provider_id: str
) -> tuple[PushState, PushOutcome, str | None, str] | None:
    """Check provider readiness under the C2/AC-14 redaction boundary."""
    try:
        ready = provider.is_ready()
    except Exception as exc:  # noqa: BLE001 - provider may raise anything
        marker = classify_write_exception(exc)
        state = _MARKER_TO_STATE.get(marker, PushState.FAILED)
        outcome = _MARKER_TO_OUTCOME.get(marker, PushOutcome.FAILED)
        exc_name = type(exc).__name__
        return (
            state,
            outcome,
            exc_name,
            f"{provider_id}: {outcome.value} ({exc_name})",
        )
    if not ready:
        return (
            PushState.FAILED,
            PushOutcome.FAILED,
            None,
            f"{provider_id}: not ready",
        )
    return None


def plan_push(
    *,
    vault: SecretsVault,
    encryption_key: bytes,
    active_environment: str,
    providers: Mapping[str, RemoteProvider],
    active_declarations: Mapping[str, VaultSecretDeclaration],
    other_environments: Mapping[tuple[str, str, str], tuple[str, ...]] | None = None,
    targets: Sequence[VaultIdentity] | None = None,
    all_mode: bool = False,
    to: str | None = None,
    undeclared_keys: frozenset[str] = frozenset(),
) -> PushPlan:
    """Inspect local vault entries against declarations and remote destinations.

    Performs read-only ``peek_for_push()`` and ``current()`` comparisons on
    writable destinations and never mutates the local vault, its audit log, or
    any remote backend.
    """
    env = active_environment.strip().casefold()
    others = other_environments or {}
    stored_by_key = (
        {entry.key: entry for entry in vault.list_entries()}
        if vault.path.exists()
        else {}
    )

    selected: list[tuple[VaultIdentity, str, VaultOrigin | None]] = []
    if targets is not None:
        for raw_identity in targets:
            ident = VaultIdentity(
                raw_identity.scope,
                raw_identity.target,
                raw_identity.field,
                env,
            )
            storage_key = ident.encode()
            entry = stored_by_key.get(storage_key)
            decl = active_declarations.get(storage_key)
            other_envs = others.get((ident.scope, ident.target, ident.field), ())
            if decl is None and other_envs:
                selected.append(
                    (ident, storage_key, entry.origin if entry is not None else None)
                )
            elif entry is None:
                raise VaultError(
                    f"No vault entry stored for {ident.scope} "
                    f"{ident.target}.{ident.field} in environment {env!r}."
                )
            else:
                selected.append((ident, storage_key, entry.origin))
    elif all_mode:
        for storage_key, entry in stored_by_key.items():
            try:
                decoded = VaultIdentity.decode(storage_key)
            except ValueError:
                continue
            if decoded.environment != env:
                continue
            selected.append((decoded, storage_key, entry.origin))
        selected.sort(key=lambda item: (item[0].scope, item[0].target, item[0].field))

    planned_slots: list[PushPlanEntry | _PlanCandidate] = []
    for ident, storage_key, origin in selected:
        decl = active_declarations.get(storage_key)
        if decl is None:
            other_envs = others.get((ident.scope, ident.target, ident.field), ())
            if other_envs:
                planned_slots.append(
                    PushPlanEntry(
                        identity=ident,
                        storage_key=storage_key,
                        origin=origin,
                        state=PushState.OTHER_ENVIRONMENT,
                        declared_environments=other_envs,
                        detail=(
                            "declared for another environment "
                            f"({', '.join(other_envs)})"
                        ),
                    )
                )
            elif all_mode:
                planned_slots.append(
                    PushPlanEntry(
                        identity=ident,
                        storage_key=storage_key,
                        origin=origin,
                        state=PushState.NO_DESTINATION,
                    )
                )
            elif to is None:
                planned_slots.append(
                    PushPlanEntry(
                        identity=ident,
                        storage_key=storage_key,
                        origin=origin,
                        state=PushState.NO_DECLARATION,
                        detail="no declaration; name the destination with --to",
                    )
                )
            else:
                selected_create = _parse_single_to(to)
                if selected_create is None:
                    planned_slots.append(
                        PushPlanEntry(
                            identity=ident,
                            storage_key=storage_key,
                            origin=origin,
                            state=PushState.INVALID_DESTINATION,
                            detail="invalid destination address",
                        )
                    )
                    continue
                create_provider_id = selected_create.provider
                create_reference = selected_create.reference
                create_destination = _format_annotation(selected_create)
                create_provider = providers.get(create_provider_id)
                if create_provider is None:
                    planned_slots.append(
                        PushPlanEntry(
                            identity=ident,
                            storage_key=storage_key,
                            origin=origin,
                            state=PushState.FAILED,
                            provider=create_provider_id,
                            reference=create_reference,
                            destination=create_destination,
                            detail=f"{create_provider_id}: not installed",
                        )
                    )
                    continue
                if not isinstance(create_provider, WritableProvider):
                    planned_slots.append(
                        PushPlanEntry(
                            identity=ident,
                            storage_key=storage_key,
                            origin=origin,
                            state=PushState.NOT_WRITABLE,
                            provider=create_provider_id,
                            reference=create_reference,
                            destination=create_destination,
                            detail=f"{create_provider_id}: not writable",
                        )
                    )
                    continue
                ready_failure = _check_ready(create_provider, create_provider_id)
                if ready_failure is not None:
                    state, _outcome, exc_name, detail = ready_failure
                    planned_slots.append(
                        PushPlanEntry(
                            identity=ident,
                            storage_key=storage_key,
                            origin=origin,
                            state=state,
                            provider=create_provider_id,
                            reference=create_reference,
                            destination=create_destination,
                            error_type=exc_name,
                            detail=detail,
                        )
                    )
                    continue
                try:
                    snapshot = vault.peek_for_push(
                        storage_key, encryption_key=encryption_key
                    )
                except VaultConcurrentModificationError:
                    planned_slots.append(
                        PushPlanEntry(
                            identity=ident,
                            storage_key=storage_key,
                            origin=origin,
                            state=PushState.CONFLICT,
                            provider=create_provider_id,
                            reference=create_reference,
                            destination=create_destination,
                            local_conflict=True,
                            error_type=VaultConcurrentModificationError.__name__,
                            detail=(
                                "local vault changed concurrently during snapshot; "
                                "retry push"
                            ),
                        )
                    )
                    continue
                if snapshot is None:
                    raise VaultError(
                        f"No vault entry stored for {ident.scope} "
                        f"{ident.target}.{ident.field} in environment {env!r}."
                    )
                planned_slots.append(
                    PushPlanEntry(
                        identity=ident,
                        storage_key=storage_key,
                        origin=origin,
                        state=PushState.NEW,
                        provider=create_provider_id,
                        reference=create_reference,
                        destination=create_destination,
                        create=True,
                        undeclared=(storage_key in undeclared_keys),
                    )
                )
            continue

        resolved = _resolve_destination(decl, to)
        if isinstance(resolved, PushPlanEntry):
            planned_slots.append(
                PushPlanEntry(
                    identity=ident,
                    storage_key=storage_key,
                    origin=origin,
                    state=resolved.state,
                    destination=resolved.destination,
                    chain_addresses=resolved.chain_addresses,
                    detail=resolved.detail,
                )
            )
            continue

        provider_id = resolved.provider
        reference = resolved.reference
        destination = _format_annotation(resolved)
        provider = providers.get(provider_id)
        if provider is None:
            planned_slots.append(
                PushPlanEntry(
                    identity=ident,
                    storage_key=storage_key,
                    origin=origin,
                    state=PushState.FAILED,
                    provider=provider_id,
                    reference=reference,
                    destination=destination,
                    detail=f"{provider_id}: not installed",
                )
            )
            continue
        if not isinstance(provider, WritableProvider):
            planned_slots.append(
                PushPlanEntry(
                    identity=ident,
                    storage_key=storage_key,
                    origin=origin,
                    state=PushState.NOT_WRITABLE,
                    provider=provider_id,
                    reference=reference,
                    destination=destination,
                    detail=f"{provider_id}: not writable",
                )
            )
            continue
        ready_failure = _check_ready(provider, provider_id)
        if ready_failure is not None:
            state, _outcome, exc_name, detail = ready_failure
            planned_slots.append(
                PushPlanEntry(
                    identity=ident,
                    storage_key=storage_key,
                    origin=origin,
                    state=state,
                    provider=provider_id,
                    reference=reference,
                    destination=destination,
                    error_type=exc_name,
                    detail=detail,
                )
            )
            continue

        try:
            snapshot = vault.peek_for_push(storage_key, encryption_key=encryption_key)
        except VaultConcurrentModificationError:
            planned_slots.append(
                PushPlanEntry(
                    identity=ident,
                    storage_key=storage_key,
                    origin=origin,
                    state=PushState.CONFLICT,
                    provider=provider_id,
                    reference=reference,
                    destination=destination,
                    local_conflict=True,
                    error_type=VaultConcurrentModificationError.__name__,
                    detail=(
                        "local vault changed concurrently during snapshot; retry push"
                    ),
                )
            )
            continue
        if snapshot is None:
            raise VaultError(
                f"No vault entry stored for {ident.scope} "
                f"{ident.target}.{ident.field} in environment {env!r}."
            )
        local_value, _local_version = snapshot
        planned_slots.append(
            _PlanCandidate(
                identity=ident,
                storage_key=storage_key,
                origin=origin,
                provider=provider,
                provider_id=provider_id,
                reference=reference,
                destination=destination,
                local_value=local_value,
            )
        )

    conflicting_dests = _conflicting_destinations(
        ((slot.provider_id, slot.reference), slot.local_value)
        for slot in planned_slots
        if isinstance(slot, _PlanCandidate)
    )

    planned: list[PushPlanEntry] = []
    compared: dict[str, tuple[tuple[str, str], str]] = {}
    for slot in planned_slots:
        if isinstance(slot, PushPlanEntry):
            planned.append(slot)
            continue
        if (slot.provider_id, slot.reference) in conflicting_dests:
            planned.append(
                PushPlanEntry(
                    identity=slot.identity,
                    storage_key=slot.storage_key,
                    origin=slot.origin,
                    state=PushState.CONFLICT,
                    provider=slot.provider_id,
                    reference=slot.reference,
                    destination=slot.destination,
                    detail=(
                        f"multiple entries target {slot.destination} "
                        "with different local values"
                    ),
                )
            )
            continue
        try:
            resolved_reference, remote_value = _compare_destination(
                slot.provider, slot.reference, all_mode=all_mode
            )
        except Exception as exc:  # noqa: BLE001 - provider may raise anything
            marker = classify_write_exception(exc)
            state = _MARKER_TO_STATE.get(marker, PushState.FAILED)
            exc_name = type(exc).__name__
            planned.append(
                PushPlanEntry(
                    identity=slot.identity,
                    storage_key=slot.storage_key,
                    origin=slot.origin,
                    state=state,
                    provider=slot.provider_id,
                    reference=slot.reference,
                    destination=slot.destination,
                    error_type=exc_name,
                    detail=f"{slot.provider_id}: {state.value} ({exc_name})",
                )
            )
            continue

        if remote_value is None:
            state = PushState.NEW
        elif remote_value == slot.local_value:
            state = PushState.SAME
        else:
            state = PushState.DIFFERS
        compared[slot.storage_key] = (
            (slot.provider_id, resolved_reference),
            slot.local_value,
        )
        planned.append(
            PushPlanEntry(
                identity=slot.identity,
                storage_key=slot.storage_key,
                origin=slot.origin,
                state=state,
                provider=slot.provider_id,
                reference=slot.reference,
                destination=slot.destination,
            )
        )

    equivalent_conflicts = _conflicting_destinations(compared.values())
    if equivalent_conflicts:
        for index, planned_entry in enumerate(planned):
            comparison = compared.get(planned_entry.storage_key)
            if comparison is not None and comparison[0] in equivalent_conflicts:
                planned[index] = replace_entry(
                    planned_entry,
                    state=PushState.CONFLICT,
                    detail="multiple entries target the same destination with different local values",
                )
    return PushPlan(
        environment=env,
        entries=tuple(planned),
        all_mode=all_mode,
        destination_conflict=bool(conflicting_dests or equivalent_conflicts),
    )


def _confirm_local(
    vault: SecretsVault,
    storage_key: str,
    local_version: VaultValueVersion,
    *,
    provider_id: str,
    destination: str,
    synced_at: str,
) -> bool:
    """Adopt a direct entry or record a confirmed push bound to ``local_version``."""
    if local_version.origin is VaultOrigin.DIRECT:
        vault.adopt_provider(
            storage_key,
            provider=provider_id,
            source=destination,
            synced_at=synced_at,
            expected_version=local_version,
        )
        return True
    vault.record_push(
        storage_key,
        provider=provider_id,
        source=destination,
        synced_at=synced_at,
        expected_version=local_version,
    )
    return False


def _passthrough_result(entry: PushPlanEntry) -> PushEntryResult:
    outcome = _STATE_TO_OUTCOME.get(entry.state, PushOutcome.FAILED)
    return PushEntryResult(
        identity=entry.identity,
        destination=entry.destination,
        provider=entry.provider,
        outcome=outcome,
        local_conflict=entry.local_conflict,
        chain_addresses=entry.chain_addresses,
        declared_environments=entry.declared_environments,
        error_type=entry.error_type,
        detail=entry.detail,
    )


def _aborted_differs_results(
    items: Sequence[_PreparedEntry | PushEntryResult],
) -> tuple[PushEntryResult, ...]:
    aborted: list[PushEntryResult] = []
    for item in items:
        if isinstance(item, PushEntryResult):
            aborted.append(item)
            continue
        if item.fresh_state is PushState.DIFFERS:
            aborted.append(
                PushEntryResult(
                    identity=item.entry.identity,
                    destination=item.destination,
                    provider=item.provider_id,
                    outcome=PushOutcome.DIFFERS,
                    detail=(
                        "remote destination holds a different value; "
                        "pass --replace to overwrite"
                    ),
                )
            )
        else:
            aborted.append(
                PushEntryResult(
                    identity=item.entry.identity,
                    destination=item.destination,
                    provider=item.provider_id,
                    outcome=PushOutcome.SKIPPED,
                    detail="aborted because another entry differs",
                )
            )
    return tuple(aborted)


def _format_declaration_block(
    identity: VaultIdentity,
    canonical_destination: str,
    *,
    undeclared: bool = False,
) -> str:
    lines = ["[[vault_secret]]"]
    if identity.scope == "job":
        if "." in identity.target:
            group_name, job_name = identity.target.rsplit(".", 1)
            lines.append(f"group = {json.dumps(group_name, ensure_ascii=False)}")
            lines.append(f"job = {json.dumps(job_name, ensure_ascii=False)}")
        else:
            lines.append(f"job = {json.dumps(identity.target, ensure_ascii=False)}")
    else:
        lines.append(f"group = {json.dumps(identity.target, ensure_ascii=False)}")
    lines.append(f"field = {json.dumps(identity.field, ensure_ascii=False)}")
    lines.append(f"source = {json.dumps(canonical_destination, ensure_ascii=False)}")
    if undeclared:
        lines.append("undeclared = true")
    return "\n".join(lines)


def _resolve_declaration_target(
    active_environment: str,
    declaration_files: Sequence[tuple[str, Mapping[str, Any]]],
    project_root: Path | None,
) -> tuple[Path | None, str | None]:
    active_slot = active_environment.strip().casefold()
    for path_str, _config in declaration_files:
        slot = parse_slot(path_str)
        if slot is None:
            continue
        if slot.casefold() == active_slot:
            candidate = Path(path_str)
            if candidate.suffix.casefold() != ".toml":
                return (
                    candidate,
                    "environment config file is not TOML; add the block manually",
                )
            return candidate, None

    target_dir: Path | None = (
        Path(declaration_files[0][0]).parent if declaration_files else project_root
    )
    if target_dir is None:
        return None, "no project directory available for config file"

    for ext in (".yaml", ".yml", ".json"):
        non_toml = target_dir / f"config.{active_slot}{ext}"
        if non_toml.exists():
            return (
                non_toml,
                "environment config file is not TOML; add the block manually",
            )
    return target_dir / f"config.{active_slot}.toml", None


def _write_vault_declaration(
    *,
    identity: VaultIdentity,
    canonical_destination: str,
    undeclared: bool,
    active_environment: str,
    declaration_files: Sequence[tuple[str, Mapping[str, Any]]],
    project_root: Path | None,
) -> tuple[bool, str | None, str, str | None]:
    """Append one ``[[vault_secret]]`` block to a TOML env file and re-parse."""
    block = _format_declaration_block(
        identity, canonical_destination, undeclared=undeclared
    )
    target_path, resolve_err = _resolve_declaration_target(
        active_environment, declaration_files, project_root
    )
    if resolve_err is not None or target_path is None:
        return (
            False,
            str(target_path) if target_path is not None else None,
            block,
            resolve_err or "could not determine declaration file",
        )

    existing = ""
    if target_path.exists():
        try:
            existing = target_path.read_text(encoding="utf-8")
        except OSError as exc:
            return (
                False,
                str(target_path),
                block,
                f"{type(exc).__name__}: could not read {target_path.name}",
            )

    updated = (
        f"{existing.rstrip(chr(10))}\n\n{block}\n" if existing.strip() else f"{block}\n"
    )
    try:
        parsed = tomllib.loads(updated)
        parse_vault_declarations([(str(target_path), parsed)])
    except (tomllib.TOMLDecodeError, VaultDeclarationError) as exc:
        return (
            False,
            str(target_path),
            block,
            f"{type(exc).__name__}: could not parse updated TOML",
        )

    tmp_path: Path | None = None
    try:
        if target_path.exists():
            existing_mode: int | None = stat.S_IMODE(target_path.stat().st_mode)
            if not os.access(target_path, os.W_OK):
                raise PermissionError(
                    errno.EACCES, "Permission denied", str(target_path)
                )
        else:
            existing_mode = None
            target_path.parent.mkdir(parents=True, exist_ok=True)
        encoded = updated.encode("utf-8")
        if existing_mode is not None:
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{target_path.name}.",
                suffix=".tmp",
                dir=target_path.parent,
            )
            tmp_path = Path(tmp_name)
        else:
            # Create new files with 0o666 so the kernel applies the caller's umask
            # rather than forcing 0o600 (mkstemp) or 0o644.
            while True:
                candidate = (
                    target_path.parent
                    / f".{target_path.name}.{secrets.token_hex(6)}.tmp"
                )
                try:
                    fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
                except FileExistsError:
                    continue
                tmp_path = candidate
                break
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        written_bytes = tmp_path.read_bytes()
        if written_bytes != encoded:
            raise OSError(
                errno.EIO,
                f"short write while updating {target_path.name}",
                str(target_path),
            )
        written_text = written_bytes.decode("utf-8")
        parsed_written = tomllib.loads(written_text)
        parse_vault_declarations([(str(target_path), parsed_written)])
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, target_path)
        tmp_path = None
    except (
        OSError,
        UnicodeDecodeError,
        tomllib.TOMLDecodeError,
        VaultDeclarationError,
    ) as exc:
        return (
            False,
            str(target_path),
            block,
            f"{type(exc).__name__}: could not write {target_path.name}",
        )
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
    return True, str(target_path), block, None


def execute_push(
    plan: PushPlan,
    *,
    vault: SecretsVault,
    encryption_key: bytes,
    providers: Mapping[str, RemoteProvider],
    replace: bool = False,
    declaration_files: Sequence[tuple[str, Mapping[str, Any]]] = (),
    project_root: Path | None = None,
) -> PushReport:
    """Execute a previously built :class:`PushPlan`.

    Revalidates every actionable entry against the local vault (read-only) and
    remote ``current()`` before any remote store or local metadata adoption.
    When ``replace`` is ``False`` and any entry differs — either in the plan or
    on fresh revalidation — execution aborts with zero remote writes and zero
    local vault or audit mutations.
    """
    if any(entry.local_conflict for entry in plan.entries):
        local_conflict_results: list[PushEntryResult] = []
        for entry in plan.entries:
            if entry.state in (PushState.NEW, PushState.SAME, PushState.DIFFERS):
                local_conflict_results.append(
                    PushEntryResult(
                        identity=entry.identity,
                        destination=entry.destination,
                        provider=entry.provider,
                        outcome=PushOutcome.SKIPPED,
                        detail="aborted because local vault changed concurrently",
                    )
                )
            else:
                local_conflict_results.append(_passthrough_result(entry))
        return PushReport(
            environment=plan.environment,
            results=tuple(local_conflict_results),
            aborted=True,
        )

    if plan.destination_conflict:
        conflict_results: list[PushEntryResult] = []
        for entry in plan.entries:
            if entry.state in (PushState.NEW, PushState.SAME, PushState.DIFFERS):
                conflict_results.append(
                    PushEntryResult(
                        identity=entry.identity,
                        destination=entry.destination,
                        provider=entry.provider,
                        outcome=PushOutcome.SKIPPED,
                        detail=(
                            "aborted because multiple entries conflict on the "
                            "same destination"
                        ),
                    )
                )
            else:
                conflict_results.append(_passthrough_result(entry))
        return PushReport(
            environment=plan.environment,
            results=tuple(conflict_results),
            aborted=True,
        )

    if not replace and plan.has_differs:
        aborted_results: list[PushEntryResult] = []
        for entry in plan.entries:
            if entry.state is PushState.DIFFERS:
                aborted_results.append(
                    PushEntryResult(
                        identity=entry.identity,
                        destination=entry.destination,
                        provider=entry.provider,
                        outcome=PushOutcome.DIFFERS,
                        detail=(
                            "remote destination holds a different value; "
                            "pass --replace to overwrite"
                        ),
                    )
                )
            elif entry.state in (PushState.NEW, PushState.SAME):
                aborted_results.append(
                    PushEntryResult(
                        identity=entry.identity,
                        destination=entry.destination,
                        provider=entry.provider,
                        outcome=PushOutcome.SKIPPED,
                        detail="aborted because another entry differs",
                    )
                )
            else:
                aborted_results.append(_passthrough_result(entry))
        return PushReport(
            environment=plan.environment,
            results=tuple(aborted_results),
            aborted=True,
        )

    # Phase A: fresh local snapshot + readiness + remote comparison for all entries.
    prepared: list[_PreparedEntry | PushEntryResult] = []
    for entry in plan.entries:
        if entry.state not in (PushState.NEW, PushState.SAME, PushState.DIFFERS):
            prepared.append(_passthrough_result(entry))
            continue

        assert (
            entry.provider is not None
            and entry.reference is not None
            and entry.destination is not None
        )
        provider_id = entry.provider
        reference = entry.reference
        destination = entry.destination

        provider = providers.get(provider_id)
        if provider is None:
            prepared.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=PushOutcome.FAILED,
                    detail=f"{provider_id}: not installed",
                )
            )
            continue
        if not isinstance(provider, WritableProvider):
            prepared.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=PushOutcome.NOT_WRITABLE,
                    detail=f"{provider_id}: not writable",
                )
            )
            continue
        ready_failure = _check_ready(provider, provider_id)
        if ready_failure is not None:
            _state, outcome, exc_name, detail = ready_failure
            prepared.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=outcome,
                    error_type=exc_name,
                    detail=detail,
                )
            )
            continue

        try:
            snapshot = vault.peek_for_push(
                entry.storage_key, encryption_key=encryption_key
            )
        except VaultConcurrentModificationError:
            prepared.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=PushOutcome.CONFLICT,
                    local_conflict=True,
                    error_type=VaultConcurrentModificationError.__name__,
                    detail=(
                        "local vault changed concurrently during snapshot; retry push"
                    ),
                )
            )
            continue
        if snapshot is None:
            prepared.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=PushOutcome.CONFLICT,
                    local_conflict=True,
                    detail="local entry was removed before execution",
                )
            )
            continue
        local_value, local_version = snapshot

        if entry.create:
            prepared.append(
                _PreparedEntry(
                    entry=entry,
                    provider=provider,
                    provider_id=provider_id,
                    reference=reference,
                    resolved_reference=reference,
                    destination=destination,
                    fresh_state=PushState.NEW,
                    local_value=local_value,
                    local_version=local_version,
                )
            )
            continue

        try:
            resolved_reference, remote_value = _compare_destination(
                provider, reference, all_mode=plan.all_mode
            )
        except Exception as exc:  # noqa: BLE001 - provider may raise anything
            marker = classify_write_exception(exc)
            outcome = _MARKER_TO_OUTCOME.get(marker, PushOutcome.FAILED)
            exc_name = type(exc).__name__
            prepared.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=outcome,
                    error_type=exc_name,
                    detail=f"{provider_id}: {outcome.value} ({exc_name})",
                )
            )
            continue

        if remote_value is None:
            fresh_state = PushState.NEW
        elif remote_value == local_value:
            fresh_state = PushState.SAME
        else:
            fresh_state = PushState.DIFFERS

        prepared.append(
            _PreparedEntry(
                entry=entry,
                provider=provider,
                provider_id=provider_id,
                reference=reference,
                resolved_reference=resolved_reference,
                destination=destination,
                fresh_state=fresh_state,
                local_value=local_value,
                local_version=local_version,
            )
        )

    # Phase B: abort entire batch before any mutation if a local snapshot
    # conflicted, entries conflict on a shared destination, or (without
    # --replace) any fresh read differs.
    if any(
        isinstance(item, PushEntryResult) and item.local_conflict for item in prepared
    ):
        aborted_local: list[PushEntryResult] = []
        for item in prepared:
            if isinstance(item, PushEntryResult):
                aborted_local.append(item)
            else:
                aborted_local.append(
                    PushEntryResult(
                        identity=item.entry.identity,
                        destination=item.destination,
                        provider=item.provider_id,
                        outcome=PushOutcome.SKIPPED,
                        detail="aborted because local vault changed concurrently",
                    )
                )
        return PushReport(
            environment=plan.environment,
            results=tuple(aborted_local),
            aborted=True,
        )

    fresh_conflicts = _conflicting_destinations(
        ((item.provider_id, item.resolved_reference), item.local_value)
        for item in prepared
        if isinstance(item, _PreparedEntry)
    )
    if fresh_conflicts:
        aborted_conflict: list[PushEntryResult] = []
        for item in prepared:
            if isinstance(item, PushEntryResult):
                aborted_conflict.append(item)
                continue
            if (item.provider_id, item.resolved_reference) in fresh_conflicts:
                aborted_conflict.append(
                    PushEntryResult(
                        identity=item.entry.identity,
                        destination=item.destination,
                        provider=item.provider_id,
                        outcome=PushOutcome.CONFLICT,
                        detail=(
                            f"multiple entries target {item.destination} "
                            "with different local values"
                        ),
                    )
                )
            else:
                aborted_conflict.append(
                    PushEntryResult(
                        identity=item.entry.identity,
                        destination=item.destination,
                        provider=item.provider_id,
                        outcome=PushOutcome.SKIPPED,
                        detail=(
                            "aborted because multiple entries conflict on the "
                            "same destination"
                        ),
                    )
                )
        return PushReport(
            environment=plan.environment,
            results=tuple(aborted_conflict),
            aborted=True,
        )

    if not replace and any(
        isinstance(item, _PreparedEntry) and item.fresh_state is PushState.DIFFERS
        for item in prepared
    ):
        return PushReport(
            environment=plan.environment,
            results=_aborted_differs_results(prepared),
            aborted=True,
        )

    # Phase C: execute confirmed writes and version-bound local metadata updates.
    results: list[PushEntryResult] = []
    written_destinations: dict[tuple[str, str], str] = {}
    for item in prepared:
        if isinstance(item, PushEntryResult):
            results.append(item)
            continue

        if item.entry.create:
            try:
                if isinstance(item.provider, CreateDestinationProvider):
                    created_ref, remote_wrote = item.provider.create_destination(
                        item.reference, item.local_value
                    )
                else:
                    created_ref = item.provider.create(item.reference, item.local_value)
                    remote_wrote = True
            except Exception as exc:  # noqa: BLE001 - provider may raise anything
                marker = classify_write_exception(exc)
                outcome = _MARKER_TO_OUTCOME.get(marker, PushOutcome.FAILED)
                exc_name = type(exc).__name__
                results.append(
                    PushEntryResult(
                        identity=item.entry.identity,
                        destination=item.destination,
                        provider=item.provider_id,
                        outcome=outcome,
                        error_type=exc_name,
                        detail=f"{item.provider_id}: {outcome.value} ({exc_name})",
                    )
                )
                continue

            prefix = f"{item.provider_id}://"
            normalized_ref = (
                created_ref[len(prefix) :]
                if isinstance(created_ref, str) and created_ref.startswith(prefix)
                else created_ref
            )
            if not isinstance(normalized_ref, str) or not normalized_ref.strip():
                results.append(
                    PushEntryResult(
                        identity=item.entry.identity,
                        destination=item.destination,
                        provider=item.provider_id,
                        outcome=PushOutcome.FAILED,
                        detail=f"{item.provider_id}: invalid created reference",
                    )
                )
                continue

            canonical_destination = f"{item.provider_id}://{normalized_ref}"
            confirmed_remote = (
                PushOutcome.PUSHED if remote_wrote else PushOutcome.UNCHANGED
            )
            synced_at = datetime.now(UTC).isoformat()
            adopted = False
            local_conflict = False
            try:
                adopted = _confirm_local(
                    vault,
                    item.entry.storage_key,
                    item.local_version,
                    provider_id=item.provider_id,
                    destination=canonical_destination,
                    synced_at=synced_at,
                )
            except VaultConcurrentModificationError:
                local_conflict = True

            decl_written, decl_path, decl_block, decl_error = _write_vault_declaration(
                identity=item.entry.identity,
                canonical_destination=canonical_destination,
                undeclared=item.entry.undeclared,
                active_environment=plan.environment,
                declaration_files=declaration_files,
                project_root=project_root,
            )
            create_detail: str | None
            if decl_error is not None:
                verb = "created" if remote_wrote else "matched"
                create_detail = (
                    f"partial success: remote item {verb}, but declaration was not "
                    f"written ({decl_error})"
                )
            elif local_conflict:
                create_detail = (
                    f"remote {confirmed_remote.value}, but local entry changed before "
                    "confirmation; local row preserved"
                )
            else:
                create_detail = None
            results.append(
                PushEntryResult(
                    identity=item.entry.identity,
                    destination=canonical_destination,
                    provider=item.provider_id,
                    outcome=PushOutcome.CONFLICT
                    if local_conflict
                    else confirmed_remote,
                    remote_outcome=confirmed_remote,
                    adopted=adopted,
                    synced_at=None if local_conflict else synced_at,
                    local_conflict=local_conflict,
                    declaration_path=decl_path,
                    declaration_block=decl_block,
                    declaration_written=decl_written,
                    declaration_error=decl_error,
                    detail=create_detail,
                )
            )
            continue

        dest_key = (item.provider_id, item.resolved_reference)
        already_written = written_destinations.get(dest_key) == item.local_value
        needs_write = item.fresh_state is not PushState.SAME and not already_written
        try:
            if plan.all_mode and isinstance(item.provider, ResolvedWriteProvider):
                item.provider.commit_destination(
                    item.reference,
                    item.resolved_reference,
                    item.local_value,
                    write=needs_write,
                )
            elif needs_write:
                item.provider.store(item.reference, item.local_value)
        except Exception as exc:  # noqa: BLE001 - provider may raise anything
            marker = classify_write_exception(exc)
            outcome = _MARKER_TO_OUTCOME.get(marker, PushOutcome.FAILED)
            exc_name = type(exc).__name__
            results.append(
                PushEntryResult(
                    identity=item.entry.identity,
                    destination=item.destination,
                    provider=item.provider_id,
                    outcome=outcome,
                    error_type=exc_name,
                    detail=f"{item.provider_id}: {outcome.value} ({exc_name})",
                )
            )
            continue

        if not needs_write:
            synced_at = datetime.now(UTC).isoformat()
            try:
                adopted = _confirm_local(
                    vault,
                    item.entry.storage_key,
                    item.local_version,
                    provider_id=item.provider_id,
                    destination=item.destination,
                    synced_at=synced_at,
                )
            except VaultConcurrentModificationError:
                results.append(
                    PushEntryResult(
                        identity=item.entry.identity,
                        destination=item.destination,
                        provider=item.provider_id,
                        outcome=PushOutcome.CONFLICT,
                        remote_outcome=PushOutcome.UNCHANGED,
                        adopted=False,
                        synced_at=None,
                        local_conflict=True,
                        detail=(
                            "remote unchanged, but local entry changed before "
                            "confirmation; local row preserved"
                        ),
                    )
                )
                continue
            results.append(
                PushEntryResult(
                    identity=item.entry.identity,
                    destination=item.destination,
                    provider=item.provider_id,
                    outcome=PushOutcome.UNCHANGED,
                    remote_outcome=PushOutcome.UNCHANGED,
                    adopted=adopted,
                    synced_at=synced_at,
                )
            )
            continue

        written_destinations[dest_key] = item.local_value
        confirmed_remote = (
            PushOutcome.REPLACED
            if item.fresh_state is PushState.DIFFERS
            else PushOutcome.PUSHED
        )
        synced_at = datetime.now(UTC).isoformat()
        try:
            adopted = _confirm_local(
                vault,
                item.entry.storage_key,
                item.local_version,
                provider_id=item.provider_id,
                destination=item.destination,
                synced_at=synced_at,
            )
        except VaultConcurrentModificationError:
            results.append(
                PushEntryResult(
                    identity=item.entry.identity,
                    destination=item.destination,
                    provider=item.provider_id,
                    outcome=PushOutcome.CONFLICT,
                    remote_outcome=confirmed_remote,
                    adopted=False,
                    synced_at=None,
                    local_conflict=True,
                    detail=(
                        f"remote {confirmed_remote.value}, but local entry "
                        "changed before confirmation; local row preserved"
                    ),
                )
            )
            continue
        results.append(
            PushEntryResult(
                identity=item.entry.identity,
                destination=item.destination,
                provider=item.provider_id,
                outcome=confirmed_remote,
                remote_outcome=confirmed_remote,
                adopted=adopted,
                synced_at=synced_at,
            )
        )

    return PushReport(
        environment=plan.environment,
        results=tuple(results),
        aborted=False,
    )


def publish_destinations_for(
    *,
    active_environment: str,
    active_declarations: Mapping[str, VaultSecretDeclaration],
    address: str,
) -> tuple[VaultPublishDestination, ...]:
    """Return active-environment group ``[[vault_secret]]`` blocks under ``address``."""
    if not isinstance(address, str) or not address.strip():
        raise ValueError("address must be a non-empty group path.")
    normalized = normalize_name(address)
    if not normalized:
        raise ValueError("address must be a non-empty group path.")
    env = active_environment.strip().casefold()
    prefix = f"{normalized}."
    matched: list[VaultPublishDestination] = []
    for decl in active_declarations.values():
        ident = decl.identity
        if ident.environment != env or ident.scope != "group":
            continue
        if ident.target != normalized and not ident.target.startswith(prefix):
            continue
        matched.append(
            VaultPublishDestination(
                identity=ident,
                group=ident.target,
                field=ident.field,
                environment=env,
                source=decl.source,
                destinations=tuple(_format_annotation(item) for item in decl.chain),
                location=decl.location,
                undeclared=decl.undeclared,
            )
        )
    matched.sort(key=lambda item: (item.group, item.field))
    return tuple(matched)


def push_value_for_job(
    *,
    group: str,
    field: str,
    value: str,
    replace: bool = False,
    active_environment: str,
    providers: Mapping[str, RemoteProvider],
    active_declarations: Mapping[str, VaultSecretDeclaration],
    other_environments: Mapping[tuple[str, str, str], tuple[str, ...]],
    vault: SecretsVault,
    resolve_encryption_key: Callable[[], bytes],
) -> VaultPushResult:
    """Publish one job-supplied value to its declared active-environment target.

    A job never creates a remote item and never holds a provider client.
    """
    env = active_environment.strip().casefold()
    ident = VaultIdentity.for_group(group, field, env)
    storage_key = ident.encode()
    decl = active_declarations.get(storage_key)
    if decl is None:
        other_envs = other_environments.get(
            (ident.scope, ident.target, ident.field), ()
        )
        if other_envs:
            detail = f"declared for another environment ({', '.join(other_envs)})"
            raise VaultPushError(
                f"{ident.target}.{ident.field}: {detail}",
                outcome=PushOutcome.OTHER_ENVIRONMENT,
                declared_environments=other_envs,
                detail=detail,
            )
        detail = "no declaration; a job cannot create a remote destination"
        raise VaultPushError(
            f"{ident.target}.{ident.field}: {detail}",
            outcome=PushOutcome.NO_DECLARATION,
            detail=detail,
        )

    if len(decl.chain) > 1:
        chain_addrs = tuple(_format_annotation(item) for item in decl.chain)
        detail = "chain: declare a single destination for job publishing"
        raise VaultPushError(
            f"{ident.target}.{ident.field}: {detail}",
            outcome=PushOutcome.CHAIN,
            chain_addresses=chain_addrs,
            detail=detail,
        )

    only = decl.chain[0]
    provider_id = only.provider
    reference = only.reference
    destination = _format_annotation(only)
    provider = providers.get(provider_id)
    if provider is None:
        detail = f"{provider_id}: not installed"
        raise VaultPushError(
            detail,
            outcome=PushOutcome.FAILED,
            destination=destination,
            provider=provider_id,
            detail=detail,
        )
    if not isinstance(provider, WritableProvider):
        detail = f"{provider_id}: not writable"
        raise VaultPushError(
            detail,
            outcome=PushOutcome.NOT_WRITABLE,
            destination=destination,
            provider=provider_id,
            detail=detail,
        )
    ready_failure = _check_ready(provider, provider_id)
    if ready_failure is not None:
        _state, outcome, exc_name, detail = ready_failure
        raise VaultPushError(
            detail,
            outcome=outcome,
            destination=destination,
            provider=provider_id,
            error_type=exc_name,
            detail=detail,
        )

    # Resolve the vault key before contacting the remote store so a locked or
    # missing key fails closed with zero remote writes.
    encryption_key = resolve_encryption_key()
    # Validate any existing vault key and capture the local row version
    # read-only before contacting the remote backend so a legacy store,
    # mismatched key, or concurrent local edit never mutates the store or
    # publishes under a wrong key.
    try:
        opens = vault.opens_with(encryption_key)
        if opens is False:
            raise VaultDecryptionError(
                f"Vault at {vault.path} was written with a different key. "
                f"Supply the original key, or drop the store with "
                f"`func builtin vault clear` — it needs no key."
            )
        local_snapshot = vault.peek_for_push(storage_key, encryption_key=encryption_key)
    except VaultConcurrentModificationError:
        detail = "local vault changed while reading before push"
        raise VaultPushError(
            f"{ident.target}.{ident.field}: {detail}",
            outcome=PushOutcome.CONFLICT,
            destination=destination,
            provider=provider_id,
            error_type=VaultConcurrentModificationError.__name__,
            detail=detail,
            remote_outcome=None,
            local_conflict=True,
        ) from None
    expected_local_version = local_snapshot[1] if local_snapshot is not None else None

    try:
        remote_value = provider.current(reference)
    except Exception as exc:  # noqa: BLE001 - provider may raise anything
        marker = classify_write_exception(exc)
        outcome = _MARKER_TO_OUTCOME.get(marker, PushOutcome.FAILED)
        exc_name = type(exc).__name__
        detail = f"{provider_id}: {outcome.value} ({exc_name})"
        raise VaultPushError(
            detail,
            outcome=outcome,
            destination=destination,
            provider=provider_id,
            error_type=exc_name,
            detail=detail,
        ) from None

    if remote_value is None:
        confirmed_outcome = PushOutcome.PUSHED
        needs_write = True
    elif remote_value == value:
        confirmed_outcome = PushOutcome.UNCHANGED
        needs_write = False
    elif not replace:
        detail = (
            "remote destination holds a different value; pass replace=True to overwrite"
        )
        raise VaultPushError(
            detail,
            outcome=PushOutcome.DIFFERS,
            destination=destination,
            provider=provider_id,
            detail=detail,
        )
    else:
        confirmed_outcome = PushOutcome.REPLACED
        needs_write = True

    if needs_write:
        try:
            provider.store(reference, value)
        except Exception as exc:  # noqa: BLE001 - provider may raise anything
            marker = classify_write_exception(exc)
            outcome = _MARKER_TO_OUTCOME.get(marker, PushOutcome.FAILED)
            exc_name = type(exc).__name__
            detail = f"{provider_id}: {outcome.value} ({exc_name})"
            raise VaultPushError(
                detail,
                outcome=outcome,
                destination=destination,
                provider=provider_id,
                error_type=exc_name,
                detail=detail,
            ) from None

    synced_at = datetime.now(UTC).isoformat()
    try:
        adopted = vault.store_pushed_value(
            storage_key,
            value,
            encryption_key=encryption_key,
            provider=provider_id,
            source=destination,
            synced_at=synced_at,
            expected_version=expected_local_version,
            expect_absent=expected_local_version is None,
        )
    except VaultConcurrentModificationError:
        detail = (
            "local vault entry changed before confirmation; newer local row preserved"
        )
        raise VaultPushError(
            f"{ident.target}.{ident.field}: remote {confirmed_outcome.value}, but {detail}",
            outcome=PushOutcome.CONFLICT,
            destination=destination,
            provider=provider_id,
            error_type=VaultConcurrentModificationError.__name__,
            detail=detail,
            remote_outcome=confirmed_outcome,
            local_conflict=True,
        ) from None
    return VaultPushResult(
        group=ident.target,
        field=ident.field,
        environment=env,
        destination=destination,
        provider=provider_id,
        outcome=confirmed_outcome.value,
        adopted=adopted,
        synced_at=synced_at,
    )
