"""Driving the ``bw`` CLI as a subprocess, under the session already there.

The ambient session is the whole feature
----------------------------------------

The Password Manager API has no official SDK (the ``bitwarden-sdk``
dependency of this package speaks Secrets Manager only), so this provider
drives the ``bw`` CLI the way an operator would: it detects the state the
user has already put the CLI in, and it consumes it. It never logs in, never
prompts for a master password, never handles 2FA, and never creates or
persists a session.

The session key travels exactly one way: inherited through the environment,
because that is where ``bw unlock`` told the user to put it. It is **never**
passed as a ``--session`` argument — argv is world-readable on every host via
``ps`` — and it is never written anywhere by this module. CLI output is
untrusted and never included in an exception, even when it is malformed.

Four states, four refusals
--------------------------

The vault keyring read distinguishes its refusal cases rather than raising
one generic failure, and this module does the same, because the recoveries
differ:

* binary missing — install the ``bw`` CLI;
* ``unauthenticated`` — ``bw login`` is a human step with a human's
  credentials; this provider never performs it;
* ``locked`` — the human runs ``bw unlock`` and sync re-runs; this is the
  operational reality of ambient state, which is less durable than a BWS
  token;
* anything else — ``BwCommandError`` with a fixed, value-free message.

Each fetch probes the current state, so a long-lived process observes a
changed session or CLI path rather than reusing a stale module cache.

No prompt can hang a sync
-------------------------

Every invocation runs with ``--nointeraction`` and ``stdin=DEVNULL``, so a
locked vault produces a fast refusal instead of a prompt nobody can answer
inside ``vault sync``. The 20-second timeout sits under core's 30-second
per-value fetch wrapper, so on a hung ``bw`` the child is killed first and
the wrapper's accounting still holds.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from functualize_secrets_bitwarden._pm_reference import CUSTOM_FIELD_PREFIX
from functualize_secrets_bitwarden._reference import InvalidReferenceError, _is_uuid

if TYPE_CHECKING:
    from functualize_secrets_bitwarden._pm_reference import PmReference

__all__ = [
    "BW_BINARY",
    "AmbiguousFieldError",
    "AmbiguousItemError",
    "BwBinaryMissingError",
    "BwCommandError",
    "BwNotLoggedInError",
    "BwSessionLockedError",
    "FieldNotFoundError",
    "ItemNotFoundError",
    "InvalidWriteReferenceError",
    "commit_destination",
    "create_item",
    "create_item_with_status",
    "current_field",
    "current_destination",
    "fetch_item",
    "session_state",
    "store_field",
]

BW_BINARY = "bw"

#: Below core's 30-second per-value wrapper, so a hung child is killed before
#: the wrapper's own timeout turns it into an unkillable future.
_SUBPROCESS_TIMEOUT = 20.0

_UNLOCKED = "unlocked"
_LOCKED = "locked"
_UNAUTHENTICATED = "unauthenticated"


class BwBinaryMissingError(RuntimeError):
    """No ``bw`` executable on PATH. Install the Bitwarden CLI."""


class BwNotLoggedInError(RuntimeError):
    """``bw status`` reports ``unauthenticated``. ``bw login`` is a human step."""


class BwSessionLockedError(RuntimeError):
    """``bw status`` reports ``locked``. A human re-unlocks; sync re-runs."""


class BwCommandError(RuntimeError):
    """A ``bw`` invocation failed otherwise, without exposing CLI output.

    Named apart from the Secrets Manager transport's ``BitwardenRequestError``
    on purpose: the two names appear side by side in this package's public
    surface, and they report failures of two different products.
    """


class ItemNotFoundError(LookupError):
    """The reference is well-formed and the vault holds no such item."""

    vault_write_outcome = "missing"


class AmbiguousItemError(LookupError):
    """An item name matches more than one item. Names the candidate ids."""

    vault_write_outcome = "invalid_destination"


class FieldNotFoundError(LookupError):
    """The item is there and the named field holds no value."""


class AmbiguousFieldError(LookupError):
    """One item carries more than one custom field of the same name."""

    vault_write_outcome = "invalid_destination"


class InvalidWriteReferenceError(InvalidReferenceError):
    """The address cannot safely identify a writable field."""

    vault_write_outcome = "invalid_destination"


class BwEditRefusedError(BwCommandError):
    """Bitwarden denied the edit."""

    vault_write_outcome = "refused"


class BwEditConflictError(BwCommandError):
    """Bitwarden reported a conflicting edit."""

    vault_write_outcome = "conflict"


class BwValueNotComparableError(BwCommandError):
    """Bitwarden's response cannot distinguish an empty field from a masked one."""


