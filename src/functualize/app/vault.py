"""The public, delivery-neutral seam for the local secrets vault.

Everything ``func builtin vault`` does, available to a ``FunctualizeApp``
directly. The CLI is one caller of this module, not the place the behavior
lives — which is the difference between a feature about *the program* and one
about *how you reach the program* (``contributor/architecture/surface-boundary.md``).

Why this is a new module rather than more of ``app/utils.py``
-------------------------------------------------------------

``app/utils.py`` already exports 130 names across job schemas, packaging, group
tries, run views and the existing vault helpers. It is the repository's clearest
case of **divergent change**, and adding a feature's worth of lifecycle to it
would deepen exactly that. The existing ``vault_*`` names stay where they are —
they are public and nothing is renamed — and the new ones start somewhere they
can be read as a unit.

Why it must be here and not in ``_config``
------------------------------------------

Deciding whether ``--job deploy --field api_token`` is a real, eligible identity
needs the **job and group schema**; storing the value needs ``_config.vault``. Those live in different
peer layers, and the import-linter contract *Peer layers are independent* means
no module in ``_config`` may reach the schema. A public module may reach both,
so this is where the two meet — and it reaches the schema *through the app
object* rather than by importing ``_engine`` or ``_discovery``, so no new edge
appears in the dependency graph at all.

No value ever leaves here
-------------------------

Every report type below carries metadata only. That is enforced by a test that
reflects over the dataclass fields, so a later field cannot reintroduce
plaintext by being added carelessly.
"""

from __future__ import annotations

import logging
import signal
import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

# Re-exported, not re-defined. `_cli` may import only public API, so the
# delivery layer needs these names from somewhere public -- and there must
# be exactly one set of them, or a CLI `except` clause would silently stop
# catching what the store actually raises.
from functualize._config.vault import (
    VaultDecryptionError,
    VaultEntryExistsError,
    VaultEntryMissingError,
    VaultEntryUnreadableError,
    VaultError,
    VaultFormatError,
    VaultOrigin,
    VaultOriginConflictError,
)
from functualize._config.vault_push import (
    PushEntryResult,
    PushOutcome,
    PushPlan,
    PushPlanEntry,
    PushReport,
    PushState,
    VaultPublishDestination,
    VaultPushError,
    execute_push,
    inert_declaration_files,
    other_environment_index,
    plan_push,
    publish_destinations_for,
)
from functualize._primitives.vault_identity import SHARED_SLOT, VaultIdentity
from functualize._types.naming import normalize_name
from functualize._types.protocols import VaultPushResult

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

    from functualize._config.vault import SecretsVault
    from functualize._config.vault_key_resolver import KeyLookup, VaultKeyResolver

__all__ = [
    "PushEntryResult",
    "PushOutcome",
    "PushPlan",
    "PushPlanEntry",
    "PushReport",
    "PushState",
    "Readability",
    "VaultIdentity",
    "VaultInitReport",
    "VaultInspectionReport",
    "VaultMutationReport",
    "VaultDecryptionError",
    "VaultEntryExistsError",
    "VaultEntryMissingError",
    "VaultEntryUnreadableError",
    "VaultError",
    "VaultFormatError",
    "VaultOrigin",
    "VaultOriginConflictError",
    "VaultKeySourceError",
    "VaultKeyState",
    "VaultKeyStatus",
    "UnlockAbandonedError",
    "VaultPathError",
    "VaultPublishDestination",
    "VaultPushError",
    "VaultPushResult",
    "vault_execute_push",
    "vault_init",
    "vault_inspect",
    "vault_key_state",
    "vault_plan_push",
    "vault_publish_destinations",
    "vault_push",
    "vault_put",
    "vault_require_key",
    "vault_supersede_synced",
    "vault_remove",
    "vault_unlock",
    "WinningSource",
    "resolve_vault_identity",
]


logger = logging.getLogger(__name__)


class VaultKeyStatus(StrEnum):
    """Whether a run would get the vault key right now (contracts §9)."""

    UNLOCKED = "unlocked"
    LOCKED = "locked"
    UNKNOWN = "unknown"
    """The keyring cannot say, or the probe hit its time cap."""

    NO_KEYRING = "no_keyring"
    NOT_APPLICABLE = "not_applicable"
    """This project has no vault file, so there is nothing to open."""


@dataclass(frozen=True, slots=True)
class VaultKeyState:
    """The answer of :func:`vault_key_state`. Never carries the key."""

    status: VaultKeyStatus
    source: str | None = None
    """``"env"``, the keyring adapter's name, or None."""

    key_stored: bool | None = None
    """On an unlocked keyring: is the vault key entry there? None if unknown."""


class Readability(StrEnum):
    """Whether a stored entry can be opened, and why not when it cannot.

    ``WRONG_KEY`` rather than "decryption failed": the answer comes from the
    store's key check value, so what is actually known is that *this key does
    not open this store* — no stored secret was decrypted to find out.
    """

    READABLE = "readable"
    KEY_UNAVAILABLE = "key_unavailable"
    WRONG_KEY = "wrong_key"
    ABSENT = "absent"


class WinningSource(StrEnum):
    """Which layer of the resolution chain would supply this field today."""

    OVERRIDE = "override"
    CLI = "cli"
    VAULT = "vault"
    ENV = "env"
    FILE = "file"
    DEFAULT = "default"
    MISSING = "missing"
    UNKNOWN = "unknown"
    """Inspect found nothing declared that settles it."""


