"""Find jobs with a tag query. Every surface that searches jobs comes here."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from functualize._app.job_tags import is_unread
from functualize._primitives.tag_query import OriginTag, parse_query
from functualize._types.tags import JOB, provided_job_tags, split_tag

if TYPE_CHECKING:
    from functualize._types.descriptors import JobDescriptor

__all__ = ["JobSearch", "get_jobs", "search_jobs"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobSearch:
    """The jobs that match, and the installed jobs that nobody could read.

    Attributes:
        jobs: In the order of the listing. An installed job is described in full.
        unreadable: ``(job name, reason)`` pairs. Whether these match is unknown.
    """

    jobs: list[JobDescriptor]
    unreadable: list[tuple[str, str]]


def get_jobs(app: Any, where: str | None) -> list[JobDescriptor]:
    """Every registered job (memoized), or those that ``where`` matches."""
    if where is not None:
        found = search_jobs(app, where)
        for name, reason in found.unreadable:
            logger.warning("Job '%s' could not be searched: %s", name, reason)
        return found.jobs
    if app._jobs_memo is None:
        app._jobs_memo = app.job_registry.get_descriptors()
    jobs: list[JobDescriptor] = app._jobs_memo
    return jobs


def search_jobs(app: Any, where: str) -> JobSearch:
    """Find jobs by their tags, their name and their group.

    An installed plain function is listed without importing its module, so its tags
    and its group are unknown. They are read here, but only for a query that asks
    about more than ``func.job``. Otherwise ``not team`` would name jobs that do
    have a team.

    Raises:
        TagQueryError: ``where`` has a mistake.
    """
    query = parse_query(where, scope="job")
    read_installed = bool(query.names - {"func.job"})
    jobs: list[JobDescriptor] = []
    unreadable: list[tuple[str, str]] = []
    for listed in app.get_jobs():
        job = listed
        if read_installed and is_unread(listed):
            try:
                job = _read(app, listed.name)
            except Exception as exc:  # noqa: BLE001 - someone else's module
                reason = next(iter(str(exc).splitlines()), "") or type(exc).__name__
                unreadable.append((listed.name, reason))
                continue
        if query.matches(_tags(job)):
            jobs.append(job)
    return JobSearch(jobs, unreadable)


def _read(app: Any, name: str) -> JobDescriptor:
    job: JobDescriptor | None = app._resolution_pipeline.resolve_one(name, strict=True)
    if job is None:
        raise LookupError("no provider knows it by this name")
    return job


def _tags(job: JobDescriptor) -> list[OriginTag]:
    declared = job.declaration.tags if job.declaration is not None else ()
    tags: list[OriginTag] = [(JOB, split_tag(text)) for text in declared]
    tags.extend((None, tag) for tag in provided_job_tags(job.name, job.group))
    return tags
