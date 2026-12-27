"""What a run's record says about tags: the job's, and those given at the start."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from functualize._types.tags import JOB, START, split_tag

if TYPE_CHECKING:
    from functualize._types.descriptors import JobDescriptor
    from functualize._types.tags import RunTags

__all__ = ["run_tag_entries", "valued_tags"]


def run_tag_entries(job: JobDescriptor | None, start: RunTags) -> list[dict[str, Any]]:
    """Every tag of a run with its origin, job tags first.

    A copy, so a later change to the job's code does not change what an old run
    says. A job tag also keeps the text that its author wrote, which is how it is
    shown, and is all there is of a label.
    """
    declaration = job.declaration if job is not None else None
    entries: list[dict[str, Any]] = [
        {"name": tag.name, "value": tag.value, "from": JOB, "text": tag.text}
        for tag in map(split_tag, declaration.tags if declaration is not None else ())
    ]
    entries.extend(
        {"name": name, "value": value, "from": START} for name, value in start.items()
    )
    return entries


def valued_tags(start: RunTags) -> dict[str, str]:
    """The start tags that have a value: the ``run_tags`` that every reader knows."""
    return {key: value for key, value in start.items() if value is not None}
