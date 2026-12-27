"""Validate and merge run tags from selected settings layers and run inputs."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING

from functualize._types.tags import RESERVED_PREFIX, TAG_NAME_RE, RunTags, is_reserved

if TYPE_CHECKING:
    from functualize._config.settings_layers import SettingsLayer

MAX_VALUE_LEN = 256
MAX_TAGS = 32

_KEY_RULE = "a run tag key uses a-z, 0-9, '.', '_' and '-'."
_RESERVED_RULE = f"names that start with '{RESERVED_PREFIX}' belong to Functualize."
#: A typed item whose value opens with a double quote, up to that quote.
_QUOTE_OPENS = re.compile(r'[^=:,]*[=:](?=")')
_QUOTED_VALUE = re.compile(r'"((?:[^"\\]|\\["\\])*)"\s*(?=,|\Z)')


class RunTagError(ValueError):
    """A run tag cannot be accepted from its stated source."""


def parse_tag(text: str, *, where: str) -> tuple[str, str]:
    """Parse one ``key:value`` filter of ``run list --tag``.

    A filter names one exact pair, so it needs a value and takes no quotes.
    Start tags are read by `parse_typed` and `parse_item`.
    """
    if not isinstance(text, str):
        raise RunTagError(f"{where}: a run tag must be a string.")
    key, separator, value = text.partition(":")
    prefix = f"{where} '{text}':"
    if not separator:
        raise RunTagError(f"{prefix} a run tag is key:value (missing ':').")
    if not key:
        raise RunTagError(f"{prefix} a run tag needs a key before ':'.")
    if not value:
        raise RunTagError(f"{prefix} a run tag needs a value after ':'.")
    if any(char.isspace() for char in text):
        raise RunTagError(f"{prefix} a run tag cannot contain whitespace.")
    if "," in value:
        raise RunTagError(f"{prefix} a run tag value cannot contain ','.")
    if TAG_NAME_RE.fullmatch(key) is None:
        raise RunTagError(f"{prefix} {_KEY_RULE}")
    if len(value) > MAX_VALUE_LEN:
        raise RunTagError(
            f"{prefix} a run tag value cannot exceed {MAX_VALUE_LEN} characters."
        )
    return key, value


def parse_item(text: object, *, where: str) -> tuple[str, str | None]:
    """Read one string of a list as one tag. Commas, spaces and quotes are text."""
    if not isinstance(text, str):
        raise RunTagError(f"{where}: a run tag must be a string.")
    key, separator, value = _split(text)
    return _checked(key, separator, value, text=text, where=where)


def parse_typed(raw: str, *, where: str) -> list[tuple[str, str, str | None]]:
    """Read typed text as ``(item, key, value)`` triples, skipping blank items.

    A comma separates tags. Double quotes around a value keep a comma or a space
    in it; inside them ``\\"`` is a quote and ``\\\\`` is a backslash.
    """
    parsed: list[tuple[str, str, str | None]] = []
    at = 0
    while at < len(raw):
        opening = _QUOTE_OPENS.match(raw, at)
        if opening is None:
            end = raw.find(",", at)
            end = len(raw) if end < 0 else end
            text = raw[at:end].strip()
        else:
            quoted = _QUOTED_VALUE.match(raw, opening.end())
            if quoted is None:
                raise RunTagError(
                    f"{_numbered(where, len(parsed) + 1)} '{raw[at:].strip()}': "
                    "the double quote is not closed, or text follows it."
                )
            end = quoted.end()
            text = raw[at:end].strip()
        at = end + 1
        if not text:
            continue
        item_where = _numbered(where, len(parsed) + 1)
        key, separator, value = _split(text)
        if opening is not None:
            value = re.sub(r"\\(.)", r"\1", quoted[1]) if quoted else value
        elif value is not None and any(char.isspace() for char in value):
            raise RunTagError(
                f"{item_where} '{text}': "
                "a run tag value with a space in it needs double quotes."
            )
        parsed.append(
            (text, *_checked(key, separator, value, text=text, where=item_where))
        )
    return parsed


def refuse_reserved(tags: RunTags, *, where: str) -> None:
    """Refuse a name that only Functualize may use."""
    for key in tags:
        if is_reserved(key):
            raise RunTagError(f"{where} '{key}': {_RESERVED_RULE}")


def _split(text: str) -> tuple[str, str, str | None]:
    """``(key, separator, value)``; without a separator the value is ``None``."""
    found = re.search(r"[=:]", text)
    if found is None:
        return text, "", None
    return text[: found.start()], found[0], text[found.end() :]


def _checked(
    key: str, separator: str, value: str | None, *, text: str, where: str
) -> tuple[str, str | None]:
    """Refuse a key or value that a start tag cannot have."""
    prefix = f"{where} '{text}':"
    if separator and not key:
        raise RunTagError(f"{prefix} a run tag needs a key before '{separator}'.")
    if value == "":
        raise RunTagError(f"{prefix} a run tag needs a value after '{separator}'.")
    if any(char.isspace() for char in key):
        raise RunTagError(f"{prefix} a run tag cannot contain whitespace.")
    if TAG_NAME_RE.fullmatch(key) is None:
        raise RunTagError(f"{prefix} {_KEY_RULE}")
    if is_reserved(key):
        raise RunTagError(f"{prefix} {_RESERVED_RULE}")
    if value is not None and len(value) > MAX_VALUE_LEN:
        raise RunTagError(
            f"{prefix} a run tag value cannot exceed {MAX_VALUE_LEN} characters."
        )
    return key, value


def _numbered(where: str, position: int) -> str:
    return where if where == "--run-tag" else f"{where} item {position}"


def _once(
    items: Sequence[tuple[str, str, str | None]], *, where: str
) -> dict[str, str | None]:
    """Refuse a key that one source gives twice."""
    parsed: dict[str, str | None] = {}
    first: dict[str, tuple[int, str]] = {}
    for position, (text, key, value) in enumerate(items, 1):
        if key in parsed:
            first_position, first_text = first[key]
            if where == "--run-tag":
                raise RunTagError(
                    f"run tag key '{key}' is given twice "
                    f"(--run-tag {first_text}, --run-tag {text})."
                )
            raise RunTagError(
                f"{where} gives run tag key '{key}' twice "
                f"(items {first_position} and {position})."
            )
        parsed[key] = value
        first[key] = (position, text)
    return parsed


def parse_env(raw: str) -> dict[str, str | None]:
    """Read ``FUNCTUALIZE_RUN_TAGS``, ignoring blank entries."""
    if not isinstance(raw, str):
        raise RunTagError("FUNCTUALIZE_RUN_TAGS must be a string.")
    where = "FUNCTUALIZE_RUN_TAGS"
    return _once(parse_typed(raw, where=where), where=where)


def parse_config_list(
    items: object, *, where: str = "[run] tags"
) -> dict[str, str | None]:
    """Validate one file's ``[run] tags`` list with its source label."""
    if not isinstance(items, list):
        location = "[run] tags in the global config" if where == "[run] tags" else where
        raise RunTagError(f"{location} must be a list of strings.")
    parsed = [
        (item, *parse_item(item, where=_numbered(where, position)))
        for position, item in enumerate(items, 1)
    ]
    return _once(parsed, where=where)


