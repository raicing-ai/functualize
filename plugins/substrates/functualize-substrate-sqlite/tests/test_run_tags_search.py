"""`where` on a project whose runs are kept in SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from functualize_substrate_sqlite import SQLiteSubstratePlugin

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize._config.chain import ResolutionChain
from functualize._config.sources import DefaultSource
from functualize.app.config import ConfigSources, PluginSources
from functualize.app.utils import RunStore, list_runs
from functualize.job import RunContext, job
from functualize.types import RunRequest


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    AppState.reset()

    @job(tags=["team=data", "Data Team"])
    def load(rc: RunContext) -> None:
        rc.tag("quality=suspect")

    @job(tags=["team=web"])
    def plan() -> None:
        raise RuntimeError("no")

    url = {"runtime_store": {"url": f"sqlite://{tmp_path / 'state.db'}"}}
    app = FunctualizeApp(
        "sqlite-tags",
        config_sources=ConfigSources(
            config_resolution_chain=ResolutionChain([DefaultSource(url)])
        ),
        plugin_sources=PluginSources(
            entry_point_group="", explicit_plugins=[SQLiteSubstratePlugin()]
        ),
    )
    app.register_dynamic_job("load", load)
    app.register_dynamic_job("infra.plan", plan, group="infra")
    for name, tags in (
        ("load", {"env": "prod", "nightly": None}),
        ("infra.plan", {"env": "dev"}),
        ("load", {}),
    ):
        app.execute(RunRequest(job_name=name, surface="app.execute", run_tags=tags))
    yield app
    AppState.reset()


@pytest.mark.parametrize(
    ("where", "jobs"),
    [
        ("team=data and env=prod", ["load"]),
        ("team=data", ["load", "load"]),
        ('nightly and "Data Team"', ["load"]),
        ("not env", ["load"]),
        ("live/quality=suspect", ["load", "load"]),
        ("live/env", []),
        ("func.group=infra and func.status=failure", ["infra.plan"]),
    ],
)
def test_runs_are_found(app: FunctualizeApp, where: str, jobs: list[str]) -> None:
    rows = list_runs(RunStore(app.substrate), where=where)
    assert [row["job"] for row in rows] == jobs


def test_the_runs_are_in_the_database(app: FunctualizeApp, tmp_path: Path) -> None:
    """Otherwise the queries above would prove nothing about SQLite."""
    assert (tmp_path / "state.db").is_file()
    assert not list(tmp_path.rglob("runs.json"))


def test_the_tag_table_holds_only_start_tags_with_a_value(
    app: FunctualizeApp, tmp_path: Path
) -> None:
    """Its rows are what a query against the database read before this feature.

    Live tags are not in it, though both runs of ``load`` have one.
    """
    with sqlite3.connect(tmp_path / "state.db") as database:
        rows = database.execute("SELECT key, value FROM run_tags").fetchall()
    assert sorted(rows) == [("env", "dev"), ("env", "prod")]
