"""``JOB_TAGS`` at the top of a file tags every job that the file defines."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from functualize._discovery.cached_provider import CachedDirectoryScanProvider
from functualize._discovery.providers import (
    DirectoryScanProvider,
    EntryPointProvider,
    StaticProvider,
)
from functualize._discovery.registry import JobRegistry
from functualize._primitives.cache_format import CACHE_FILENAME
from functualize._primitives.locator import ResourceLocator
from functualize.job import job
from tests.discovery.test_entry_point_jobs import _FakeEntryPoint, _with_entry_points

if TYPE_CHECKING:
    from functualize._types.descriptors import JobDescriptor

_WAREHOUSE = """\
from typing import ClassVar

from pydantic import BaseModel

from functualize.job import job

JOB_GROUP = "warehouse"
JOB_TAGS = ["team=data", "Data Team", "nightly"]


@job
def load(): ...


def plain(): ...


@job(tags=["team:finance", "slow"])
def invoices(): ...


@job(tags=["nightly"])
class Backup(BaseModel):
    JOB_TAGS: ClassVar[list[str]] = ["kind=copy"]

    def run_it(self): ...

    @job(tags=["team=ops"])
    def check(self): ...
"""

_EXPECTED = {
    "warehouse.load": ("team=data", "Data Team", "nightly"),
    "warehouse.plain": ("team=data", "Data Team", "nightly"),
    "warehouse.invoices": ("team:finance", "slow", "Data Team", "nightly"),
    "warehouse.backup.run-it": ("nightly", "kind=copy", "team=data", "Data Team"),
    "warehouse.backup.check": ("team=ops", "nightly", "kind=copy", "Data Team"),
}


def _tags(descriptors: list[JobDescriptor]) -> dict[str, tuple[str, ...]]:
    return {
        d.name: d.declaration.tags if d.declaration is not None else ()
        for d in descriptors
    }


@pytest.fixture
def jobs(tmp_path: Path) -> Path:
    folder = tmp_path / "jobs"
    folder.mkdir()
    return folder


def _cached(jobs: Path) -> CachedDirectoryScanProvider:
    cache = jobs.parent / "cache"
    cache.mkdir(exist_ok=True)
    locator = ResourceLocator().search_explicit(cache).write_to_explicit(cache)
    return CachedDirectoryScanProvider([str(jobs)], locator, project_root=jobs.parent)


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """An importable package that is not a job folder."""
    root = tmp_path / "installed"
    root.mkdir()
    monkeypatch.syspath_prepend(str(root))

    def write(name: str, text: str) -> None:
        (root / f"{name}.py").write_text(text)

    yield write
    for path in root.glob("*.py"):
        sys.modules.pop(path.stem, None)


class TestEveryWayAJobIsFound:
    def test_folder_scan(self, jobs: Path) -> None:
        (jobs / "warehouse.py").write_text(_WAREHOUSE)
        assert _tags(DirectoryScanProvider([str(jobs)]).list_jobs()) == _EXPECTED

    def test_cold_cache_warm_cache_and_a_cache_from_0_5_1(self, jobs: Path) -> None:
        (jobs / "warehouse.py").write_text(_WAREHOUSE)
        assert _tags(_cached(jobs).list_jobs()) == _EXPECTED
        assert _tags(_cached(jobs).list_jobs()) == _EXPECTED

        path = next((jobs.parent / "cache").rglob(CACHE_FILENAME))
        text = path.read_text()
        assert '"team=data"' in text
        old = json.loads(text.replace('"team=data"', '"stale"'))
        path.write_text(json.dumps(old))
        assert "stale" in str(_tags(_cached(jobs).list_jobs())), (
            "the cache was not read"
        )
        old["version"] = 31
        path.write_text(json.dumps(old))
        assert _tags(_cached(jobs).list_jobs()) == _EXPECTED

    def test_the_registry_scan(self, package) -> None:
        package("warehouse_a", _WAREHOUSE)
        found = _tags(JobRegistry().extract_descriptors("warehouse_a"))
        assert found["warehouse.invoices"] == _EXPECTED["warehouse.invoices"]
        assert found["warehouse.plain"] == _EXPECTED["warehouse.plain"]

    def test_statically_wired_jobs(self, package) -> None:
        package("warehouse_b", _WAREHOUSE)
        import warehouse_b as module

        found = _tags(StaticProvider([module.plain, module.Backup]).list_jobs())
        assert found["plain"] == _EXPECTED["warehouse.plain"]
        assert found["warehouse.backup.check"] == _EXPECTED["warehouse.backup.check"]

    def test_installed_jobs(self, package) -> None:
        package("warehouse_c", _WAREHOUSE)
        with _with_entry_points(
            _FakeEntryPoint("load", "warehouse_c:load"),
            _FakeEntryPoint("backup", "warehouse_c:Backup"),
        ):
            provider = EntryPointProvider()
            listed = _tags(provider.list_jobs())
            loaded = provider.get_job("load")

        assert loaded is not None
        assert _tags([loaded])["load"] == _EXPECTED["warehouse.load"]
        assert listed["load"] == (), "a listing must not import a plain function"
        assert listed["warehouse.backup.run-it"] == _EXPECTED["warehouse.backup.run-it"]


def test_an_imported_job_keeps_the_tags_of_its_own_file(package) -> None:
    package("origin_mod", 'JOB_TAGS = ["from=origin"]\ndef work(): ...\n')
    package("facade_mod", 'from origin_mod import work\nJOB_TAGS = ["from=facade"]\n')
    import facade_mod

    assert _tags(StaticProvider([facade_mod.work]).list_jobs()) == {
        "work": ("from=origin",)
    }
    with _with_entry_points(_FakeEntryPoint("work", "facade_mod:work")):
        loaded = EntryPointProvider().get_job("work")
    assert loaded is not None
    assert _tags([loaded]) == {"work": ("from=origin",)}


def test_a_file_without_tags_changes_nothing(jobs: Path) -> None:
    (jobs / "a.py").write_text("JOB_TAGS = []\ndef one(): ...\n")
    (jobs / "b.py").write_text("def two(): ...\n")
    found = DirectoryScanProvider([str(jobs)]).list_jobs()
    assert [d.declaration for d in found] == [None, None]


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ('JOB_TAGS = "team=data"', "must be a list or tuple of strings"),
        ("JOB_TAGS = ['a', 1]", "must be a list or tuple of strings"),
        ("JOB_TAGS = {'a'}", "must be a list or tuple of strings"),
        ("JOB_TAGS = ['func.job=x']", "belong to Functualize"),
    ],
)
def test_a_wrong_list_fails_the_file_and_only_the_file(
    jobs: Path, line: str, message: str
) -> None:
    (jobs / "bad.py").write_text(f"{line}\ndef broken(): ...\n")
    (jobs / "good.py").write_text("def fine(): ...\n")
    provider = _cached(jobs)

    assert list(_tags(provider.list_jobs())) == ["fine"]
    (failure,) = provider.discovery_failures
    assert failure.path.endswith("bad.py")
    assert "JOB_TAGS" in failure.message
    assert message in failure.message


def test_a_reserved_name_is_refused_where_it_is_written(jobs: Path) -> None:
    with pytest.raises(ValueError, match=r"nope: tag 'func\.group=x'"):

        @job(tags=["ok", "func.group=x"])
        def nope() -> None: ...

    (jobs / "cls.py").write_text(
        "from typing import ClassVar\n"
        "from pydantic import BaseModel\n"
        "from functualize.job import job\n"
        "@job\nclass Backup(BaseModel):\n"
        '    JOB_TAGS: ClassVar[list[str]] = ["func.job=x"]\n'
        "    def run_it(self): ...\n"
    )
    provider = _cached(jobs)
    assert list(provider.list_jobs()) == []
    assert r"Backup.JOB_TAGS 'func.job=x'" in provider.discovery_failures[0].message


def test_an_installed_job_with_a_wrong_list_stays_listed_and_is_reported(
    package, caplog: pytest.LogCaptureFixture
) -> None:
    package("broken_tags", "JOB_TAGS = 1\ndef work(): ...\n")
    with _with_entry_points(_FakeEntryPoint("work", "broken_tags:work")):
        found = EntryPointProvider().get_job("work")
    assert found is not None
    assert found.function is None
    assert "JOB_TAGS" in caplog.text
