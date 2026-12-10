"""End-to-end group dispatch, now that `_dispatch_group` walks the group trie.

Convergence A4.1 replaced a greedy dotted-prefix loop over a merged name set
with a single trie descent. The corpus in `test_dispatch_characterization.py`
covers `detect_mode`'s *classification*; nothing covered what the group handler
does after it, which is where the walk actually lived. These are the behaviors
the walk is responsible for, pinned end-to-end through the real `main()`.

A4.1 is a zero-behavioral-diff task, so every expectation here was captured
from the pre-trie implementation before the rewrite, not written to describe
the new one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import surfaces

# `func`-only: this exercises the **pre-boot dispatch layer**
# (`_cli/dispatch.py` + `_cli/main.py`), which resolves the command, renders
# listings and errors, and handles pre-command global flags before an app is
# ever built. An app entry point has no such layer — click owns its tree — so
# there is no second surface for these to run on.
#
# The underlying divergence is real and recorded in `.spec/STATE.md`: the two
# surfaces disagree about listings, unknown commands and their exit codes.
# Nothing in this cycle decided to close it.
pytestmark = surfaces("func")

JOBS = {
    # A top-level job whose name is also a group -> the duality case.
    "top.py": "def deploy():\n    '''Top-level deploy.'''\n    print('TOP-DEPLOY')\n",
    "dual.py": (
        'JOB_GROUP = "deploy"\n\n'
        "def web():\n    '''Deploy web.'''\n    print('DEPLOY-WEB')\n"
    ),
    "infra_root.py": (
        'JOB_GROUP = "infra"\n\n'
        "def provision():\n    '''Provision.'''\n    print('PROVISION')\n"
    ),
    "infra_aws.py": (
        'JOB_GROUP = "infra.aws"\n\n'
        "def launch(region: str = 'eu'):\n"
        "    '''Launch a box.'''\n"
        "    print(f'LAUNCH {region}')\n\n"
        "def terminate():\n    '''Terminate a box.'''\n    print('TERMINATE')\n"
    ),
}


@pytest.fixture()
def grouped(project_tree) -> Path:
    return project_tree(jobs=JOBS)


class TestNavigation:
    def test_nested_group_runs_its_job(self, cli_run, grouped: Path) -> None:
        result = cli_run(["infra", "aws", "launch"], cwd=grouped)
        assert result.exit_code == 0
        assert "LAUNCH eu" in result.stdout

    def test_job_options_survive_the_walk(self, cli_run, grouped: Path) -> None:
        """Tokens after the command are the job's, not the walk's."""
        result = cli_run(["infra", "aws", "launch", "--region", "us"], cwd=grouped)
        assert result.exit_code == 0
        assert "LAUNCH us" in result.stdout

    def test_dotted_token_refused_but_spaced_path_runs(
        self, cli_run, grouped: Path
    ) -> None:
        for _ in range(2):  # cold discovery, then cache-backed discovery
            result = cli_run(["infra.aws", "launch"], cwd=grouped)
            assert result.exit_code != 0
            assert "navigate groups with spaces" in result.stderr
            assert "func infra aws" in result.stderr
        spaced = cli_run(["infra", "aws", "launch"], cwd=grouped)
        assert spaced.exit_code == 0
        assert "LAUNCH eu" in spaced.stdout

    def test_dotted_identity_remains_an_alias_target(
        self, cli_run, project_tree
    ) -> None:
        root = project_tree(
            jobs=JOBS,
            functualize_toml='[aliases]\nlaunch = "infra.aws.launch"\n',
        )
        result = cli_run(["launch"], cwd=root)
        assert result.exit_code == 0, result.stderr
        assert "LAUNCH eu" in result.stdout

    def test_literal_dot_leaf_is_one_trie_edge(
        self, tmp_path, monkeypatch, capsys
    ) -> None:
        from functualize._cli.main import _dispatch_group
        from functualize._discovery.providers import Job, StaticProvider
        from functualize.app import FunctualizeApp, JobSources

        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

        def lint() -> None:
            print("LITERAL-LINT")

        app = FunctualizeApp(
            name="sample",
            job_sources=JobSources(
                job_providers=[StaticProvider([Job(function=lint, name="tools.lint")])]
            ),
        )
        assert _dispatch_group(app, ["tools.lint"], set()) == 0
        assert "LITERAL-LINT" in capsys.readouterr().out

    def test_shallow_group_runs_its_own_job(self, cli_run, grouped: Path) -> None:
        result = cli_run(["infra", "provision"], cwd=grouped)
        assert result.exit_code == 0
        assert "PROVISION" in result.stdout


class TestListing:
    def test_group_lists_sub_groups_and_commands(self, cli_run, grouped: Path) -> None:
        result = cli_run(["infra"], cwd=grouped)
        assert result.exit_code == 0
        assert "Sub-groups:" in result.stdout
        assert "aws" in result.stdout
        assert "provision" in result.stdout

    def test_leaf_group_lists_only_commands(self, cli_run, grouped: Path) -> None:
        result = cli_run(["infra", "aws"], cwd=grouped)
        assert result.exit_code == 0
        assert "Sub-groups:" not in result.stdout
        assert "launch" in result.stdout
        assert "terminate" in result.stdout

    def test_dotted_group_listing_is_refused(self, cli_run, grouped: Path) -> None:
        result = cli_run(["infra.aws"], cwd=grouped)
        assert result.exit_code != 0
        assert "navigate groups with spaces" in result.stderr
        spaced = cli_run(["infra", "aws"], cwd=grouped)
        assert spaced.exit_code == 0
        assert "Usage: func infra aws <command>" in spaced.stdout

    def test_a_duality_node_runs_its_job_when_ready_and_lists_on_help(
        self, cli_run, grouped: Path
    ) -> None:
        """B8: a ready dual node executes its job; `--help` lists help + child without running."""
        result = cli_run(["deploy"], cwd=grouped)
        assert result.exit_code == 0, result.stderr
        assert "TOP-DEPLOY" in result.stdout

        help_res = cli_run(["deploy", "--help"], cwd=grouped)
        assert help_res.exit_code == 0, help_res.stderr
        assert "TOP-DEPLOY" not in help_res.stdout
        assert "web" in help_res.stdout

    def test_a_duality_node_still_routes_to_its_children(
        self, cli_run, grouped: Path
    ) -> None:
        result = cli_run(["deploy", "web"], cwd=grouped)
        assert result.exit_code == 0
        assert "DEPLOY-WEB" in result.stdout

    def test_pd1_pd3_and_grammar_refusals_across_project_and_file_doors(
        self, cli_run, tmp_path: Path
    ) -> None:
        """Req 3 / PD-1 / PD-3 on real `func` project and file doors."""
        jobs = tmp_path / ".functualize" / "jobs"
        jobs.mkdir(parents=True)
        factory_marker = tmp_path / "factory_ran.txt"
        run_marker = tmp_path / "job_ran.txt"
        (tmp_path / "config.base.toml").write_text(
            '[ops]\nenv = "toml"\n', encoding="utf-8"
        )
        (jobs / "grammar.py").write_text(
            "from typing import Annotated\n"
            "from pydantic import Field\n"
            "from functualize.job import Arg, GroupOptions, Option, PromptIfMissing, job\n\n"
            "class OpsOpts(GroupOptions, group='ops'):\n"
            "    env: str = 'dev'\n"
            "    dry_run: bool = False\n\n"
            "def _boom() -> str:\n"
            f"    open({str(factory_marker)!r}, 'a').write('boom\\n')\n"
            "    return 'x'\n\n"
            "@job(group='ops')\n"
            "def deploy(\n"
            "    opts: OpsOpts,\n"
            "    count: Annotated[int, Option('--count')] = 1,\n"
            "    factory_arg: Annotated[str, Field(default_factory=_boom), PromptIfMissing()] = '',\n"
            "    items: Annotated[tuple[str, ...], Arg()] = ('seed',),\n"
            ") -> None:\n"
            f"    open({str(run_marker)!r}, 'a').write('ran\\n')\n"
            "    print(f'RAN env={opts.env} count={count} items={list(items)}')\n\n"
            "@job(group='ops')\n"
            "def empty_var(items: Annotated[tuple[str, ...], Arg()] = ()) -> None:\n"
            "    print(f'EMPTY_VAR={list(items)}')\n\n"
            "@job(group='ops')\n"
            "def req_var(items: Annotated[tuple[str, ...], Arg()]) -> None:\n"
            "    print(f'REQ_VAR={list(items)}')\n",
            encoding="utf-8",
        )

        # Group flag after job token + equal typed scalar repeat collapse
        for prefix in ([], [".functualize/jobs/grammar.py"]):
            ok = cli_run(
                [
                    *prefix,
                    "ops",
                    "deploy",
                    "--count",
                    "2",
                    "--count",
                    "02",
                    "--env",
                    "prod",
                ],
                cwd=tmp_path,
            )
            assert ok.exit_code == 0, ok.stderr
            assert "RAN env=prod count=2 items=['seed']" in ok.stdout

        # Explicit variadic + PD-3 empty default + omitted required variadic refusal
        empty_ok = cli_run(["ops", "empty-var"], cwd=tmp_path)
        assert empty_ok.exit_code == 0, empty_ok.stderr
        assert "EMPTY_VAR=[]" in empty_ok.stdout

        explicit_ok = cli_run(["ops", "deploy", "a", "b"], cwd=tmp_path)
        assert explicit_ok.exit_code == 0, explicit_ok.stderr
        assert "items=['a', 'b']" in explicit_ok.stdout

        req_bad = cli_run(["ops", "req-var"], cwd=tmp_path)
        assert req_bad.exit_code == 2

        run_marker.unlink(missing_ok=True)
        factory_marker.unlink(missing_ok=True)

        # PD-1: unequal scalar repeat and underscore refusal execute nothing and call zero factories
        for bad_args in (
            ["ops", "deploy", "--count", "2", "--count", "3"],
            [
                ".functualize/jobs/grammar.py",
                "ops",
                "deploy",
                "--count",
                "2",
                "--count",
                "3",
            ],
            ["ops", "--dry_run", "deploy"],
            [".functualize/jobs/grammar.py", "ops", "--dry_run", "deploy"],
        ):
            bad = cli_run(bad_args, cwd=tmp_path)
            assert bad.exit_code != 0
        assert not run_marker.exists()
        assert not factory_marker.exists()


class TestErrors:
    def test_unknown_sub_command_names_the_group(self, cli_run, grouped: Path) -> None:
        result = cli_run(["infra", "nope"], cwd=grouped)
        assert result.exit_code == 1
        assert "Unknown command 'nope' in group 'infra'" in result.stderr
        assert "Available:" in result.stderr

    def test_unknown_sub_command_in_a_nested_group(
        self, cli_run, grouped: Path
    ) -> None:
        result = cli_run(["infra", "aws", "nope"], cwd=grouped)
        assert result.exit_code == 1
        assert "in group 'infra aws'" in result.stderr


class TestGroupWithNoJobs:
    """A group the cold-boot sweep knows about but no job registers under.

    `enumerate_group_names` AST-scans for `JOB_GROUP` independently of what
    discovery registers, so on a cold boot `func ghost` classifies as GROUP
    while the booted app has nothing under `ghost`. It listed an empty group
    before the trie; without seeding the trie from the caller's group names it
    would resolve nothing and report `ghost` as an unknown command *inside
    itself*. The warm path cannot reach this — cached group names are derived
    from cached job entries — so it needs its own fixture.
    """

    def test_declared_but_empty_group_lists_rather_than_errors(
        self, cli_run, project_tree
    ) -> None:
        root = project_tree(
            jobs={
                "empty_group.py": 'JOB_GROUP = "ghost"\n\n\ndef _helper():\n    return 1\n'
            }
        )
        result = cli_run(["ghost"], cwd=root)
        assert result.exit_code == 0
        assert "Usage: func ghost <command>" in result.stdout
        assert "No commands available." in result.stdout
