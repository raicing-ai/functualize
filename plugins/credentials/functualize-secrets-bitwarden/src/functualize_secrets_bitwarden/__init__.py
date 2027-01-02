"""Bitwarden providers for functualize — two products, one package.

Registered through the ``functualize.remote_providers`` entry-point group and
consulted by ``func builtin vault sync``, not during job execution — a run
reads the project's encrypted local vault and never touches the network
(ADR-016).

``bws`` — Bitwarden **Secrets Manager**
    The machine-account product, spoken through Bitwarden's own SDK. Addresses
    secrets by uuid or key name::

        [[vault_secret]]
        job = "database"
        field = "password"
        source = "bws://8a9c2f0e-1b3d-4c5e-9f70-2a1b3c4d5e6f"

``bwpm`` — Bitwarden **Password Manager**
    The personal-vault product — the one Vaultwarden reimplements — spoken
    through the user's own ``bw`` CLI as a subprocess, under the session that
    user has already unlocked. It never logs in, never prompts, never
    persists a session; a locked vault is a refusal naming itself, and the
    recovery is a human running ``bw unlock``::

        [[vault_secret]]
        group = "deploy"
        field = "token"
        source = "bwpm://deploy-token/password"

Two products, not one product with modes
----------------------------------------

Bitwarden ships two separate things that share a name and nothing else.
**Secrets Manager** (``bws`` CLI, Bitwarden-licensed SDK) is the machine
account product; **Password Manager** (``bw`` CLI) is the human vault, and it
is what Vaultwarden reimplements. The APIs do not overlap: the ``bws``
endpoints are exactly the ones Vaultwarden lacks, which is why the Secrets
Manager provider cannot serve a self-hosted Vaultwarden at all, however its
URL is configured — and why the second provider in this package is the
project's first self-hosted-friendly secret source.

``BWS_API_URL`` and ``BWS_IDENTITY_URL`` point the SDK at a self-hosted
*Bitwarden* server, which is a different thing from Vaultwarden. The ``bwpm``
provider invents no server variables at all: server selection stays with the
``bw`` CLI's own configuration, per the 12-factor reasoning recorded in
``_client``.

The two schemes are deliberately unconfusable. ``bw://`` would sit one
character from ``bws://`` while naming a different product with different
credentials; a misread scheme silently sends the lookup to the wrong one, and
the error would send the reader debugging the wrong credential system.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from functualize_secrets_bitwarden._client import (
    ACCESS_TOKEN_VAR,
    ORGANIZATION_VAR,
    BitwardenAuthError,
    BitwardenRequestError,
    ClientIdentity,
    MissingOrganizationError,
    build_client,
    client_identity,
    organization_for,
    request,
)
from functualize_secrets_bitwarden._pm_client import (
    AmbiguousFieldError,
    AmbiguousItemError,
    BwBinaryMissingError,
    BwCommandError,
    BwNotLoggedInError,
    BwSessionLockedError,
    FieldNotFoundError,
    InvalidWriteReferenceError,
    ItemNotFoundError,
    commit_destination,
    create_item,
    create_item_with_status,
    current_destination,
    current_field,
    extract_field,
    fetch_item,
    store_field,
)
from functualize_secrets_bitwarden._pm_reference import (
    CUSTOM_FIELD_PREFIX,
    PM_FIELDS,
    PmReference,
    parse_pm_reference,
)
from functualize_secrets_bitwarden._reference import (
    HONOURED_KEYS,
    BwsReference,
    InvalidReferenceError,
    _is_uuid,
    parse_reference,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "ACCESS_TOKEN_VAR",
    "CUSTOM_FIELD_PREFIX",
    "HONOURED_KEYS",
    "ORGANIZATION_VAR",
    "PM_FIELDS",
    "AmbiguousFieldError",
    "AmbiguousItemError",
    "AmbiguousKeyError",
    "BitwardenAuthError",
    "BitwardenRequestError",
    "BwBinaryMissingError",
    "BwCommandError",
    "BwNotLoggedInError",
    "BwSessionLockedError",
    "BwsReference",
    "FieldNotFoundError",
    "InvalidReferenceError",
    "ItemNotFoundError",
    "MissingOrganizationError",
    "PasswordManagerProvider",
    "PmReference",
    "SecretNotFoundError",
    "SecretsManagerProvider",
    "parse_pm_reference",
    "parse_reference",
]


class SecretNotFoundError(KeyError):
    """The reference is well-formed and nothing is stored under it."""


class AmbiguousKeyError(LookupError):
    """A key name matches more than one secret.

    Bitwarden does not require key names to be unique across projects, so this
    is a normal state of the world rather than a corrupt one. Picking a winner
    would make a config file resolve differently depending on which project a
    colleague happened to create a secret in, and the wrong pick is a *working*
    run with the wrong credential — the quietest possible failure.
    """


class SecretsManagerProvider:
    """``bws://<uuid>`` or ``bws://<key>`` — Bitwarden Secrets Manager.

    Owns the authenticated client it builds, keyed by the identity it was built
    for (access token and endpoints): one sync authenticates once, and a token
    changed within one process authenticates again rather than answering from
    the previous account. The entry point builds one instance per app.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._identity: ClientIdentity | None = None
        self._authenticated: Any = None

    def identifier(self) -> str:
        return "bws"

    def is_ready(self) -> bool:
        """Whether a fetch could succeed at all: is an access token set.

        For Secrets Manager that is the whole question, and it is cheap.
        Deliberately does not authenticate: readiness is asked per value, and
        a network round-trip per value to answer "is a token set" is not a
        readiness check, it is a fetch. A rejected token is ``fetch``'s to
        report, by its own exception class.
        """
        import os

        return bool(os.environ.get(ACCESS_TOKEN_VAR))

    def fetch(self, reference: str) -> str:
        """Resolve one reference to its value.

        Args:
            reference: Everything after ``bws://``, opaque to core, parsed here.

        Returns:
            The secret's value, as a string.

        Raises:
            InvalidReferenceError: Malformed, or an unknown override key.
            BitwardenAuthError: No access token, or Bitwarden did not accept
                it: rejected, malformed, or the identity server unreachable.
            MissingOrganizationError: A key name with nowhere to search.
            AmbiguousKeyError: A key name matching more than one secret.
            SecretNotFoundError: Well-formed, and nothing is there.
            BitwardenRequestError: The service refused the request — an id
                or organization this machine account cannot read.
        """
        ref = parse_reference(reference)
        client = self._client()
        secret_id = ref.secret_id or self._resolve_key(client, ref)
        secret = request(
            lambda: client.secrets().get(secret_id), f"secret {ref.label!r}"
        )
        value = getattr(secret, "value", None)
        if value is None:
            raise SecretNotFoundError(f"Secret {ref.label!r} holds no value.")
        return str(value)

    def _client(self) -> Any:
        """The client for the identity the environment names now.

        Only the current identity is kept: a changed token replaces the old
        client instead of accumulating one per token.
        """
        identity = client_identity()
        with self._lock:
            if self._identity != identity or self._authenticated is None:
                self._authenticated = build_client(identity)
                self._identity = identity
            return self._authenticated

    @staticmethod
    def _resolve_project(
        client: Any, organization: str, project: str | None
    ) -> str | None:
        if project is None:
            return None
        if _is_uuid(project):
            return project
        listing = request(
            lambda: client.projects().list(organization),
            f"the project list for organization {organization!r}",
        )
        matches = [
            p
            for p in (getattr(listing, "data", []) or [])
            if getattr(p, "name", None) == project
        ]
        if not matches:
            raise SecretNotFoundError(
                f"No project named {project!r} in organization {organization!r}."
            )
        if len(matches) > 1:
            ids = ", ".join(sorted(str(m.id) for m in matches))
            raise AmbiguousKeyError(
                f"Project name {project!r} matches {len(matches)} projects: "
                f"{ids}.\nBitwarden does not require project names to be "
                f"unique. Address the one you mean with '?project=<uuid>'."
            )
        return str(matches[0].id)

    def _resolve_key(self, client: Any, ref: BwsReference) -> str:
        """Turn a key name into a secret id, or explain why it cannot."""
        organization = organization_for(ref)
        project_id = self._resolve_project(client, organization, ref.project)
        listing = request(
            lambda: client.secrets().list(organization),
            f"the secret list for organization {organization!r}",
        )
        identifiers = getattr(listing, "data", []) or []
        matches = self._matching(identifiers, ref.key, project_id)

        if not matches:
            hint = ""
            if (
                ref.raw_key is not None
                and ref.raw_key != ref.key
                and self._matching(identifiers, ref.raw_key, project_id)
            ):
                hint = (
                    " Note: '%' is now percent-decoded; if the secret name "
                    "contains a literal '%', write '%25'."
                )
            raise SecretNotFoundError(
                f"No secret with key {ref.key!r} in organization "
                f"{organization!r}"
                + (f" and project {ref.project!r}." if ref.project else ".")
                + hint
            )
        if len(matches) > 1:
            ids = ", ".join(sorted(str(m.id) for m in matches))
            raise AmbiguousKeyError(
                f"Key {ref.key!r} matches {len(matches)} secrets: {ids}.\n"
                f"Bitwarden does not require key names to be unique across "
                f"projects. Address the one you mean by its uuid, or narrow "
                f"with '?project=<uuid>'."
            )
        return str(matches[0].id)

    @staticmethod
    def _matching(
        identifiers: Sequence[Any], key: str | None, project_id: str | None
    ) -> list[Any]:
        found = [i for i in identifiers if getattr(i, "key", None) == key]
        if project_id is None:
            return found
        # `project_ids` is plural on an identifier: a secret can belong to
        # more than one project, so this is a membership test, not equality.
        wanted = project_id.casefold()
        return [
            i
            for i in found
            if wanted
            in {str(p).casefold() for p in (getattr(i, "project_ids", None) or [])}
        ]


