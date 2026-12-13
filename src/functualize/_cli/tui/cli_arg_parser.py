"""Bar text → a job's arguments, with the CLI's own grammar (D8 / K4).

The SmartBar's tokens are scanned and reduced by the single command grammar
(:func:`parse_job_args` and :func:`resolve_tui_command`), with zero Click
object construction while typing, hinting, or evaluating readiness.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

_SINGLE_JOB_CACHE: dict[tuple[Any, ...], tuple[Any, dict[str, Any]]] = {}
_SINGLE_JOB_TRIE_CACHE: Any = None
_SCALAR_PARSERS: dict[str, Callable[[str], Any]] = {
    "int": int,
    "float": float,
    "decimal": Decimal,
    "uuid": UUID,
    "date": date.fromisoformat,
    "datetime": datetime.fromisoformat,
    "time": time.fromisoformat,
    "timedelta": lambda s: timedelta(seconds=float(s)),
    "path": Path,
}


def _single_job_trie() -> Any:
    global _SINGLE_JOB_TRIE_CACHE
    if _SINGLE_JOB_TRIE_CACHE is None:
        from functualize.app.utils import GroupTrie, NodeKind, TrieNode

        leaf = TrieNode(
            segment="job",
            path=("job",),
            payload="job",
            children={},
            kind=NodeKind.JOB,
        )
        root = TrieNode(
            segment="",
            path=(),
            payload=None,
            children={"job": leaf},
            kind=NodeKind.GROUP,
        )
        _SINGLE_JOB_TRIE_CACHE = GroupTrie(root)
    return _SINGLE_JOB_TRIE_CACHE


def _normalize_field(field: Any) -> Any:
    fd = _descriptor(field)
    contract = getattr(fd, "contract", None)
    if (
        contract is not None
        and contract.json_schema is None
        and contract.shape is not None
        and contract.verdict.value not in ("injected", "rejected_discovery")
    ):
        return replace(fd, contract=replace(contract, json_schema={"type": "string"}))
    return fd


def _field_signature(field: Any) -> tuple[Any, ...]:
    c = getattr(field, "contract", None)
    cli = getattr(c, "cli", None) if c is not None else None
    sh = getattr(c, "shape", None) if c is not None else None
    return (
        getattr(field, "name", ""),
        bool(getattr(field, "required", False)),
        bool(getattr(field, "positional", False)),
        getattr(field, "short_flag", None),
        getattr(c, "verdict", None),
        getattr(cli, "long", None) if cli is not None else None,
        getattr(cli, "short", None) if cli is not None else None,
        getattr(cli, "negative", None) if cli is not None else None,
        bool(getattr(cli, "positional", False)) if cli is not None else False,
        bool(getattr(cli, "repeatable", False)) if cli is not None else False,
        bool(getattr(cli, "variadic", False)) if cli is not None else False,
        bool(getattr(cli, "hidden", False)) if cli is not None else False,
        getattr(sh, "scalar", None) if sh is not None else None,
        getattr(sh, "container", None) if sh is not None else None,
        getattr(sh, "enum_values", ()) if sh is not None else (),
    )


def single_job_grammar(fields: Sequence[Any]) -> tuple[Any, dict[str, Any]]:
    """Return ``(EffectiveInputContract, fields_by_key)`` for a single job's fields."""
    key = tuple(_field_signature(f) for f in fields)
    cached = _SINGLE_JOB_CACHE.get(key)
    if cached is not None:
        return cached

    from functualize.app.utils import JobDescriptor, build_effective_contract

    norm = [_normalize_field(f) for f in fields]
    by_key = {f.name: f for f in norm}
    contract = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=norm), {}
    )
    if len(_SINGLE_JOB_CACHE) >= 256:
        _SINGLE_JOB_CACHE.clear()
    _SINGLE_JOB_CACHE[key] = (contract, by_key)
    return contract, by_key


