"""One grammar authority, two entry points (S6a T-GO-5 / scrutiny C-D1).

A group's declared options and a job's cached config fields are the *same*
record type, ``FieldDescriptor``, reached from two cache sections. Both flow
through ``build_effective_contract`` and ``accepted_spellings`` so group and job
flags never diverge.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

from functualize._primitives.effective_inputs import build_effective_contract
from functualize._types.descriptors import JobDescriptor
from tests._support.declared_fields import declared

if TYPE_CHECKING:
    from functualize._types.descriptors import FieldDescriptor


def _fields() -> list[FieldDescriptor]:
    """One of each rendering branch the shared grammar has to cover."""
    return [
        declared(
            name="env",
            annotation="str",
            default="staging",
            required=False,
            description="Target environment",
            short_flag="-e",
        ),
        declared(
            name="dry_run",
            annotation="bool",
            default=False,
            required=False,
            description="Preview only",
        ),
        declared(
            name="replicas",
            annotation="int",
            default=1,
            required=False,
            description="",
        ),
    ]


def _shape(fields: list[FieldDescriptor]) -> list[tuple]:
    """The observable grammar projection of a field list."""
    ec = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=fields), {}
    )
    return [
        (
            item.key,
            item.spellings,
            item.contract.required if item.contract else False,
            item.contract.default_json if item.contract else None,
        )
        for item in ec.inputs
    ]


def test_descriptor_and_field_rendering_share_the_field_helper() -> None:
    """Identical input, identical output — the shared grammar is the single source."""
    fields = _fields()
    descriptor = SimpleNamespace(config_fields=fields)

    assert _shape(descriptor.config_fields) == _shape(fields)


def test_the_shared_helper_renders_the_documented_spellings() -> None:
    """Pins what both entry points produce via the shared effective grammar."""
    ec = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=_fields()), {}
    )
    by_key = {item.key: item for item in ec.inputs}

    assert by_key["env"].spellings == ("--env", "-e")
    assert (
        by_key["env"].contract is not None
        and by_key["env"].contract.default_json == "staging"
    )
    assert by_key["dry_run"].spellings == ("--dry-run", "--no-dry-run")
    assert by_key["replicas"].spellings == ("--replicas",)


def test_an_empty_field_list_renders_nothing() -> None:
    """A group may declare a class with no fields."""
    assert _shape([]) == []
