"""``JOB_TAGS`` at the top of a job file: default tags for every job in it."""

from __future__ import annotations

import sys
from dataclasses import replace
from typing import Any

from functualize._types.job_declaration import JobDeclaration
from functualize._types.tags import RESERVED_PREFIX, is_reserved, split_tag

__all__ = [
    "add_file_tags",
    "file_tags",
    "refuse_reserved_tags",
    "with_module_tags",
]


def file_tags(module: object) -> tuple[str, ...]:
    """The module's ``JOB_TAGS``.

    Raises:
        ValueError: It is not a list or tuple of strings, or it uses a name that
            belongs to Functualize. The file then fails to load, like any other
            broken job file.
    """
    declared = getattr(module, "JOB_TAGS", None)
    if declared is None:
        return ()
    if not isinstance(declared, list | tuple) or not all(
        isinstance(tag, str) for tag in declared
    ):
        where = getattr(module, "__file__", None) or getattr(module, "__name__", "?")
        raise ValueError(f"JOB_TAGS in {where} must be a list or tuple of strings")
    refuse_reserved_tags(declared, where="JOB_TAGS")
    return tuple(declared)


def refuse_reserved_tags(tags: list[str] | tuple[str, ...], *, where: str) -> None:
    """Refuse a tag with a name that nobody can write."""
    for tag in tags:
        if is_reserved(tag):
            raise ValueError(
                f"{where} '{tag}': names that start with '{RESERVED_PREFIX}' "
                "belong to Functualize"
            )


def add_file_tags(
    declaration: JobDeclaration | None, tags: tuple[str, ...]
) -> JobDeclaration | None:
    """``declaration`` with the file's tags after its own.

    A file tag is a default: it is left out when the job or its class already has
    a tag with the same name. A job without ``@job`` gets a declaration that
    holds only the tags.
    """
    own = declaration.tags if declaration is not None else ()
    named = {split_tag(tag).key for tag in own}
    added = tuple(tag for tag in tags if split_tag(tag).key not in named)
    if not added:
        return declaration
    merged = (*own, *dict.fromkeys(added))
    return replace(declaration or JobDeclaration(), tags=merged)


def with_module_tags(
    declaration: JobDeclaration | None, function: Any
) -> JobDeclaration | None:
    """``declaration`` with the tags of the file that defines ``function``.

    For a function that arrives as an object. The defining module is the one
    whose ``JOB_TAGS`` count, so a job that another file imports keeps the tags
    of its own file.
    """
    module = sys.modules.get(getattr(function, "__module__", None) or "")
    return add_file_tags(declaration, file_tags(module))