def _format_grammar_usage_error(finding: Any, contract: Any) -> str:
    code = getattr(finding, "code", "")
    name = getattr(finding, "name", "")
    if code == "unknown_option":
        return f"No such option: {name}"
    if code == "missing_option_value":
        return f"Option '{name}' requires an argument."
    if code == "input_inline_bool":
        claims = getattr(finding, "claims", ())
        neg = claims[0].field if claims else ""
        if neg and neg != name and neg.startswith("--no-"):
            return f"Option '{name}' does not take a value. Use '{neg}'."
        return f"Option '{name}' does not take a value."
    if code == "input_underscore_flag":
        canon = f"--{name[2:].replace('_', '-')}" if name.startswith("--") else name
        claims = getattr(finding, "claims", ())
        target = (
            claims[0].field if claims and claims[0].field.startswith("--") else canon
        )
        return f"'{name}' is not a valid option; use '{target}'."
    if code == "input_repeat_conflict":
        return f"Repeated option '{name}' cannot be set to conflicting values."
    if code == "unexpected_argument":
        return f"Got unexpected extra argument ({name})."
    return f"Invalid usage for {name}: {code}"


def _convert_scalar_value(item: Any, raw_val: Any) -> Any:
    c = getattr(item, "contract", None)
    sh = getattr(c, "shape", None) if c is not None else None
    if sh is None:
        return raw_val
    scalar_val = sh.scalar.value
    enum_values = getattr(sh, "enum_values", ()) or ()
    if enum_values:
        matched = next((ev for ev in enum_values if str(ev) == str(raw_val)), None)
        if matched is None:
            choices = ", ".join(str(v) for v in enum_values)
            raise ValueError(
                f"Invalid value for '{item.key}': {raw_val!r} is not one of {choices}."
            )
        return matched
    if scalar_val == "bool":
        if isinstance(raw_val, bool):
            return raw_val
        low = str(raw_val).lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no"):
            return False
        raise ValueError(f"Invalid boolean value for '{item.key}': {raw_val!r}.")
    parser = _SCALAR_PARSERS.get(scalar_val)
    if parser is None:
        return raw_val
    if scalar_val == "timedelta":
        text = str(raw_val).strip()
        if text.lstrip("+-").startswith("P"):
            from pydantic import TypeAdapter

            return TypeAdapter(timedelta).validate_python(text)
        units = {"s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}
        if len(text) > 1 and text[-1] in units:
            return timedelta(seconds=float(text[:-1]) * units[text[-1]])
        return timedelta(seconds=float(text))
    return parser(str(raw_val))


def _is_collection_item(item: Any) -> bool:
    c = getattr(item, "contract", None)
    if c is None:
        return False
    cli = getattr(c, "cli", None)
    if cli is not None and (cli.repeatable or cli.variadic):
        return True
    sh = getattr(c, "shape", None)
    return bool(sh is not None and sh.container.value in ("list", "tuple", "set"))


def _convert_parsed_kwargs(
    kwargs: Mapping[str, Any], contract: Any, *, raw: bool
) -> dict[str, Any]:
    by_key = {it.key: it for it in contract.inputs}
    out: dict[str, Any] = {}
    for key, val in kwargs.items():
        item = by_key.get(key)
        if raw:
            if isinstance(val, list):
                out[key] = [
                    ("true" if v else "false") if isinstance(v, bool) else str(v)
                    for v in val
                ]
            elif isinstance(val, bool):
                out[key] = "true" if val else "false"
            else:
                out[key] = val
            continue
        if isinstance(val, list) or (item is not None and _is_collection_item(item)):
            seq = list(val) if isinstance(val, (list, tuple)) else [val]
            out[key] = [
                _convert_scalar_value(item, v) if item is not None else v for v in seq
            ]
        elif item is not None:
            out[key] = _convert_scalar_value(item, val)
        else:
            out[key] = val
    return out


def parse_job_args(
    args: Sequence[str],
    fields: Sequence[Any],
    *,
    raw: bool = False,
) -> dict[str, Any]:
    """Parse a job's own bar tokens with the shared command grammar (K4).

    Args:
        args: The job's own tokens, after group route/group-option tokens.
        fields: The job's field descriptors (``get_descriptor_fields``).
        raw: ``False`` parses values to CLI types and raises
            ``click.UsageError`` on grammar refusals. ``True`` uses the
            grammar's partial scan without raising; bools read
            ``"true"``/``"false"`` and repeatables read lists.

    Returns:
        The parameters supplied in ``args``. Omitted defaults remain absent.
    """
    from functualize.app.utils import reduce, scan

    contract, _ = single_job_grammar(fields)
    parsed = scan(
        _single_job_trie(),
        lambda _n: contract,
        list(args),
        start=("job",),
        partial=raw,
    )
    reduced = reduce(parsed, contract)

    if not raw and reduced.findings:
        import click

        raise click.UsageError(
            _format_grammar_usage_error(reduced.findings[0], contract)
        )

    try:
        return _convert_parsed_kwargs(reduced.kwargs, contract, raw=raw)
    except (ValueError, InvalidOperation) as exc:
        if raw:
            return dict(reduced.kwargs)
        import click

        raise click.UsageError(str(exc)) from exc


def evaluate_bar_args(
    args: Sequence[str], fields: Sequence[Any]
) -> tuple[str | None, set[str]]:
    """Evaluate a job's argument tokens for SmartBar readiness (K4 partial scan).

    Returns ``(error_reason_or_none, provided_field_names)``.
    """
    from functualize.app.utils import reduce, scan

    contract, _ = single_job_grammar(fields)
    parsed = scan(
        _single_job_trie(),
        lambda _n: contract,
        list(args),
        start=("job",),
        partial=True,
    )
    reduced = reduce(parsed, contract)

    for finding in reduced.findings:
        code = getattr(finding, "code", "")
        name = getattr(finding, "name", "")
        if code == "unknown_option":
            if _looks_like_number(name):
                continue
            return f"Unknown flag: {name}", set()
        if code == "input_underscore_flag":
            canon = f"--{name[2:].replace('_', '-')}" if name.startswith("--") else name
            return f"'{name}' is not valid; use '{canon}'.", set()
        if code == "input_inline_bool":
            claims = getattr(finding, "claims", ())
            neg = claims[0].field if claims else ""
            if neg and neg.startswith("--no-"):
                return f"Flag takes no value: {name} (use {neg})", set()
            return f"Flag takes no value: {name}", set()
        if code == "input_repeat_conflict":
            return f"Conflicting values for '{name}'", set()

    provided = {occ.key for occ in parsed.occurrences if occ.key is not None}
    provided.update(reduced.kwargs.keys())
    return None, provided


def _looks_like_number(token: str) -> bool:
    if len(token) < 2 or token[0] != "-":
        return False
    try:
        float(token)
        return True
    except ValueError:
        return False


def _descriptor(field: Any) -> Any:
    """A ``FieldDescriptor`` for a field-like row (the panel's ``FieldDef``, say)."""
    from functualize.types import FieldDescriptor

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
        contract=getattr(field, "contract", None),
    )


