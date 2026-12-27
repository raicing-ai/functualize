"""`func builtin run list --where` and the tags in `run show`."""

from __future__ import annotations

import json

import pytest

from functualize.app._run_view import list_runs
from functualize.app.utils import RunStore
from tests.conftest import surfaces

pytestmark = surfaces("func")

_JOBS = {
    "pipe.py": (
        "from functualize.job import job\n"
        '@job(tags=["team:data"])\n'
        "def load() -> None: ...\n"
        '@job(group="infra", tags=["Data Team"])\n'
        "def plan() -> None:\n"
        "    raise RuntimeError('no')\n"
        "def bare() -> None: ...\n"
    )
}


@pytest.fixture
def project(project_tree, cli_run):
    root = project_tree(jobs=_JOBS)
    (root / ".functualize").mkdir(exist_ok=True)
    cli_run(["--run-tag", "env=prod,nightly", "load"], cwd=root)
    cli_run(["--run-tag", 'env=dev,note="two words"', "infra", "plan"], cwd=root)
    cli_run(["bare"], cwd=root)
    return root


def _list(cli_run, project, *args: str):
    return cli_run(["builtin", "run", "list", *args], cwd=project)


def _rows(result) -> list[list[str]]:
    """Each row without its id and its duration."""
    rows = [line.split("  ") for line in result.stdout.splitlines()]
    return [[*row[1:4], *row[5:]] for row in rows]


def test_the_example_of_the_feature(cli_run, project) -> None:
    result = _list(cli_run, project, "--where", "team=data and env=prod")
    assert result.exit_code == 0, result.stderr
    assert _rows(result) == [
        ["load", "success", "func.job", "team:data env=prod nightly"]
    ]


@pytest.mark.parametrize(
    ("where", "jobs"),
    [
        ("func.status=failure", ["infra.plan"]),
        ("func.group=infra and start/env=dev", ["infra.plan"]),
        ('note="two words"', ["infra.plan"]),
        ("not env", ["bare"]),
        ('"Data Team" or nightly', ["infra.plan", "load"]),
    ],
)
def test_queries(cli_run, project, where: str, jobs: list[str]) -> None:
    result = _list(cli_run, project, "--where", where)
    assert [row[0] for row in _rows(result)] == jobs


def test_without_where_only_start_tags_are_shown(cli_run, project) -> None:
    result = _list(cli_run, project)
    assert _rows(result) == [
        ["bare", "success", "func.job"],
        ["infra.plan", "failure", "func.group", "env:dev note:two words"],
        ["load", "success", "func.job", "env:prod nightly"],
    ]


def test_where_shows_a_value_as_it_can_be_typed(cli_run, project) -> None:
    result = _list(cli_run, project, "--where", "note")
    assert _rows(result)[0][-1] == 'Data Team env=dev note="two words"'


def test_where_and_the_other_filters(cli_run, project) -> None:
    both = _list(cli_run, project, "--where", "env", "--tag", "env:prod")
    assert [row[0] for row in _rows(both)] == ["load"]
    one = _list(cli_run, project, "--where", "env", "--limit", "1")
    assert [row[0] for row in _rows(one)] == ["infra.plan"]


def test_json_is_the_shared_projection(cli_run, project) -> None:
    result = _list(cli_run, project, "--where", "team", "--format", "json")
    store = RunStore.for_project(project)
    assert json.loads(result.stdout) == {"runs": list_runs(store, where="team")}


def test_no_match_is_not_an_error(cli_run, project) -> None:
    result = _list(cli_run, project, "--where", "team=nobody")
    assert (result.exit_code, result.stdout) == (0, "No matching runs.\n")
    result = _list(cli_run, project, "--where", "team=nobody", "--format", "json")
    assert (result.exit_code, json.loads(result.stdout)) == (0, {"runs": []})


@pytest.mark.parametrize(
    ("where", "position", "reason"),
    [
        ("", 0, "the query is empty"),
        ("team=data env=prod", 10, "expected 'and', 'or' or the end"),
        ("env in ()", 8, "a value is missing"),
        ("team==data", 4, "write '=' instead of '=='"),
        ("a && b", 2, "write 'and' instead of '&&'"),
        ("a || b", 2, "write 'or' instead of '||'"),
        ("!slow", 0, "write 'not' instead of '!'"),
        ("a=1, b=2", 3, "write 'and' instead of ','"),
        ('"team=data"', 0, "write a tag without quotes, or quote only its value"),
        ("func.color=x", 0, "Functualize has no tag func.color; it has "),
        ("start/func.job=x", 0, "func.job has no origin"),
        ("func.status=failed", 12, "unknown status 'failed'; use one of: abandoned"),
        ("live/a", 0, "unknown origin 'live'"),
    ],
)
def test_a_mistake_exits_2_with_a_mark(
    cli_run, project, where: str, position: int, reason: str
) -> None:
    result = _list(cli_run, project, "--where", where)
    assert (result.exit_code, result.stdout) == (2, "")
    first, shown, mark = result.stderr.splitlines()[-3:]
    assert first.startswith(f"Error: --where: {reason}")
    assert (shown, mark) == (f"  {where}", " " * (position + 2) + "^")


def test_run_show_prints_origins_and_provided_tags(cli_run, project) -> None:
    listed = _list(cli_run, project, "--where", "team", "--format", "json")
    run_id = json.loads(listed.stdout)["runs"][0]["run_id"]

    shown = cli_run(["builtin", "run", "show", run_id], cwd=project).stdout

    assert shown.partition("run_tags:")[2] == (
        " env:prod\n"
        "tags:\n"
        "  job    team:data\n"
        "  start  env=prod\n"
        "  start  nightly\n"
        "provided:\n"
        "  func.job=load\n"
        "  func.surface=func.job\n"
        "  func.status=success\n"
    )