class PasswordManagerProvider:
    """``bwpm://<item>/<field>`` — the Password Manager vault, via ``bw``.

    The ambient-session principle: sync invents no credential-passing
    mechanism. It detects and consumes the state the user has already put
    the CLI in — signed in, unlocked, ``$BW_SESSION`` exported — and fails
    closed, naming the state it found, when it is absent. The session key,
    master password and item values never enter an error, a log, a command
    line, or the vault; the vault receives only what :meth:`fetch` returns.
    """

    def identifier(self) -> str:
        return "bwpm"

    def is_ready(self) -> bool:
        """Always true — by design, not by carelessness.

        The sync report deliberately does not echo provider exception text
        (it cannot know what a provider's message carries), so a failed fetch
        is reported by its exception **class** name. That is exactly where
        this provider's specificity lives: a missing binary, a signed-out
        vault and a locked session are three distinct exception classes, and
        the report reads ``bwpm: BwSessionLockedError during fetch``. Any
        ``False`` here would flatten every one of those states into the
        generic "not ready" reason before ``fetch`` could ever name what it
        found — and answering honestly would require the very probe
        ``fetch`` performs, once per value. An absent or locked ambient
        session is a normal operating state of this provider, not an
        unconfigured one.
        """
        return True

    def fetch(self, reference: str) -> str:
        """Resolve one reference to its value.

        Args:
            reference: Everything after ``bwpm://``, opaque to core, parsed
                here.

        Returns:
            The field's value, as a string.

        Raises:
            InvalidReferenceError: Malformed, or an unknown field — decided
                before any subprocess spawns.
            BwBinaryMissingError: No ``bw`` executable on ``PATH``.
            BwNotLoggedInError: The vault is not signed in.
            BwSessionLockedError: The session is locked.
            BwCommandError: A ``bw`` invocation failed otherwise.
            ItemNotFoundError: No such item.
            FieldNotFoundError: The item stores no value for the field.
            AmbiguousItemError: An item name matching more than one item.
            AmbiguousFieldError: Duplicate custom-field names in one item.
        """
        ref = parse_pm_reference(reference)
        item = fetch_item(ref)
        return extract_field(item, ref)

    def current(self, reference: str) -> str | None:
        """Return the refreshed value, or None for an empty field on an item."""
        return current_field(self._write_reference(reference))

    def current_destination(self, reference: str) -> tuple[str, str | None]:
        """Return the UUID-based write reference and its refreshed value."""
        return current_destination(self._write_reference(reference))

    def commit_destination(
        self, reference: str, resolved_reference: str, value: str, *, write: bool
    ) -> None:
        """Edit or confirm the pinned field within the declared vault scope."""
        commit_destination(
            self._write_reference(reference),
            self._write_reference(resolved_reference),
            value,
            write=write,
        )

    def store(self, reference: str, value: str) -> None:
        """Edit the addressed field using the caller's existing bw session."""
        store_field(self._write_reference(reference), value)

    def create(self, reference: str, value: str) -> str:
        """Create a named item and return its canonical ID-based reference."""
        return create_item(self._write_reference(reference), value)

    def create_destination(self, reference: str, value: str) -> tuple[str, bool]:
        """Create or match a named item and return ``(canonical_ref, wrote)``."""
        return create_item_with_status(self._write_reference(reference), value)

    @staticmethod
    def _write_reference(reference: str) -> PmReference:
        try:
            return parse_pm_reference(reference)
        except InvalidReferenceError:
            raise InvalidWriteReferenceError(
                "Invalid Password Manager destination."
            ) from None
