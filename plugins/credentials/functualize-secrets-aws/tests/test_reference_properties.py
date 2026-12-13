"""The reference grammar, as properties (spec B1; K-C1).

``test_reference.py`` pins examples. These generate them: any name with any
subset of the four overrides, written in any order and either raw or
percent-encoded, parses back to exactly what was written; and every kind of
malformed reference is refused, whatever the rest of it looks like.

The renderer below lives in the test on purpose. The package has no public
"render a reference" function and does not need one; the property is about the
parser.
"""

from __future__ import annotations

import re
from urllib.parse import quote

import pytest
from functualize_secrets_aws import (
    HONOURED_KEYS,
    AwsReference,
    InvalidReferenceError,
    UnknownOverrideError,
    parse_reference,
)
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

settings.register_profile(
    "secrets-aws", max_examples=150, suppress_health_check=[HealthCheck.too_slow]
)
settings.load_profile("secrets-aws")

#: SSM names are `[a-zA-Z0-9_.-/]`; ARNs add `:`. Neither admits `?`.
names = st.from_regex(r"[A-Za-z0-9_.\-/:]{1,60}", fullmatch=True)
profiles = st.from_regex(r"[A-Za-z0-9_+.\-@]{1,24}", fullmatch=True)
regions = st.from_regex(
    r"(us|eu|ap|sa|ca|me|af|il|cn)(-gov)?-[a-z]{4,9}-[1-9]", fullmatch=True
)
accounts = st.from_regex(r"[0-9]{12}", fullmatch=True)
roles = st.builds(
    lambda account, path: f"arn:aws:iam::{account}:role/{path}",
    accounts,
    st.from_regex(r"[A-Za-z0-9+=,.@_\-/]{1,40}", fullmatch=True),
)
overrides = st.fixed_dictionaries(
    {},
    optional={
        "profile": profiles,
        "region": regions,
        "account": accounts,
        "role": roles,
    },
)


def render(name: str, values: dict[str, str], order: list[str], *, encode: bool) -> str:
    if not values:
        return name
    pairs = [f"{k}={quote(values[k], safe='') if encode else values[k]}" for k in order]
    return f"{name}?{'&'.join(pairs)}"


@st.composite
def references(draw: st.DrawFn) -> tuple[str, AwsReference]:
    name = draw(names)
    values = draw(overrides)
    order = draw(st.permutations(sorted(values)))
    encode = draw(st.booleans())
    return render(name, values, list(order), encode=encode), AwsReference(
        name=name, **values
    )


@given(references())
def test_property_any_valid_reference_round_trips(
    case: tuple[str, AwsReference],
) -> None:
    text, expected = case

    assert parse_reference(text) == expected


@given(names, profiles)
def test_property_a_plus_is_never_read_as_a_space(name: str, profile: str) -> None:
    raw = f"{name}?profile={profile}+x"

    assert parse_reference(raw).profile == f"{profile}+x"


@given(names)
def test_property_a_present_empty_query_is_refused(name: str) -> None:
    with pytest.raises(InvalidReferenceError):
        parse_reference(f"{name}?")


@given(
    names,
    st.from_regex(r"[a-z_]{1,14}", fullmatch=True),
    st.text(min_size=1, max_size=10),
)
def test_property_an_unknown_key_is_refused(name: str, key: str, value: str) -> None:
    if key in HONOURED_KEYS:
        return
    value = quote(value, safe="")
    with pytest.raises(UnknownOverrideError, match="Unknown override"):
        parse_reference(f"{name}?{key}={value}")


@given(names, st.sampled_from(HONOURED_KEYS))
def test_property_a_repeated_key_is_refused(name: str, key: str) -> None:
    good = {
        "profile": "p",
        "region": "us-east-1",
        "account": "123456789012",
        "role": "arn:aws:iam::123456789012:role/R",
    }[key]
    with pytest.raises(InvalidReferenceError, match="more than once"):
        parse_reference(f"{name}?{key}={good}&{key}={good}")


@given(names, st.sampled_from(HONOURED_KEYS))
def test_property_an_empty_value_is_refused(name: str, key: str) -> None:
    with pytest.raises(InvalidReferenceError, match="empty value"):
        parse_reference(f"{name}?{key}=")


@given(names, st.sampled_from(HONOURED_KEYS))
def test_property_a_key_without_a_value_is_refused(name: str, key: str) -> None:
    with pytest.raises(InvalidReferenceError, match="missing a '='"):
        parse_reference(f"{name}?{key}")


@given(names, profiles)
def test_property_an_empty_entry_is_refused(name: str, profile: str) -> None:
    with pytest.raises(InvalidReferenceError, match="Empty entry"):
        parse_reference(f"{name}?profile={profile}&&region=us-east-1")


@given(st.text(max_size=30).filter(lambda s: "?" not in s))
def test_property_an_empty_name_is_refused(rest: str) -> None:
    with pytest.raises(InvalidReferenceError, match="No secret id"):
        parse_reference(f"?{quote(rest, safe='=&')}")


@given(
    names,
    st.text(min_size=1, max_size=20).filter(
        lambda s: not re.fullmatch(r"\d{12}", s.strip())
    ),
)
def test_property_a_malformed_account_is_refused(name: str, account: str) -> None:
    with pytest.raises(InvalidReferenceError):
        parse_reference(f"{name}?account={quote(account, safe='')}")


@given(names, st.text(min_size=1, max_size=20))
def test_property_a_malformed_region_is_refused(name: str, region: str) -> None:
    if re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-\d+", region.strip()):
        return
    with pytest.raises(InvalidReferenceError):
        parse_reference(f"{name}?region={quote(region, safe='')}")


@given(names, st.text(min_size=1, max_size=40))
def test_property_a_role_that_is_not_an_iam_role_arn_is_refused(
    name: str, role: str
) -> None:
    if re.fullmatch(r"arn:aws[a-z-]*:iam::\d{12}:role/\S+", role.strip()):
        return
    with pytest.raises(InvalidReferenceError):
        parse_reference(f"{name}?role={quote(role, safe='')}")
