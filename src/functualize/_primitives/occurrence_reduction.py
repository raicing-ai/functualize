"""Reduce lossless scan occurrences into request maps and findings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, TypeAlias
from uuid import UUID

from functualize._primitives.effective_inputs import unused_group_options
from functualize._types.effective_inputs import EffectiveInput as _Ei
from functualize._types.effective_inputs import EffectiveInputContract as _Ec
from functualize._types.effective_inputs import InputClaim, InputReach
from functualize._types.effective_inputs import InputFinding as _Find
from functualize._types.invocation import Occurrence as _Occ
from functualize._types.invocation import OccurrenceKind as _Ok
from functualize._types.invocation import ParsedInvocation
from functualize._types.parameter_contract import Container, Scalar, Verdict

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_FE: TypeAlias = tuple[int, str, _Find]
_State: TypeAlias = tuple[dict[str, Any], dict[str, Any], dict[str, Any]]
_UA = "unexpected_argument"
_SCALARS: dict[Scalar, Callable[[str], Any]] = {
    Scalar.INT: int,
    Scalar.FLOAT: float,
    Scalar.DECIMAL: Decimal,
    Scalar.UUID: UUID,
    Scalar.DATE: date.fromisoformat,
    Scalar.DATETIME: datetime.fromisoformat,
    Scalar.TIME: time.fromisoformat,
    Scalar.TIMEDELTA: lambda s: timedelta(seconds=float(s)),
}


@dataclass(frozen=True, slots=True)
class ReducedInvocation:
    """Reduced command-line inputs ready for request construction or refusal."""

    kwargs: Mapping[str, Any]
    group_option_values: Mapping[str, Any]
    literal_tail: tuple[str, ...]
    findings: tuple[_Find, ...]


def _is_col(it: _Ei) -> bool:
    if (c := it.contract) is None:
        return False
    cols = {Container.LIST, Container.TUPLE, Container.SET}
    cli_col = bool(c.cli and (c.cli.repeatable or c.cli.variadic))
    return cli_col or bool(c.shape and c.shape.container in cols)


def _is_var(it: _Ei | None) -> bool:
    return bool(it and it.contract and it.contract.cli and it.contract.cli.variadic)


def _scalar_comp(it: _Ei, raw: Any) -> tuple[bool, Any]:
    sh = it.contract.shape if it.contract else None
    if sh is None or isinstance(raw, bool) or sh.scalar is Scalar.BOOL:
        return (True, bool(raw) if sh and sh.scalar is Scalar.BOOL else raw)
    if (parser := _SCALARS.get(sh.scalar)) is None:
        return (True, raw)
    try:
        return (True, parser(str(raw)))
    except (ValueError, InvalidOperation):
        return (False, raw)


def _record(occ: _Occ, it: _Ei | None, st: _State, fnds: list[_FE], job: str) -> None:
    if it is None:
        return
    kwargs, grp, seen = st
    is_flag = occ.value is None and occ.kind is _Ok.OPTION
    val: Any = (not occ.negated) if is_flag else occ.value
    dest = kwargs if it.reach is InputReach.OWN else grp
    if _is_col(it):
        dest.setdefault(it.key, []).append(val)
        return
    comp = _scalar_comp(it, val)
    if it.key in seen and seen[it.key][1] != comp:
        cl = (InputClaim(it.owner, it.site, it.key),)
        fn = _Find("input_repeat_conflict", job, it.key, cl)
        fnds.append((min(seen[it.key][0], occ.index), "input_repeat_conflict", fn))
        return
    seen.setdefault(it.key, (occ.index, comp))
    dest[it.key] = val


def _apply_lits(
    lits: list[_Occ], ec: _Ec, nvp: int, st: _State, fnds: list[_FE]
) -> None:
    pos, idx = [i for i in ec.inputs if i.positional and i.reach is InputReach.OWN], nvp
    for lo in lits:
        if idx >= len(pos):
            fnds.append((lo.index, _UA, _Find(_UA, ec.job, lo.token, ())))
            continue
        t = pos[idx]
        po = _Occ(_Ok.POSITIONAL, lo.index, lo.token, lo.node, t.key, t.owner, lo.token)
        _record(po, t, st, fnds, ec.job)
        idx += 0 if _is_var(t) else 1


def _apply_transitional_defaults(ec: _Ec, kwargs: dict[str, Any]) -> None:
    # TRANSITIONAL(6.4): unmarked bare direct bool keeps implicit False; variadic stays absent (PD-3).
    for it in ec.inputs:
        c = it.contract
        if it.reach is not InputReach.OWN or it.key in kwargs or not c:
            continue
        req = (
            c.verdict is Verdict.ACCEPTED_FLAG
            and not c.prompt_if_missing
            and c.required
        )
        if (
            req
            and not _is_var(it)
            and c.shape
            and c.shape.scalar is Scalar.BOOL
            and not _is_col(it)
        ):
            kwargs[it.key] = False


def reduce(
    parsed: ParsedInvocation, ec: _Ec, *, include_transitional_defaults: bool = True
) -> ReducedInvocation:
    """Collapse equal typed scalar repeats, accumulate collections, preserve absence."""
    by_key = {item.key: item for item in ec.inputs}
    st: _State = ({}, {}, {})
    lits, nvp, fnds = [], 0, [(-1, f.code, f) for f in parsed.findings]
    for occ in parsed.occurrences:
        if occ.kind is _Ok.LITERAL:
            lits.append(occ)
        elif occ.kind is not _Ok.ROUTE and occ.key is None:
            fnds.append((occ.index, _UA, _Find(_UA, ec.job, occ.token, ())))
        elif occ.kind is not _Ok.ROUTE:
            it = by_key.get(occ.key or "")
            nvp += 1 if occ.kind is _Ok.POSITIONAL and it and not _is_var(it) else 0
            _record(occ, it, st, fnds, ec.job)
    _apply_lits(lits, ec, nvp, st, fnds)
    fnds.extend(
        (len(parsed.occurrences) + 1, uf.code, uf)
        for uf in unused_group_options(ec, st[1])
    )
    if include_transitional_defaults and ec.admitted:
        _apply_transitional_defaults(ec, st[0])
    ordered = tuple(f for _i, _c, f in sorted(fnds, key=lambda x: (x[0], x[1])))
    return ReducedInvocation(st[0], st[1], tuple(o.token for o in lits), ordered)
