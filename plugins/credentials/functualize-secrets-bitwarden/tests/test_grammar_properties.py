"""Both reference grammars, as properties (plugin test standard K-C1).

``test_reference.py`` and ``test_pm_reference.py`` pin chosen examples. These
generate the inputs instead: every valid reference parses to the parts it was
built from and survives a round trip through its parsed form, every refusal
holds for every input of its kind, and arbitrary text either parses or raises
``InvalidReferenceError`` — never anything else, because core reports a sync
failure by exception class and an ``AttributeError`` would name nothing.
"""

from __future__ import annotations

import string

import pytest
from functualize_secrets_bitwarden import (
    CUSTOM_FIELD_PREFIX,
    HONOURED_KEYS,
    PM_FIELDS,
    BwsReference,
    InvalidReferenceError,
    PmReference,
    parse_pm_reference,
    parse_reference,
)
from hypothesis import given
from hypothesis import strategies as st

pytestmark = pytest.mark.slow

_uuids = st.uuids().map(str) | st.uuids().map(lambda u: str(u).upper())

#: Characters a key name or item name may use without meaning anything to
#: either grammar (no '?', '&', '=', '/', '%').
_NAME_CHARS = string.ascii_letters + string.digits + "_-. "
_names = (
    st.text(_NAME_CHARS, min_size=1, max_size=40)
    .map(str.strip)
    .filter(lambda s: bool(s) and not _is_uuid_shaped(s))
)


def _is_uuid_shaped(value: str) -> bool:
    try:
        parse_reference(value)
    except InvalidReferenceError:
        return False
    return parse_reference(value).secret_id is not None


# --- bws:// ------------------------------------------------------------------


def _render_bws(ref: BwsReference, order: list[str]) -> str:
    target = ref.secret_id or ref.key or ""
    pairs = [(k, getattr(ref, k)) for k in order if getattr(ref, k) is not None]
    return target + ("?" + "&".join(f"{k}={v}" for k, v in pairs) if pairs else "")


@given(
    key=_names,
    project=st.none() | _uuids,
    organization=st.none() | _uuids,
    order=st.permutations(list(HONOURED_KEYS)),
)
def test_a_key_reference_round_trips(
    key: str, project: str | None, organization: str | None, order: list[str]
) -> None:
    built = BwsReference(key=key, project=project, organization=organization)
    text = _render_bws(built, order)

    parsed = parse_reference(text)

    assert parsed == built
    assert parse_reference(_render_bws(parsed, list(HONOURED_KEYS))) == parsed


@given(secret_id=_uuids)
def test_a_uuid_reference_resolves_by_id(secret_id: str) -> None:
    parsed = parse_reference(secret_id)
    assert parsed == BwsReference(secret_id=secret_id)


@given(secret_id=_uuids, key=st.sampled_from(HONOURED_KEYS), value=_uuids)
def test_no_override_applies_to_a_uuid(secret_id: str, key: str, value: str) -> None:
    with pytest.raises(InvalidReferenceError, match="cannot apply"):
        parse_reference(f"{secret_id}?{key}={value}")


@given(
    key=_names,
    unknown=st.text(string.ascii_lowercase + "_", min_size=1, max_size=20).filter(
        lambda k: k not in HONOURED_KEYS
    ),
    value=_uuids,
)
def test_an_unknown_override_is_refused(key: str, unknown: str, value: str) -> None:
    with pytest.raises(InvalidReferenceError, match="Unknown override"):
        parse_reference(f"{key}?{unknown}={value}")


@given(key=_names, name=st.sampled_from(HONOURED_KEYS), a=_uuids, b=_uuids)
def test_a_repeated_override_is_refused(key: str, name: str, a: str, b: str) -> None:
    with pytest.raises(InvalidReferenceError, match="more than once"):
        parse_reference(f"{key}?{name}={a}&{name}={b}")