class VaultPathError(ValueError):
    """An identity does not name a field the vault could ever supply.

    Carries a stable ``reason`` so a delivery surface can classify the failure
    without parsing prose. The message is safe to print: it names the scope,
    target and field and what is wrong with them, never a candidate value.
    ``path`` is a readable label for the identity, not a storage key.
    """

    def __init__(self, reason: str, message: str, *, path: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.path = path


@dataclass(frozen=True)
class VaultInitReport:
    """What ``vault_init`` did. Never the key."""

    key_provider: str
    created: bool
    """``False`` means an existing key was found or validated, and **nothing
    was written anywhere** — the ``--key-source env`` case. Surfaces must say
    which of the two happened rather than a generic "initialized"."""

    key_scope: str = "user"
    """One key opens every project's vault (ADR-023 §4). Stated in the report
    because "initialized" otherwise reads as per-project."""


@dataclass(frozen=True)
class VaultMutationReport:
    """The outcome of a write or a removal. Carries no value."""

    identity: VaultIdentity
    origin: VaultOrigin | None
    created: bool = False
    replaced: bool = False
    removed: bool = False
    updated_at: datetime | None = None
    warning: str | None = None
    """Set only when a *direct* entry was removed, because that is the only
    kind with no upstream copy. A provider entry comes back on the next sync,
    so warning about it would be noise that teaches people to ignore it."""


@dataclass(frozen=True)
class VaultInspectionReport:
    """Everything known about an identity without holding its value."""

    identity: VaultIdentity
    eligible: bool
    exists: bool
    origin: VaultOrigin | None = None
    provider: str | None = None
    reference: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    synced_at: datetime | None = None
    key_provider: str | None = None
    readability: Readability = Readability.ABSENT
    stale: bool | None = None
    winning_source: WinningSource = WinningSource.MISSING
    mismatch: str | None = None
    """How the stored entry differs from what is declared, or None if it matches:
    ``no_declared_field``, ``plain_field`` (declared, but not secret),
    ``group_field`` (a class job, whose fields are read at its group) or
    ``other_environment`` (not the active one).

    Never proof that the entry is unused: code can name any address, with
    ``rc.config.get_model(Model, section=...)``, plugin config or ``Vault.read``.
    So ``winning_source`` is ``UNKNOWN`` whenever this is set."""


def resolve_vault_identity(
    app: Any,
    *,
    group: str | None = None,
    job: str | None = None,
    field: str,
    undeclared: bool = False,
) -> VaultIdentity:
    """Validate a group, a leaf job, or a job within a group.

    Args:
        app: The app whose declarations are checked.
        group: A group path, or an address a job reads with ``Vault.read``.
        job: A leaf job name.
        field: The secret field's name.
        undeclared: Accept a group address or field that nothing declares. A
            job may decide the address it reads while it runs, so no
            declaration can exist for it. A field declared without the secret
            marker, here or in a known group below, is still refused, because
            it would never receive the value.
    """
    if group is None and job is None:
        raise VaultPathError(
            "scope_required",
            "Supply --group, --job, or both --group and --job.",
            path=_label(
                "group" if group is not None else "job", group or job or "", field
            ),
        )
    if not field.strip():
        raise VaultPathError(
            "unknown_field",
            "A field name is required.",
            path=_label("", group or job or "", ""),
        )
    if job is not None and "." in job:
        raise VaultPathError(
            "dotted_job",
            "--job must be a leaf name; use --group deploy --job web.",
            path=_label("job", job, field),
        )
    if undeclared and job is not None:
        raise VaultPathError(
            "undeclared_job",
            "Only a group address can be undeclared. A job entry is read "
            "through that job's own config field, so the field must exist.",
            path=_label("job", job, field),
        )
    if job is None:
        assert group is not None
        label = _label("group", group, field)
        spec = app.get_group_options_spec(group)
        if undeclared and (
            spec is None or _match_field(list(spec.fields), field) is None
        ):
            return _undeclared_identity(app, group, field, label)
        if spec is None:
            raise VaultPathError(
                "unknown_group",
                f"No group options are declared for group {group!r}. "
                f"Run `func builtin info jobs` to see what is available.",
                path=label,
            )
        match = _match_field(list(spec.fields), field)
        if match is None:
            raise VaultPathError(
                "unknown_field",
                f"Group {spec.group!r} has no option {field!r}.",
                path=label,
            )
        if not match.secret:
            raise VaultPathError(
                "field_not_secret",
                f"Group {spec.group!r} option {match.name!r} is not secret. The "
                f"vault stores only fields declared Secret[str] (or marked "
                f"secret), so that a value can never be stored somewhere it "
                f"would later be printed.",
                path=label,
            )
        return VaultIdentity("group", spec.group, match.name)

    assert job is not None
    target = f"{group}.{job}" if group is not None else job
    label = (
        f"--group {group} --job {job} --field {field}"
        if group is not None
        else _label("job", job, field)
    )
    descriptor = _resolve_job(app, target, label)
    match = _resolve_field(descriptor, field, label)
    return VaultIdentity("job", _descriptor_name(descriptor), match.name)


def _undeclared_identity(
    app: Any, address: str, field: str, label: str
) -> VaultIdentity:
    """The identity of an address nothing declares, or why it is refused."""
    # Checked on the stored spelling: normalization turns a full-width dot into
    # a separator and strips a segment of underscores to nothing.
    target = normalize_name(address) or ""
    if not all(part.strip() for part in target.split(".")):
        raise VaultPathError(
            "malformed_group",
            f"Group address {address!r} has an empty segment.",
            path=label,
        )
    identity = VaultIdentity.for_group(address, field)
    # Help against a mistake, not protection: a plain field never receives a
    # vault value, so one found here would not get what is about to be stored.
    # Only groups that discovery already knows are asked; nothing is imported.
    known = {
        ".".join(parts[:depth])
        for parts in (_descriptor_name(job).split(".") for job in app.get_jobs())
        for depth in range(1, len(parts))
    }
    for group in sorted(known):
        if not group.startswith(f"{target}."):
            continue
        spec = app.get_group_options_spec(group)
        match = _match_field(list(spec.fields), field) if spec is not None else None
        if match is not None and not match.secret:
            raise VaultPathError(
                "field_not_secret",
                f"Group {group!r} inherits from {target!r}, but declares "
                f"{match.name!r} without a secret marker, so it would not receive "
                f"the value. Declare that field Secret[str], or choose another "
                f"name.",
                path=label,
            )
    return identity


def _label(scope: str, target: str, field: str) -> str:
    """A readable identity for errors; never parsed and never a storage key."""
    parts = [
        f"--{scope} {target}" if scope else target,
        f"--field {field}" if field else "",
    ]
    return " ".join(part for part in parts if part)


def _revalidate(
    app: Any, identity: VaultIdentity, *, undeclared: bool = False
) -> VaultIdentity:
    """Check an identity a caller built, returning its canonical spelling."""
    if identity.scope == "job" and "." in identity.target:
        group, job = identity.target.rsplit(".", 1)
        return resolve_vault_identity(
            app, group=group, job=job, field=identity.field, undeclared=undeclared
        )
    return resolve_vault_identity(
        app,
        group=identity.target if identity.scope == "group" else None,
        job=identity.target if identity.scope == "job" else None,
        field=identity.field,
        undeclared=undeclared,
    )


def _stored_spelling(identity: VaultIdentity) -> VaultIdentity:
    """How the name as typed would be stored, whatever is declared today."""
    if identity.scope == "group":
        return VaultIdentity.for_group(
            identity.target, identity.field, identity.environment
        )
    return VaultIdentity(
        "job",
        normalize_name(identity.target) or identity.target,
        identity.field.replace("-", "_"),
        identity.environment,
    )


def _is_other_job(typed: VaultIdentity, resolved: VaultIdentity) -> bool:
    """Whether a short name was completed: ``d`` found the job ``deploy.d``.

    Handy when storing. But ``d`` may also have been a job of its own once, and
    its entry is still stored under that name.
    """
    return typed.scope == "job" and normalize_name(typed.target) != normalize_name(
        resolved.target
    )


def _active_identity(app: Any, identity: VaultIdentity) -> VaultIdentity:
    """Give a validated target the slot selected by the booted app."""
    return VaultIdentity(
        identity.scope,
        identity.target,
        identity.field,
        app.configuration.active_environment(),
    )


def _mismatch(
    app: Any, stored: VaultIdentity, refusal: str | None, active: str
) -> str | None:
    """How a stored entry differs from what is declared, or None."""
    from functualize._types.functualize_settings import SHELL_SUDO_PASSWORD

    if stored.environment not in (SHARED_SLOT, active.casefold()):
        return "other_environment"
    if refusal == "field_not_secret":
        return "plain_field"
    if (stored.scope, stored.target, stored.field) == (
        "job",
        SHELL_SUDO_PASSWORD.section,
        SHELL_SUDO_PASSWORD.key,
    ):
        return None
    if refusal is not None:
        return "no_declared_field"
    if stored.scope != "job":
        return None
    descriptor = app.get_job(stored.target)
    return "group_field" if getattr(descriptor, "owner_class", None) else None


def _descriptor_name(descriptor: Any) -> str:
    return str(getattr(descriptor, "name", ""))


def _resolve_job(app: Any, job_part: str, path: str) -> Any:
    """Find the one job a ``--job`` target names.

    Uses the app's own lookup and then the repository's single naming policy,
    so ``build_wheel`` reaches the registered ``build-wheel`` exactly as it does
    everywhere else. A second resolver here would be a fourth spelling of the
    same question.
    """
    from functualize.app.utils import resolve_name

    descriptor = app.get_job(job_part)
    if descriptor is not None:
        return descriptor

    known = [str(d.name) for d in app.get_jobs()]
    try:
        resolved = resolve_name(job_part, known)
    except Exception as exc:
        raise VaultPathError(
            "unknown_job",
            f"No job named {job_part!r}. "
            f"Run `func builtin info jobs` to see what is available.",
            path=path,
        ) from exc

    descriptor = app.get_job(resolved)
    if descriptor is None:  # pragma: no cover - resolve_name just found it
        raise VaultPathError(
            "unknown_job",
            f"No job named {job_part!r}.",
            path=path,
        )
    return descriptor


def _resolve_field(descriptor: Any, field_part: str, path: str) -> Any:
    """Find an eligible config field, or explain precisely why there is none.

    Three refusals, deliberately distinct, because they send the reader
    somewhere different: the field does not exist, it exists but is not
    sensitive, or it is sensitive but lives somewhere the vault could never
    reach it.
    """
    config_fields = list(getattr(descriptor, "config_fields", None) or [])
    parameters = list(getattr(descriptor, "parameters", None) or [])

    # The published schema is `config_fields or parameters`, so a job with no
    # config model publishes its signature. Those fields are bound from the
    # invocation, never from the resolution chain, so a secret one is
    # addressable and undeliverable -- the distinction this check exists for.
    from_model = [f for f in config_fields if getattr(f, "from_config_model", False)]

    match = _match_field(from_model, field_part)
    if match is not None:
        if not getattr(match, "secret", False):
            raise VaultPathError(
                "field_not_secret",
                f"Job {_descriptor_name(descriptor)!r} config field "
                f"{match.name!r} is not secret. The vault stores only fields "
                f"declared Secret[str] (or marked secret), so that a value can "
                f"never be stored somewhere it would later be printed.",
                path=path,
            )
        return match

    stray = _match_field(parameters, field_part) or _match_field(
        config_fields, field_part
    )
    if stray is not None:
        raise VaultPathError(
            "field_not_config_model",
            f"Job {_descriptor_name(descriptor)!r} field {field_part!r} is a "
            f"job *parameter*, not a config field. Parameters "
            f"are supplied per invocation and never read from the resolution "
            f"chain, so a value stored here could never reach the job. Move it "
            f"to the job's config model to make it vault-backed.",
            path=path,
        )

    raise VaultPathError(
        "unknown_field",
        f"{_descriptor_name(descriptor)!r} has no field {field_part!r}. "
        f"Run `func builtin info jobs` to see its inputs.",
        path=path,
    )


def _match_field(fields: list[Any], wanted: str) -> Any | None:
    """Match a field name, accepting the CLI's spelling of it.

    The chain is keyed on the *model* field name (``api_token``) while the flag
    a user types is ``--api-token``. Accepting both and reporting the canonical
    one costs a normalization and saves a class of "I typed exactly what the
    help said" confusion.
    """
    normalized = wanted.replace("-", "_")
    for field in fields:
        name = str(getattr(field, "name", ""))
        if name in (wanted, normalized):
            return field
    return None


class VaultKeySourceError(RuntimeError):
    """No key source could do what was asked, and why.

    Carries a stable ``reason`` so a delivery surface classifies without
    parsing prose, and a message that teaches: on a stock install this is the
    first thing a user meets, so it names *both* routes forward rather than
    only the one that happens to be unavailable.
    """

    #: ``key_unavailable`` was once the reason for every keyless state. It is
    #: kept as a spelling a caller may still pass, and means ``no_keyring`` —
    #: the one of the three outcomes it can honestly still describe.
    _LEGACY_REASONS: dict[str, str] = {"key_unavailable": "no_keyring"}  # noqa: RUF012

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = self._LEGACY_REASONS.get(reason, reason)


def vault_init(
    *, key_source: str | None = None, cwd: str | Path | None = None
) -> VaultInitReport:
    """Ensure a vault key exists, without ever showing it.

    Takes **no app**: the shipped providers are user-scoped (ADR-023 §4), so
    there is no discovery to run and this is done once per machine rather than
    once per project.

    It does still resolve a ``project_id``, cheaply and without booting, and
    hands it to the provider. Both shipped providers ignore it — but key scope
    is a *provider's* choice, and a third-party KMS may legitimately hold one
    key per project. Passing a placeholder would quietly break exactly those.

    Args:
        key_source: A provider identifier such as ``"env"`` or ``"keychain"``.
            ``None`` picks the first available one, non-interactive first —
            the ordering ADR-016 §5 made part of the contract, because
            reversed, an unattended run blocks on a prompt nobody can answer.
        cwd: Where to resolve the project from. Defaults to the working
            directory.

    Returns:
        A report naming the provider and whether a key was **created**.
        ``created=False`` means one already existed or was merely validated —
        the ``--key-source env`` case, where nothing is written anywhere.

    Raises:
        VaultKeySourceError: No usable source. Never falls back to printing a
            key: ``keygen`` exists for that and is explicitly the operator's to
            place.

    Writes nothing to the vault file. The key check value is written by the
    first *store* write, so ``vault_init(key_source="env")`` is genuinely
    read-only and the vault file still appears on first write.
    """
    from functualize._config.vault_keys import default_providers

    project_id = _project_id(cwd)
    providers = list(default_providers())

    if key_source is not None:
        chosen = next((p for p in providers if p.identifier() == key_source), None)
        if chosen is None:
            known = ", ".join(sorted(p.identifier() for p in providers))
            raise VaultKeySourceError(
                "unknown_key_source",
                f"No key source named {key_source!r}. Available: {known}.",
            )
        return _init_with(chosen, project_id)

    for provider in _non_interactive_first(providers):
        if not provider.is_available():
            continue
        return _init_with(provider, project_id)

    raise VaultKeySourceError("key_source_unavailable", _NO_KEY_STORE_MESSAGE)


def _non_interactive_first(providers: list[Any]) -> list[Any]:
    """Two passes rather than a sort, matching `resolve_vault_key`.

    An interactive provider must not be consulted merely because it sorted
    first; the split is the contract, not a tiebreak.
    """
    return [p for p in providers if not p.interactive()] + [
        p for p in providers if p.interactive()
    ]


def _project_id(cwd: str | Path | None) -> str:
    """This project's identity, without booting anything."""
    from functualize._config.vault_paths import project_root_for
    from functualize._primitives.locator import compute_project_id

    return compute_project_id(str(project_root_for(cwd)))


#: What a stock install meets first, so it teaches both routes rather than
#: naming only the one that is missing. `keyring` is an optional extra, and the
#: environment route needs no install at all.
_NO_KEY_STORE_MESSAGE = (
    "No key store is available on this machine.\n\n"
    "Two ways forward:\n\n"
    "  pip install 'functualize[keychain]'\n"
    "     then re-run this command\n\n"
    "  func builtin vault keygen\n"
    "     export FUNCTUALIZE_VAULT_KEY=<it>\n"
    "     func builtin vault init --key-source env"
)


def _init_with(provider: Any, project_id: str) -> VaultInitReport:
    """Create or validate through one provider, reporting which happened."""
    from functualize._config.vault import (
        KeyringLockedError,
        KeyringUnavailableError,
        KeyringUnverifiedError,
    )
    from functualize.plugin import VaultKeyInitializer

    identifier = provider.identifier()

    try:
        existing = provider.get_key(project_id)
    except (KeyringLockedError, KeyringUnavailableError):
        # Locked, or a backend a run may not read: not "no key". The
        # initializer below says which, and never prompts either: only
        # `vault unlock` asks a keyring to unlock (spec B4').
        existing = None
    if existing is not None:
        # Idempotent, and honest about it: nothing was written, so the report
        # must not say "created". `--key-source env` always lands here, which
        # is what makes it a pure preflight.
        return VaultInitReport(key_provider=identifier, created=False)

    if not isinstance(provider, VaultKeyInitializer):
        detail = (
            "Run `func builtin vault keygen` and export $FUNCTUALIZE_VAULT_KEY."
            if identifier == "env"
            else _NO_KEY_STORE_MESSAGE
        )
        raise VaultKeySourceError(
            "key_source_not_initializable",
            f"The {identifier!r} key source can only read a key, not create "
            f"one — only you can set it. {detail}",
        )

    if not provider.is_available():
        raise VaultKeySourceError(
            "key_source_unavailable",
            f"The {identifier!r} key source is not available here.\n\n"
            f"{_NO_KEY_STORE_MESSAGE}",
        )

    try:
        provider.initialize_key(project_id)
    except KeyringLockedError as exc:
        raise VaultKeySourceError("key_locked", str(exc)) from exc
    except KeyringUnverifiedError as exc:
        raise VaultKeySourceError("key_unverified", str(exc)) from exc
    except KeyringUnavailableError as exc:
        raise VaultKeySourceError("no_keyring", str(exc)) from exc
    return VaultInitReport(key_provider=identifier, created=True)


def _open_store(cwd: str | Path | None = None) -> SecretsVault:
    """This project's store.

    Annotated concretely rather than as ``Any``. The verify phase's orphan scan
    resolves call targets through return types, and an ``Any`` here made
    ``SecretsVault.delete`` look like it had no production caller at all — the
    scan is a repo discipline, so blinding it has a real cost.
    """
    from functualize._config.vault import SecretsVault
    from functualize._config.vault_paths import vault_path_for_project

    return SecretsVault(vault_path_for_project(cwd))


def _key_failure(lookup: KeyLookup, *, timeout: float | None) -> VaultKeySourceError:
    """The refusal for a lookup that found no key — the one message (spec B3)."""
    from functualize._config.vault_key_resolver import KeyStatus, describe_key_failure

    reasons = {
        KeyStatus.LOCKED: "key_locked",
        KeyStatus.NO_KEYRING: "no_keyring",
        KeyStatus.NOT_STORED: "key_not_stored",
        KeyStatus.UNVERIFIED: "key_unverified",
    }
    return VaultKeySourceError(
        reasons.get(lookup.status, "no_keyring"),
        describe_key_failure(lookup, timeout=timeout if lookup.timed_out else None),
    )


def _resolve_key(app: Any = None, cwd: str | Path | None = None) -> KeyLookup:
    """The vault key, behind the configured deadline, or a refusal saying why.

    Bounded like a job run (``vault put`` also runs from scripts, where an
    unbounded wait is the hang this exists to remove); only
    :func:`vault_unlock` waits without a limit.
    """
    from functualize._config.vault import app_keyring_timeout
    from functualize._config.vault_key_resolver import (
        KeyAccess,
        KeyStatus,
        resolve_vault_key,
    )

    timeout = app_keyring_timeout(app)
    lookup = resolve_vault_key(
        _project_id(cwd), access=KeyAccess.BOUNDED, timeout=timeout
    )
    if lookup.status is not KeyStatus.FOUND:
        raise _key_failure(lookup, timeout=timeout)
    return lookup


class UnlockAbandonedError(VaultKeySourceError):
    """``vault_unlock`` was interrupted twice while the unlock prompt was open.

    The keyring's prompt is left to the keyring daemon. Ending an active
    prompt from the client side can make some keyring daemons misbehave until
    they restart, which is why the first interrupt only warns.
    """


#: The guidance logged on the first interrupt while the prompt is open.
_WAITING_NOTICE = (
    "Waiting for the keyring's unlock prompt — answer or cancel it there. "
    "Interrupt again to stop waiting; the keyring may then misbehave until "
    "it is restarted."
)


def vault_unlock(app: Any = None, cwd: str | Path | None = None) -> KeyLookup:
    """Ask the keyring to unlock, and wait — with no deadline — for its outcome.

    The one operation that may show the keyring's own unlock dialog. Run by a
    person, it waits for the dialog to be answered or cancelled there, and
    never cancels it from this side: ending an active prompt from the client
    can crash some keyring daemons. functualize unlocks nothing of its own and
    keeps nothing — the keyring decides how long it stays unlocked, and every
    later run reads it silently while it does.

    **Interrupts.** While the prompt is open, the first SIGINT or SIGTERM logs
    a warning and keeps waiting; a second raises
    :class:`UnlockAbandonedError`. The previous signal handlers are restored
    either way. Off the main thread no handlers are installed.

    Args:
        app: Accepted for symmetry with the sibling functions; the wait has no
            deadline, so no timeout setting is read.
        cwd: Where to resolve the project from.

    Returns:
        The outcome, naming the provider that answered and, in
        ``unlock_how``, whether the keyring was already unlocked, unlocked now,
        or had nothing to unlock. **The key itself is stripped** — this
        function never returns, prints or logs it.

    Raises:
        VaultKeySourceError: No key could be had. ``reason`` is ``cancelled``
            (cancelled in the dialog), ``no_prompt`` (no dialog appeared),
            ``key_locked``, ``no_keyring`` or ``key_not_stored``.
        UnlockAbandonedError: Interrupted twice while the prompt was open.
    """
    from functualize._config.vault_key_resolver import KeyLookup, KeyStatus

    lookup = _wait_for_unlock(_project_id(cwd))
    if lookup.status is not KeyStatus.FOUND:
        raise _unlock_failure(lookup)
    return KeyLookup(
        KeyStatus.FOUND,
        provider_id=lookup.provider_id,
        waited=lookup.waited,
        unlock_how=lookup.unlock_how,
    )


def _wait_for_unlock(project_id: str) -> KeyLookup:
    """Run the foreground lookup, holding on the first interrupt."""
    from functualize._config.vault_key_resolver import KeyAccess, resolve_vault_key

    done = threading.Event()
    result: list[KeyLookup] = []
    error: list[BaseException] = []

    def run() -> None:
        try:
            result.append(resolve_vault_key(project_id, access=KeyAccess.FOREGROUND))
        except BaseException as exc:  # noqa: BLE001 - re-raised on the caller
            error.append(exc)
        finally:
            done.set()

    interrupts = 0

    def on_signal(signum: int, frame: object) -> None:
        nonlocal interrupts
        interrupts += 1
        if interrupts == 1:
            logger.warning(_WAITING_NOTICE)

    previous: dict[int, Any] = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, on_signal)
    worker = threading.Thread(target=run, daemon=True, name="functualize-vault-unlock")
    worker.start()
    try:
        while not done.wait(0.1):
            if interrupts >= 2:
                raise UnlockAbandonedError(
                    "unlock_abandoned",
                    "Stopped waiting for the keyring's unlock prompt. If the "
                    "keyring misbehaves now (no dialog, or everything locked "
                    "again), restart it by logging out and back in.",
                )
    finally:
        for restored, handler in previous.items():
            signal.signal(restored, handler)
    if error:
        raise error[0]
    return result[0]


