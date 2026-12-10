"""Build one job's effective input namespace from declarations alone.

The pure builder behind the Effective Input Contract: it reads a
:class:`JobDescriptor` and the ``{dotted group: GroupOptionsSpec}`` map and
returns frozen owner/site/address/placement metadata plus every independent
admission conflict. It never imports a job module, runs a default factory,
reads configuration, env or vault, or touches a collector — the descriptors
and specs it reads are the same cacheable data a warm boot holds.

Admission rules (shape "Effective Input Contract"; R7-C):

* One canonical wire key per selected job. Own parameters, class fields, every
  ``GroupOptions`` on the job's group path and every injected off-path
  ``GroupOptions`` share one namespace; a key claimed twice is an
  ``input_name_conflict``, whatever the precedence would have chosen.
* One owner per flag spelling the CLI accepts: the declared long (or stdin)
  flag, its short alias and, for a single bool, the negative the grammar
  allows. Look-alike spellings (``--dry_run`` beside ``--dry-run``) are
  compared in normalized form, so they collide instead of coexisting.
* Injecting the same declaration twice is one owner, not two claims.
* Findings are aggregated, never first-wins, and refuse only the affected job:
  each job is built independently, so siblings may reuse names.

Flag spellings are exactly what ``app/adapters/click_params.render_click_params``
renders from the same :class:`CliSpelling`, with the negative decided by the
grammar's ``negative_flag_for``. An input with no CLI spelling — positional,
invocation-only or contractless — owns no flag.
"""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING

from functualize._types.effective_inputs import (
    EffectiveInput,
    EffectiveInputContract,
    InputClaim,
    InputFinding,
    InputOwner,
    InputReach,
    InputSite,
    OwnerKind,
    StorageAddress,
)
from functualize._types.flag_grammar import negative_flag_for as _negative_flag_for
from functualize._types.naming import CommandPath
from functualize._types.parameter_contract import Container, Scalar, Verdict

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from functualize._types.descriptors import (
        FieldDescriptor,
        GroupOptionsSpec,
        JobDescriptor,
    )

__all__ = [
    "AMBIGUOUS_GROUP_DECLARATION",
    "INPUT_NAME_CONFLICT",
    "UNUSED_GROUP_OPTION",
    "build_effective_contract",
    "build_effective_contracts",
    "may_appear_at",
    "owner_of_spelling",
    "unused_group_options",
]

AMBIGUOUS_GROUP_DECLARATION = "ambiguous_group_declaration"
INPUT_NAME_CONFLICT = "input_name_conflict"
UNUSED_GROUP_OPTION = "unused_group_option"


# TRANSITIONAL(5.2): ``build_effective_contract`` is wired into the published
# job schema (task 2.3); ``build_effective_contracts`` and ``may_appear_at``
# remain transitional until task 5.2 routes CLI placement through them.
def build_effective_contracts(
    descriptors: Iterable[JobDescriptor],
    group_options: Mapping[str, GroupOptionsSpec],
) -> dict[str, EffectiveInputContract]:
    """Every job's contract, each built independently of the others.

    A conflict in one job's namespace never refuses a sibling, and group-only
    nodes have no contract to refuse.
    """
    return {
        descriptor.name: build_effective_contract(descriptor, group_options)
        for descriptor in descriptors
    }


def build_effective_contract(
    descriptor: JobDescriptor,
    group_options: Mapping[str, GroupOptionsSpec],
) -> EffectiveInputContract:
    """The effective input namespace of ``descriptor`` and its findings."""
    path = CommandPath.of(descriptor.group, descriptor.name).segments
    site = InputSite(descriptor.source_file, descriptor.module_path)
    injected, ambiguous = _resolve_injections(
        _injected_declarations(descriptor), group_options
    )
    inputs = list(_own_inputs(descriptor, path, site))
    # A mounted child namespace precedes the declared group in the command
    # path; group option placement is measured from the group itself.
    offset = len(path) - 1 - len(descriptor.group.split(".")) if descriptor.group else 0
    claimed: set[str] = set()
    for spec, segments in _specs_on_path(descriptor.group, group_options):
        claimed.add(spec.group)
        earliest = path[: offset + len(segments)]
        consumed = spec.group in injected
        inputs.extend(_group_inputs(spec, InputReach.PATH, earliest, consumed))
    for spec in _off_path_specs(injected, group_options, claimed):
        inputs.extend(_group_inputs(spec, InputReach.OFF_PATH, path, True))
    findings = (
        *_ambiguity_findings(descriptor.name, ambiguous),
        *_conflicts(descriptor.name, inputs),
    )
    return EffectiveInputContract(
        job=descriptor.name,
        command_path=path,
        site=site,
        inputs=tuple(inputs),
        findings=findings,
    )


