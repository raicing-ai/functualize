"""Finding jobs by tags, name and group, installed jobs included."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest
from tests.app.test_transform_tags import AddTag, Hide
from tests.discovery.test_entry_point_jobs import _FakeEntryPoint, _with_entry_points

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize.app.config import JobSources
from functualize.app.utils import search_jobs
from functualize.types import TagQueryError

_INSTALLED = """\
from functualize.job import job

JOB_TAGS = ["from=package"]


@job(group="ops", tags=["team=ops"])
def backup(): ...


def bare(): ...
"""


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    AppState.reset()
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "pipe.py").write_text(
        "from functualize.job import job\n"
        '@job(tags=["team=data", "Data Team"])\n'
        "def load(): ...\n"
        '@job(tags=["team=web", "slow"], group="infra")\n'
        "def plan(): ...\n"
        '@job(group="infra.db")\n'
        "def dump(): ...\n"
        '@job(group="infrared", tags=["slow"])\n'
        "def scan(): ...\n"
    )
    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / "search_ops.py").write_text(_INSTALLED)
    (installed / "search_broken.py").write_text("import nowhere_to_be_found\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(installed))
    yield tmp_path
    for name in ("search_ops", "search_broken"):
        sys.modules.pop(name, None)
    AppState.reset()


def _app(project: Path) -> FunctualizeApp:
    return FunctualizeApp(
        "searched", job_sources=JobSources(directories=[str(project / "jobs")])
    )


def _names(app: FunctualizeApp, where: str) -> set[str]:
    return {job.name for job in app.get_jobs(where=where)}


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        ("team=data", {"load"}),
        ("team!=data", {"infra.plan", "infra.db.dump", "infrared.scan"}),
        ("not team", {"infra.db.dump", "infrared.scan"}),
        ("team in (data, web) and not slow", {"load"}),
        ("func.group=infra", {"infra.plan", "infra.db.dump"}),
        ("func.group=infra.db", {"infra.db.dump"}),
        ("func.group", {"infra.plan", "infra.db.dump", "infrared.scan"}),
        ("func.job=infra.plan", {"infra.plan"}),
        ('"Data Team"', {"load"}),
        ("job/slow", {"infra.plan", "infrared.scan"}),
        ("team=nobody", set()),
    ],
)
def test_folder_jobs(project: Path, where: str, expected: set[str]) -> None:
    app = _app(project)
    assert _names(app, where) == expected
    assert len(app.get_jobs()) == 4, "a query must not change the listing"


@pytest.mark.parametrize("where", ["", "func.status=failure", "start/env", "a b"])
def test_a_mistake_is_raised_and_nothing_is_searched(project: Path, where: str) -> None:
    with pytest.raises(TagQueryError):
        _app(project).get_jobs(where=where)


class TestInstalledJobs:
    @pytest.fixture(autouse=True)
    def _entry_points(self):
        with _with_entry_points(
            _FakeEntryPoint("backup", "search_ops:backup"),
            _FakeEntryPoint("bare", "search_ops:bare"),
        ):
            yield

    def test_a_tag_query_reads_them(self, project: Path) -> None:
        app = _app(project)
        assert "backup" not in _names(app, "not team")
        assert "bare" in _names(app, "not team")
        assert _names(app, "func.group=ops") == {"backup"}
        assert _names(app, "from=package") == {"backup", "bare"}

    def test_a_listing_and_a_name_query_do_not(self, project: Path) -> None:
        app = _app(project)
        app.get_jobs()
        assert _names(app, "func.job=backup or func.job=bare") == {"backup", "bare"}
        assert "search_ops" not in sys.modules
        _names(app, "team")
        assert "search_ops" in sys.modules

    def test_a_plugin_tag_is_found_on_both_kinds(self, project: Path) -> None:
        app = _app(project)
        app.extensions.add_job_transform(AddTag("cost=low"))
        assert _names(app, "cost=low and team") == {"load", "infra.plan", "backup"}

    def test_a_hidden_installed_job_stays_hidden(self, project: Path) -> None:
        app = _app(project)
        app.extensions.add_job_transform(Hide("bare"))
        app.refresh()
        found = search_jobs(app, "from=package")
        assert [job.name for job in found.jobs] == ["backup"]
        assert found.unreadable == []


def test_a_broken_installed_job_is_named_and_the_others_answered(
    project: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        _with_entry_points(
            _FakeEntryPoint("broken", "search_broken:work"),
            _FakeEntryPoint("backup", "search_ops:backup"),
            _FakeEntryPoint("gone", "search_ops:gone"),
        ),
        caplog.at_level(logging.WARNING),
    ):
        app = _app(project)
        found = search_jobs(app, "not team=ops")
        assert "could not be searched" not in caplog.text, "the caller says it"
        listed = app.get_jobs(where="team=ops")
        app.get_job("broken")
        again = search_jobs(app, "team=ops")

    assert {job.name for job in found.jobs} == {
        "load",
        "infra.plan",
        "infra.db.dump",
        "infrared.scan",
    }
    unreadable = dict(found.unreadable)
    assert set(unreadable) == {"broken", "gone"}
    assert "nowhere_to_be_found" in unreadable["broken"]
    assert [job.name for job in listed] == ["backup"]
    assert "Job 'broken' could not be searched" in caplog.text
    assert again.unreadable == found.unreadable, "a failed read is not remembered"