def _run(*args: str, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    # The binary is resolved from PATH by name; stdin is DEVNULL so no
    # invocation can wait on a prompt nobody can answer inside a sync.
    try:
        return subprocess.run(
            [BW_BINARY, "--nointeraction", *args],
            stdin=subprocess.DEVNULL if input_text is None else None,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=_SUBPROCESS_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        # TimeoutExpired retains stdout/stderr, which may hold item values.
        raise BwCommandError("`bw` timed out.") from None
    except UnicodeError:
        raise BwCommandError("`bw` could not exchange UTF-8 text.") from None


def session_state() -> str:
    """The CLI's current state, probed for this fetch.

    Returns:
        ``"unlocked"``, ``"locked"`` or ``"unauthenticated"`` — bw's own word
        for the state found, which is what a refusal should name.

    Raises:
        BwBinaryMissingError: No ``bw`` on PATH.
        BwCommandError: The probe failed, or its output is not the JSON
            shape this module understands.
    """
    if shutil.which(BW_BINARY) is None:
        raise BwBinaryMissingError(
            "No 'bw' executable on PATH. Install the Bitwarden CLI and "
            "sign in with `bw login`."
        )

    completed = _run("status", "--raw")
    if completed.returncode != 0:
        raise BwCommandError("`bw status` failed; CLI output was withheld.")
    try:
        status = json.loads(completed.stdout).get("status")
    except (json.JSONDecodeError, AttributeError):
        raise BwCommandError("`bw status` did not return the expected JSON.") from None
    if status not in (_UNLOCKED, _LOCKED, _UNAUTHENTICATED):
        raise BwCommandError("`bw status` returned an unknown state.")
    return str(status)


def _unlocked_or_raise() -> None:
    state = session_state()
    if state == _UNAUTHENTICATED:
        raise BwNotLoggedInError(
            f"`{BW_BINARY}` reports the vault is not signed in. Sign in "
            f"yourself with `bw login`; this provider never logs in, never "
            f"prompts for a master password, and never handles 2FA."
        )
    if state == _LOCKED:
        raise BwSessionLockedError(
            f"`{BW_BINARY}` reports the session is locked. Run `bw unlock` "
            f"and export $BW_SESSION as it instructs, then re-run the sync. "
            f"The session key is read from the environment only: it is never "
            f"stored, never logged, and never placed on a command line."
        )


def fetch_item(ref: PmReference, *, refresh: bool = False) -> dict[str, Any]:
    """Return the referenced item's JSON as a dict.

    Raises:
        BwCommandError: A ``bw`` invocation failed.
        ItemNotFoundError: A name matched nothing.
        AmbiguousItemError: A name matched more than one item.
    """
    _unlocked_or_raise()
    # `bw get` reads the CLI's cache. Push comparisons need the current
    # remote item, including changes made by another client since login.
    if refresh and _run("sync", "--raw").returncode != 0:
        raise BwCommandError("`bw sync` failed; CLI output was withheld.")
    if ref.item_id is not None:
        return _get_item(ref.item_id)
    return _get_item(_match_name(ref))


def _get_item(item_id: str) -> dict[str, Any]:
    completed = _run("get", "item", item_id, "--raw")
    if completed.returncode != 0:
        if completed.stderr.strip().casefold().startswith("not found."):
            raise ItemNotFoundError(f"No Password Manager item with id {item_id}.")
        raise BwCommandError("`bw get item` failed; CLI output was withheld.")
    try:
        item = json.loads(completed.stdout)
    except json.JSONDecodeError:
        raise BwCommandError("`bw get item` did not return JSON.") from None
    if not isinstance(item, dict):
        raise BwCommandError(
            f"`{BW_BINARY} get item {item_id}` returned {type(item).__name__}, "
            f"not an item object."
        )
    return item


def current_field(ref: PmReference) -> str | None:
    """Refresh and read the value needed by the push comparison."""
    return _current_value(fetch_item(ref, refresh=True), ref)


def _canonical_reference(item_id: str, ref: PmReference) -> str:
    field = ref.field
    if field is None:
        assert ref.custom_field is not None
        field = CUSTOM_FIELD_PREFIX + quote(ref.custom_field, safe="")
    return f"{item_id.lower()}/{field}"


def current_destination(ref: PmReference) -> tuple[str, str | None]:
    """Resolve and read the same item, then pin its UUID and addressed field."""
    item = fetch_item(ref, refresh=True)
    item_id = _writable_item_id(item, ref)
    return _canonical_reference(item_id, ref), _current_value(item, ref)


def _current_value(item: dict[str, Any], ref: PmReference) -> str | None:
    if item.get("organizationId"):
        # bw uses null for both empty and masked organization passwords,
        # TOTP seeds, and hidden fields. Treating a mask as empty could let
        # push overwrite a value without --replace.
        login = item.get("login")
        masked_login = (
            ref.field in ("password", "totp")
            and isinstance(login, dict)
            and login.get(ref.field) is None
        )
        custom = (
            _custom_field_entry(item, ref.custom_field, ref.label)
            if ref.custom_field is not None
            else None
        )
        if masked_login or (
            custom is not None
            and custom.get("type") == 1
            and custom.get("value") is None
        ):
            raise BwValueNotComparableError(
                "Bitwarden returned no visible value to compare for the organization field."
            )
    try:
        return extract_field(item, ref)
    except FieldNotFoundError:
        return None


def _writable_item_id(item: dict[str, Any], ref: PmReference) -> str:
    item_id = item.get("id")
    if not isinstance(item_id, str) or not _is_uuid(item_id):
        raise BwCommandError("`bw get item` did not return a valid item id.")
    if ref.item_id is not None and not _uuid_eq(item_id, ref.item_id):
        raise BwCommandError("`bw get item` returned a different item id.")
    if ref.vault == "personal" and item.get("organizationId"):
        raise InvalidWriteReferenceError("The item is outside the personal vault.")
    return item_id


def store_field(ref: PmReference, value: str) -> None:
    """Edit one field on an existing item, passing the payload through stdin."""
    item = fetch_item(ref)
    item_id = _writable_item_id(item, ref)
    _edit_field(item, item_id, ref, value)


def commit_destination(
    declared: PmReference, resolved: PmReference, value: str, *, write: bool
) -> None:
    """Check the declared scope on the pinned item before editing or confirming."""
    item = fetch_item(resolved)
    item_id = _writable_item_id(item, resolved)
    org_id, collection_id = _resolve_scope(declared)
    if not _matches_scope(
        item, vault=declared.vault, org_id=org_id, collection_id=collection_id
    ):
        raise ItemNotFoundError(
            "The item is no longer in the declared Password Manager scope."
        )
    if write:
        _edit_field(item, item_id, resolved, value)
    elif _current_value(item, resolved) != value:
        raise BwEditConflictError(
            "The Password Manager field changed before confirmation."
        )


def create_item_with_status(ref: PmReference, value: str) -> tuple[str, bool]:
    """Create a named Password Manager item, or reuse an exact match on retry.

    Requires either ``?collection=<name or ID>`` or ``?vault=personal``.
    Login fields create a login item (type 1); ``notes`` and ``field:<name>``
    create a secure note (type 2) with hidden custom fields (type 1).
    Returns ``(canonical_reference, wrote)`` where ``canonical_reference`` is
    ``<item-id>/<field>`` and ``wrote`` is ``False`` when the existing item in
    scope already held ``value`` with zero remote writes.
    """
    if ref.item_id is not None or not ref.item_name:
        raise InvalidWriteReferenceError(
            "Creation requires an item name with '?collection=' or '?vault=personal'."
        )
    if ref.collection is None and ref.vault != "personal":
        raise InvalidWriteReferenceError(
            "Creating a Password Manager item requires '?collection=<name or ID>' "
            "or '?vault=personal'."
        )

    _unlocked_or_raise()
    if _run("sync", "--raw").returncode != 0:
        raise BwCommandError("`bw sync` failed; CLI output was withheld.")

    if ref.collection is not None:
        requested_org_id = (
            _resolve_organization_id(ref.organization)
            if ref.organization is not None
            else None
        )
        collection_id, org_id = _resolve_collection_for_create(
            ref.collection, requested_org_id
        )
    else:
        collection_id, org_id = None, None

    items = _list_json("items")
    scoped = [
        i
        for i in items
        if _matches_scope(
            i, vault=ref.vault, org_id=org_id, collection_id=collection_id
        )
    ]
    matches = [i for i in scoped if i.get("name") == ref.item_name]
    if len(matches) > 1:
        ids = ", ".join(sorted(str(i.get("id")) for i in matches))
        raise AmbiguousItemError(
            f"Item name {ref.item_name!r} matches {len(matches)} items: {ids}. "
            f"Address the one you mean by its uuid."
        )
    if len(matches) == 1:
        existing_item = _get_item(str(matches[0].get("id")))
        existing_id = _writable_item_id(existing_item, ref)
        existing_val = _current_value(existing_item, ref)
        if existing_val == value:
            return _canonical_reference(existing_id, ref), False
        if existing_val is None:
            _edit_field(existing_item, existing_id, ref, value)
            return _canonical_reference(existing_id, ref), True
        raise BwEditConflictError(
            "A Password Manager item with that name already exists in this scope "
            "with a different value."
        )

    payload = _build_create_payload(
        ref, value, org_id=org_id, collection_id=collection_id
    )
    encoded = _run("encode", input_text=json.dumps(payload))
    encoded_payload = encoded.stdout.strip()
    if encoded.returncode != 0 or not encoded_payload:
        raise BwCommandError("`bw encode` failed; CLI output was withheld.")
    created = _run("create", "item", "--raw", input_text=encoded_payload)
    if created.returncode != 0:
        _raise_write_error(created.stderr, command="bw create item")
    try:
        created_obj = json.loads(created.stdout)
    except json.JSONDecodeError:
        raise BwCommandError("`bw create item` did not return JSON.") from None
    if not isinstance(created_obj, dict):
        raise BwCommandError("`bw create item` did not return an item object.")
    created_id = _writable_item_id(created_obj, ref)
    return _canonical_reference(created_id, ref), True


def create_item(ref: PmReference, value: str) -> str:
    """Create a named Password Manager item, or reuse an exact match on retry."""
    return create_item_with_status(ref, value)[0]


def _build_create_payload(
    ref: PmReference,
    value: str,
    *,
    org_id: str | None,
    collection_id: str | None,
) -> dict[str, Any]:
    if ref.field in ("password", "username", "totp", "uri"):
        payload: dict[str, Any] = {
            "type": 1,
            "name": ref.item_name,
            "notes": None,
            "login": {
                "username": None,
                "password": None,
                "totp": None,
                "uris": [],
            },
        }
    else:
        payload = {
            "type": 2,
            "name": ref.item_name,
            "notes": None,
            "secureNote": {"type": 0},
        }
    if collection_id is not None:
        payload["organizationId"] = org_id
        payload["collectionIds"] = [collection_id]
    _set_field(payload, ref, value)
    return payload


def _resolve_collection_for_create(
    collection: str, org_id: str | None
) -> tuple[str, str]:
    collections = _list_json("collections")
    if org_id is not None:
        collections = [
            c for c in collections if _uuid_eq(c.get("organizationId"), org_id)
        ]
    if _is_uuid(collection):
        matches = [c for c in collections if _uuid_eq(c.get("id"), collection)]
    else:
        matches = [c for c in collections if c.get("name") == collection]
    if not matches:
        scope = f" in organization {org_id!r}" if org_id is not None else ""
        raise ItemNotFoundError(f"No Bitwarden collection named {collection!r}{scope}.")
    if len(matches) > 1:
        ids = ", ".join(sorted(str(c.get("id")) for c in matches))
        raise AmbiguousItemError(
            f"Collection name {collection!r} matches {len(matches)} "
            f"collections: {ids}. Narrow with '?organization=' or address "
            f"the collection by its uuid."
        )
    coll_id = matches[0].get("id")
    coll_org = matches[0].get("organizationId")
    if not isinstance(coll_id, str) or not coll_id:
        raise BwCommandError("`bw list collections` returned an invalid collection id.")
    if not isinstance(coll_org, str) or not coll_org:
        raise InvalidWriteReferenceError(
            "Collection has no organization id; cannot create an item in it."
        )
    return coll_id, coll_org


def _edit_field(
    item: dict[str, Any], item_id: str, ref: PmReference, value: str
) -> None:
    _set_field(item, ref, value)
    encoded = _run("encode", input_text=json.dumps(item))
    payload = encoded.stdout.strip()
    if encoded.returncode != 0 or not payload:
        raise BwCommandError("`bw encode` failed; CLI output was withheld.")
    edited = _run("edit", "item", item_id, "--raw", input_text=payload)
    if edited.returncode != 0:
        _raise_write_error(edited.stderr, command="bw edit item")


def _raise_write_error(stderr: str, *, command: str = "bw edit item") -> None:
    # bw surfaces these backend errors via stderr, with the same process
    # exit code for each. Classify the response without propagating its text.
    reason = stderr.lstrip().casefold()
    if reason.startswith(("not found.", "404 not found", "cipher doesn't exist")):
        raise ItemNotFoundError("The Password Manager item no longer exists.")
    if reason.startswith(
        (
            "you do not have permission to create",
            "you do not have permission to edit",
            "editing this item type is restricted by organizational policy",
            "an organization policy restricts",
            "cipher is not write accessible",
            "403 forbidden",
            "forbidden",
        )
    ):
        verb = "create" if "create" in command else "edit"
        raise BwEditRefusedError(f"Bitwarden refused the {verb}.")
    if reason.startswith(
        ("conflict", "409 conflict", "the client copy of this cipher is out of date")
    ):
        verb = "create" if "create" in command else "edit"
        raise BwEditConflictError(f"Bitwarden reported a {verb} conflict.")
    raise BwCommandError(f"`{command}` failed; CLI output was withheld.")


def _uuid_eq(left: Any, right: str) -> bool:
    return isinstance(left, str) and left.casefold() == right.casefold()


def _list_json(kind: str) -> list[dict[str, Any]]:
    completed = _run("list", kind, "--raw")
    if completed.returncode != 0:
        raise BwCommandError(f"`bw list {kind}` failed; CLI output was withheld.")
    try:
        entries = json.loads(completed.stdout)
    except json.JSONDecodeError:
        raise BwCommandError(f"`bw list {kind}` did not return JSON.") from None
    if not isinstance(entries, list):
        raise BwCommandError(f"`bw list {kind}` did not return a JSON list.")
    return [entry for entry in entries if isinstance(entry, dict)]


def _resolve_organization_id(organization: str) -> str:
    if _is_uuid(organization):
        return organization
    organizations = _list_json("organizations")
    matches = [o for o in organizations if o.get("name") == organization]
    if not matches:
        raise ItemNotFoundError(f"No Bitwarden organization named {organization!r}.")
    if len(matches) > 1:
        ids = ", ".join(sorted(str(o.get("id")) for o in matches))
        raise AmbiguousItemError(
            f"Organization name {organization!r} matches {len(matches)} "
            f"organizations: {ids}. Address the one you mean by its uuid."
        )
    return str(matches[0].get("id"))


def _resolve_collection_id(collection: str, org_id: str | None) -> str:
    if _is_uuid(collection):
        return collection
    collections = _list_json("collections")
    if org_id is not None:
        collections = [
            c for c in collections if _uuid_eq(c.get("organizationId"), org_id)
        ]
    matches = [c for c in collections if c.get("name") == collection]
    if not matches:
        scope = f" in organization {org_id!r}" if org_id is not None else ""
        raise ItemNotFoundError(f"No Bitwarden collection named {collection!r}{scope}.")
    if len(matches) > 1:
        ids = ", ".join(sorted(str(c.get("id")) for c in matches))
        raise AmbiguousItemError(
            f"Collection name {collection!r} matches {len(matches)} "
            f"collections: {ids}. Narrow with '?organization=' or address "
            f"the collection by its uuid."
        )
    return str(matches[0].get("id"))


def _matches_scope(
    item: dict[str, Any],
    *,
    vault: str | None,
    org_id: str | None,
    collection_id: str | None,
) -> bool:
    """Apply ``vault``, ``organization``, and ``collection`` as logical AND.

    ``bw list items`` combines its own organization and collection flags with
    logical OR, so this plugin filters the returned items locally instead.
    """
    if vault == "personal" and item.get("organizationId"):
        return False
    if org_id is not None and not _uuid_eq(item.get("organizationId"), org_id):
        return False
    if collection_id is not None:
        collection_ids = item.get("collectionIds")
        if not isinstance(collection_ids, list) or not any(
            _uuid_eq(cid, collection_id) for cid in collection_ids
        ):
            return False
    return True


def _resolve_scope(ref: PmReference) -> tuple[str | None, str | None]:
    org_id = (
        _resolve_organization_id(ref.organization)
        if ref.organization is not None
        else None
    )
    collection_id = (
        _resolve_collection_id(ref.collection, org_id)
        if ref.collection is not None
        else None
    )
    return org_id, collection_id


def _match_name(ref: PmReference) -> str:
    item_name = ref.item_name or ""
    org_id, collection_id = _resolve_scope(ref)
    items = _list_json("items")
    # Exact match on purpose. `bw list items --search` fuzzes, and a fuzzy
    # hit that is not the item the config file named is a *working* run with
    # the wrong credential.
    scoped = [
        i
        for i in items
        if _matches_scope(
            i, vault=ref.vault, org_id=org_id, collection_id=collection_id
        )
    ]
    matches = [i for i in scoped if i.get("name") == item_name]
    if not matches:
        hint = ""
        if (
            ref.raw_item_name is not None
            and ref.raw_item_name != item_name
            and any(i.get("name") == ref.raw_item_name for i in scoped)
        ):
            hint = (
                " Note: '%' is now percent-decoded; if the item name contains "
                "a literal '%', write '%25'."
            )
        raise ItemNotFoundError(
            f"No Password Manager item named {item_name!r} in the vault this "
            f"session can see.{hint}"
        )
    if len(matches) > 1:
        ids = ", ".join(sorted(str(i.get("id")) for i in matches))
        raise AmbiguousItemError(
            f"Item name {item_name!r} matches {len(matches)} items: {ids}.\n"
            f"Bitwarden does not require item names to be unique across "
            f"folders and organizations. Address the one you mean by its uuid, "
            f"or narrow with '?collection=', '?organization=', or "
            f"'?vault=personal'."
        )
    return str(matches[0].get("id"))


def extract_field(item: dict[str, Any], ref: PmReference) -> str:
    """The item's value for the reference's field, or the refusal why not.

    Values never appear in an error: every message names the item and the
    field, and stops there.
    """
    label = ref.label
    if ref.field is not None:
        if ref.field == "notes":
            # `notes` sits on the item itself, not under `login` — the one
            # built-in slot that is not login-shaped.
            value: Any = item.get("notes")
        else:
            login = item.get("login")
            if not isinstance(login, dict):
                raise FieldNotFoundError(
                    f"Item behind {label!r} has no login block — 'login' "
                    f"fields live on login items (this item's type may be a "
                    f"note, card or identity)."
                )
            if ref.field == "uri":
                return _first_uri(login, label)
            value = login.get(ref.field)
    else:
        assert ref.custom_field is not None
        value = _custom_field(item, ref.custom_field, label)

    if value is None or str(value) == "":
        raise FieldNotFoundError(
            f"Item behind {label!r} stores no value for that field. An empty "
            f"value would sit in the vault pretending to be a credential."
        )
    return str(value)


def _first_uri(login: dict[str, Any], label: str) -> str:
    """The first URI — ``bw get uri``'s own convention."""
    entry = _first_uri_entry(login)
    if entry is None:
        raise FieldNotFoundError(f"Item behind {label!r} stores no uri.")
    return str(entry["uri"])


def _first_uri_entry(login: dict[str, Any]) -> dict[str, Any] | None:
    uris = login.get("uris")
    if not isinstance(uris, list):
        return None
    return next(
        (entry for entry in uris if isinstance(entry, dict) and entry.get("uri")),
        None,
    )


def _custom_field(item: dict[str, Any], name: str, label: str) -> Any:
    entry = _custom_field_entry(item, name, label)
    if entry is None:
        raise FieldNotFoundError(
            f"Item behind {label!r} has no custom field named {name!r}."
        )
    return entry.get("value")


def _custom_field_entry(
    item: dict[str, Any], name: str, label: str
) -> dict[str, Any] | None:
    fields = item.get("fields")
    if not isinstance(fields, list):
        return None
    matches = [
        entry
        for entry in fields
        if isinstance(entry, dict) and entry.get("name") == name
    ]
    if len(matches) > 1:
        # Bitwarden allows duplicate field names within one item. Picking a
        # winner would make the value depend on which field a colleague
        # added last.
        raise AmbiguousFieldError(
            f"Item behind {label!r} carries {len(matches)} custom fields "
            f"named {name!r}. Rename one in the vault, or address a "
            f"built-in slot instead."
        )
    return matches[0] if matches else None


def _set_field(item: dict[str, Any], ref: PmReference, value: str) -> None:
    if ref.field == "notes":
        item["notes"] = value
        return
    if ref.field is None:
        assert ref.custom_field is not None
        custom = _custom_field_entry(item, ref.custom_field, ref.label)
        if custom is not None:
            custom["value"] = value
            return
        _append_field(
            item, "fields", {"name": ref.custom_field, "value": value, "type": 1}
        )
        return

    login = item.get("login")
    if not isinstance(login, dict):
        raise InvalidWriteReferenceError("The destination item has no login fields.")
    if ref.field != "uri":
        login[ref.field] = value
        return
    uri = _first_uri_entry(login)
    if uri is not None:
        uri["uri"] = value
    else:
        _append_field(login, "uris", {"uri": value})


def _append_field(obj: dict[str, Any], key: str, entry: dict[str, Any]) -> None:
    fields = obj.get(key)
    if fields is None:
        obj[key] = [entry]
    elif isinstance(fields, list):
        fields.append(entry)
    else:
        raise BwCommandError("`bw get item` returned an invalid field list.")