def tokenize_bar_text(text: str) -> list[str]:
    """Split SmartBar text into tokens the way the emitters wrote it.

    The one owner of "how bar text becomes tokens". ``str.split()`` is not it:
    every emitter in ``sync.py`` quotes a value containing whitespace, and a
    plain split hands the opening quote back as part of the value and the rest
    as a stray path token. ``deploy --env "us east" web run`` then resolves to
    *no job at all* — the fixed point ``emit(resolve(text)) == text`` fails on
    the one input class the emitters go out of their way to produce.

    Delegates to the completion tokenizer, which is shlex-based and already
    tolerates the unclosed quote a user is mid-way through typing.
    """
    if not text.strip():
        return []
    from functualize._cli.completions.quote_handling import tokenize_smart_bar

    return tokenize_smart_bar(text)


def build_group_option_trie(func_app: Any) -> Any:
    """Build a ``GroupTrie`` over a booted app's jobs + cached group options.

    The same inputs the CLI's ``_dispatch_group`` feeds the trie (the job list
    plus the cached ``{group: GroupOptionsSpec}`` map), so
    ``group_options_on_path`` resolves inheritance identically wherever it is
    called (scrutiny D2 — one resolver). Jobs always form the navigation trie;
    absent group options leave its option map empty.

    The heavy imports are function-local so this module stays import-light on
    the pre-boot path that imports this module.
    """
    try:
        from pathlib import Path

        from functualize.app.utils import (
            build_group_trie,
            discovery_hash_for,
            read_group_options_from_cache,
            resolve_cache_path,
        )

        # get_jobs() first: on a cold cache it is the scan that *writes* the
        # group-options section, so reading the cache before it would miss a
        # project's options on the very first call.
        jobs = func_app.get_jobs()
        try:
            specs = read_group_options_from_cache(
                resolve_cache_path(Path.cwd()),
                discovery_hash=discovery_hash_for(func_app),
            )
        except Exception as exc:
            logger.debug("build_group_option_trie: no group options (%s)", exc)
            specs = {}
        return build_group_trie(
            [(j.group, j.name, "job") for j in jobs],
            [],
            group_options=specs,
        )
    except Exception as exc:
        # Discovery or trie construction failed; the caller retains its
        # identity-based completion fallback.
        logger.debug("build_group_option_trie: no trie (%s)", exc)
        return None


