"""Build the JSON Schema for a job's parameters (schema boundary).

The properties are the parameter contracts' own ``json_schema`` (D4: one
shape-to-JSON-Schema function), so the published type of a parameter is the
contract's verdict — never a second mapping from annotation spellings. The
``required`` list is the contracts' requiredness. Together these are what
makes the four renderings one description: the CLI's parameters come from the
same contracts (T2), and both this function and the MCP schema builder read
them (T6 / contracts.md §8).

An ad-hoc contractless field can still publish a string property. Discovered
job and group fields carry contracts, which own their type and verdict.

Enumerations are *not* a vocabulary entry, because they are not part of the
type mapping: an enum contract's ``json_schema`` carries its ``enum`` values
from the shape (``Literal``), and the fallback adds ``enum`` per field from the
field's choices.

Group options are merged inside ``job_input_schema`` through
:func:`build_effective_contract`: own parameters, class fields, path
``GroupOptions``, and injected off-path ``GroupOptions`` share one admitted
ownership decision, with no silent clash winner. Merged group options are
never ``required`` — "a group option always has a resolved value (default <
file < env)", so demanding one from the caller would make every call carry it.
The core renderer performs this projection for ``info``, MCP, and AI tool-scope,
so their properties and requiredness agree by construction.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from functualize._primitives.effective_inputs import build_effective_contract
from functualize._types.descriptors import (
    FieldDescriptor,
    GroupOptionsSpec,
    JobDescriptor,
)
from functualize._types.effective_inputs import InputOwner, InputReach, OwnerKind
from functualize._types.parameter_contract import Verdict

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

__all__ = ["field_property", "input_schema", "job_input_schema"]


def _is_json_native(default: Any) -> bool:
    """True when a default belongs in a schema as a literal value.

    This function serves two masters: the schema extractor includes the
    per-field ``default`` when it is JSON-native, and `field_property` gates a
    contract's ``default_json`` the same way. ``None`` is excluded on purpose:
    it is how both sources spell "no default" (the `_REQUIRED_SENTINEL` for a
    contract, `FieldDescriptor.default`'s `None`).
    """
    if isinstance(default, str | int | float | bool):
        return True
    if isinstance(default, list | tuple):
        return all(_is_json_native(item) for item in default)
    if isinstance(default, dict):
        return all(
            isinstance(key, str) and _is_json_native(value)
            for key, value in default.items()
        )
    return False


def field_property(field: FieldDescriptor) -> dict[str, Any]:
    """The JSON Schema property for a field (schema boundary).

    A property is the field's parameter contract's ``json_schema`` (D4),
    enriched with the declaration's description and the contract's JSON
    default. The contract is the cached verdict, so the default survives a
    cold boot even when the live field's own default does not (F-34). A field
    with no contract publishes a string property, preserving the per-field
    ``enum`` and default rules.
    """
    contract = getattr(field, "contract", None)
    if contract is not None:
        if contract.json_schema is None:
            return {}
        prop = dict(contract.json_schema)
    else:
        prop = {"type": "string"}
    if field.description:
        prop["description"] = field.description
    if contract is not None:
        if not contract.required and _is_json_native(contract.default_json):
            prop["default"] = contract.default_json
    elif not field.required and _is_json_native(field.default):
        prop["default"] = field.default
    if contract is None and field.choices:
        prop["enum"] = list(field.choices)
    return prop


def input_schema(fields: Iterable[FieldDescriptor]) -> dict[str, Any]:
    """A JSON Schema object for a field collection.

    `required` is the contracts' requiredness — whether the declaration has a
    default — not the extractor's per-field judgement; a field with no contract
    keeps its own `required` flag. An empty `required` list is omitted: an empty
    required list is noise on a schema every consumer must branch on.
    """
    properties: dict[str, Any] = {}
    required: list[str] = []
    for field in fields:
        contract = getattr(field, "contract", None)
        if contract is not None and contract.json_schema is None:
            # The contract publishes nothing: an `INJECTED` parameter is filled
            # by the engine (B-22), and a `REJECTED_DISCOVERY` one is refused at
            # discovery, so no caller may supply either.
            continue
        properties[field.name] = field_property(field)
        needed = contract.required if contract is not None else field.required
        if needed:
            required.append(field.name)
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def _as_field_descriptor(field: Any) -> FieldDescriptor:
    if isinstance(field, FieldDescriptor):
        return field
    return FieldDescriptor(
        name=field.name,
        default=getattr(field, "default", None),
        description=getattr(field, "description", "") or "",
        required=bool(getattr(field, "required", False)),
        choices=getattr(field, "choices", None),
        positional=bool(getattr(field, "positional", False)),
        short_flag=getattr(field, "short_flag", None),
        is_stdin=bool(getattr(field, "is_stdin", False)),
        stdin_flag=getattr(field, "stdin_flag", None),
        secret=bool(getattr(field, "secret", False)),
        from_config_model=bool(getattr(field, "from_config_model", False)),
        contract=getattr(field, "contract", None),
    )


def _as_job_descriptor(descriptor: Any) -> JobDescriptor:
    if isinstance(descriptor, JobDescriptor):
        return descriptor
    return JobDescriptor(
        name=getattr(descriptor, "name", None) or "_",
        group=getattr(descriptor, "group", None),
        parameters=[
            _as_field_descriptor(f)
            for f in (getattr(descriptor, "parameters", None) or ())
        ],
        config_fields=[
            _as_field_descriptor(f)
            for f in (getattr(descriptor, "config_fields", None) or ())
        ],
        source_file=getattr(descriptor, "source_file", "") or "",
        module_path=getattr(descriptor, "module_path", "") or "",
        owner_class=getattr(descriptor, "owner_class", None),
        omitted_contracts=tuple(getattr(descriptor, "omitted_contracts", ()) or ()),
    )


def _as_group_options(
    group_options: Mapping[str, Any] | None,
) -> Mapping[str, GroupOptionsSpec]:
    if not group_options:
        return {}
    if all(isinstance(spec, GroupOptionsSpec) for spec in group_options.values()):
        return group_options
    normalized: dict[str, GroupOptionsSpec] = {}
    for group, spec in group_options.items():
        if isinstance(spec, GroupOptionsSpec):
            normalized[group] = spec
        else:
            normalized[group] = GroupOptionsSpec(
                group=getattr(spec, "group", group),
                class_name=getattr(spec, "class_name", ""),
                fields=[
                    _as_field_descriptor(f)
                    for f in (getattr(spec, "fields", None) or ())
                ],
                source_file=getattr(spec, "source_file", "") or "",
                module_path=getattr(spec, "module_path", "") or "",
            )
    return normalized


def _is_schema_value_field(field: FieldDescriptor) -> bool:
    contract = field.contract
    if contract is None:
        return True
    return contract.json_schema is not None and contract.verdict is not Verdict.INJECTED


def _fields_by_owner_key(
    descriptor: JobDescriptor,
    specs: Mapping[str, GroupOptionsSpec],
) -> dict[tuple[InputOwner, str], FieldDescriptor]:
    """Index value fields by ``(owner, key)`` without hashing EffectiveInput."""
    by_owner_key: dict[tuple[InputOwner, str], FieldDescriptor] = {}
    for field in (*descriptor.parameters, *descriptor.config_fields):
        if not _is_schema_value_field(field):
            continue
        if descriptor.owner_class is not None and field.from_config_model:
            owner = InputOwner(
                OwnerKind.CLASS, descriptor.group or "", descriptor.owner_class or ""
            )
        else:
            owner = InputOwner(
                OwnerKind.JOB, descriptor.name, descriptor.owner_class or ""
            )
        by_owner_key.setdefault((owner, field.name), field)
    for spec in specs.values():
        if not spec.class_name:
            continue
        owner = InputOwner(OwnerKind.GROUP, spec.group, spec.class_name)
        for field in spec.fields:
            if not _is_schema_value_field(field):
                continue
            by_owner_key.setdefault((owner, field.name), field)
    return by_owner_key


def job_input_schema(
    descriptor: JobDescriptor,
    *,
    group_options_class_names: Iterable[str] = (),
    group_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """A JSON Schema object for a job (schema boundary).

    Routes through :func:`build_effective_contract` so own parameters, class
    fields, path ``GroupOptions``, and injected off-path ``GroupOptions`` share
    one ownership decision across ``info``, MCP, and AI tool-scope.

    When admission reports any conflict or ambiguity (``not contract.admitted``),
    no silent clash winner is picked and an empty object schema is returned.
    A parameter whose contract names a known ``GroupOptions`` class is an
    injection point rather than a caller input. Merged group options are never
    ``required``.
    """
    normalized_descriptor = _as_job_descriptor(descriptor)
    specs = _as_group_options(group_options)
    contract = build_effective_contract(normalized_descriptor, specs)
    if not contract.admitted:
        return {"type": "object", "properties": {}, "required": []}

    known = frozenset(name for name in group_options_class_names if name)
    fields = _fields_by_owner_key(normalized_descriptor, specs)
    properties: dict[str, Any] = {}
    required: list[str] = []
    has_own_properties = False
    for item in contract.inputs:
        if (
            item.reach is InputReach.OWN
            and item.contract is not None
            and item.contract.display in known
        ):
            continue
        field = fields.get((item.owner, item.key))
        if field is None:
            continue
        prop = field_property(field)
        if not prop:
            continue
        properties[item.key] = prop
        if item.reach is InputReach.OWN:
            has_own_properties = True
            if item.required:
                required.append(item.key)

    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    elif not has_own_properties:
        schema["required"] = []
    return schema
