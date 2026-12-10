"""Single command-grammar scanner over GroupTrie and EffectiveInputContract."""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Any, TypeAlias

from functualize._primitives.effective_inputs import (
    build_effective_contract,
    may_appear_at,
)
from functualize._types.descriptors import JobDescriptor
from functualize._types.effective_inputs import EffectiveInput as _Ei
from functualize._types.effective_inputs import EffectiveInputContract as _Ec
from functualize._types.effective_inputs import InputClaim as _Cl
from functualize._types.effective_inputs import InputFinding as _Fn
from functualize._types.effective_inputs import InputOwner, InputReach, OwnerKind
from functualize._types.invocation import Occurrence as _Occ
from functualize._types.invocation import OccurrenceKind as _Ok
from functualize._types.invocation import ParsedInvocation
from functualize._types.invocation import PendingKind as _Pk
from functualize._types.invocation import PendingToken as _Pend
from functualize._types.parameter_contract import Container, Scalar

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from functualize._types.naming import GroupTrie, TrieNode

    _Ctx: TypeAlias = tuple[
        GroupTrie, Callable[[str], _Ec], set[str], list[_Occ], list[Any], list[str]
    ]

_Nd: TypeAlias = tuple[str, ...]
_FE: TypeAlias = tuple[int, str, _Fn]
_Step: TypeAlias = tuple[list[_Occ], list[_FE], _Pend | None, int]


def _f(i: int, c: str, j: str, n: str, *cl: _Cl) -> _FE:
    return (i, c, _Fn(c, j, n, cl))


def _opt(i: int, t: str, nd: _Nd, it: _Ei, v: str | None, fl: str) -> _Occ:
    return _Occ(_Ok.OPTION, i, t, nd, it.key, it.owner, v, False, fl)


def _group_contract(trie: GroupTrie, nd: TrieNode) -> _Ec:
    from dataclasses import replace

    specs = {
        s.group: replace(
            s,
            fields=[
                replace(f, contract=replace(c, json_schema={"type": "string"}))
                if (c := f.contract)
                and c.json_schema is None
                and c.shape
                and c.verdict.value != "injected"
                else f
                for f in s.fields
            ],
        )
        for s in trie.group_options_on_path(nd.path)
    }
    nm, grp = ".".join((*nd.path, "__g__")), ".".join(nd.path) or None
    return build_effective_contract(JobDescriptor(name=nm, group=grp), specs)


def _option_index(ec: _Ec, path: _Nd) -> tuple[dict[str, _Ei], tuple[_Ei, ...]]:
    opts: dict[str, _Ei] = {}
    pos: list[_Ei] = []
    for it in ec.inputs:
        if it.positional and it.reach is InputReach.OWN:
            pos.append(it)
        elif may_appear_at(ec, it, path):
            g = not it.contract and it.owner.kind is OwnerKind.GROUP
            for sp in it.spellings or ((f"--{it.key.replace('_', '-')}",) if g else ()):
                opts[sp] = it
    return opts, tuple(pos)


def _bool_neg(it: _Ei) -> tuple[bool, str | None]:
    c = it.contract
    if not c or not c.cli or not c.shape:
        return False, None
    cols = {Container.LIST, Container.TUPLE}
    is_b = c.shape.scalar is Scalar.BOOL
    return is_b and not (c.cli.repeatable or c.shape.container in cols), c.cli.negative


def _miss(i: int, fl: str, it: _Ei, job: str, part: bool) -> _Step:
    if part:
        return [], [], _Pend(_Pk.EXPECTS_VALUE, it.key, fl), i + 1
    return (
        [],
        [_f(i, "missing_option_value", job, fl, _Cl(it.owner, it.site, it.key))],
        None,
        i + 1,
    )


def _read_short(
    argv: Sequence[str], i: int, nd: _Nd, opts: Mapping[str, _Ei], job: str, part: bool
) -> _Step:
    tok = argv[i]
    occs: list[_Occ] = []
    for p in range(1, len(tok)):
        fl = f"-{tok[p]}"
        if (it := opts.get(fl)) is None:
            pend = _Pend(_Pk.UNKNOWN_PREFIX, text=tok) if part else None
            return (
                occs,
                [_f(i, "unknown_option", job, tok if p == 1 else fl)],
                pend,
                i + 1,
            )
        if _bool_neg(it)[0]:
            occs.append(_opt(i, fl, nd, it, None, fl))
        elif rest := tok[p + 1 :]:
            return [*occs, _opt(i, tok, nd, it, rest, fl)], [], None, i + 1
        elif i + 1 >= len(argv):
            mo, mf, mp, mi = _miss(i, fl, it, job, part)
            return occs + mo, mf, mp, mi
        else:
            return [*occs, _opt(i, tok, nd, it, argv[i + 1], fl)], [], None, i + 2
    return occs, [], None, i + 1


