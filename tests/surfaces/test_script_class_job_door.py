"""Wave-0 observations of approved grouping paths on the unfixed parent source."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.surfaces import _job_identity_project as parent_probe
from tests.surfaces._script_door_project import (
    CASES,
    GroupingCase,
    independent_doors,
    observe,
)


class KnownRefusalError(Exception):
    """Only the exact historical file-selector refusal is an expected failure."""


@pytest.fixture(scope="module", params=CASES, ids=lambda case: case.id)
def door_case(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> tuple:
    """Four fresh-process observations per shape cell, shared by its checks."""
    case: GroupingCase = request.param
    (project_root, project), (file_root, file_project) = independent_doors(
        tmp_path_factory.mktemp(f"door-{case.id}"), case
    )
    observations = {}
    for label, root, target, file in (
        ("PC", project_root, project, False),
        ("PW", project_root, project, False),
        ("FC", file_root, file_project, True),
        ("FR", file_root, file_project, True),
    ):
        actual = observe(target, root, case.tokens, file=file)
        observations[label] = actual
        print(f"{case.id} {label} {actual!r}")
    return case, project, file_project, observations


def _assert_success(case: GroupingCase, label: str, actual: dict) -> None:
    assert actual["code"] == 0, (case.id, label, actual)
    assert actual["job"] == case.identity, (case.id, label, actual)
    suffix = f" configured-{case.id}" if case.kind == "class" else ""
    assert f"W0_MARKER {case.id} {case.identity}{suffix}" in actual["stdout"], (
        case.id,
        label,
        actual,
    )


def _exact_refusal(case: GroupingCase, label: str, source: Path, actual: dict) -> None:
    expected = f"Error: Function '{case.tokens[0]}' not found in module '{source}'\n"
    assert actual["code"] == 1, (case.id, label, actual)
    assert actual["stderr"] == expected, (case.id, label, actual)
    assert actual["stdout"] == "", (case.id, label, actual)
    assert actual["job"] is None, (case.id, label, actual)


def test_project_cold_cache_and_warm_reuse(door_case: tuple) -> None:
    case, _, _, observations = door_case
    for label in ("PC", "PW"):
        actual = observations[label]
        _assert_success(case, label, actual)
    cold, warm = observations["PC"], observations["PW"]
    assert cold["cache"] is not None, (case.id, cold)
    assert warm["cache"] == cold["cache"], (case.id, cold, warm)
    assert cold["imports"] >= 1, (case.id, cold)
    # The callback imports on execution; the persisted descriptor is unchanged.
    assert warm["imports"] == cold["imports"] + 1, (case.id, cold, warm)
    assert case.identity in warm["cache"]["names"]


def test_file_exact_historical_characterization(door_case: tuple) -> None:
    case, _, file_project, observations = door_case
    source = (file_project / "jobs" / "subject.py").resolve()
    for label in ("FC", "FR"):
        actual = observations[label]
        if case.id == "F01":
            _assert_success(case, label, actual)
        else:
            _exact_refusal(case, label, source, actual)
            assert actual["cache"] is None, (case.id, label, actual)
    if case.id == "F01":
        cold, repeat = observations["FC"], observations["FR"]
        assert cold["cache"] is not None, cold
        assert repeat["cache"] == cold["cache"], (cold, repeat)
        assert repeat["imports"] == cold["imports"] + 1, (cold, repeat)


@pytest.mark.xfail(
    strict=True,
    raises=KnownRefusalError,
    reason="canonical file route still has the exact historical selector refusal",
)
def test_file_future_canonical_success(door_case: tuple) -> None:
    case, _, file_project, observations = door_case
    if case.id == "F01":
        pytest.skip("root function already succeeds on both file invocations")
    source = (file_project / "jobs" / "subject.py").resolve()
    for label in ("FC", "FR"):
        actual = observations[label]
        if actual["code"] != 0:
            _exact_refusal(case, label, source, actual)
        else:
            _assert_success(case, label, actual)
    if any(observations[label]["code"] != 0 for label in ("FC", "FR")):
        raise KnownRefusalError(case.id)


def test_dual_node_project_lists_while_file_runs_legacy_function(
    tmp_path: Path,
) -> None:
    """The current divergent dual-node selection; Wave 5 replaces this oracle."""
    root = tmp_path / "dual"
    project = root / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "dual-baseline"\nversion = "0"\n'
        '[tool.functualize]\njobs_directories = ["jobs"]\n',
        encoding="utf-8",
    )
    (jobs / "top.py").write_text(
        "def deploy():\n    print('W0_TOP')\n",
        encoding="utf-8",
    )
    (jobs / "dual.py").write_text(
        "JOB_GROUP = 'deploy'\ndef web():\n    print('W0_CHILD')\n",
        encoding="utf-8",
    )
    project_result = parent_probe.func(project, "deploy", root=root)
    file_result = parent_probe.func(project, "jobs/top.py", "deploy", root=root)
    assert project_result.returncode == 0
    assert "Usage: func deploy <command>" in project_result.stdout
    assert "W0_TOP" not in project_result.stdout
    assert file_result.returncode == 0
    assert "W0_TOP" in file_result.stdout


@pytest.mark.parametrize("decorator", ["@job", "@job(group=None)"])
def test_bare_and_none_decorator_inherit_module_group(
    decorator: str, tmp_path: Path
) -> None:
    """Two declaration spellings have the same registered project identity."""
    root = tmp_path / "decorator"
    project = root / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "decorator-baseline"\nversion = "0"\n'
        '[tool.functualize]\njobs_directories = ["jobs"]\n',
        encoding="utf-8",
    )
    (jobs / "subject.py").write_text(
        "from functualize.job import RunContext, job\n"
        "JOB_GROUP = 'infra'\n"
        f"{decorator}\ndef run(rc: RunContext):\n"
        "    print('W0_INHERITED', rc.name)\n",
        encoding="utf-8",
    )
    result = parent_probe.func(project, "infra", "run", root=root)
    assert result.returncode == 0, result.stderr
    assert "W0_INHERITED infra.run" in result.stdout
