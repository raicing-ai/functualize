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


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_grouping_project_and_file_cold_warm(
    case: GroupingCase, tmp_path: Path
) -> None:
    """Four fresh-process observations per shape §11b cell; log actual results."""
    (project_root, project), (file_root, file_project) = independent_doors(
        tmp_path, case
    )
    observations = []
    for label, root, target, file in (
        ("PC", project_root, project, False),
        ("PW", project_root, project, False),
        ("FC", file_root, file_project, True),
        ("FW", file_root, file_project, True),
    ):
        actual = observe(target, root, case.tokens, file=file)
        observations.append((label, actual))
        print(f"{case.id} {label} {actual!r}")
    for label, actual in observations[:2]:
        assert actual["code"] == 0, (case.id, label, actual)
        assert actual["job"] == case.identity, (case.id, label, actual)
        suffix = f" configured-{case.id}" if case.kind == "class" else ""
        assert f"W0_MARKER {case.id} {case.identity}{suffix}" in actual["stdout"], (
            case.id,
            label,
            actual,
        )
    for label, actual in observations[2:]:
        if actual["code"] != 0:
            assert all(
                row["code"] != 0
                and row["job"] is None
                and "W0_MARKER" not in row["stdout"]
                for _, row in observations[2:]
            ), (case.id, observations[2:])
            pytest.xfail(
                f"unfixed script door lacks canonical registered path: {case.id} {label}"
            )
        assert actual["job"] == case.identity, (case.id, label, actual)
        suffix = f" configured-{case.id}" if case.kind == "class" else ""
        assert f"W0_MARKER {case.id} {case.identity}{suffix}" in actual["stdout"], (
            case.id,
            label,
            actual,
        )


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
