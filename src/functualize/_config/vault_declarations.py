"""Explicit, scoped remote-secret declarations from parsed config files."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from functualize._config.manifest import parse_annotation
from functualize._config.roles import BASE_SLOT, parse_slot
from functualize._primitives.vault_identity import VaultIdentity
from functualize._types.enums import ConfigFileRole
from functualize._types.naming import normalize_name

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from functualize._config.manifest import SourceAnnotation


class _IdentityResolver(Protocol):
    """Validates a parsed target against the app's declared schema."""

    def __call__(
        self,
        *,
        group: str | None = None,
        job: str | None = None,
        field: str,
        undeclared: bool = False,
    ) -> VaultIdentity: ...


_VAULT_SECRET_SECTION = "vault_secret"
_GROUP = "group"
_JOB = "job"
_FIELD = "field"
_SOURCE = "source"
_UNDECLARED = "undeclared"
_VAULT_SECRET_FIELDS = frozenset({_GROUP, _JOB, _FIELD, _SOURCE, _UNDECLARED})


class VaultDeclarationError(ValueError):
    """A declaration cannot safely identify one secret and its provider."""


@dataclass(frozen=True)
class VaultSecretDeclaration:
    """One provider source and its validated storage identity."""

    identity: VaultIdentity
    source: str
    location: str
    chain: tuple[SourceAnnotation, ...]
    undeclared: bool = False
    """The block opts in to an address no group options or job class declares."""


def parse_vault_declarations(
    per_file_values: Iterable[tuple[str, Mapping[str, Any]]],
) -> list[VaultSecretDeclaration]:
    """Read every block before any provider is contacted or vault is written.

    Parsing the individual files, instead of the merged config, retains both
    locations when two files declare the same identity.
    """
    declarations: list[VaultSecretDeclaration] = []
    locations: dict[VaultIdentity, str] = {}
    for path, config in per_file_values:
        slot = parse_slot(path)
        environment = slot or BASE_SLOT
        blocks = config.get(_VAULT_SECRET_SECTION, [])
        if not isinstance(blocks, list):
            raise VaultDeclarationError(
                f"{path}: [[vault_secret]] must be an array of tables"
            )
        for number, block in enumerate(blocks, start=1):
            location = f"{path}: [[vault_secret]] #{number}"
            if not isinstance(block, dict):
                raise VaultDeclarationError(f"{location}: expected a table")
            group, job = block.get(_GROUP), block.get(_JOB)
            field, source = block.get(_FIELD), block.get(_SOURCE)
            if group is None and job is None:
                raise VaultDeclarationError(
                    f"{location}: supply group, job, or both group and job"
                )
            if set(block) - _VAULT_SECRET_FIELDS:
                raise VaultDeclarationError(
                    f"{location}: unsupported key in declaration"
                )
            if (
                not isinstance(field, str)
                or not field
                or not isinstance(source, str)
                or not source
                or any(
                    not isinstance(value, str) or not value
                    for value in (group, job)
                    if value is not None
                )
            ):
                raise VaultDeclarationError(
                    f"{location}: target, field, and source must be nonempty strings"
                )
            undeclared = block.get(_UNDECLARED, False)
            if not isinstance(undeclared, bool):
                raise VaultDeclarationError(
                    f"{location}: undeclared must be true or false"
                )
            if isinstance(job, str) and "." in job:
                raise VaultDeclarationError(
                    f"{location}: job must be a leaf name; use group and job separately "
                    "(for example --group deploy --job web)"
                )
            assert isinstance(field, str) and isinstance(source, str)
            target = (
                f"{group}.{job}"
                if group is not None and job is not None
                else group
                if group is not None
                else job
            )
            assert isinstance(target, str)
            try:
                # Canonical, because that is the spelling resolution asks for.
                identity = (
                    VaultIdentity(
                        "job", normalize_name(target) or "", field, environment
                    )
                    if job is not None
                    else VaultIdentity.for_group(target, field, environment)
                )
            except ValueError as exc:
                raise VaultDeclarationError(f"{location}: {exc}") from exc
            try:
                chain = parse_annotation(source)
            except ValueError as exc:
                raise VaultDeclarationError(
                    f"{location}: invalid provider source"
                ) from exc
            if not chain:
                raise VaultDeclarationError(
                    f"{location}: source must use provider://reference syntax"
                )
            if identity in locations:
                raise VaultDeclarationError(
                    f"{location}: duplicate secret identity also declared in {locations[identity]}"
                )
            locations[identity] = location
            declarations.append(
                VaultSecretDeclaration(
                    identity, source, location, tuple(chain), undeclared
                )
            )
    return declarations


def active_declaration_files(
    sources: Iterable[Any],
) -> list[tuple[str, Mapping[str, Any]]]:
    """Collect ``(path, config)`` pairs from non-inert file sources.

    Walks ``sources`` in resolution order and drops files classified as
    ``ConfigFileRole.INERT`` so declarations belonging to inactive overlays
    are excluded.
    """
    files: list[tuple[str, Mapping[str, Any]]] = []
    for source in sources:
        if getattr(source, "source_type", None) != "file":
            continue
        infos = getattr(source, "file_infos", None)
        selected = (
            {info.path for info in infos if info.role is not ConfigFileRole.INERT}
            if infos is not None
            else None
        )
        files.extend(
            item
            for item in source.per_file_values
            if selected is None or item[0] in selected
        )
    return files


def declarations_for(
    files: Iterable[tuple[str, Mapping[str, Any]]],
    *,
    resolve_identity: _IdentityResolver | None = None,
) -> dict[str, VaultSecretDeclaration]:
    """Parse ``[[vault_secret]]`` blocks and index them by encoded identity.

    When ``resolve_identity`` is supplied, each declaration is validated and
    canonicalized through it before duplicate detection so syntactically
    different spellings that resolve to the same target are rejected before
    any provider call.
    """
    declarations = parse_vault_declarations(files)
    canonical: dict[str, VaultSecretDeclaration] = {}
    for declaration in declarations:
        identity = declaration.identity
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
                    undeclared=declaration.undeclared,
                )
            except ValueError as exc:
                hint = (
                    " If a job reads this address with `Vault.read`, add "
                    "`undeclared = true` to the block."
                    if identity.scope == "group"
                    and not declaration.undeclared
                    and getattr(exc, "reason", None)
                    in ("unknown_group", "unknown_field")
                    else ""
                )
                raise VaultDeclarationError(
                    f"{declaration.location}: {exc}{hint}"
                ) from exc
            encoded = VaultIdentity(
                validated.scope,
                validated.target,
                validated.field,
                identity.environment,
            ).encode()
        else:
            encoded = identity.encode()
        if encoded in canonical:
            raise VaultDeclarationError(
                f"{declaration.location}: duplicate secret identity"
            )
        canonical[encoded] = declaration
    return canonical
