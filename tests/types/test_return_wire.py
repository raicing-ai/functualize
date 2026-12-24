"""``json_safe`` — the one JSON-safe form of a job's return value.

Row-per-branch tests of the conversion table in
``functualize._types.return_wire`` (feature: adapter-result-fidelity,
spec R1). Two properties matter more than the rows themselves:

- the form is the one MCP already returns for the same value — the
  cross-adapter agreement test (``tests/adapters/``) pins that against the
  real MCP serializer, and these rows only pin the rule itself;
- an unconvertible object still answers as ``str(value)`` instead of
  failing the response.
"""

from __future__ import annotations

import datetime
import enum
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import BaseModel

from functualize.types import json_safe


class _Model(BaseModel):
    host: str
    free_gb: int


class _Colour(enum.Enum):
    RED = "red"


class _IntLevel(enum.IntEnum):
    LOW = 1


class _StrColour(enum.StrEnum):
    RED = "red"


@dataclass(frozen=True)
class _Report:
    host: str
    when: datetime.date
    colour: _Colour


class _Opaque:
    """Anything the rule cannot convert."""


# ── Plain values do not move ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("hello", "hello"),
        (42, 42),
        (3.14, 3.14),
        (True, True),
        (False, False),
    ],
)
def test_plain_values_pass_through(value: Any, expected: Any) -> None:
    assert json_safe(value) == expected
    assert json_safe(value) is value  # identity: not rebuilt, not copied


def test_plain_list_and_dict_unchanged() -> None:
    value: list[dict[str, int]] = [{"a": 1}, {"b": [1, 2]}]
    assert json_safe(value) == value


# ── Scalars inside containers ───────────────────────────────────────────


def test_tuple_becomes_a_list() -> None:
    assert json_safe((1, "two")) == [1, "two"]


def test_non_string_dict_keys_become_strings() -> None:
    assert json_safe({1: "one"}) == {"1": "one"}


# ── Dates, times, enums ─────────────────────────────────────────────────


def test_datetime_date_and_time_become_iso_strings() -> None:
    value = datetime.datetime(2026, 12, 23, 10, 30, 0)
    assert json_safe(value) == "2026-12-23T10:30:00"
    assert json_safe(datetime.date(2026, 12, 23)) == "2026-12-23"
    assert json_safe(datetime.time(10, 30)) == "10:30:00"


def test_enum_becomes_its_value() -> None:
    result = json_safe(_Colour.RED)
    assert result == "red"
    assert type(result) is str


def test_int_enum_becomes_its_value() -> None:
    result = json_safe(_IntLevel.LOW)
    assert result == 1
    assert type(result) is int


def test_str_enum_becomes_its_value() -> None:
    result = json_safe(_StrColour.RED)
    assert result == "red"
    assert type(result) is str


def test_enum_nested_inside_containers() -> None:
    assert json_safe({"colour": [_Colour.RED]}) == {"colour": ["red"]}


# ── Models and dataclasses, at any depth ────────────────────────────────


def test_model_becomes_its_fields() -> None:
    assert json_safe(_Model(host="db1", free_gb=42)) == {
        "host": "db1",
        "free_gb": 42,
    }


def test_dataclass_becomes_its_fields_with_json_safe_scalars() -> None:
    report = _Report(host="db1", when=datetime.date(2026, 12, 23), colour=_Colour.RED)
    assert json_safe(report) == {
        "host": "db1",
        "when": "2026-12-23",
        "colour": "red",
    }


def test_model_nested_in_list_in_dict_converts_at_every_level() -> None:
    value = {"reports": [_Model(host="db1", free_gb=42)]}
    assert json_safe(value) == {"reports": [{"host": "db1", "free_gb": 42}]}


def test_dataclass_nested_in_model_converts() -> None:
    class _Outer(BaseModel):
        report: _Report

    value = _Outer(
        report=_Report(host="db1", when=datetime.date(2026, 12, 23), colour=_Colour.RED)
    )
    assert json_safe(value) == {
        "report": {
            "host": "db1",
            "when": "2026-12-23",
            "colour": "red",
        }
    }


# ── The fallback ────────────────────────────────────────────────────────


def test_unconvertible_object_falls_back_to_str() -> None:
    value = _Opaque()
    assert json_safe(value) == str(value)


def test_unconvertible_object_inside_a_dict_falls_back_to_str() -> None:
    opaque = _Opaque()
    assert json_safe({"thing": opaque}) == {"thing": str(opaque)}


def test_result_is_json_encodable() -> None:
    import json

    value = {
        "report": _Report(
            host="db1", when=datetime.date(2026, 12, 23), colour=_Colour.RED
        ),
        "opaque": _Opaque(),
    }
    json.dumps(json_safe(value))  # must not raise
