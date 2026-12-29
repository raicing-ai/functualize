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
    "KEY_RULE",
    "LIVE",
    "MAX_TAGS",
    "MAX_VALUE_LEN",
    "PROVIDED",
    "RESERVED_PREFIX",
    "RESERVED_RULE",
    "START",
    "TAG_NAME_RE",
    "RunTagError",
    "RunTags",
    "Tag",
    "check_tag",
    "cut_tag",
    "is_reserved",
    "provided_job_tags",
    "quote_tag",
    "read_tag",
    "split_tag",
]

#: Start tags by name. ``None`` is a name alone, such as ``nightly``.
RunTags: TypeAlias = Mapping[str, str | None]

TAG_NAME_RE: Final = re.compile(r"[a-z0-9][a-z0-9._-]*")

#: Where a tag on a run came from: the job's own definition, its start, or the
#: job while it ran.
JOB: Final = "job"
START: Final = "start"
LIVE: Final = "live"

#: Limits for tags that a run is given, at its start and while it runs.
MAX_VALUE_LEN: Final = 256
MAX_TAGS: Final = 32

#: Names with this prefix are read from what is known about a job or a run.
#: Nobody can write them.
RESERVED_PREFIX: Final = "func."
PROVIDED: Final = ("func.job", "func.group", "func.surface", "func.status")

KEY_RULE: Final = "a run tag key uses a-z, 0-9, '.', '_' and '-'."
RESERVED_RULE: Final = (
    f"names that start with '{RESERVED_PREFIX}' belong to Functualize."
)


class RunTagError(ValueError):
    """A run tag cannot be accepted from its stated source."""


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


def cut_tag(text: str) -> tuple[str, str, str | None]:
    """``(name, separator, value)``; without a separator the value is ``None``."""
    found = re.search(r"[=:]", text)
    if found is None:
        return text, "", None
    return text[: found.start()], found[0], text[found.end() :]


def split_tag(text: str) -> Tag:
    """Read one tag. Never refuses: what does not fit is a label."""
    name, _, value = cut_tag(text)
    if TAG_NAME_RE.fullmatch(name) is None or value == "":
        return Tag(None, None, text)
    return Tag(name, value, text)


def read_tag(text: object, *, where: str) -> tuple[str, str | None]:
    """Read one string as one tag of a run. Commas, spaces and quotes are text.

    Raises:
        RunTagError: The tag is not valid. The message names ``where``.
    """
    if not isinstance(text, str):
        raise RunTagError(f"{where}: a run tag must be a string.")
    # A plain string, also from a subclass that prints itself in its own way.
    text = str.__str__(text)
    return check_tag(*cut_tag(text), text=text, where=where)


def check_tag(
    key: str, separator: str, value: str | None, *, text: str, where: str
) -> tuple[str, str | None]:
    """Refuse a key or value that a tag of a run cannot have."""
    prefix = f"{where} '{text}':"
    if separator and not key:
        raise RunTagError(f"{prefix} a run tag needs a key before '{separator}'.")
    if value == "":
        raise RunTagError(f"{prefix} a run tag needs a value after '{separator}'.")
    if any(char.isspace() for char in key):
        raise RunTagError(f"{prefix} a run tag cannot contain whitespace.")
    if TAG_NAME_RE.fullmatch(key) is None:
        raise RunTagError(f"{prefix} {KEY_RULE}")
    if is_reserved(key):
        raise RunTagError(f"{prefix} {RESERVED_RULE}")
    if value is not None and len(value) > MAX_VALUE_LEN:
        raise RunTagError(
            f"{prefix} a run tag value cannot exceed {MAX_VALUE_LEN} characters."
        )
    return key, value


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
