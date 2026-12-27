"""One tag: the form that jobs and runs share.

A tag is a name, or a name and a value: ``slow``, ``team=data``. It splits at the
first ``=`` or ``:``. A job's tag may be any text, so one that does not fit the
form is kept as a *label*: it has no name and is compared by its exact text.

Lives in ``_types`` because discovery, the settings layer, the engine and the
query (`_primitives/tag_query.py`) all read tags, and the first three may not
import each other.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, TypeAlias

__all__ = [
    "JOB",
    "PROVIDED",
    "RESERVED_PREFIX",
    "START",
    "TAG_NAME_RE",
    "RunTags",
    "Tag",
    "is_reserved",
    "provided_job_tags",
    "quote_tag",
    "split_tag",
]

#: Start tags by name. ``None`` is a name alone, such as ``nightly``.
RunTags: TypeAlias = Mapping[str, str | None]

TAG_NAME_RE: Final = re.compile(r"[a-z0-9][a-z0-9._-]*")

#: Where a tag on a run came from: the job's own definition, or its start.
JOB: Final = "job"
START: Final = "start"

#: Names with this prefix are read from what is known about a job or a run.
#: Nobody can write them.
RESERVED_PREFIX: Final = "func."
PROVIDED: Final = ("func.job", "func.group", "func.surface", "func.status")


@dataclass(frozen=True, slots=True)
class Tag:
    """A tag as it is compared (``name``, ``value``) and as it was written."""

    name: str | None
    value: str | None
    text: str

    @property
    def key(self) -> str:
        """What a query compares: the name, or a label's whole text."""
        return self.text if self.name is None else self.name


def split_tag(text: str) -> Tag:
    """Read one tag. Never refuses: what does not fit is a label."""
    separator = re.search(r"[=:]", text)
    if separator is None:
        name, value = text, None
    else:
        name, value = text[: separator.start()], text[separator.end() :]
    if TAG_NAME_RE.fullmatch(name) is None or value == "":
        return Tag(None, None, text)
    return Tag(name, value, text)


def is_reserved(text: str) -> bool:
    """Whether this tag, or tag name, belongs to Functualize."""
    return text.startswith(RESERVED_PREFIX)


def provided_job_tags(name: str, group: str | None) -> list[Tag]:
    """``func.job``, and one ``func.group`` for every enclosing group."""
    tags = [_provided("func.job", name)]
    segments = group.split(".") if group else []
    tags.extend(
        _provided("func.group", ".".join(segments[:depth]))
        for depth in range(1, len(segments) + 1)
    )
    return tags


def _provided(name: str, value: str) -> Tag:
    return Tag(name, value, f"{name}={value}")


def quote_tag(text: str) -> str:
    """``text`` as a double-quoted value or label, for a query.

    Example::

        where = f"team={quote_tag(name)} and func.status=failure"
    """
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
