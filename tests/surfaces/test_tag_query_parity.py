"""One query, one answer: the command line, Python and MCP agree.

The project holds what makes a search hard: a job in a folder, a job of an
installed package, a tag that only a plugin adds, and runs that were skipped,
refused or never finished.
"""

from __future__ import annotations

import asyncio
import json
import sys

import pytest
from functualize_mcp._config import MCPConfig
from functualize_mcp._tools import MCPToolRegistry
from functualize_mcp._workflow_tools import WorkflowToolProvider

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize.app.config import JobSources
from functualize.app.utils import RunStore, list_runs
from functualize.types import TagQueryError
from tests.conftest import surfaces
from tests.discovery.test_entry_point_jobs import _FakeEntryPoint, _with_entry_points

pytestmark = surfaces("func")

_JOBS = """\
from functualize.job import RunContext, job

JOB_TAGS = ["area=ingest"]


@job(tags=["team=data", "slow"])
def load() -> None: ...


@job(group="infra", tags=["team=web"])
def plan() -> None:
    raise RuntimeError("no")


def bare(rc: RunContext) -> None:
    rc.tag("quality=suspect", children=True)
    rc.tag("team=night")
    rc.invoke("load")
"""

_INSTALLED = """\
from functualize.job import job


@job(group="ops", tags=["team=ops"])
def backup() -> None: ...
"""

_PLUGIN = """\
from dataclasses import replace

from functualize._types.job_declaration import JobDeclaration


class Owner:
    name = "owner"
    version = "1"
    description = "Every job gets an owner."

    def __call__(self, app) -> None:
        app.extensions.add_job_transform(self)

    def _add(self, job):
        declared = job.declaration or JobDeclaration()
        tags = (*declared.tags, "owner=platform")
        return replace(job, declaration=replace(declared, tags=tags))

    def transform_list(self, jobs):
        return [self._add(job) for job in jobs]

    def transform_get(self, name, job):
        return None if job is None else self._add(job)


plugin = Owner()
"""


@pytest.fixture
def project(project_tree, cli_run, monkeypatch):
    root = project_tree(
        jobs={"pipe.py": _JOBS},
        plugins={"owner.py": _PLUGIN},
        extra_files={"installed/parity_ops.py": _INSTALLED},
    )
    monkeypatch.syspath_prepend(str(root / "installed"))
    with _with_entry_points(_FakeEntryPoint("backup", "parity_ops:backup")):
        for args in (
            ["--run-tag", "env=prod,nightly", "load"],
            ["--run-tag", "env=dev", "infra", "plan"],
            ["bare"],
            ["backup"],
        ):
            cli_run(args, cwd=root)
        store = RunStore(_app(root).substrate)
        for job, status in (
            ("skipped-job", "skipped"),
            ("refused-job", "refused"),
            ("lost-job", None),
        ):
            run_id = store.open_run(
                {"job": job, "surface": "http", "runner": "elsewhere"}
            )
            if status:
                store.close_run(run_id, status)
        yield root
    sys.modules.pop("parity_ops", None)
    AppState.reset()


def _app(root) -> FunctualizeApp:
    AppState.reset()
    jobs = JobSources(directories=[str(root / ".functualize" / "jobs")])
    return FunctualizeApp("func", job_sources=jobs)


JOB_QUERIES = {
    "team=data": {"load"},
    "team": {"load", "infra.plan", "backup"},
    "not team": {"bare"},
    "team!=data": {"bare", "infra.plan", "backup"},
    "team in (data, ops)": {"load", "backup"},
    "slow or func.group=infra": {"load", "infra.plan"},
    "func.group=ops": {"backup"},
    "func.job=load": {"load"},
    "area=ingest": {"load", "infra.plan", "bare"},
    "owner=platform": {"load", "infra.plan", "bare", "backup"},
    "team=nobody": set(),
}

