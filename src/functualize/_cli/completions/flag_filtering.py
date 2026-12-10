"""Flag filtering logic for SmartBar completions.

Excludes single-value flags that have already been used in the current command
text, while keeping list-typed flags always available for repeated use.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FlagDescriptor:
    """Describes a flag for filtering purposes."""

    long_name: str  # e.g., "region" (without --): the rendered primary spelling
    short_name: str | None = None  # e.g., "r" (without -)
    is_list_type: bool = (
        False  # True for a repeatable flag (the contract's `cli.repeatable`)
    )
    #: The parameter's other long spellings, e.g. ``("no-dry-run",)``: using
    #: one retires the flag as the primary does.
    other_long_names: tuple[str, ...] = ()
    field_name: str = ""  # the parameter the flag sets


def filter_used_flags(
    all_flags: list[FlagDescriptor],
    used_tokens: list[str],
) -> list[FlagDescriptor]:
    """Filter out single-value flags that are already used.

    Args:
        all_flags: All available flag descriptors for the job.
        used_tokens: Tokens from the current command text (already parsed).

    Returns:
        Flags that should still be shown as completion candidates.
        List-typed flags are always included.
        Single-value flags are excluded if their long or short form appears in used_tokens.
    """
    # Build short-to-long and alias-to-long mappings
    short_to_long: dict[str, str] = {}
    alias_to_long: dict[str, str] = {}
    for flag in all_flags:
        if flag.short_name:
            short_to_long[flag.short_name] = flag.long_name
        for alias in flag.other_long_names:
            alias_to_long[alias] = flag.long_name

    # Build set of used flag names (normalized to long form)
    used_long_names: set[str] = set()

    for token in used_tokens:
        if token.startswith("--"):
            # Long form: --region or --region=value
            name = token[2:].split("=", 1)[0]
            used_long_names.add(alias_to_long.get(name, name))
        elif (
            token.startswith("-") and len(token) >= 2 and not token[1:].startswith("-")
        ):
            # Short form: -r (single char after -)
            short = token[1:].split("=", 1)[0]
            if short in short_to_long:
                used_long_names.add(short_to_long[short])

    # Filter: keep list-typed flags always, exclude used single-value flags
    result: list[FlagDescriptor] = []
    for flag in all_flags:
        if flag.is_list_type or flag.long_name not in used_long_names:
            result.append(flag)

    return result


def _is_repeatable_item(item: Any) -> bool:
    c = getattr(item, "contract", None)
    if c is None:
        return False
    cli = getattr(c, "cli", None)
    if cli is not None and cli.repeatable:
        return True
    sh = getattr(c, "shape", None)
    return bool(sh is not None and sh.container.value in ("list", "tuple", "set"))


def _owner_permits_option(item: Any, path: tuple[str, ...], *, at_leaf: bool) -> bool:
    """Owner placement and consumption filter for grammar completion candidates."""
    if not item.spellings or item.positional:
        return False
    cli = item.contract.cli if item.contract is not None else None
    if cli is not None and cli.hidden:
        return False
    if at_leaf and not item.consumed:
        return False
    earliest = tuple(getattr(item, "earliest", ()))
    return len(path) >= len(earliest) and path[: len(earliest)] == earliest


def _trie_node_at(trie: Any, path: Sequence[str]) -> Any:
    node = trie.root
    for seg in path:
        nxt = node.children.get(seg) or trie.step(node, seg)
        if nxt is None:
            return None
        node = nxt
    return node


def grammar_completion_candidates(
    trie: Any,
    contracts_for: Callable[[str], Any],
    tokens: Sequence[str],
    *,
    current_word: str = "",
) -> list[str]:
    """Compute completion candidates from ``scan(..., partial=True)`` with zero Click.

    Honors owner placement (``earliest`` prefix and ``consumed``), keeps
    repeatable collections visible, hides used single-value flags by
    ``(owner, key)``, offers enum choices when awaiting a flag value, and
    returns ``[]`` inside literal tail after ``--``.
    """
    from functualize.app.utils import JobDescriptor, build_effective_contract, scan

    parsed = scan(trie, contracts_for, list(tokens), partial=True)
    pend = parsed.pending
    if pend is not None and pend.kind.value == "in_literal_tail":
        return []

    if parsed.payload is not None:
        contract = contracts_for(parsed.payload)
    else:
        specs_map = {s.group: s for s in trie.group_options_on_path(parsed.path)}
        pseudo = JobDescriptor(
            name=".".join((*parsed.path, "__g__")),
            group=".".join(parsed.path) or None,
        )
        contract = build_effective_contract(pseudo, specs_map)

    if pend is not None and pend.kind.value == "expects_value":
        for item in contract.inputs:
            if item.key != pend.key:
                continue
            sh = item.contract.shape if item.contract is not None else None
            enum_vals = sh.enum_values if sh is not None and sh.enum_values else ()
            choices = [str(v) for v in enum_vals]
            if current_word:
                choices = [c for c in choices if c.startswith(current_word)]
            return choices
        return []

    if parsed.payload is not None and not contract.admitted:
        return []

    candidates: list[str] = []
    node = _trie_node_at(trie, parsed.path)
    if node is not None and node.children:
        for child_name in sorted(node.children):
            if not current_word or child_name.startswith(current_word):
                candidates.append(child_name)

    used_owner_keys = {
        (occ.owner, occ.key)
        for occ in parsed.occurrences
        if occ.kind.value == "option" and occ.key is not None
    }

    for item in contract.inputs:
        if not _owner_permits_option(
            item, parsed.path, at_leaf=parsed.payload is not None
        ):
            continue
        if not _is_repeatable_item(item) and (item.owner, item.key) in used_owner_keys:
            continue
        for sp in item.spellings:
            if not sp.startswith("-"):
                continue
            if current_word and not sp.startswith(current_word):
                continue
            candidates.append(sp)

    return list(dict.fromkeys(candidates))