def may_appear_at(
    contract: EffectiveInputContract, item: EffectiveInput, node: Sequence[str]
) -> bool:
    """Whether a flag for ``item`` may be typed at command-path ``node``.

    A path group option may appear at its declaring group, any deeper node on
    the selected job's path, or after the job; an own or off-path input only
    after the job token. A node off the job's path (a wrong sibling) or before
    the declaring group is never legal.
    """
    node = tuple(node)
    on_path = contract.command_path[: len(node)] == node
    return on_path and len(item.earliest) <= len(node)


def owner_of_spelling(
    contract: EffectiveInputContract, spelling: str
) -> EffectiveInput | None:
    """The input that owns a flag ``spelling`` (``--name=value`` accepted).

    A refused contract names no owner: its job may not run, and answering
    would hand a later parser the very winner admission refused to pick.
    """
    if not contract.admitted:
        return None
    wanted = spelling.partition("=")[0]
    for item in contract.inputs:
        if wanted in item.spellings:
            return item
    return None


def unused_group_options(
    contract: EffectiveInputContract, supplied: Iterable[str]
) -> tuple[InputFinding, ...]:
    """Findings for supplied group-option keys the job does not consume.

    A key the job does not inject — a path option it never reads, or a key no
    group of this job declares — is refused rather than silently dropped.
    """
    consumed = {
        item.key: item
        for item in contract.inputs
        if item.reach is not InputReach.OWN and item.consumed
    }
    declared = {
        item.key: item for item in contract.inputs if item.reach is InputReach.PATH
    }
    findings = []
    for key in sorted(set(supplied)):
        if key in consumed:
            continue
        holder = declared.get(key)
        claims = (InputClaim(holder.owner, holder.site, holder.key),) if holder else ()
        findings.append(InputFinding(UNUSED_GROUP_OPTION, contract.job, key, claims))
    return tuple(findings)


# ── namespace members ────────────────────────────────────────────────────


def _is_value_input(field: FieldDescriptor) -> bool:
    """A caller-suppliable input: not injected, not refused at discovery."""
    contract = field.contract
    if contract is None:
        return True
    return contract.json_schema is not None and contract.verdict is not (
        Verdict.INJECTED
    )


def _own_inputs(
    descriptor: JobDescriptor, path: tuple[str, ...], site: InputSite
) -> Iterable[EffectiveInput]:
    """Signature parameters and class/config fields, each declaration once.

    A function job lists the same declarations in ``parameters`` and
    ``config_fields``; those collapse. A class field and a method parameter
    of one name are two declarations (``from_config_model`` tells them apart),
    so both reach admission and refuse rather than one silently winning.
    """
    seen: set[tuple[str, bool]] = set()
    fields = [*descriptor.parameters, *descriptor.config_fields]
    own = [f for f in fields if _is_value_input(f)]
    siblings = list(dict.fromkeys(f.name for f in own))
    for field in own:
        identity = (field.name, field.from_config_model)
        if identity in seen:
            continue
        seen.add(identity)
        class_field = descriptor.owner_class is not None and field.from_config_model
        if class_field:
            section = descriptor.group or ""
            owner = InputOwner(OwnerKind.CLASS, section, descriptor.owner_class or "")
            address = StorageAddress(OwnerKind.CLASS, section)
        else:
            owner = InputOwner(
                OwnerKind.JOB, descriptor.name, descriptor.owner_class or ""
            )
            address = StorageAddress(OwnerKind.JOB, descriptor.name)
        yield _input(field, owner, site, address, InputReach.OWN, path, True, siblings)