def parse_flag_list(items: Sequence[str] | None) -> dict[str, str | None]:
    """Read every ``--run-tag`` of one command. Each may hold several tags."""
    if items is None:
        return {}
    if isinstance(items, (str, bytes)) or not isinstance(items, Sequence):
        raise RunTagError("--run-tag values must be a list of strings.")
    parsed: list[tuple[str, str, str | None]] = []
    for item in items:
        tags = parse_typed(item, where="--run-tag")
        if not tags:
            raise RunTagError(f"--run-tag '{item}': a run tag is missing.")
        parsed.extend(tags)
    return _once(parsed, where="--run-tag")


def merge_layers(*layers: RunTags) -> RunTags:
    """Overlay lowest-to-highest layers and freeze the effective map."""
    merged: dict[str, str | None] = {}
    for layer in layers:
        merged.update(layer)
    if len(merged) > MAX_TAGS:
        raise RunTagError(f"a run may have at most {MAX_TAGS} run tags.")
    return MappingProxyType(merged)


def _file_label(layer: SettingsLayer) -> str:
    section = f"{layer.section_prefix}.run" if layer.section_prefix else "run"
    return f"[{section}] tags in {layer.path}"


def resolve_run_tags(
    layers: Sequence[SettingsLayer],
    *,
    flag_items: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> RunTags:
    """Overlay selected files, environment, and CLI flags per key.

    ``settings_layers`` supplies nearest-first projects and the global file
    last. Reverse that sequence to apply the ordinary precedence ladder.
    Files are never reopened here. Every source is validated before merging.
    """
    parsed: list[RunTags] = []
    for layer in reversed(layers):
        run_section = layer.values.get("run")
        if not isinstance(run_section, dict) or "tags" not in run_section:
            continue
        parsed.append(parse_config_list(run_section["tags"], where=_file_label(layer)))

    source = os.environ if environ is None else environ
    parsed.append(parse_env(source.get("FUNCTUALIZE_RUN_TAGS", "")))
    parsed.append(parse_flag_list(flag_items))
    return merge_layers(*parsed)