def _unlock_failure(lookup: KeyLookup) -> VaultKeySourceError:
    """The refusal for a ``vault unlock`` that ended without a key."""
    from functualize._config.vault_keyring import UnlockHow

    if lookup.unlock_how is UnlockHow.CANCELLED:
        return VaultKeySourceError(
            "cancelled",
            "The unlock was cancelled in the keyring's dialog. Run "
            "`func builtin vault unlock` again when you are ready.",
        )
    if lookup.unlock_how is UnlockHow.NO_PROMPT:
        return VaultKeySourceError(
            "no_prompt",
            "The keyring was asked to unlock, but no unlock dialog appeared. "
            "Its service may need a restart (log out and back in), or set "
            "`FUNCTUALIZE_VAULT_KEY` instead.",
        )
    return _key_failure(lookup, timeout=None)


#: How long a diagnostic (`inspect`, `status`) waits on a hung keyring.
_DIAGNOSTIC_READ_SECONDS = 2.0


def vault_key_state(app: Any = None, cwd: str | Path | None = None) -> VaultKeyState:
    """Whether a run would get the vault key now — never prompting (spec B8).

    Never prompts, never unlocks, never reads the secret, never raises (a
    failure is ``UNKNOWN``), and answers within about 250 ms. With
    ``$FUNCTUALIZE_VAULT_KEY`` set it answers ``UNLOCKED`` from ``"env"``
    without touching a keyring. The answer is cached for a couple of seconds
    on the app's own key resolver, so a surface that polls it — the TUI status
    bar — costs one probe per window.

    Args:
        app: The app whose vault this is, when there is one; its resolver's
            cache is used. Without it a fresh resolver answers, uncached.
        cwd: Where to resolve the project from.
    """
    try:
        from functualize._config.vault_paths import vault_path_for_project

        if not vault_path_for_project(cwd).exists():
            return VaultKeyState(VaultKeyStatus.NOT_APPLICABLE)
        state = _resolver_for(app, cwd).key_state()
    except Exception:  # noqa: BLE001 - a state probe never raises
        return VaultKeyState(VaultKeyStatus.UNKNOWN)
    if not state.reachable:
        return VaultKeyState(VaultKeyStatus.NO_KEYRING)
    return VaultKeyState(
        VaultKeyStatus(state.availability.value),
        source=state.source,
        key_stored=state.key_stored,
    )