def _group_inputs(
    spec: GroupOptionsSpec,
    reach: InputReach,
    earliest: tuple[str, ...],
    consumed: bool,
) -> Iterable[EffectiveInput]:
    owner = InputOwner(OwnerKind.GROUP, spec.group, spec.class_name)
    site = InputSite(spec.source_file, spec.module_path)
    address = StorageAddress(OwnerKind.GROUP, spec.group)
    fields = [f for f in spec.fields if _is_value_input(f)]
    siblings = [f.name for f in fields]
    for field in fields:
        yield _input(field, owner, site, address, reach, earliest, consumed, siblings)


def _input(
    field: FieldDescriptor,
    owner: InputOwner,
    site: InputSite,
    address: StorageAddress,
    reach: InputReach,
    earliest: tuple[str, ...],
    consumed: bool,
    siblings: Sequence[str],
) -> EffectiveInput:
    contract = field.contract
    cli = contract.cli if contract is not None else None
    spellings = _spellings(field, siblings)
    positional = cli is not None and cli.positional and not spellings
    secret = field.secret or (
        contract is not None
        and contract.shape is not None
        and contract.shape.scalar is Scalar.SECRET_STR
    )
    return EffectiveInput(
        key=field.name,
        owner=owner,
        site=site,
        address=address,
        reach=reach,
        earliest=earliest,
        spellings=spellings,
        positional=positional,
        consumed=consumed,
        required=contract.required if contract is not None else field.required,
        secret=secret,
        prompt_if_missing=contract.prompt_if_missing if contract else False,
        contract=contract,
    )


_RENDERED = frozenset(
    {Verdict.ACCEPTED_FLAG, Verdict.ACCEPTED_POSITIONAL, Verdict.CONFIG_FIELD}
)


def _spellings(field: FieldDescriptor, siblings: Sequence[str]) -> tuple[str, ...]:
    """The exact option spellings the CLI renders for ``field``, either sign.

    Mirrors ``render_click_params``: no contract, no CLI spelling, an
    unrendered verdict or a (non-config) positional renders no option; the
    long is the stdin flag or the declared long; the negative exists only for
    a single bool whose ``no_<name>`` is not a sibling's own name.
    """
    contract = field.contract
    if contract is None or contract.cli is None or contract.shape is None:
        return ()
    if contract.verdict not in _RENDERED:
        return ()
    cli, shape = contract.cli, contract.shape
    is_config = contract.verdict is Verdict.CONFIG_FIELD or field.from_config_model
    if cli.positional and not is_config:
        return ()
    names = [cli.stdin_flag or cli.long or f"--{field.name.replace('_', '-')}"]
    multiple = cli.repeatable or shape.container in {Container.LIST, Container.TUPLE}
    is_flag = shape.scalar is Scalar.BOOL and not multiple
    if (
        is_flag
        and cli.negative
        and _negative_flag_for(field.name, siblings) is not None
    ):
        names.append(cli.negative)
    if cli.short:
        names.append(cli.short)
    return tuple(dict.fromkeys(names))


def _normalize(spelling: str) -> str:
    """``--dry_run`` and ``--dry-run`` are one long spelling; shorts are exact."""
    if spelling.startswith("--"):
        return "--" + spelling[2:].replace("_", "-")
    return spelling


# ── group declarations ───────────────────────────────────────────────────


def _injected_declarations(
    descriptor: JobDescriptor,
) -> frozenset[tuple[str, str | None]]:
    """``(class name, file:qualname or None)`` of every engine-filled model.

    The injection point is an ``INJECTED`` contract whose ``display`` is the
    declaring class name — the same match ``job_input_schema`` uses — and
    whose ``Injection.declaration`` is its identity when discovery recorded
    one. Injecting one declaration twice is one entry.
    """
    contracts = [
        *descriptor.omitted_contracts,
        *(f.contract for f in descriptor.parameters if f.contract is not None),
        *(f.contract for f in descriptor.config_fields if f.contract is not None),
    ]
    return frozenset(
        (c.display, c.injection.declaration if c.injection is not None else None)
        for c in contracts
        if c.verdict is Verdict.INJECTED and c.display
    )


