"""Frozen parse-occurrence and pending-token records (plan Req 2, no logic)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from functualize._types.effective_inputs import InputFinding, InputOwner

__all__ = [
    "Occurrence",
    "OccurrenceKind",
    "ParsedInvocation",
    "PendingKind",
    "PendingToken",
]


class OccurrenceKind(Enum):
    """Grammar role of one scanned argv token."""

    ROUTE = "route"
    OPTION = "option"
    POSITIONAL = "positional"
    LITERAL = "literal"


class PendingKind(Enum):
    """Partial-scan state when the final token is incomplete."""

    EXPECTS_VALUE = "expects_value"
    EXPECTS_CHILD_OR_OPTION = "expects_child_or_option"
    IN_LITERAL_TAIL = "in_literal_tail"
    UNKNOWN_PREFIX = "unknown_prefix"


@dataclass(frozen=True, slots=True)
class PendingToken:
    """Partial-scan state describing what the command line expects next."""

    kind: PendingKind
    key: str | None = None
    text: str = ""


@dataclass(frozen=True, slots=True)
class Occurrence:
    """Lossless record of one parsed command token or option+value pair."""

    kind: OccurrenceKind
    index: int
    token: str
    node: tuple[str, ...]
    key: str | None = None
    owner: InputOwner | None = None
    value: str | None = None
    negated: bool = False
    spelling: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedInvocation:
    """Complete result of scanning argv against the command trie and contracts."""

    path: tuple[str, ...]
    payload: str | None
    occurrences: tuple[Occurrence, ...]
    findings: tuple[InputFinding, ...]
    help_requested: bool = False
    pending: PendingToken | None = None
    consumed: tuple[str, ...] = ()
    remaining: tuple[str, ...] = ()
    bad_path: tuple[str, ...] | None = None