def _resolver_for(app: Any, cwd: str | Path | None) -> VaultKeyResolver:
    """The app's own key resolver when it has a vault source, else a fresh one."""
    from functualize._config.vault_key_resolver import VaultKeyResolver

    chain = getattr(app, "_resolution_chain", None)
    for source in getattr(chain, "sources", None) or ():
        resolver = getattr(source, "resolver", None)
        if isinstance(resolver, VaultKeyResolver):
            return resolver
    return VaultKeyResolver(_project_id(cwd))


def _found_key(lookup: KeyLookup) -> bytes:
    """The key of a FOUND lookup — narrowed once rather than asserted per site."""
    if lookup.key is None:
        msg = "a FOUND key lookup carried no key"
        raise VaultKeySourceError("no_keyring", msg)
    return lookup.key


def vault_put(
    app: Any,
    identity: VaultIdentity,
    value: str,
    *,
    replace: bool = False,
    undeclared: bool = False,
    cwd: str | Path | None = None,
) -> VaultMutationReport:
    """Store one value against a scoped identity.

    Args:
        app: A booted app, for the schema the identity is checked against.
        identity: The scope, target and field. Validated *before* anything
            else happens.
        value: The plaintext. Never logged, never returned, never in a report.
        replace: Permit overwriting an existing direct entry.
        undeclared: Accept a group address nothing declares; see
            :func:`resolve_vault_identity`.
        cwd: Project directory. Defaults to the working directory.

    Raises:
        VaultPathError: The identity names nothing the vault could supply.
        VaultKeySourceError: No key is available to encrypt with.
        VaultEntryExistsError: An entry exists and ``replace`` is False.
        VaultOriginConflictError: A provider entry holds this identity. Changing
            what wrote an entry is never a side effect of writing it.

    The caller is expected to have validated the identity with
    :func:`resolve_vault_identity` before collecting ``value`` — a typo must
    not cost someone the secret they already typed. This re-validates anyway,
    because a public function cannot assume its caller did.
    """
    resolved = _active_identity(app, _revalidate(app, identity, undeclared=undeclared))
    resolution = _resolve_key(app, cwd)
    store = _open_store(cwd)

    key = resolved.encode()
    existed = any(e.key == key for e in store.list_entries())
    store.put(
        key,
        value,
        encryption_key=_found_key(resolution),
        origin=VaultOrigin.DIRECT,
        replace=replace,
    )
    entry = next(e for e in store.list_entries() if e.key == key)
    return VaultMutationReport(
        identity=resolved,
        origin=entry.origin,
        created=not existed,
        replaced=existed,
        updated_at=entry.updated_at,
    )