def _resolve_injections(
    injected: frozenset[tuple[str, str | None]],
    group_options: Mapping[str, GroupOptionsSpec],
) -> tuple[frozenset[str], dict[str, list[GroupOptionsSpec]]]:
    """The group paths a job injects, and the class names it cannot resolve.

    A declaration is identified by ``<declaring file>:<qualname>``. A candidate
    spec whose source file is recorded must match it; a candidate whose file
    is unknown (the eager annotation fallback records none) stays a candidate. One
    remaining candidate is the declaration; more than one is refused as
    ambiguous rather than guessed; none means the declaration is not in the
    catalog, so nothing is attributed.
    """
    resolved: set[str] = set()
    ambiguous: dict[str, list[GroupOptionsSpec]] = {}
    for name, declaration in sorted(
        injected, key=lambda item: (item[0], item[1] or "")
    ):
        candidates = [
            spec
            for _group, spec in sorted(group_options.items())
            if spec.class_name == name
        ]
        if declaration is not None:
            candidates = [
                spec
                for spec in candidates
                if not spec.source_file or _declares(spec, declaration)
            ]
        if len(candidates) == 1:
            resolved.add(candidates[0].group)
        elif candidates:
            ambiguous.setdefault(name, []).extend(
                spec for spec in candidates if spec not in ambiguous.get(name, [])
            )
    return frozenset(resolved), ambiguous


def _declares(spec: GroupOptionsSpec, declaration: str) -> bool:
    """Whether ``spec`` is the class ``declaration`` (``file:qualname``) names."""
    source, _, qualname = declaration.rpartition(":")
    return (
        posixpath.normpath(source) == posixpath.normpath(spec.source_file)
        and qualname.rsplit(".", 1)[-1] == spec.class_name
    )


def _ambiguity_findings(
    job: str, ambiguous: Mapping[str, Sequence[GroupOptionsSpec]]
) -> tuple[InputFinding, ...]:
    """One typed finding per ambiguous class name, naming every candidate."""
    return tuple(
        InputFinding(
            AMBIGUOUS_GROUP_DECLARATION,
            job,
            name,
            tuple(
                InputClaim(
                    InputOwner(OwnerKind.GROUP, spec.group, spec.class_name),
                    InputSite(spec.source_file, spec.module_path),
                    spec.class_name,
                )
                for spec in specs
            ),
        )
        for name, specs in sorted(ambiguous.items())
    )


def _specs_on_path(
    group: str | None, group_options: Mapping[str, GroupOptionsSpec]
) -> list[tuple[GroupOptionsSpec, tuple[str, ...]]]:
    """Declarations along ``group``, outermost first, with their segments."""
    if not group:
        return []
    segments = tuple(group.split("."))
    found = []
    for depth in range(1, len(segments) + 1):
        spec = group_options.get(".".join(segments[:depth]))
        # A spec with no declaring class is the vault facade's answer for a
        # class job's own fields (``get_group_options_spec``), not a declared
        # GroupOptions: those fields are already CLASS-owned inputs.
        if spec is not None and spec.class_name:
            found.append((spec, segments[:depth]))
    return found


def _off_path_specs(
    injected: frozenset[str],
    group_options: Mapping[str, GroupOptionsSpec],
    on_path: set[str],
) -> list[GroupOptionsSpec]:
    """Resolved injected declarations outside the path, each declaration once."""
    return [
        spec
        for group, spec in sorted(group_options.items())
        if spec.class_name and spec.group in injected and group not in on_path
    ]


# ── conflicts ────────────────────────────────────────────────────────────


def _conflicts(job: str, inputs: Sequence[EffectiveInput]) -> tuple[InputFinding, ...]:
    """Every wire key and flag spelling claimed by more than one declaration."""
    by_key: dict[str, list[EffectiveInput]] = {}
    by_spelling: dict[str, list[EffectiveInput]] = {}
    for item in inputs:
        by_key.setdefault(item.key, []).append(item)
        for spelling in item.spellings:
            by_spelling.setdefault(_normalize(spelling), []).append(item)
    findings: list[InputFinding] = []
    reported: list[frozenset[tuple[InputOwner, str]]] = []
    for table in (by_key, by_spelling):
        for name in sorted(table):
            claimants = table[name]
            identities = frozenset((c.owner, c.key) for c in claimants)
            if len(identities) < 2 or any(identities <= seen for seen in reported):
                # One declaration, or a pair already refused by its wire key:
                # `--target` adds nothing to a `target` key conflict.
                continue
            reported.append(identities)
            findings.append(
                InputFinding(
                    INPUT_NAME_CONFLICT,
                    job,
                    name,
                    tuple(InputClaim(c.owner, c.site, c.key) for c in claimants),
                )
            )
    return tuple(findings)