def _unknown_long(
    i: int, tok: str, name: str, opts: Mapping[str, _Ei], pc: _Ec, part: bool
) -> _Step:
    canon = f"--{name[2:].replace('_', '-')}" if "_" in name[2:] else ""
    tgt = opts.get(canon) if canon else None
    cl = (
        _Cl(tgt.owner, tgt.site, canon)
        if tgt
        else _Cl(InputOwner(OwnerKind.JOB, pc.job), pc.site, tok)
    )
    code = "input_underscore_flag" if tgt is not None else "unknown_option"
    return (
        [],
        [_f(i, code, pc.job, name, cl)],
        (_Pend(_Pk.UNKNOWN_PREFIX, text=tok) if part else None),
        i + 1,
    )


def _read_long(
    argv: Sequence[str], i: int, nd: _Nd, opts: Mapping[str, _Ei], pc: _Ec, part: bool
) -> _Step:
    tok, (name, sep, inline) = argv[i], argv[i].partition("=")
    if (it := opts.get(name)) is None:
        return _unknown_long(i, tok, name, opts, pc, part)
    is_bool, neg = _bool_neg(it)
    if is_bool and sep == "=":
        cl = _Cl(it.owner, it.site, neg or f"--{it.key.replace('_', '-')}")
        return [], [_f(i, "input_inline_bool", pc.job, name, cl)], None, i + 1
    if is_bool:
        return (
            [_Occ(_Ok.OPTION, i, tok, nd, it.key, it.owner, None, name == neg, name)],
            [],
            None,
            i + 1,
        )
    if sep == "=":
        return [_opt(i, tok, nd, it, inline, name)], [], None, i + 1
    return (
        _miss(i, name, it, pc.job, part)
        if i + 1 >= len(argv)
        else ([_opt(i, tok, nd, it, argv[i + 1], name)], [], None, i + 2)
    )


def _add_cf(pc: _Ec, ctx: _Ctx) -> None:
    if pc.job and not pc.admitted and pc.job not in ctx[2]:
        ctx[2].add(pc.job)
        ctx[4].extend((-1, cf.code, cf) for cf in pc.findings)


def _read_option(
    argv: Sequence[str], i: int, nd: TrieNode, locked: bool, ctx: _Ctx, part: bool
) -> tuple[bool, _Pend | None, int, bool]:
    trie, get_c, _, occs, fnds, _ = ctx
    tok, head = argv[i], argv[i].partition("=")[0]
    pc = get_c(nd.payload) if locked and nd.payload else _group_contract(trie, nd)
    opts, _ = _option_index(pc, nd.path)
    if not locked and nd.has_payload and nd.payload and head not in opts:
        p_pc = get_c(nd.payload)
        pmap, _ = _option_index(p_pc, nd.path)
        sh = f"-{tok[1]}" if len(tok) > 1 and not tok.startswith("--") else ""
        if head in pmap or sh in pmap:
            locked, pc, opts = True, p_pc, pmap
    if locked:
        _add_cf(pc, ctx)
    no, nf, pend, nxt_i = (
        _read_long(argv, i, nd.path, opts, pc, part)
        if tok.startswith("--")
        else _read_short(argv, i, nd.path, opts, pc.job, part)
    )
    occs.extend(no)
    fnds.extend(nf)  # noqa: E702
    return locked, pend, nxt_i, pend is not None or (bool(nf) and not locked)


def _read_route(
    trie: GroupTrie, nd: TrieNode, tok: str, i: int
) -> tuple[TrieNode | None, _Occ | None, _Nd | None]:
    walked = nd.children.get(tok) or trie.step(nd, tok)
    if walked is None:
        return None, None, None
    if len(walked.path) - len(nd.path) > 1:
        return None, None, walked.path
    return walked, _Occ(_Ok.ROUTE, i, tok, walked.path), None


