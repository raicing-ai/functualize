"""Embedded Click shell witnesses (plan Requirement 1 / task 5.3 K3)."""

from __future__ import annotations

import inspect
import textwrap
from pathlib import Path

import click
from click.testing import CliRunner

from functualize.app import FunctualizeApp, JobSources
from functualize.app.adapters import CliAdapter


def _write_project(root: Path) -> Path:
    jobs_dir = root / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    (jobs_dir / "__init__.py").write_text("", encoding="utf-8")
    (jobs_dir / "_opts.py").write_text(
        textwrap.dedent(
            """\
            from functualize.job import GroupOptions

            class LabOptions(GroupOptions, group="lab"):
                target: str = "dev"
                dry_run: bool = False
            """
        ),
        encoding="utf-8",
    )
    (jobs_dir / "deploy.py").write_text(
        textwrap.dedent(
            """\
            from typing import Annotated
            from _opts import LabOptions
            from functualize.job import Arg, job

            JOB_GROUP = "lab"

            @job
            def deploy(opts: LabOptions = None) -> str:
                \"\"\"Root deploy duality job.\"\"\"
                print(f"DEPLOY_RAN target={opts.target} dry_run={opts.dry_run}")
                return f"deploy:{opts.target}"
            """
        ),
        encoding="utf-8",
    )
    (jobs_dir / "web.py").write_text(
        textwrap.dedent(
            """\
            from typing import Annotated
            from _opts import LabOptions
            from functualize.job import Arg, job

            JOB_GROUP = "lab.deploy.app"

            @job
            def web(
                version: Annotated[str, Arg()],
                opts: LabOptions = None,
            ) -> str:
                \"\"\"Web app deployment.\"\"\"
                print(f"WEB_RAN version={version} target={opts.target} dry_run={opts.dry_run}")
                return f"web:{version}:{opts.target}"

            @job
            def batch(
                items: Annotated[tuple[str, ...], Arg()] = ("fallback",),
            ) -> tuple[str, ...]:
                \"\"\"Variadic Arg with non-empty default.\"\"\"
                print(f"BATCH_RAN items={items!r}")
                return items
            """
        ),
        encoding="utf-8",
    )
    return root


def _build_external_cli(
    project: Path,
    monkeypatch,
    *,
    register_builtins: bool = False,
) -> tuple[click.Group, list[str], FunctualizeApp]:
    monkeypatch.chdir(project)
    app = FunctualizeApp(
        name="extapp",
        job_sources=JobSources(directories=[str(project / "jobs")]),
    )
    seen_profiles: list[str] = []

    @click.group()
    @click.option("--profile", default="default", help="External profile.")
    def ext(profile: str) -> None:
        seen_profiles.append(profile)

    adapter = CliAdapter()
    adapter(app, cli_group=ext, register_builtins=register_builtins)
    return ext, seen_profiles, app


def test_external_click_group_callback_and_grammar_execution_cold_and_warm(
    tmp_path: Path, monkeypatch, clean_sys_modules: None
) -> None:
    project = _write_project(tmp_path / "proj")
    runner = CliRunner()

    for phase in ("cold", "warm"):
        ext, seen_profiles, app = _build_external_cli(
            project, monkeypatch, register_builtins=(phase == "warm")
        )
        # 1. Plan Requirement 1 witness: external option + callback + equal repeat collapse
        res = runner.invoke(
            ext,
            [
                "--profile",
                "p",
                "lab",
                "deploy",
                "--target",
                "prod",
                "app",
                "web",
                "--target",
                "prod",
                "v1",
            ],
        )
        assert res.exit_code == 0, (phase, res.output)
        assert seen_profiles == ["p"], (phase, seen_profiles)
        assert "WEB_RAN version=v1 target=prod dry_run=False" in res.output, (
            phase,
            res.output,
        )

        # 2. Unequal scalar repeat refuses (exit 2, Error:) while external callback still ran
        seen_profiles.clear()
        conflict = runner.invoke(
            ext,
            [
                "--profile",
                "p",
                "lab",
                "deploy",
                "--target",
                "prod",
                "app",
                "web",
                "--target",
                "staging",
                "v1",
            ],
        )
        assert conflict.exit_code == 2, (phase, conflict.exit_code, conflict.output)
        assert "Error:" in conflict.output, (phase, conflict.output)
        assert "WEB_RAN" not in conflict.output, (phase, conflict.output)
        assert seen_profiles == ["p"], (phase, seen_profiles)

        # 3. Group flag after job token is accepted
        after_job = runner.invoke(
            ext,
            ["lab", "deploy", "app", "web", "v2", "--target", "canary"],
        )
        assert after_job.exit_code == 0, (phase, after_job.output)
        assert "WEB_RAN version=v2 target=canary" in after_job.output

        # 4. Underscore group flag refused with canonical spelling hint
        underscore = runner.invoke(
            ext,
            ["lab", "deploy", "--dry_run", "app", "web", "v2"],
        )
        assert underscore.exit_code == 2, (
            phase,
            underscore.exit_code,
            underscore.output,
        )
        assert "Error:" in underscore.output
        assert "--dry-run" in underscore.output
        assert "WEB_RAN" not in underscore.output

        # 5. Duality node runs directly and renders help from grammar
        dual_run = runner.invoke(ext, ["lab", "deploy", "--dry-run"])
        assert dual_run.exit_code == 0, (phase, dual_run.output)
        assert "DEPLOY_RAN target=dev dry_run=True" in dual_run.output

        dual_help = runner.invoke(ext, ["lab", "deploy", "--help"])
        assert dual_help.exit_code == 0, (phase, dual_help.output)
        assert "Root deploy duality job." in dual_help.output
        assert "app" in dual_help.output

        # 6. PD-3 variadic Arg with declared default stays absent through reduce -> default applies
        batch_res = runner.invoke(ext, ["lab", "deploy", "app", "batch"])
        assert batch_res.exit_code == 0, (phase, batch_res.output)
        assert "BATCH_RAN items=('fallback',)" in batch_res.output

        # 7. Builtins remain Click commands when registered beside GrammarGroup
        if phase == "warm":
            builtin_help = runner.invoke(ext, ["builtin", "--help"])
            assert builtin_help.exit_code == 0, builtin_help.output
            assert "info" in builtin_help.output

        assert app.name == "extapp"


def test_public_cli_adapter_and_app_signatures_preserved() -> None:
    call_sig = inspect.signature(CliAdapter.__call__)
    assert list(call_sig.parameters) == [
        "self",
        "app",
        "cli_group",
        "fallbacks",
        "register_callback",
        "register_builtins",
    ]
    assert hasattr(CliAdapter, "cli_command")