def group_option_specs_on_path(trie: Any, job_name: str) -> list[Any]:
    """The group-option specs a job inherits, outermost first (or ``[]``).

    Find the identity in the trie, then use its actual path. A literal dot in
    one leaf is not a group boundary.
    """
    if trie is None:
        return []
    pending = list(trie.root.children.values())
    while pending:
        node = pending.pop()
        if node.payload == job_name:
            return list(trie.group_options_on_path(node.path[:-1]))
        pending.extend(node.children.values())
    return []


class TuiCommandResolution:
    """What a line of SmartBar tokens resolves to (S6b).

    Attributes:
        job_name: The resolved leaf job's canonical dotted name, or ``None``
            when the tokens do not reach a runnable job.
        args: Tokens after the command — the job's own arguments.
        group_values: Group options consumed **mid-path**, exactly as the CLI
            consumes them (``deploy --env prod web run``).
        dotted_token: A path token the user spelled with a dot
            (``deploy.web.run``). The TUI navigates by spaces, so this is a
            refusal, reported rather than silently accepted.
        dotted_path: The trie's full path for ``dotted_token`` — the spelling
            the refusal offers instead. Set exactly when ``dotted_token`` is.
        bad_flag: A ``-``-prefixed token no consumed ancestor declares.
    """

    __slots__ = (
        "args",
        "bad_flag",
        "bad_flag_hint",
        "dotted_path",
        "dotted_token",
        "group_values",
        "job_name",
    )

    def __init__(
        self,
        job_name: str | None,
        args: list[str],
        group_values: dict[str, Any],
        dotted_token: str | None = None,
        bad_flag: str | None = None,
        bad_flag_hint: str | None = None,
        dotted_path: tuple[str, ...] | None = None,
    ) -> None:
        self.job_name = job_name
        self.args = args
        self.group_values = group_values
        self.dotted_token = dotted_token
        self.dotted_path = dotted_path
        self.bad_flag = bad_flag
        self.bad_flag_hint = bad_flag_hint