def vault_supersede_synced(
    app: Any,
    identity: VaultIdentity,
    value: str,
    *,
    cwd: str | Path | None = None,
) -> VaultMutationReport:
    """Replace an entry ``vault sync`` wrote with a direct value.

    The one sanctioned way to change what wrote an entry, used by redeem when
    the receiver ticks a ``(synced from …)`` row. The identity is validated
    and given the active environment exactly as :func:`vault_put` does.

    Consequence the caller must have shown: the entry is direct from now on,
    so ``vault sync`` refuses this identity until it is removed (ADR-023 §3).

    Raises:
        VaultPathError: The identity names nothing the vault could supply.
        VaultKeySourceError: No key is available to encrypt with.
        VaultError: No provider entry holds this identity.
    """
    resolved = _active_identity(app, _revalidate(app, identity))
    resolution = _resolve_key(app, cwd)
    store = _open_store(cwd)

    key = resolved.encode()
    store.supersede(key, value, encryption_key=_found_key(resolution))
    entry = next(e for e in store.list_entries() if e.key == key)
    return VaultMutationReport(
        identity=resolved,
        origin=entry.origin,
        created=False,
        replaced=True,
        updated_at=entry.updated_at,
    )


def vault_require_key(app: Any = None, *, cwd: str | Path | None = None) -> None:
    """Refuse now if a write would find no vault key; otherwise do nothing.

    Silent and bounded, like every run's key read — it never prompts and never
    asks a keyring to unlock (ADR-016 §5). Redeem calls it before a share is
    redeemed, so a locked keyring costs the receiver nothing: the redemption
    that could not have been stored is never consumed.

    Raises:
        VaultKeySourceError: The lookup found no key; ``reason`` and message
            are the lookup's own (``key_locked``, ``no_keyring``, …).
    """
    _resolve_key(app, cwd)


