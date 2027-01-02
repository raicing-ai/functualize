"""The ``bwpm://`` reference grammar (revision 2).

::

    bwpm://<item name or ID>/<field>[?collection=<name or ID>][&organization=<name or ID>]
    bwpm://<item name or ID>/<field>?vault=personal

One item, one field, and a field that is never defaulted
--------------------------------------------------------

``<item>`` is a Password Manager item addressed by its **uuid** — one
``bw get item`` call — or by its **exact name**, which lists the vault and
matches. ``<field>`` is one of the five built-in slots (``password``,
``username``, ``totp``, ``notes``, ``uri``) or ``field:<name>`` for a custom
field by exact name. There is no default field: ``bwpm://deploy-token`` does
not mean the password, it means nothing — an item alone does not say which of
its values a config file wants, and guessing the obvious one would resolve a
config file differently from what its author read on the screen when they
wrote it.

An unknown field is an error, not a no-op. A caller who writes
``bwpm://item/api-key`` has stated an intent; quietly resolving under a
different one is the defect this rule exists to remove. A bare custom name
gets a close-match suggestion pointing at the ``field:`` prefix, because the
two spellings differ by six characters a reader can unsee once shown.

Query options
-------------

Name lookups may be narrowed with ``?collection=``, ``?organization=``, or
``?vault=personal``. ``vault=personal`` is mutually exclusive with
``collection`` and ``organization``. Any other query key, repeated key, empty
value, or bare ``?`` is refused.

An item UUID is already exact, so pairing any query option with a UUID item is
refused rather than silently ignored.

Percent-decoding
----------------

Path and query components are percent-decoded strictly (for example
``Team%2FDev``); ``+`` is preserved literally. A literal ``%`` must be written
as ``%25``.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from dataclasses import field as dataclass_field

from functualize_secrets_bitwarden._reference import (
    _decode_component,
    _fail,
    _is_uuid,
    _split_pairs,
)

__all__ = [
    "PM_FIELDS",
    "CUSTOM_FIELD_PREFIX",
    "PmReference",
    "parse_pm_reference",
]

#: The built-in slots a reference may name directly.
PM_FIELDS: tuple[str, ...] = ("notes", "password", "totp", "uri", "username")

#: Prefix that addresses a custom field by exact name.
CUSTOM_FIELD_PREFIX = "field:"

_FIELD_SEGMENT = "/"
_PM_HONOURED_KEYS: tuple[str, ...] = ("collection", "organization", "vault")
_PERSONAL_VAULT = "personal"


@dataclass(frozen=True)
class PmReference:
    """A parsed reference: which item, which field, and optional scope."""

    item_id: str | None = None
    """Set when the reference was a uuid. Resolves in one ``bw get item``."""

    item_name: str | None = None
    """Set when the reference was a name. Lists the vault and matches exactly."""

    field: str | None = None
    """The built-in slot, when the reference named one."""

    custom_field: str | None = None
    """The custom field's exact name, when the reference used ``field:``."""

    collection: str | None = None
    """Optional collection name or uuid narrowing a name lookup."""

    organization: str | None = None
    """Optional organization name or uuid narrowing a name lookup."""

    vault: str | None = None
    """Optional vault scope; only ``'personal'`` is supported."""

    raw_item_name: str | None = dataclass_field(default=None, repr=False, compare=False)
    """Raw (pre-decoding) item name, used only to hint ``%25`` on misses."""

    @property
    def label(self) -> str:
        """How to name this reference in an error. Never a value."""
        item = self.item_id or self.item_name or "<empty>"
        if self.custom_field is not None:
            slot = f"{CUSTOM_FIELD_PREFIX}{self.custom_field}"
        else:
            slot = self.field or "<no field>"
        parts = [
            f"{key}={value}"
            for key, value in (
                ("collection", self.collection),
                ("organization", self.organization),
                ("vault", self.vault),
            )
            if value is not None
        ]
        suffix = f"?{'&'.join(parts)}" if parts else ""
        return f"{item}/{slot}{suffix}"


def _suggest(field: str) -> str:
    if field.startswith(CUSTOM_FIELD_PREFIX):
        return ""
    close = difflib.get_close_matches(field, PM_FIELDS, n=1, cutoff=0.6)
    hinted = f"{CUSTOM_FIELD_PREFIX}{field}"
    if close:
        return f" Did you mean '{close[0]}', or '{hinted}' for a custom field?"
    return f" Custom fields are addressed as '{hinted}'."


