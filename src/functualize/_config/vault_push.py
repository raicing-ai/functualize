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

from dataclasses import dataclass
from dataclasses import replace as replace_entry
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from functualize._config.manifest import SourceAnnotation, parse_annotation
from functualize._config.protocols import (
    RemoteProvider,
    ResolvedWriteProvider,
    WritableProvider,
    classify_write_exception,
)
from functualize._config.vault import (
    SecretsVault,
    VaultConcurrentModificationError,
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

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from functualize._config.vault_declarations import _IdentityResolver

__all__ = [
    "PushEntryResult",
    "PushOutcome",
    "PushPlan",
    "PushPlanEntry",
    "PushReport",
    "PushState",
    "execute_push",
    "inert_declaration_files",
    "other_environment_index",
    "plan_push",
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
            result.outcome in _OK_OUTCOMES for result in self.results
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
            else:
                # TRANSITIONAL(T4.1): remote creation via --to lands in Wave 4.
                planned_slots.append(
                    PushPlanEntry(
                        identity=ident,
                        storage_key=storage_key,
                        origin=origin,
                        state=PushState.NO_DECLARATION,
                        detail="no declaration",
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


def execute_push(
    plan: PushPlan,
    *,
    vault: SecretsVault,
    encryption_key: bytes,
    providers: Mapping[str, RemoteProvider],
    replace: bool = False,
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