def _read_value(
    app: Any, identity: VaultIdentity, *, cwd: str | Path | None = None
) -> str:
    """The stored plaintext for ``identity`` in the active environment.

    **Private on purpose** (maintainer decision 2026-11-01): there is no public
    plaintext read. Its one caller is ``app.vault_handoff``, which seals the
    value straight into a share envelope and never prints it.

    Raises:
        VaultPathError: The identity names nothing the vault could supply, or
            nothing is stored for it in the active environment
            (``reason="not_stored"``).
        VaultKeySourceError: No key is available to decrypt with.
    """
    resolved = _active_identity(app, _revalidate(app, identity))
    resolution = _resolve_key(app, cwd)
    value = _open_store(cwd).get(
        resolved.encode(), encryption_key=_found_key(resolution)
    )
    if value is None:
        raise VaultPathError(
            "not_stored",
            "Nothing is stored for this entry in the active environment.",
            path=_label(resolved.scope, resolved.target, resolved.field),
        )
    return value


def vault_remove(
    app: Any, identity: VaultIdentity, *, cwd: str | Path | None = None
) -> VaultMutationReport:
    """Remove one entry of either origin. Needs no vault key.

    Args:
        app: Used only to canonicalize ``identity``. One that does **not**
            resolve is still attempted literally — see below.
        identity: The scope, target and field of the entry. Without an
            environment, only the active environment's entry is removed. The
            entry shared by all environments is removed only when ``environment``
            is ``base``. A name that code declares is canonicalized before it is
            looked up, also when the identity was decoded from a stored key.
        cwd: Project directory.

    Returns:
        What was removed. ``removed=False`` with ``origin=None`` when nothing
        was there, which is success: asking for something gone to be gone has
        been satisfied.

    **An unresolvable identity is not refused.** This is the recovery command, and
    the entries most needing removal are the ones whose job has since been
    renamed or deleted — validating against the current schema would make the
    orphans it exists to clear unreachable. An identity that resolves is
    canonicalized so flag spelling works. Otherwise the name is tried in its
    stored spelling, then verbatim; a typo simply matches nothing.

    **A short job name is never completed.** ``d`` removes the entry stored for
    ``d``, not the one of a job ``deploy.d``: that would delete a live secret in
    place of an old one.

    Raises:
        VaultPathError: ``short_job_name``. Nothing is stored for the name given,
            and the one job it could be short for has an entry. The message
            gives that job's full address.
    """
    environment = identity.environment or app.configuration.active_environment()

    def _here(spelling: VaultIdentity) -> VaultIdentity:
        return VaultIdentity(
            spelling.scope, spelling.target, spelling.field, environment
        )

    spellings = [_stored_spelling(identity), identity]
    other = None
    try:
        resolved = _revalidate(app, identity)
    except VaultPathError:
        pass
    else:
        if _is_other_job(identity, resolved):
            other = _here(resolved)
        else:
            spellings.insert(0, resolved)
    attempts = [_here(spelling) for spelling in spellings]
    store = _open_store(cwd)
    removed = None
    for attempt in attempts:
        removed = store.delete(attempt.encode())
        if removed is not None:
            break
    identity = attempt if removed is not None else attempts[0]
    if removed is None:
        if other is not None and other.encode() in {
            entry.key for entry in store.list_entries()
        }:
            group, _, leaf = other.target.rpartition(".")
            raise VaultPathError(
                "short_job_name",
                f"Nothing is stored for job {identity.target!r} in environment "
                f"{environment!r}. An entry is stored for {other.target!r}. "
                f"To remove that one, use --group {group} "
                f"--job {leaf} --field {other.field}.",
                path=_label("job", identity.target, identity.field),
            )
        return VaultMutationReport(identity=identity, origin=None, removed=False)

    return VaultMutationReport(
        identity=identity,
        origin=removed.origin,
        removed=True,
        updated_at=removed.updated_at,
        warning=(
            "no upstream copy; this value is gone"
            if removed.origin is VaultOrigin.DIRECT
            else None
        ),
    )