def _suggest_query_key(key: str) -> str:
    close = difflib.get_close_matches(key, _PM_HONOURED_KEYS, n=1, cutoff=0.6)
    return f" Did you mean '{close[0]}'?" if close else ""


def _parse_query(query: str, reference: str) -> dict[str, str]:
    if not query:
        raise _fail(reference, "Empty query string after '?'.")
    values: dict[str, str] = {}
    for key, value in _split_pairs(query, reference):
        if key not in _PM_HONOURED_KEYS:
            raise _fail(
                reference,
                f"Unknown override '{key}'.{_suggest_query_key(key)} "
                f"Honoured keys: {', '.join(_PM_HONOURED_KEYS)}.",
            )
        if key in values:
            raise _fail(
                reference,
                f"Override '{key}' given more than once; which one wins is "
                f"not something this grammar should have to guess.",
            )
        if not value:
            raise _fail(reference, f"Override '{key}' has an empty value.")
        values[key] = value

    vault = values.get("vault")
    if vault is not None:
        if vault != _PERSONAL_VAULT:
            raise _fail(
                reference,
                f"Unknown value {vault!r} for 'vault'. Only "
                f"'vault={_PERSONAL_VAULT}' is supported.",
            )
        if "collection" in values or "organization" in values:
            raise _fail(
                reference,
                "'vault=personal' cannot be combined with 'collection' or "
                "'organization'.",
            )
    return values


def parse_pm_reference(reference: str) -> PmReference:
    """Parse a ``bwpm://`` reference into its parts.

    Args:
        reference: Everything after ``bwpm://``, exactly as core passed it.

    Returns:
        The parsed reference, addressed by uuid or by exact item name, with
        either a built-in field or a custom field name and optional query scope.

    Raises:
        InvalidReferenceError: No item, no field, an unknown field, an empty
            ``field:`` name, malformed percent-encoding, an invalid query, or
            any query paired with an item uuid — all decided before any
            subprocess spawns.
    """
    path, has_query, query = reference.partition("?")

    # The split is on the *first* slash, so a `field:` name may itself
    # contain one — everything after the prefix is the name. An item name
    # holding a slash is percent-encoded as `%2F`.
    raw_item, has_slash, raw_field = path.partition(_FIELD_SEGMENT)
    if not raw_item:
        raise _fail(reference, "No item before the '/'.")
    item = _decode_component(raw_item, reference)
    if not item:
        raise _fail(reference, "No item before the '/'.")
    if not has_slash or not raw_field:
        raise _fail(
            reference,
            "No field after the '/'. A field is never defaulted: name one of "
            f"{', '.join(PM_FIELDS)}, or a custom field as "
            f"'{CUSTOM_FIELD_PREFIX}<name>'.",
        )

    builtin_field: str | None = None
    custom_name: str | None = None
    if raw_field.startswith(CUSTOM_FIELD_PREFIX):
        raw_custom = raw_field[len(CUSTOM_FIELD_PREFIX) :]
        custom_name = _decode_component(raw_custom, reference)
        if not custom_name:
            raise _fail(
                reference,
                f"'{CUSTOM_FIELD_PREFIX}' names a custom field, and no name "
                f"followed it.",
            )
    else:
        decoded_field = _decode_component(raw_field, reference)
        if decoded_field in PM_FIELDS:
            builtin_field = decoded_field
        else:
            raise _fail(
                reference,
                f"Unknown field '{decoded_field}'.{_suggest(decoded_field)} "
                f"Honoured fields: {', '.join(PM_FIELDS)}, or a custom field "
                f"as '{CUSTOM_FIELD_PREFIX}<name>'.",
            )

    values = _parse_query(query, reference) if has_query else {}
    by_id = _is_uuid(item)
    if by_id and has_query:
        raise _fail(
            reference,
            f"{', '.join(sorted(values))} cannot apply to an item addressed "
            f"by uuid: the id is already exact. Drop the query, or address "
            f"the item by its name.",
        )

    return PmReference(
        item_id=item if by_id else None,
        item_name=None if by_id else item,
        field=builtin_field,
        custom_field=custom_name,
        collection=values.get("collection"),
        organization=values.get("organization"),
        vault=values.get("vault"),
        raw_item_name=None if by_id else raw_item,
    )