def _read_positional(
    tok: str, i: int, nd: _Nd, pos: Sequence[_Ei], pos_i: int
) -> tuple[_Occ, int]:
    if pos_i >= len(pos):
        return _Occ(_Ok.POSITIONAL, i, tok, nd, None, None, tok), pos_i
    t = pos[pos_i]
    nxt = (
        pos_i
        if t.contract and t.contract.cli and t.contract.cli.variadic
        else pos_i + 1
    )
    return _Occ(_Ok.POSITIONAL, i, tok, nd, t.key, t.owner, tok), nxt


def _finish(
    nd: TrieNode,
    ctx: _Ctx,
    hp: tuple[bool, _Pend | None, bool],
    rem: Sequence[str],
    bp: _Nd | None = None,
) -> ParsedInvocation:
    help_req, pend, part = hp
    ordered = tuple(f for _i, _c, f in sorted(ctx[4], key=lambda x: (x[0], x[1])))
    if part and pend is None and not help_req:
        pend = _Pend(_Pk.EXPECTS_CHILD_OR_OPTION)
    pl = nd.payload if nd.has_payload else None
    head = (nd.path, pl, tuple(ctx[3]), ordered, help_req, pend)
    return ParsedInvocation(*head, tuple(ctx[5]), tuple(rem), bp)


def _step_word(
    argv: Sequence[str], i: int, nd: TrieNode, locked: bool, pos_i: int, ctx: _Ctx
) -> tuple[TrieNode, bool, int, int, _Nd | None, bool]:
    trie, get_c, _, occs, fnds, cons = ctx
    tok = argv[i]
    if not locked:
        nxt, ro, bp = _read_route(trie, nd, tok, i)
        if bp is not None:
            fnds.append(_f(i, "dotted_group_route", ".".join(bp), tok))
            return nd, locked, i, pos_i, bp, True
        if nxt and ro:
            occs.append(ro)
            cons.append(tok)  # noqa: E702
            return nxt, nxt.has_payload and nxt.is_leaf, i + 1, pos_i, None, False
        if not nd.has_payload:
            return nd, locked, i, pos_i, None, True
        locked = True
    pc = get_c(nd.payload) if nd.payload else _group_contract(trie, nd)
    _add_cf(pc, ctx)
    po, pos_i = _read_positional(tok, i, nd.path, _option_index(pc, nd.path)[1], pos_i)
    occs.append(po)
    return nd, locked, i + 1, pos_i, None, False


def _step_tail(
    argv: Sequence[str], i: int, nd: TrieNode, ctx: _Ctx, part: bool
) -> tuple[_Pend | None, Sequence[str]]:
    if not nd.has_payload:
        ctx[4].append(_f(i, "unexpected_literal", ".".join(nd.path), argv[i]))
        return None, argv[i:]
    tail = enumerate(argv[i + 1 :], i + 1)
    ctx[3].extend(_Occ(_Ok.LITERAL, j, t, nd.path, value=t) for j, t in tail)
    return (_Pend(_Pk.IN_LITERAL_TAIL) if part else None), ()


def scan(
    trie: GroupTrie,
    contracts_for: Callable[[str], _Ec],
    argv: Sequence[str],
    *,
    start: _Nd = (),
    partial: bool = False,
) -> ParsedInvocation:
    """Scan ``argv`` once into lossless occurrences and deterministic findings."""
    nd = trie.root
    for seg in start:
        if (nxt := nd.children.get(seg) or trie.step(nd, seg)) is None:
            break
        nd = nxt
    ctx: _Ctx = (trie, lru_cache(maxsize=None)(contracts_for), set(), [], [], [])
    pend: _Pend | None = None
    help_req, locked, pos_i, i, bp = False, nd.has_payload and nd.is_leaf, 0, 0, None
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            pend, tail_rem = _step_tail(argv, i, nd, ctx, partial)
            return _finish(nd, ctx, (help_req, pend, partial), tail_rem)
        if tok in ("--help", "-h"):
            help_req, i = True, i + 1
        elif tok.startswith("-"):
            locked, pend, i, stop = _read_option(argv, i, nd, locked, ctx, partial)
            if stop:
                rem = () if pend else argv[i - 1 :]
                return _finish(nd, ctx, (help_req, pend, partial), rem)
        else:
            nd, locked, i, pos_i, bp, stop = _step_word(argv, i, nd, locked, pos_i, ctx)
            if stop:
                return _finish(nd, ctx, (help_req, pend, partial), argv[i:], bp)
    if nd.has_payload and nd.payload:
        _add_cf(ctx[1](nd.payload), ctx)
    return _finish(nd, ctx, (help_req, pend, partial), argv[i:], bp)
