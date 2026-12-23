"""Wave-0 observations of approved grouping paths on the unfixed parent source."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.surfaces import _job_identity_project as parent_probe
from tests.surfaces._script_door_project import (
    CASES,
    GroupingCase,
    independent_doors,
    observe,
)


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


def test_file_cold_cache_and_warm_reuse(door_case: tuple) -> None:
    """Every shape cell (F01-F09, C01-C09) runs via canonical tokens cold and warm."""
    case, _, _, observations = door_case
    cold, warm = observations["FC"], observations["FR"]
    _assert_success(case, "FC", cold)
    _assert_success(case, "FR", warm)
    assert cold["cache"] is not None, (case.id, cold)
    assert warm["cache"] == cold["cache"], (case.id, cold, warm)
    assert cold["imports"] >= 1, (case.id, cold)
    assert warm["imports"] == cold["imports"] + 1, (case.id, cold, warm)
    assert case.identity in warm["cache"]["names"]


def test_canonical_c01_class_method_and_bare_refusal(tmp_path: Path) -> None:
    """A2: `func jobs/db.py pg start-up` runs configured class method; bare `start_up` refuses."""
    root = tmp_path / "c01"
    project = root / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "c01-door"\nversion = "0"\n'
        '[tool.functualize]\njobs_directories = ["jobs"]\n',
        encoding="utf-8",
    )
    (project / "config.base.toml").write_text(
        '[pg]\nhost = "db-host-toml"\n', encoding="utf-8"
    )
    (jobs / "db.py").write_text(
        "from pydantic import BaseModel\n"
        "from functualize.job import RunContext, job\n\n"
        "@job\n"
        "class Pg(BaseModel):\n"
        "    host: str = 'default'\n"
        "    def start_up(self, rc: RunContext) -> str:\n"
        "        print(f'C01_RAN {rc.name} {self.host}')\n"
        "        return rc.name\n",
        encoding="utf-8",
    )

    ok = parent_probe.func(project, "jobs/db.py", "pg", "start-up", root=root)
    assert ok.returncode == 0, ok.stderr
    assert "C01_RAN pg.start-up db-host-toml" in ok.stdout

    bare = parent_probe.func(project, "jobs/db.py", "start_up", root=root)
    assert bare.returncode != 0
    assert "C01_RAN" not in bare.stdout
    combined = bare.stdout + bare.stderr
    assert "jobs/db.py pg start-up" in combined


def test_retired_file_selectors_refuse_with_canonical_guidance(tmp_path: Path) -> None:
    """B3/A3: raw, dotted, camel, and underscore selectors refuse without running."""
    root = tmp_path / "retired"
    project = root / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "retired-door"\nversion = "0"\n'
        '[tool.functualize]\njobs_directories = ["jobs"]\n',
        encoding="utf-8",
    )
    marker = project / "side_effect.txt"
    (jobs / "infra.py").write_text(
        "from functualize.job import job\n"
        "JOB_GROUP = 'infra'\n"
        "@job\n"
        "def provision_db() -> str:\n"
        f"    open({str(marker)!r}, 'a').write('ran\\n')\n"
        "    return 'ok'\n",
        encoding="utf-8",
    )
    (jobs / "deploy.py").write_text(
        "from functualize.job import job\n"
        "@job\n"
        "def ship_by_string() -> str:\n"
        f"    open({str(marker)!r}, 'a').write('ran\\n')\n"
        "    return 'ok'\n",
        encoding="utf-8",
    )

    for args, expected_guidance in (
        (("jobs/infra.py", "provision_db"), "jobs/infra.py infra provision-db"),
        (("jobs/infra.py", "infra.provision-db"), "jobs/infra.py infra provision-db"),
        (("jobs/deploy.py", "ship_by_string"), "jobs/deploy.py ship-by-string"),
        (("jobs/deploy.py", "shipByString"), "jobs/deploy.py ship-by-string"),
    ):
        res = parent_probe.func(project, *args, root=root)
        assert res.returncode != 0, (args, res.stdout, res.stderr)
        assert expected_guidance in (res.stdout + res.stderr), (args, res.stderr)
    assert not marker.exists()


def test_external_file_class_symlink_listing_and_pep723(tmp_path: Path) -> None:
    """A2/A3/A4: external file, symlink site parity, zero-import warm listing, PEP 723."""
    root = tmp_path / "ext"
    project = root / "project"
    jobs = project / "jobs"
    scripts = project / "scripts"
    jobs.mkdir(parents=True)
    scripts.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "ext-door"\nversion = "0"\n'
        '[tool.functualize]\njobs_directories = ["jobs"]\n',
        encoding="utf-8",
    )
    (project / "config.base.toml").write_text(
        '[pg]\nhost = "ext-pg-host"\n', encoding="utf-8"
    )
    (scripts / "tools.py").write_text(
        "from pydantic import BaseModel\n"
        "from functualize.job import RunContext, job\n"
        "with open(__file__ + '.imports', 'a', encoding='utf-8') as f:\n"
        "    f.write('imported\\n')\n\n"
        "@job\n"
        "class Pg(BaseModel):\n"
        "    host: str = 'default'\n"
        "    def start_up(self, rc: RunContext) -> str:\n"
        "        print(f'EXT_CLASS {rc.name} {self.host}')\n"
        "        return rc.name\n\n"
        "@job(group='ops')\n"
        "def ship(rc: RunContext) -> str:\n"
        "    print(f'EXT_FN {rc.name}')\n"
        "    return rc.name\n",
        encoding="utf-8",
    )

    cls_res = parent_probe.func(
        project, "scripts/tools.py", "pg", "start-up", root=root
    )
    assert cls_res.returncode == 0, cls_res.stderr
    assert "EXT_CLASS pg.start-up ext-pg-host" in cls_res.stdout

    fn_res = parent_probe.func(project, "scripts/tools.py", "ops", "ship", root=root)
    assert fn_res.returncode == 0, fn_res.stderr
    assert "EXT_FN ops.ship" in fn_res.stdout

    # Discovered file cold + warm listing does not execute jobs or re-import on warm.
    (jobs / "cached.py").write_text(
        "from functualize.job import job\n"
        "with open(__file__ + '.imports', 'a', encoding='utf-8') as f:\n"
        "    f.write('imported\\n')\n"
        "@job(group='ops')\n"
        "def deploy_web() -> str:\n"
        "    print('SHOULD_NOT_RUN')\n"
        "    return 'ok'\n",
        encoding="utf-8",
    )
    list_cold = parent_probe.func(project, "jobs/cached.py", root=root)
    assert list_cold.returncode == 0, list_cold.stderr
    assert "ops" in list_cold.stdout
    assert "SHOULD_NOT_RUN" not in list_cold.stdout

    list_warm = parent_probe.func(project, "jobs/cached.py", "--help", root=root)
    assert list_warm.returncode == 0, list_warm.stderr
    assert "SHOULD_NOT_RUN" not in list_warm.stdout
    assert (jobs / "cached.py.imports").read_text().count("imported") == 1

    # Symlink to same site preserves bare identity.
    link = project / "linked_cached.py"
    link.symlink_to(jobs / "cached.py")
    link_res = parent_probe.func(
        project, "linked_cached.py", "ops", "deploy-web", root=root
    )
    assert link_res.returncode == 0, link_res.stderr

    # PEP 723 entry job preserves remaining argv intact.
    pep = project / "script_entry.py"
    pep.write_text(
        "# /// script\n"
        "# [tool.functualize]\n"
        '# job = "ship_it"\n'
        "# ///\n"
        "from functualize.job import Arg, job\n"
        "from typing import Annotated\n\n"
        "@job\n"
        "def ship_it(target: Annotated[str, Arg()]) -> str:\n"
        "    print(f'PEP_RAN {target}')\n"
        "    return target\n",
        encoding="utf-8",
    )
    pep_res = parent_probe.func(project, "script_entry.py", "prod", root=root)
    assert pep_res.returncode == 0, pep_res.stderr
    assert "PEP_RAN prod" in pep_res.stdout


def test_dual_node_project_and_file_execute_when_ready_and_list_on_help(
    tmp_path: Path,
) -> None:
    """B8 dual-node oracle: both project and file doors execute ready dual jobs; --help lists."""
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
    assert "W0_TOP" in project_result.stdout
    assert file_result.returncode == 0
    assert "W0_TOP" in file_result.stdout

    child_result = parent_probe.func(project, "deploy", "web", root=root)
    assert child_result.returncode == 0
    assert "W0_CHILD" in child_result.stdout

    help_result = parent_probe.func(project, "deploy", "--help", root=root)
    assert help_result.returncode == 0
    assert "W0_TOP" not in help_result.stdout
    assert "web" in help_result.stdout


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


async def test_tui_live_submission_uses_shared_preparation_post_64(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 8.1: actual post-6.4 TUI submission routes via shared input preparation."""
    from functualize._app.state import AppState
    from functualize._cli.tui.app import FunctualizeInlineTUI
    from functualize._cli.tui.job_execution import execute_job_sync
    from functualize.app import FunctualizeApp, JobSources

    project = tmp_path / "tui-proj"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    home = tmp_path / "tui-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    AppState.reset()
    (jobs / "deploy.py").write_text(
        "from typing import Annotated\n"
        "from functualize.job import GroupOptions, PromptIfMissing, job\n"
        "class DeployOpts(GroupOptions, group='deploy'):\n"
        "    env: str = 'staging'\n"
        "@job(group='deploy')\n"
        "def unmarked(target: str) -> str:\n"
        "    return f'UNMARKED:{target}'\n"
        "@job(group='deploy')\n"
        "def marked(target: Annotated[str, PromptIfMissing()], opts: DeployOpts = None) -> str:\n"
        "    return f'MARKED:{target}:{opts.env}'\n",
        encoding="utf-8",
    )
    app = FunctualizeApp(
        name="tui-live-81",
        job_sources=JobSources(directories=[str(jobs)]),
    )
    tui_app = FunctualizeInlineTUI(app)
    prompts_seen: list[str] = []

    async with tui_app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        # 1. Unmarked missing input refuses immediately with zero PromptModal prompts
        rc_unmarked = execute_job_sync(tui_app, "deploy.unmarked", {})
        assert rc_unmarked != 0
        assert prompts_seen == []

        # 2. Direct supplied + GroupOptions value succeeds through TUI -> engine.run
        rc_direct = execute_job_sync(
            tui_app, "deploy.unmarked", {"target": "eu-1"}, group_option_values=None
        )
        assert rc_direct == 0

        # 3. Marked missing input with group options triggers _TuiRunCollector / PromptModal path
        from functualize.ui import PromptModal

        orig_push = tui_app.push_screen

        def auto_answer_push(
            screen: object, callback: Any = None, **kwargs: Any
        ) -> Any:
            if isinstance(screen, PromptModal):
                prompts_seen.append(str(screen.request.question))
                if callback is not None:
                    callback({"value": "prod-target", "source": "user"})
                return None
            return orig_push(screen, callback=callback, **kwargs)

        monkeypatch.setattr(tui_app, "push_screen", auto_answer_push)
        rc_marked = execute_job_sync(
            tui_app, "deploy.marked", {}, group_option_values={"env": "prod"}
        )
        assert rc_marked == 0
        assert len(prompts_seen) == 1
        assert "target" in prompts_seen[0]
    AppState.reset()
