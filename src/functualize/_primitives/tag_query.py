"""The query language over tags: ``team=data and not (env=prod or slow)``.

One parser for every surface that searches jobs or runs. Everything that can be
wrong with a query is refused while parsing, so a query that parses gives an
answer and never raises.

``not`` means "does not match", also when the tag is missing. So a query and its
``not`` always split every set of jobs or runs in two.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal, NoReturn, TypeAlias

from functualize._types.enums import RUN_STATES
from functualize._types.run_request import RUN_SURFACES
from functualize._types.tags import (
    JOB,
    LIVE,
    PROVIDED,
    START,
    TAG_NAME_RE,
    Tag,
    is_reserved,
)

__all__ = ["OriginTag", "TagQuery", "TagQueryError", "parse_query"]

#: A tag and where it came from. ``None`` is a tag that Functualize provides.
OriginTag: TypeAlias = tuple[str | None, Tag]

_WORDS: Final = ("and", "or", "not", "in")
_ORIGINS: Final = (JOB, START, LIVE)
_QUOTED: Final = re.compile(r'"((?:[^"\\]|\\["\\])*)"')
_BARE_VALUE: Final = re.compile(r'[^\s(),"=][^\s(),"]*')
_WORD_END: Final = r"(?![a-z0-9._/-])"
_AFTER_NAME: Final = " \t\r\n)&|,!=:"
_RUN_ONLY: Final = ("func.surface", "func.status")
#: What people write out of habit, and the word that is meant.
_HINTS: Final = (("&&", "and"), ("||", "or"), (",", "and"), ("!", "not"))
_KNOWN_VALUES: Final = {
    "func.status": ("status", frozenset(RUN_STATES)),
    "func.surface": ("surface", RUN_SURFACES),
}
#: Far above any real query, and below Python's recursion limit.
_MAX_DEPTH: Final = 50


class TagQueryError(ValueError):
    """A tag query that cannot be read.

    Attributes:
        query: The query as it was given.
        position: 0-based place of the mistake.
        reason: One line on what is wrong, without the query.
    """

    def __init__(self, reason: str, query: str, position: int) -> None:
        self.reason = reason
        self.query = query
        self.position = position
        shown = re.sub(r"\s", " ", query)
        super().__init__(f"{reason}\n  {shown}\n  {' ' * position}^")


@dataclass(frozen=True, slots=True)
class _Term:
    """One test on one name. ``values`` is None for "has this tag"."""

    origin: str | None
    name: str
    values: frozenset[str] | None

    def matches(self, tags: list[OriginTag]) -> bool:
        return any(
            tag.key == self.name
            and (self.origin is None or origin == self.origin)
            and (self.values is None or tag.value in self.values)
            for origin, tag in tags
        )


@dataclass(frozen=True, slots=True)
class _Not:
    node: _Node

    def matches(self, tags: list[OriginTag]) -> bool:
        return not self.node.matches(tags)


@dataclass(frozen=True, slots=True)
class _All:
    nodes: tuple[_Node, ...]

    def matches(self, tags: list[OriginTag]) -> bool:
        return all(node.matches(tags) for node in self.nodes)


@dataclass(frozen=True, slots=True)
class _Any:
    nodes: tuple[_Node, ...]

    def matches(self, tags: list[OriginTag]) -> bool:
        return any(node.matches(tags) for node in self.nodes)


_Node: TypeAlias = _Term | _Not | _All | _Any


@dataclass(frozen=True, slots=True)
class TagQuery:
    """A query that was read without a mistake.

    Attributes:
        names: Every name and label the query looks at.
    """

    text: str
    names: frozenset[str]
    _root: _Node

    def matches(self, tags: Iterable[OriginTag]) -> bool:
        """Whether a job or run with these tags is in the answer."""
        return self._root.matches(list(tags))


def parse_query(text: str, *, scope: Literal["job", "run"]) -> TagQuery:
    """Read a query over jobs or over runs.

    Raises:
        TagQueryError: The query has a mistake, or asks a job for something that
            only a run has.
    """
    parser = _Parser(text, scope)
    root = parser.parse()
    return TagQuery(text, frozenset(parser.names), root)


class _Parser:
    def __init__(self, text: str, scope: str) -> None:
        self.text = text
        self.scope = scope
        self.at = 0
        self.depth = 0
        self.names: set[str] = set()

    def parse(self) -> _Node:
        self._space()
        if self.at == len(self.text):
            raise TagQueryError("the query is empty", self.text, 0)
        node = self._or()
        self._space()
        if self.at < len(self.text):
            self._expected("expected 'and', 'or' or the end")
        return node

    # -- the grammar, loosest binding first ---------------------------------

    def _or(self) -> _Node:
        nodes = [self._and()]
        while self._word("or"):
            nodes.append(self._and())
        return nodes[0] if len(nodes) == 1 else _Any(tuple(nodes))

    def _and(self) -> _Node:
        nodes = [self._not()]
        while self._word("and"):
            nodes.append(self._not())
        return nodes[0] if len(nodes) == 1 else _All(tuple(nodes))

    def _not(self) -> _Node:
        self._space()
        self.depth += 1
        if self.depth > _MAX_DEPTH:
            self._fail("the query is nested too deeply")
        try:
            start = self.at
            if self._word("not"):
                self._refuse_word_as_name("not", start)
                return _Not(self._not())
            if self._symbol("("):
                node = self._or()
                if not self._symbol(")"):
                    self._expected("expected ')'")
                return node
            return self._term()
        finally:
            self.depth -= 1

    def _term(self) -> _Node:
        self._space()
        start = self.at
        origin = self._origin()
        name = self._name(start)
        self._check_name(origin, name, start)
        self.names.add(name)
        negated, values = self._test()
        if values is None:
            return _Term(origin, name, None)
        self._check_values(name, values, start)
        term = _Term(origin, name, frozenset(value for value, _ in values))
        return _Not(term) if negated else term

    def _test(self) -> tuple[bool, list[tuple[str, int]] | None]:
        """``= value``, ``!= value``, ``[not] in (...)``, or nothing."""
        self._space()
        if self.text.startswith("==", self.at):
            self._fail("write '=' instead of '=='")
        if self._symbol("!="):
            return True, [self._value()]
        if self._symbol("=") or self._symbol(":"):
            return False, [self._value()]
        before = self.at
        negated = self._word("not")
        if not self._word("in"):
            self.at = before
            return False, None
        if not self._symbol("("):
            self._fail("expected '(' after 'in'")
        values = [self._value()]
        while self._symbol(","):
            values.append(self._value())
        if not self._symbol(")"):
            self._fail("expected ',' or ')'")
        return negated, values

    # -- one name, one value ------------------------------------------------

    def _origin(self) -> str | None:
        match = re.compile(r"([a-z0-9._-]+)/").match(self.text, self.at)
        if match is None:
            return None
        if match[1] not in _ORIGINS:
            self._fail(f"unknown origin '{match[1]}'; use 'job/', 'start/' or 'live/'")
        self.at = match.end()
        return match[1]

    def _name(self, start: int) -> str:
        if self.text.startswith('"', self.at):
            name = self._quoted()
            if re.match(rf"{TAG_NAME_RE.pattern}[=:].", name, re.S):
                self._fail("write a tag without quotes, or quote only its value", start)
            return name
        for word in _WORDS:
            if self._word(word):
                self._fail(
                    f"'{word}' cannot stand here; a tag called {word} needs quotes",
                    start,
                )
        match = TAG_NAME_RE.match(self.text, self.at)
        if match is None:
            self._expected("a tag name is missing")
        self.at = match.end()
        if self.at < len(self.text) and self.text[self.at] not in _AFTER_NAME:
            self._fail("this is not a tag name; other text needs quotes", start)
        return match[0]

    def _value(self) -> tuple[str, int]:
        self._space()
        start = self.at
        if self.text.startswith('"', self.at):
            return self._quoted(), start
        match = _BARE_VALUE.match(self.text, self.at)
        if match is None:
            self._fail("a value is missing")
        self.at = match.end()
        if self.text.startswith('"', self.at):
            self._fail("a value with a double quote in it needs quotes", start)
        return match[0], start

    def _quoted(self) -> str:
        match = _QUOTED.match(self.text, self.at)
        if match is None:
            self._fail("the quote is not closed, or has a wrong backslash")
        self.at = match.end()
        return re.sub(r"\\(.)", r"\1", match[1])

    # -- names and values that can never match ------------------------------

    def _check_name(self, origin: str | None, name: str, start: int) -> None:
        if is_reserved(name):
            if name not in PROVIDED:
                self._fail(
                    f"Functualize has no tag {name}; it has {', '.join(PROVIDED)}",
                    start,
                )
            if origin is not None:
                self._fail(f"{name} has no origin; write it without '{origin}/'", start)
        if self.scope == "job":
            if name in _RUN_ONLY:
                self._fail(f"jobs have no {name}; only runs do", start)
            if origin == START:
                self._fail("jobs have no start tags; only runs do", start)
            if origin == LIVE:
                self._fail("jobs have no live tags; only runs do", start)

    def _check_values(
        self, name: str, values: list[tuple[str, int]], start: int
    ) -> None:
        if TAG_NAME_RE.fullmatch(name) is None:
            self._fail(f'"{name}" is a label, so it has no value', start)
        if name in _KNOWN_VALUES:
            what, known = _KNOWN_VALUES[name]
            for value, at in values:
                if value not in known:
                    self._fail(
                        f"unknown {what} '{value}'; use one of: "
                        f"{', '.join(sorted(known))}",
                        at,
                    )

    # -- reading and refusing -----------------------------------------------

    def _space(self) -> None:
        while self.at < len(self.text) and self.text[self.at].isspace():
            self.at += 1

    def _symbol(self, symbol: str) -> bool:
        self._space()
        found = self.text.startswith(symbol, self.at)
        if found:
            self.at += len(symbol)
        return found

    def _word(self, word: str) -> bool:
        self._space()
        match = re.compile(word + _WORD_END).match(self.text, self.at)
        if match is not None:
            self.at = match.end()
        return match is not None

    def _refuse_word_as_name(self, word: str, start: int) -> None:
        if re.compile(r"\s*(=|:|!=)").match(self.text, self.at):
            self._fail(f"a tag called {word} needs quotes", start)

    def _expected(self, reason: str) -> NoReturn:
        """Refuse what stands here, naming the right word for a known habit."""
        self._space()
        for written, meant in _HINTS:
            if self.text.startswith(written, self.at):
                self._fail(f"write '{meant}' instead of '{written}'")
        word = re.compile(r"[A-Za-z]+").match(self.text, self.at)
        if word is not None and word[0] != word[0].lower() in _WORDS:
            self._fail(f"write '{word[0].lower()}' in small letters")
        self._fail(reason)

    def _fail(self, reason: str, at: int | None = None) -> NoReturn:
        if at is None:
            self._space()
            at = self.at
        raise TagQueryError(reason, self.text, at)
