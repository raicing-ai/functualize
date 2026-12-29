"""A tag that a plugin's transform adds is on the job, wherever it came from."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from tests.discovery.test_entry_point_jobs import _FakeEntryPoint, _with_entry_points

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize._types.job_declaration import JobDeclaration
from functualize.app.config import JobSources
from functualize.app.utils import JobDescriptor, load_single_file_jobs


class AddTag:
    """What a plugin writes: a transform that appends one tag."""

    def __init__(self, tag: str, *, fail_on: str = "") -> None:
        self.tag = tag
        self.fail_on = fail_on

    def _add(self, job: JobDescriptor) -> JobDescriptor:
        if job.name == self.fail_on:
            raise RuntimeError("no such luck")
        declaration = job.declaration or JobDeclaration()
        return replace(
            job, declaration=replace(declaration, tags=(*declaration.tags, self.tag))
        )

    def transform_list(self, jobs: Sequence[JobDescriptor]) -> list[JobDescriptor]:
        return [self._add(job) for job in jobs]

    def transform_get(
        self, name: str, descriptor: JobDescriptor | None
    ) -> JobDescriptor | None:
        return self._add(descriptor) if descriptor is not None else None


class Hide:
    def __init__(self, name: str) -> None:
        self.name = name

    def transform_list(self, jobs: Sequence[JobDescriptor]) -> list[JobDescriptor]:
        return [job for job in jobs if job.name != self.name]

    def transform_get(
        self, name: str, descriptor: JobDescriptor | None
    ) -> JobDescriptor | None:
        return None if name == self.name else descriptor


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    AppState.reset()
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "pipe.py").write_text(
        "from functualize.job import job\n"
        'JOB_TAGS = ["team=data"]\n'
        '@job(tags=["nightly"])\n'
        "def load(): ...\n"
        "def plain(): ...\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path / "installed"))
    yield tmp_path
    AppState.reset()


def _app(project: Path, *, lazy: bool = True) -> FunctualizeApp:
    return FunctualizeApp(
        "tagged",
        job_sources=JobSources(directories=[str(project / "jobs")], lazy=lazy),
    )


def _tags(app: FunctualizeApp, name: str) -> tuple[str, ...]:
    (job,) = [job for job in app.get_jobs() if job.name == name]
    return job.declaration.tags if job.declaration is not None else ()


@pytest.mark.parametrize("lazy", [True, False])
def test_a_folder_job_has_the_tag_in_every_view(project: Path, lazy: bool) -> None:
    app = _app(project, lazy=lazy)
    app.extensions.add_job_transform(AddTag("cost=low"))

    expected = ("nightly", "team=data", "cost=low")
    assert _tags(app, "load") == expected
    assert _tags(app, "plain") == ("team=data", "cost=low")
    for seen in (app.get_job("load"), app.admitted_job("load")):
        assert seen is not None
        assert seen.declaration is not None
        assert seen.declaration.tags == expected


@pytest.mark.parametrize("lazy", [True, False])
def test_a_transform_present_at_registration_adds_its_tag_once(
    project: Path, lazy: bool
) -> None:
    app = _app(project, lazy=lazy)
    app.extensions.add_job_transform(AddTag("cost=low"))
    generation = app.catalog_generation

    app.refresh()

    assert _tags(app, "load") == ("nightly", "team=data", "cost=low")
    assert app.catalog_generation == generation, "a refresh without a change"


def test_a_late_transform_advances_the_catalog(project: Path) -> None:
    app = _app(project)
    before = app.catalog_generation
    app.extensions.add_job_transform(AddTag("cost=low"))
    assert app.catalog_generation > before


def test_a_job_registered_from_code_gets_file_and_plugin_tags(project: Path) -> None:
    import sys

    (project / "installed").mkdir()
    (project / "installed" / "code_jobs.py").write_text(
        'JOB_TAGS = ["from=code"]\ndef work(): ...\n'
    )
    import code_jobs

    app = _app(project)
    app.extensions.add_job_transform(AddTag("cost=low"))
    app.register_dynamic_job("work", code_jobs.work)
    app.refresh()
    sys.modules.pop("code_jobs")

    assert _tags(app, "work") == ("from=code", "cost=low")
    assert not hasattr(code_jobs.work, "__functualize_job__")


def test_a_single_file_outside_the_folder(project: Path) -> None:
    script = project / "script.py"
    script.write_text('JOB_TAGS = ["one-off"]\ndef go(): ...\n')
    app = _app(project)
    app.extensions.add_job_transform(AddTag("cost=low"))

    ((_, job),), _ = load_single_file_jobs(app, script)

    assert job.declaration is not None
    assert job.declaration.tags == ("one-off", "cost=low")
    assert app.admitted_job(job.name) == job


def test_an_installed_job_is_read_only_when_it_is_asked_for(project: Path) -> None:
    import sys

    (project / "installed").mkdir()
    (project / "installed" / "ops_jobs.py").write_text(
        "from functualize.job import job\n"
        '@job(group="ops", tags=["team=ops"])\n'
        "def backup(): ...\n"
    )
    with _with_entry_points(_FakeEntryPoint("backup", "ops_jobs:backup")):
        app = _app(project)
        app.extensions.add_job_transform(AddTag("cost=low"))
        assert "ops_jobs" not in sys.modules
        assert _tags(app, "backup") == ("cost=low",)

        admitted = app.admitted_job("backup")

    assert admitted is not None
    assert admitted.group == "ops"
    assert admitted.declaration is not None
    assert admitted.declaration.tags == ("team=ops", "cost=low")
    listed = next(job for job in app.get_jobs() if job.name == "backup")
    assert listed.group is None, "asking must not change the listing"
    sys.modules.pop("ops_jobs")


def test_a_reserved_tag_from_a_plugin_is_dropped_with_one_warning(
    project: Path, caplog: pytest.LogCaptureFixture
) -> None:
    app = _app(project)
    with caplog.at_level(logging.WARNING):
        app.extensions.add_job_transform(AddTag("func.job=fake"))
        app.get_job("load")
        app.refresh()

    assert _tags(app, "load") == ("nightly", "team=data")
    job = app.get_job("load")
    assert job is not None
    assert job.declaration is not None
    assert job.declaration.tags == ("nightly", "team=data")
    warnings = [r.getMessage() for r in caplog.records if "'load'" in r.getMessage()]
    assert len(warnings) == 1
    assert "func.job=fake" in warnings[0]


def test_a_transform_that_fails_on_one_job_leaves_the_others(
    project: Path, caplog: pytest.LogCaptureFixture
) -> None:
    app = _app(project)
    app.extensions.add_job_transform(AddTag("cost=low", fail_on="load"))

    assert _tags(app, "load") == ("nightly", "team=data")
    assert _tags(app, "plain") == ("team=data", "cost=low")
    assert "AddTag failed on job 'load'" in caplog.text


def test_a_hiding_transform_does_not_take_a_folder_jobs_tags(project: Path) -> None:
    app = _app(project)
    app.extensions.add_job_transform(Hide("load"))
    app.extensions.add_job_transform(AddTag("cost=low"))
    assert _tags(app, "load") == ("nightly", "team=data", "cost=low")


def test_an_unknown_job_is_not_admitted(project: Path) -> None:
    assert _app(project).admitted_job("nope") is None


def test_a_plugin_tag_does_not_stay_on_the_function(project: Path) -> None:
    app = _app(project, lazy=False)
    app.extensions.add_job_transform(AddTag("cost=low"))
    app.refresh()
    function = app.registered_jobs()["plain"].function
    assert getattr(function, "__functualize_job__", None) is None