@given(key=_names, name=st.sampled_from(HONOURED_KEYS), value=_names)
def test_an_override_that_is_not_a_uuid_is_refused(
    key: str, name: str, value: str
) -> None:
    with pytest.raises(InvalidReferenceError, match="must be a uuid"):
        parse_reference(f"{key}?{name}={value}")


@given(query=st.text(max_size=30))
def test_an_empty_target_is_refused(query: str) -> None:
    with pytest.raises(InvalidReferenceError):
        parse_reference(f"?{query}")


@given(text=st.text(max_size=80))
def test_bws_parses_or_refuses_by_name_and_nothing_else(text: str) -> None:
    try:
        parsed = parse_reference(text)
    except InvalidReferenceError as exc:
        assert "in reference:" in str(exc)
    else:
        assert (parsed.secret_id is None) != (parsed.key is None)


# --- bwpm:// -----------------------------------------------------------------

_items = _uuids | _names.filter(lambda s: "/" not in s)
_custom_names = st.text(
    st.characters(blacklist_characters="?", blacklist_categories=("Cs",)),
    min_size=1,
    max_size=30,
)


def _render_pm(ref: PmReference) -> str:
    item = ref.item_id or ref.item_name or ""
    slot = (
        f"{CUSTOM_FIELD_PREFIX}{ref.custom_field}"
        if ref.custom_field is not None
        else ref.field
    )
    return f"{item}/{slot}"


@given(item=_items, field=st.sampled_from(PM_FIELDS))
def test_a_builtin_field_reference_round_trips(item: str, field: str) -> None:
    parsed = parse_pm_reference(f"{item}/{field}")

    assert parsed.field == field
    assert parsed.custom_field is None
    assert (parsed.item_id or parsed.item_name) == item
    assert parse_pm_reference(_render_pm(parsed)) == parsed


@given(item=_items, name=_custom_names)
def test_a_custom_field_reference_round_trips_even_with_a_slash(
    item: str, name: str
) -> None:
    """The split is on the first '/', so a custom field name may hold one."""
    parsed = parse_pm_reference(f"{item}/{CUSTOM_FIELD_PREFIX}{name}")

    assert parsed.custom_field == name
    assert parsed.field is None
    assert parse_pm_reference(_render_pm(parsed)) == parsed


@given(item=_items, field=st.sampled_from(PM_FIELDS), query=st.text(max_size=20))
def test_any_query_is_refused(item: str, field: str, query: str) -> None:
    with pytest.raises(InvalidReferenceError, match="takes no query"):
        parse_pm_reference(f"{item}/{field}?{query}")


@given(
    item=_items,
    field=st.text(string.ascii_lowercase + "-_", min_size=1, max_size=20).filter(
        lambda f: f not in PM_FIELDS and not f.startswith(CUSTOM_FIELD_PREFIX)
    ),
)
def test_an_unknown_field_is_refused(item: str, field: str) -> None:
    with pytest.raises(InvalidReferenceError, match="Unknown field"):
        parse_pm_reference(f"{item}/{field}")


@given(item=_items)
def test_a_missing_field_is_refused_never_defaulted(item: str) -> None:
    with pytest.raises(InvalidReferenceError, match="never defaulted"):
        parse_pm_reference(f"{item}/")
    with pytest.raises(InvalidReferenceError):
        parse_pm_reference(item)


@given(field=st.sampled_from(PM_FIELDS))
def test_a_missing_item_is_refused(field: str) -> None:
    with pytest.raises(InvalidReferenceError, match="No item"):
        parse_pm_reference(f"/{field}")


@given(text=st.text(max_size=80))
def test_bwpm_parses_or_refuses_by_name_and_nothing_else(text: str) -> None:
    try:
        parsed = parse_pm_reference(text)
    except InvalidReferenceError as exc:
        assert "in reference:" in str(exc)
    else:
        assert (parsed.field is None) != (parsed.custom_field is None)
        assert (parsed.item_id is None) != (parsed.item_name is None)