def vault_inspect(
    app: Any, identity: VaultIdentity, *, cwd: str | Path | None = None
) -> VaultInspectionReport:
    """Describe an identity without holding its value.

    Answers eligibility, existence, provenance and readability. Readability
    comes from the store's key check value, so **no stored secret is decrypted
    to produce this report** — which is what makes the security claim about
    this command true rather than aspirational.

    An ineligible identity is reported as ``eligible=False`` rather than raised,
    because "why can I not store this here?" is the question the command exists
    to answer.
    """
    from functualize._config.vault_key_resolver import (
        KeyAccess,
        KeyStatus,
        resolve_vault_key,
    )

    try:
        resolved = _revalidate(app, identity)
        eligible, refusal = True, None
    except VaultPathError as exc:
        resolved, eligible, refusal = _stored_spelling(identity), False, exc.reason

    active = app.configuration.active_environment()

    def _candidates(name: VaultIdentity) -> tuple[VaultIdentity, ...]:
        if identity.environment not in (None, active.casefold()):
            return (
                VaultIdentity(
                    name.scope, name.target, name.field, identity.environment
                ),
            )
        return VaultIdentity.lookup_candidates(
            name.scope, name.target, name.field, active
        )

    store = _open_store(cwd)
    entries = {entry.key: entry for entry in store.list_entries()}
    if _is_other_job(identity, resolved):
        # An entry under the name as typed is the one asked about, even when the
        # name now also finds another job.
        typed = _stored_spelling(identity)
        if any(name.encode() in entries for name in _candidates(typed)):
            resolved, eligible, refusal = typed, False, "unknown_job"
    candidates = _candidates(resolved)
    selected = next(
        (
            (candidate, entries[candidate.encode()])
            for candidate in candidates
            if candidate.encode() in entries
        ),
        None,
    )
    display, entry = selected if selected is not None else (candidates[0], None)
    if entry is None:
        return VaultInspectionReport(
            identity=display,
            eligible=eligible,
            exists=False,
            readability=Readability.ABSENT,
            winning_source=WinningSource.MISSING,
        )

    mismatch = _mismatch(app, display, refusal, active)

    # A silent read: inspect never raises a dialog, and a locked keyring
    # reads as KEY_UNAVAILABLE at once. The short bound only guards a hung
    # backend, so a diagnostic never waits long.
    lookup = resolve_vault_key(
        _project_id(cwd), access=KeyAccess.BOUNDED, timeout=_DIAGNOSTIC_READ_SECONDS
    )
    if lookup.status is not KeyStatus.FOUND:
        readability = Readability.KEY_UNAVAILABLE
    else:
        opens = store.opens_with(_found_key(lookup))
        # `None` means the store predates the check row. Reporting that as
        # readable would be a guess; reporting it as wrong would libel every
        # vault written before this feature. Unknown is neither, so it maps to
        # the state that says "a key is present but unverified".
        readability = (
            Readability.READABLE if opens is not False else Readability.WRONG_KEY
        )

    return VaultInspectionReport(
        identity=display,
        eligible=eligible,
        exists=True,
        origin=entry.origin,
        provider=entry.provider,
        reference=entry.annotation,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
        synced_at=entry.synced_at,
        key_provider=entry.key_provider,
        readability=readability,
        winning_source=(
            WinningSource.UNKNOWN
            if mismatch is not None
            else WinningSource.VAULT
            if readability is Readability.READABLE
            else WinningSource.MISSING
        ),
        mismatch=mismatch,
    )


