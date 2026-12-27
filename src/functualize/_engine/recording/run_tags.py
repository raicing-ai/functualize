"""What a run's record says about tags."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from functualize._types.tags import RunTags

__all__ = ["valued_tags"]


def valued_tags(start: RunTags) -> dict[str, str]:
    """The start tags that have a value: the ``run_tags`` that every reader knows."""
    return {key: value for key, value in start.items() if value is not None}
