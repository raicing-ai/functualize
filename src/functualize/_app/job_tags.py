"""One set of tags per job, wherever the job came from.

A folder's jobs are registered from their own provider, before app-level
transforms run, and a transform may also be added after registration. So a tag
that a plugin adds would be on some copies of a job and not on others. This
module puts it on the registered copy, which listings, queries and run records
read.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from functualize._types.job_declaration import JobDeclaration

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from functualize._types.descriptors import JobDescriptor
    from functualize._types.protocols import JobTransform

__all__ = ["admitted_job", "apply_late_transform", "with_transform_tags"]


def with_transform_tags(
    app: Any,
    descriptors: Iterable[JobDescriptor],
    transforms: Sequence[JobTransform] | None = None,
) -> list[JobDescriptor]:
    """``descriptors`` with the tags that the app's transforms give them.

    Only the tags are taken. A transform that hides or renames a job does not
    change what is registered here.
    """
    pipeline = app._resolution_pipeline
    return [
        _with_tags(descriptor, pipeline.transform_tags(descriptor, transforms))
        for descriptor in descriptors
    ]


def apply_late_transform(app: Any, transform: JobTransform) -> None:
    """Give a new transform's tags to the jobs that are already registered."""
    registered = app.job_registry._job_descriptors
    tagged = with_transform_tags(app, registered, [transform])
    if all(new is old for new, old in zip(tagged, registered, strict=True)):
        return
    registered[:] = tagged
    app._catalog_generation = app.catalog_generation + 1


def admitted_job(app: Any, name: str) -> JobDescriptor | None:
    """The job that a run of ``name`` runs, with all its tags and its group.

    This is the registered descriptor. An installed plain function is the
    exception: it is registered without importing its module, so what it declares
    is known only to its provider, which keeps the loaded copy. Reads only.
    """
    descriptor: JobDescriptor | None = app.get_descriptor(name)
    if descriptor is None or not is_unread(descriptor):
        return descriptor
    return app.get_job(name) or descriptor


def is_unread(descriptor: JobDescriptor) -> bool:
    """Whether an installed job was listed without reading what it declares."""
    return descriptor.source == "<entry_point>" and descriptor.function is None


def _with_tags(descriptor: JobDescriptor, tags: tuple[str, ...]) -> JobDescriptor:
    declaration = descriptor.declaration
    if tags == (declaration.tags if declaration is not None else ()):
        return descriptor
    return replace(
        descriptor, declaration=replace(declaration or JobDeclaration(), tags=tags)
    )