def _select_push_targets(
    app: Any,
    store: SecretsVault,
    *,
    identity: VaultIdentity | None,
    group: str | None,
    job: str | None,
    all_entries: bool,
    active_env: str,
    active_declarations: dict[str, Any],
    other_environments: dict[tuple[str, str, str], tuple[str, ...]],
) -> tuple[list[VaultIdentity] | None, bool, frozenset[str]]:
    """Validate and resolve the target list for :func:`vault_plan_push`."""
    active_slot = active_env.strip().casefold()
    if identity is not None:
        try:
            canonical = _revalidate(app, identity, undeclared=False)
        except VaultPathError as exc:
            if identity.scope == "group" and exc.reason in (
                "unknown_group",
                "unknown_field",
            ):
                candidate = _revalidate(app, identity, undeclared=True)
                scoped = _active_identity(app, candidate)
                encoded = scoped.encode()
                slot_key = (scoped.scope, scoped.target, scoped.field)
                stored_keys = (
                    {entry.key for entry in store.list_entries()}
                    if store.path.exists()
                    else set()
                )
                if (
                    encoded in stored_keys
                    or encoded in active_declarations
                    or slot_key in other_environments
                ):
                    return [scoped], False, frozenset({encoded})
            raise
        return [_active_identity(app, canonical)], False, frozenset()

    if not all_entries:
        raise ValueError("Supply an identity or set all_entries=True.")

    if group is None and job is None:
        return None, True, frozenset()

    if job is not None:
        if "." in job:
            raise VaultPathError(
                "dotted_job",
                "--job must be a leaf name; use --group deploy --job web.",
                path=_label("job", job, ""),
            )
        target_name = f"{group}.{job}" if group is not None else job
        descriptor = _resolve_job(app, target_name, _label("job", target_name, ""))
        canonical_target = _descriptor_name(descriptor)
        scope_filter = "job"
    else:
        assert group is not None
        spec = app.get_group_options_spec(group)
        canonical_target = (
            spec.group if spec is not None else (normalize_name(group) or group)
        )
        scope_filter = "group"

    matched: list[VaultIdentity] = []
    if not store.path.exists():
        return matched, True, frozenset()
    for entry in store.list_entries():
        try:
            decoded = VaultIdentity.decode(entry.key)
        except ValueError:
            continue
        if decoded.environment != active_slot:
            continue
        if decoded.scope == scope_filter and decoded.target == canonical_target:
            matched.append(decoded)
    matched.sort(key=lambda item: (item.scope, item.target, item.field))
    return matched, True, frozenset()


def vault_plan_push(
    app: Any,
    identity: VaultIdentity | None = None,
    *,
    group: str | None = None,
    job: str | None = None,
    all_entries: bool = False,
    to: str | None = None,
    cwd: str | Path | None = None,
) -> PushPlan:
    """Build a metadata-only :class:`PushPlan` without writing locally or remotely."""
    from functualize._config.vault_declarations import (
        active_declaration_files,
        declarations_for,
    )

    active_env = app.configuration.active_environment()
    sources = getattr(app._resolution_chain, "sources", ())
    active_files = active_declaration_files(sources)
    inert_files = inert_declaration_files(sources)

    def _resolve_target(
        *,
        group: str | None = None,
        job: str | None = None,
        field: str,
        undeclared: bool = False,
    ) -> VaultIdentity:
        return resolve_vault_identity(
            app, group=group, job=job, field=field, undeclared=undeclared
        )

    active_declarations = declarations_for(
        active_files, resolve_identity=_resolve_target
    )
    other_environments = other_environment_index(
        active_declarations,
        inert_files,
        active_env,
        resolve_identity=_resolve_target,
    )
    store = _open_store(cwd)
    lookup = _resolve_key(app, cwd)
    assert lookup.key is not None
    targets, all_mode, undeclared_keys = _select_push_targets(
        app,
        store,
        identity=identity,
        group=group,
        job=job,
        all_entries=all_entries,
        active_env=active_env,
        active_declarations=active_declarations,
        other_environments=other_environments,
    )
    return plan_push(
        vault=store,
        encryption_key=lookup.key,
        active_environment=active_env,
        providers=app.config_registry.list_remote_providers(),
        active_declarations=active_declarations,
        other_environments=other_environments,
        targets=targets,
        all_mode=all_mode,
        to=to,
        undeclared_keys=undeclared_keys,
    )


def vault_execute_push(
    app: Any,
    plan: PushPlan,
    *,
    replace: bool = False,
    cwd: str | Path | None = None,
) -> PushReport:
    """Execute a previously computed :class:`PushPlan`."""
    from functualize._config.vault_declarations import active_declaration_files
    from functualize._config.vault_paths import project_root_for

    store = _open_store(cwd)
    lookup = _resolve_key(app, cwd)
    assert lookup.key is not None
    sources = getattr(app._resolution_chain, "sources", ())
    return execute_push(
        plan,
        vault=store,
        encryption_key=lookup.key,
        providers=app.config_registry.list_remote_providers(),
        replace=replace,
        declaration_files=active_declaration_files(sources),
        project_root=project_root_for(cwd),
    )


def vault_publish_destinations(
    app: Any, address: str
) -> tuple[VaultPublishDestination, ...]:
    """Return active-environment ``[[vault_secret]]`` blocks under ``address``."""
    from functualize._config.vault_declarations import (
        active_declaration_files,
        declarations_for,
    )

    active_env = app.configuration.active_environment()
    sources = getattr(app._resolution_chain, "sources", ())
    active_files = active_declaration_files(sources)

    def _resolve_target(
        *,
        group: str | None = None,
        job: str | None = None,
        field: str,
        undeclared: bool = False,
    ) -> VaultIdentity:
        return resolve_vault_identity(
            app, group=group, job=job, field=field, undeclared=undeclared
        )

    active_declarations = declarations_for(
        active_files, resolve_identity=_resolve_target
    )
    return publish_destinations_for(
        active_environment=active_env,
        active_declarations=active_declarations,
        address=address,
    )


def vault_push(
    app: Any,
    identity: VaultIdentity | None = None,
    *,
    group: str | None = None,
    job: str | None = None,
    all_entries: bool = False,
    replace: bool = False,
    to: str | None = None,
    cwd: str | Path | None = None,
) -> PushReport:
    """Plan and execute an explicit push from the local vault to a provider."""
    plan = vault_plan_push(
        app,
        identity,
        group=group,
        job=job,
        all_entries=all_entries,
        to=to,
        cwd=cwd,
    )
    return vault_execute_push(app, plan, replace=replace, cwd=cwd)
