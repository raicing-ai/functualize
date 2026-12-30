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
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from functualize._config.manifest import SourceAnnotation, parse_annotation
from functualize._config.protocols import (
    RemoteProvider,
    WritableProvider,
    classify_write_exception,
)
from functualize._config.vault import (
    SecretsVault,
    VaultError,
    VaultOrigin,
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
    origin: VaultOrigin
    state: PushState
    provider: str | None = None
    reference: str | None = None
    destination: str | None = None
    chain_addresses: tuple[str, ...] = ()
    declared_environments: tuple[str, ...] = ()
    error_type: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class PushPlan:
    """Command-style plan produced by :func:`plan_push` before any write."""

    environment: str
    entries: tuple[PushPlanEntry, ...]
    all_mode: bool = False

    @property
    def has_differs(self) -> bool:
        """Whether any entry in this plan differs from its remote value."""
        return any(entry.state is PushState.DIFFERS for entry in self.entries)

    @property
    def writable_entries(self) -> tuple[PushPlanEntry, ...]:
        """Entries whose destination is writable and compared."""
        return tuple(
            entry
            for entry in self.entries
            if entry.state in (PushState.NEW, PushState.SAME, PushState.DIFFERS)
        )


@dataclass(frozen=True)
class PushEntryResult:
    """Metadata-only outcome for one entry after :func:`execute_push`."""

    identity: VaultIdentity
    destination: str | None
    provider: str | None
    outcome: PushOutcome
    adopted: bool = False
    synced_at: str | None = None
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
                origin=VaultOrigin.DIRECT,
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
                origin=VaultOrigin.DIRECT,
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
                origin=VaultOrigin.DIRECT,
                state=PushState.INVALID_DESTINATION,
                destination=_format_annotation(only),
                detail="destination does not match the declared address",
            )
    return only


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

    Performs read-only ``current()`` comparisons on writable destinations and
    never writes locally or remotely.
    """
    env = active_environment.strip().casefold()
    others = other_environments or {}
    stored_by_key = {entry.key: entry for entry in vault.list_entries()}

    selected: list[tuple[VaultIdentity, str, VaultOrigin]] = []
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
            if entry is None:
                raise VaultError(
                    f"No vault entry stored for {ident.scope} "
                    f"{ident.target}.{ident.field} in environment {env!r}."
                )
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

    planned: list[PushPlanEntry] = []
    for ident, storage_key, origin in selected:
        decl = active_declarations.get(storage_key)
        if decl is None:
            other_envs = others.get((ident.scope, ident.target, ident.field), ())
            if other_envs:
                planned.append(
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
                planned.append(
                    PushPlanEntry(
                        identity=ident,
                        storage_key=storage_key,
                        origin=origin,
                        state=PushState.NO_DESTINATION,
                    )
                )
            else:
                # TRANSITIONAL(T4.1): remote creation via --to lands in Wave 4.
                planned.append(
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
            planned.append(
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
            planned.append(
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
            planned.append(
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
        if not provider.is_ready():
            planned.append(
                PushPlanEntry(
                    identity=ident,
                    storage_key=storage_key,
                    origin=origin,
                    state=PushState.FAILED,
                    provider=provider_id,
                    reference=reference,
                    destination=destination,
                    detail=f"{provider_id}: not ready",
                )
            )
            continue

        local_value = vault.get(storage_key, encryption_key=encryption_key)
        try:
            remote_value = provider.current(reference)
        except Exception as exc:  # noqa: BLE001 - provider may raise anything
            marker = classify_write_exception(exc)
            state = _MARKER_TO_STATE.get(marker, PushState.FAILED)
            exc_name = type(exc).__name__
            planned.append(
                PushPlanEntry(
                    identity=ident,
                    storage_key=storage_key,
                    origin=origin,
                    state=state,
                    provider=provider_id,
                    reference=reference,
                    destination=destination,
                    error_type=exc_name,
                    detail=f"{provider_id}: {state.value} ({exc_name})",
                )
            )
            continue

        if remote_value is None:
            state = PushState.NEW
        elif remote_value == local_value:
            state = PushState.SAME
        else:
            state = PushState.DIFFERS
        planned.append(
            PushPlanEntry(
                identity=ident,
                storage_key=storage_key,
                origin=origin,
                state=state,
                provider=provider_id,
                reference=reference,
                destination=destination,
            )
        )

    return PushPlan(environment=env, entries=tuple(planned), all_mode=all_mode)


def _confirm_local(
    vault: SecretsVault,
    entry: PushPlanEntry,
    *,
    provider_id: str,
    destination: str,
    synced_at: str,
) -> bool:
    """Adopt a direct entry or record a confirmed push on a provider entry."""
    if entry.origin is VaultOrigin.DIRECT:
        vault.adopt_provider(
            entry.storage_key,
            provider=provider_id,
            source=destination,
            synced_at=synced_at,
        )
        return True
    vault.record_push(
        entry.storage_key,
        provider=provider_id,
        source=destination,
        synced_at=synced_at,
    )
    return False


def _passthrough_result(entry: PushPlanEntry) -> PushEntryResult:
    outcome = _STATE_TO_OUTCOME.get(entry.state, PushOutcome.FAILED)
    return PushEntryResult(
        identity=entry.identity,
        destination=entry.destination,
        provider=entry.provider,
        outcome=outcome,
        chain_addresses=entry.chain_addresses,
        declared_environments=entry.declared_environments,
        error_type=entry.error_type,
        detail=entry.detail,
    )


def execute_push(
    plan: PushPlan,
    *,
    vault: SecretsVault,
    encryption_key: bytes,
    providers: Mapping[str, RemoteProvider],
    replace: bool = False,
) -> PushReport:
    """Execute a previously built :class:`PushPlan`.

    When ``replace`` is ``False`` and any entry in ``plan`` has state
    ``DIFFERS``, execution aborts immediately with zero remote writes and zero
    local vault mutations.
    """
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

    results: list[PushEntryResult] = []
    for entry in plan.entries:
        if entry.state not in (PushState.NEW, PushState.SAME, PushState.DIFFERS):
            results.append(_passthrough_result(entry))
            continue

        assert (
            entry.provider is not None
            and entry.reference is not None
            and entry.destination is not None
        )
        provider_id = entry.provider
        reference = entry.reference
        destination = entry.destination

        if entry.state is PushState.SAME:
            synced_at = datetime.now(UTC).isoformat()
            adopted = _confirm_local(
                vault,
                entry,
                provider_id=provider_id,
                destination=destination,
                synced_at=synced_at,
            )
            results.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=PushOutcome.UNCHANGED,
                    adopted=adopted,
                    synced_at=synced_at,
                )
            )
            continue

        provider = providers.get(provider_id)
        if provider is None:
            results.append(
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
            results.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=PushOutcome.NOT_WRITABLE,
                    detail=f"{provider_id}: not writable",
                )
            )
            continue
        if not provider.is_ready():
            results.append(
                PushEntryResult(
                    identity=entry.identity,
                    destination=destination,
                    provider=provider_id,
                    outcome=PushOutcome.FAILED,
                    detail=f"{provider_id}: not ready",
                )
            )
            continue

        local_value = vault.get(entry.storage_key, encryption_key=encryption_key)
        if local_value is None:
            raise VaultError(
                f"No vault entry stored for {entry.identity.scope} "
                f"{entry.identity.target}.{entry.identity.field} in environment "
                f"{plan.environment!r}."
            )
        try:
            provider.store(reference, local_value)
        except Exception as exc:  # noqa: BLE001 - provider may raise anything
            marker = classify_write_exception(exc)
            outcome = _MARKER_TO_OUTCOME.get(marker, PushOutcome.FAILED)
            exc_name = type(exc).__name__
            results.append(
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

        synced_at = datetime.now(UTC).isoformat()
        adopted = _confirm_local(
            vault,
            entry,
            provider_id=provider_id,
            destination=destination,
            synced_at=synced_at,
        )
        results.append(
            PushEntryResult(
                identity=entry.identity,
                destination=destination,
                provider=provider_id,
                outcome=(
                    PushOutcome.REPLACED
                    if entry.state is PushState.DIFFERS
                    else PushOutcome.PUSHED
                ),
                adopted=adopted,
                synced_at=synced_at,
            )
        )

    return PushReport(
        environment=plan.environment,
        results=tuple(results),
        aborted=False,
    )