RUN_QUERIES = {
    "team=data and env=prod": {"load"},
    "quality=suspect": {"bare", "load"},
    "live/quality=suspect": {"bare"},
    "start/quality=suspect": {"load"},
    "live/team": {"bare"},
    "team=night and not job/team": {"bare"},
    "nightly": {"load"},
    "env": {"load", "infra.plan"},
    "func.status=failure": {"infra.plan"},
    "func.status in (skipped, refused)": {"skipped-job", "refused-job"},
    # What `--state` says about a run that was opened and never closed.
    "func.status=running": {"lost-job"},
    "func.surface=http": {"skipped-job", "refused-job", "lost-job"},
    "owner=platform": {"load", "infra.plan", "bare", "backup"},
    "not owner": {"skipped-job", "refused-job", "lost-job"},
    "start/env=dev or job/team=ops": {"infra.plan", "backup"},
}


def test_every_surface_finds_the_same_jobs(project, cli_run) -> None:
    app = _app(project)
    registry = MCPToolRegistry(app, config=MCPConfig())
    for where, expected in JOB_QUERIES.items():
        printed = cli_run(
            ["builtin", "info", "jobs", "--json", "--where", where], cwd=project
        )
        served = asyncio.run(registry._discover_jobs(where=where))
        found = {
            "command line": {row["name"] for row in json.loads(printed.stdout)},
            "Python": {job.name for job in app.get_jobs(where=where)},
            "MCP": {job["name"] for job in served["jobs"]},
        }
        assert found == dict.fromkeys(found, expected), where


def test_every_surface_finds_the_same_runs(project, cli_run) -> None:
    app = _app(project)
    provider = WorkflowToolProvider(app)
    for where, expected in RUN_QUERIES.items():
        printed = cli_run(
            ["builtin", "run", "list", "--format", "json", "--where", where],
            cwd=project,
        )
        served = asyncio.run(provider._list_runs(where=where))
        rows = {
            "command line": json.loads(printed.stdout)["runs"],
            "Python": list_runs(RunStore(app.substrate), where=where),
            "MCP": served["runs"],
        }
        found = {surface: {row["job"] for row in rows[surface]} for surface in rows}
        assert found == dict.fromkeys(found, expected), where


def test_every_surface_shows_the_same_tags(project, cli_run) -> None:
    app = _app(project)
    provider = WorkflowToolProvider(app)
    printed = cli_run(
        ["builtin", "run", "list", "--format", "json", "--where", "live/quality"],
        cwd=project,
    )
    (row,) = json.loads(printed.stdout)["runs"]
    shown = cli_run(
        ["builtin", "run", "show", row["run_id"], "--format", "json"], cwd=project
    )
    served = asyncio.run(provider._get_run(row["run_id"]))
    (listed,) = asyncio.run(provider._list_runs(where="live/quality"))["runs"]
    assert row["tags"] == json.loads(shown.stdout)["tags"] == served["tags"]
    assert listed["tags"] == row["tags"]
    assert [(t["from"], t["name"], t["value"], "at" in t) for t in row["tags"]] == [
        ("job", "area", "ingest", False),
        ("job", "owner", "platform", False),
        ("live", "quality", "suspect", True),
        ("live", "team", "night", True),
    ]


def test_no_surface_looks_for_live_tags_on_a_job(project, cli_run) -> None:
    app = _app(project)
    where = "team and live/quality"
    mark = "jobs have no live tags; only runs do\n  team and live/quality\n           ^"
    result = cli_run(["builtin", "info", "jobs", "--where", where], cwd=project)
    assert (result.exit_code, result.stdout) == (2, "")
    assert mark in result.stderr
    with pytest.raises(TagQueryError) as caught:
        app.get_jobs(where=where)
    assert mark in str(caught.value)
    registry = MCPToolRegistry(app, config=MCPConfig())
    served = asyncio.run(registry._discover_jobs(where=where))
    assert mark in served["error"]["message"]


def test_every_surface_marks_the_same_mistake(project, cli_run) -> None:
    app = _app(project)
    where = "team=data env=prod"
    mark = "\n  team=data env=prod\n            ^"
    for args in (["info", "jobs"], ["run", "list"]):
        result = cli_run(["builtin", *args, "--where", where], cwd=project)
        assert (result.exit_code, result.stdout) == (2, "")
        assert mark in result.stderr
    jobs = asyncio.run(
        MCPToolRegistry(app, config=MCPConfig())._discover_jobs(where=where)
    )
    runs = asyncio.run(WorkflowToolProvider(app)._list_runs(where=where))
    assert mark in jobs["error"]["message"]
    assert mark in runs["message"]