def _group_option_token_indices(
    parsed: Any, tokens: Sequence[str], owner_kind_group: Any
) -> set[int]:
    """Indices into ``tokens`` consumed by route segments or group options."""
    skip: set[int] = set()
    for occ in parsed.occurrences:
        if occ.kind.value == "route":
            skip.add(occ.index)
        elif (
            occ.kind.value == "option"
            and occ.owner is not None
            and occ.owner.kind is owner_kind_group
        ):
            skip.add(occ.index)
            tok = tokens[occ.index]
            if (
                occ.value is not None
                and "=" not in tok
                and occ.index + 1 < len(tokens)
                and tokens[occ.index + 1] == occ.value
            ):
                skip.add(occ.index + 1)
    pend = parsed.pending
    if (
        pend is not None
        and pend.kind.value == "expects_value"
        and tokens
        and tokens[-1].startswith("-")
    ):
        skip.add(len(tokens) - 1)
    return skip


def resolve_tui_command(
    trie: Any,
    tokens: list[str],
    *,
    descriptor_for: Callable[[str], Any] | None = None,
) -> TuiCommandResolution:
    """Walk space-separated tokens to a job, scanning group & job flags (K4).

    Uses ``scan(..., partial=True)`` and ``reduce(...)`` rather than the
    legacy path walker so group flags declared anywhere on the command line (mid-path or after the job token per R7-C/B7) bind to
    ``group_values`` and deprecated underscore group flags report canonical
    hints.
    """
    if not tokens:
        return TuiCommandResolution(None, [], {})

    if trie is None:
        return TuiCommandResolution(tokens[0], list(tokens[1:]), {})

    from functualize.app.utils import (
        JobDescriptor,
        OwnerKind,
        build_effective_contract,
        reduce,
        scan,
    )

    specs_map = dict(getattr(trie, "_group_options", {}) or {})

    def _contracts_for(name: str) -> Any:
        desc = descriptor_for(name) if descriptor_for is not None else None
        if desc is None or not isinstance(
            getattr(desc, "parameters", None), (tuple, list)
        ):
            desc = JobDescriptor(
                name=name,
                group=name.rpartition(".")[0] or None,
            )
        return build_effective_contract(desc, specs_map)

    parsed = scan(trie, _contracts_for, tokens, partial=True)

    if parsed.bad_path is not None:
        bad_tok = next((t for t in tokens if "." in t), "")
        return TuiCommandResolution(
            None,
            [],
            {},
            dotted_token=bad_tok,
            dotted_path=parsed.bad_path,
        )

    job_name = parsed.payload
    contract = _contracts_for(job_name) if job_name is not None else None
    group_values: dict[str, Any] = {}
    if contract is not None:
        reduced = reduce(parsed, contract)
        group_values = dict(reduced.group_option_values)
    else:
        for occ in parsed.occurrences:
            if (
                occ.kind.value == "option"
                and occ.key is not None
                and occ.owner is not None
                and occ.owner.kind is OwnerKind.GROUP
            ):
                group_values[occ.key] = (
                    (not occ.negated) if occ.value is None else occ.value
                )

    bad_flag: str | None = None
    bad_flag_hint: str | None = None
    for finding in parsed.findings:
        code = getattr(finding, "code", "")
        name = getattr(finding, "name", "")
        if code == "input_underscore_flag":
            bad_flag = name
            claims = getattr(finding, "claims", ())
            canon = (
                claims[0].field
                if claims and claims[0].field.startswith("--")
                else f"--{name[2:].replace('_', '-')}"
            )
            bad_flag_hint = f"'{name}' is not a valid option; use '{canon}'."
            break
        if code == "unknown_option" and job_name is None:
            bad_flag = name
            break

    skip = _group_option_token_indices(parsed, tokens, OwnerKind.GROUP)
    if job_name is None and bad_flag is not None and bad_flag in tokens:
        args = list(tokens[tokens.index(bad_flag) :])
    else:
        args = [tok for idx, tok in enumerate(tokens) if idx not in skip]

    return TuiCommandResolution(
        job_name=job_name,
        args=args,
        group_values=group_values,
        bad_flag=bad_flag,
        bad_flag_hint=bad_flag_hint,
    )
