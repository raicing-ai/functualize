"""Contract witnesses for K4: TUI typing is a partial scan, not Click (5.4)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import click
import pytest

from functualize._cli.tui.bar import BarReadiness
from functualize._cli.tui.cli_arg_parser import (
    parse_job_args,
    tokenize_bar_text,
)
from functualize.app.config import JobSources
from functualize.app.core import FunctualizeApp


def _item_main(item: Any) -> str:
    main = getattr(item, "main", item)
    plain = getattr(main, "plain", str(main))
    return str(plain).split()[0] if str(plain).strip() else ""


def _spy_click(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    for cls_name in ("Command", "Option", "Argument"):
        cls = getattr(click, cls_name)
        orig_init = cls.__init__

        def _wrap(orig: Any, label: str) -> Any:
            def _wrapped(self: Any, *args: Any, **kwargs: Any) -> None:
                calls.append(label)
                orig(self, *args, **kwargs)

            return _wrapped

        monkeypatch.setattr(cls, "__init__", _wrap(orig_init, cls_name))
    return calls


_PROJECT_SRC = """\
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from functualize.job import Arg, GroupOptions, Option, PromptIfMissing, job
from functualize.types import Secret


def _exploding_default() -> str:
    raise AssertionError("default factory must never run while typing")


class DeployOptions(GroupOptions, group="deploy"):
    env: str = "staging"
    dry_run: bool = False
    token: Secret[str] = Field(default_factory=_exploding_default)  # type: ignore[assignment]


@job(group="deploy")
def ship(
    target: Annotated[str, Arg()],
    verbose: Annotated[bool, Option("-v")] = False,
    quiet: Annotated[bool, Option("-q")] = False,
    count: int = 1,
    label: str = "default",
    force_run: bool = False,
    tags: list[str] = [],  # noqa: B006
    rest: Annotated[tuple[str, ...], Arg()] = ("kept-default",),
    secret_tok: Annotated[str, PromptIfMissing()] = "",
    opts: DeployOptions = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    return {
        "target": target,
        "verbose": verbose,
        "quiet": quiet,
        "count": count,
        "label": label,
        "force_run": force_run,
        "tags": list(tags),
        "rest": rest,
    }
"""


def _boot_contract_tui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, warm: bool = False
) -> tuple[Any, FunctualizeApp]:
    from functualize._cli.tui.app import FunctualizeInlineTUI

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)

    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(exist_ok=True)
    job_file = jobs_dir / "deploy_mod.py"
    job_file.write_text(_PROJECT_SRC, encoding="utf-8")

    # Warm cache before fresh app creation when verifying cold vs warm zero-import.
    if warm:
        warm_app = FunctualizeApp(
            name="k4tui",
            job_sources=JobSources(directories=[str(jobs_dir)]),
        )
        warm_app.get_jobs()
        for mod_name in [m for m in list(sys.modules) if "deploy_mod" in m]:
            sys.modules.pop(mod_name, None)

    app = FunctualizeApp(
        name="k4tui",
        job_sources=JobSources(directories=[str(jobs_dir)]),
    )
    app.get_jobs()
    tui = FunctualizeInlineTUI(app)
    tui._get_command_names()
    return tui, app


class TestZeroClickDuringTuiGrammar:
    """K4 invariant: bar readiness, autocomplete, and parse_job_args build 0 Click objects."""

    @pytest.mark.parametrize(
        "line",
        [
            "deploy --env prod ship --cou",
            "deploy ship --count ",
            "deploy ship -v z -- -q",
            "deploy ship z --env prod --tags a --tags b",
        ],
    )
    async def test_typing_builds_no_click_objects(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
    ) -> None:
        from functualize._cli.completions.provenance import (
            CompletionProvenanceClassifier,
        )
        from functualize._cli.tui.smart_bar_autocomplete import SmartBarAutoComplete

        tui, app = _boot_contract_tui(tmp_path, monkeypatch)
        clicks = _spy_click(monkeypatch)

        autocomplete = SmartBarAutoComplete(app, CompletionProvenanceClassifier(app))
        tokens = tokenize_bar_text(line)
        resolution = tui.resolve_command(tokens)
        desc = app.get_job("deploy.ship")
        assert desc is not None
        fields = desc.parameters
        parse_job_args(resolution.args, fields, raw=True)
        tui._smart_bar.evaluate(
            tokens,
            tui._get_command_names(),
            tui._get_required_fields,
            get_fields=tui._get_job_fields,
            resolution=resolution,
        )
        autocomplete._command_mode_candidates(line, len(line))

        assert clicks == [], (
            f"Unexpected Click object construction for {line!r}: {clicks}"
        )

    def test_strict_parse_job_args_builds_no_click_objects(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _tui, app = _boot_contract_tui(tmp_path, monkeypatch)
        desc = app.get_job("deploy.ship")
        assert desc is not None
        clicks = _spy_click(monkeypatch)

        parsed = parse_job_args(
            ["z", "-vq", "--count", "4", "--tags", "a", "--tags", "b"],
            desc.parameters,
            raw=False,
        )
        assert parsed["target"] == "z"
        assert parsed["count"] == 4
        assert parsed["tags"] == ["a", "b"]
        assert clicks == []


class TestPartialTypingSafety:
    """Partial inputs never execute, prompt, or read config/env/vault sources."""

    @pytest.mark.parametrize(
        "line,expected_readiness",
        [
            ("deploy ship --cou", BarReadiness.GREY),
            ("deploy ship --count ", BarReadiness.PENDING),
            ("deploy ship z --count ", BarReadiness.READY),
            ("deploy ship -v z -- -q", BarReadiness.READY),
        ],
    )
    async def test_partial_inputs_never_execute_prompt_or_read_sources(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        line: str,
        expected_readiness: BarReadiness,
    ) -> None:
        tui, app = _boot_contract_tui(tmp_path, monkeypatch)
        executed: list[str] = []
        monkeypatch.setattr(app, "execute", lambda *a, **k: executed.append("exec"))

        monkeypatch.setattr(
            os,
            "getenv",
            lambda key, default=None, _orig=os.getenv: (
                (_ for _ in ()).throw(
                    AssertionError(f"job env {key} must not be read while typing")
                )
                if any(p in key for p in ("DEPLOY_", "SECRET", "TOKEN"))
                else _orig(key, default)
            ),
        )

        async with tui.run_test(size=(120, 40)) as pilot:
            tui._smart_bar.value = line
            await pilot.pause()
            readiness = tui._smart_bar.readiness

        assert readiness is expected_readiness
        assert executed == []


class TestA13TuiGrammarRows:
    """A13 shared-grammar rows through TUI resolution, readiness, and strict parse."""

    def test_clustered_short_attached_negative_and_repeatable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _tui, app = _boot_contract_tui(tmp_path, monkeypatch)
        desc = app.get_job("deploy.ship")
        assert desc is not None
        fields = desc.parameters

        parsed = parse_job_args(
            [
                "-vq",
                "--label=foo",
                "--count",
                "-5",
                "z",
                "--tags",
                "a",
                "--tags",
                "b",
            ],
            fields,
            raw=False,
        )
        assert parsed["verbose"] is True
        assert parsed["quiet"] is True
        assert parsed["label"] == "foo"
        assert parsed["count"] == -5
        assert parsed["target"] == "z"
        assert parsed["tags"] == ["a", "b"]
        assert "rest" not in parsed  # PD-3 variadic default remains absent

    def test_mixed_order_and_equal_scalar_repeat(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _tui, app = _boot_contract_tui(tmp_path, monkeypatch)
        desc = app.get_job("deploy.ship")
        assert desc is not None
        fields = desc.parameters

        parsed = parse_job_args(
            ["z", "--count", "2", "--count", "02"],
            fields,
            raw=False,
        )
        assert parsed["target"] == "z"
        assert parsed["count"] == 2

    def test_unequal_scalar_repeat_refused_in_strict_and_bar(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tui, app = _boot_contract_tui(tmp_path, monkeypatch)
        desc = app.get_job("deploy.ship")
        assert desc is not None

        with pytest.raises(click.UsageError, match="count"):
            parse_job_args(["z", "--count", "2", "--count", "3"], desc.parameters)

        tokens = tokenize_bar_text("deploy ship z --count 2 --count 3")
        resolution = tui.resolve_command(tokens)
        readiness = tui._smart_bar.evaluate(
            tokens,
            tui._get_command_names(),
            tui._get_required_fields,
            get_fields=tui._get_job_fields,
            resolution=resolution,
        )
        assert readiness is BarReadiness.GREY

    @pytest.mark.parametrize(
        "line",
        [
            "deploy --env prod ship z",
            "deploy ship z --env prod",
        ],
    )
    def test_group_flag_before_and_after_job_token_accepted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
    ) -> None:
        tui, _app = _boot_contract_tui(tmp_path, monkeypatch)
        tokens = tokenize_bar_text(line)
        resolution = tui.resolve_command(tokens)
        assert resolution.job_name == "deploy.ship"
        assert resolution.group_values == {"env": "prod"}
        assert resolution.bad_flag is None
        assert resolution.args == ["z"]
        readiness = tui._smart_bar.evaluate(
            tokens,
            tui._get_command_names(),
            tui._get_required_fields,
            get_fields=tui._get_job_fields,
            resolution=resolution,
        )
        assert readiness is BarReadiness.READY

    @pytest.mark.parametrize(
        "line",
        [
            "deploy --dry_run ship z",
            "deploy ship z --dry_run",
        ],
    )
    def test_underscore_group_flag_refused_with_canonical_hint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
    ) -> None:
        tui, _app = _boot_contract_tui(tmp_path, monkeypatch)
        tokens = tokenize_bar_text(line)
        resolution = tui.resolve_command(tokens)
        assert resolution.bad_flag == "--dry_run"
        assert resolution.bad_flag_hint is not None
        assert "--dry-run" in resolution.bad_flag_hint

    def test_bool_attached_value_refusal_mentions_negative_spelling(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tui, app = _boot_contract_tui(tmp_path, monkeypatch)
        desc = app.get_job("deploy.ship")
        assert desc is not None

        with pytest.raises(click.UsageError, match="--no-force-run"):
            parse_job_args(["z", "--force-run=false"], desc.parameters)

        tokens = tokenize_bar_text("deploy ship z --force-run=false")
        resolution = tui.resolve_command(tokens)
        readiness = tui._smart_bar.evaluate(
            tokens,
            tui._get_command_names(),
            tui._get_required_fields,
            get_fields=tui._get_job_fields,
            resolution=resolution,
        )
        assert readiness is BarReadiness.GREY
        assert "--no-force-run" in str(tui._smart_bar.placeholder)


class TestWarmMetadataOnlyProjection:
    """D09-D12: warm candidates & group hints never import job modules or build Click."""

    def test_warm_candidates_avoid_module_import_and_click(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize._cli.completions.provenance import (
            CompletionProvenanceClassifier,
        )
        from functualize._cli.tui.smart_bar_autocomplete import SmartBarAutoComplete

        tui, app = _boot_contract_tui(tmp_path, monkeypatch, warm=True)
        clicks = _spy_click(monkeypatch)
        autocomplete = SmartBarAutoComplete(app, CompletionProvenanceClassifier(app))

        group_flags = [
            _item_main(it)
            for it in autocomplete._command_mode_candidates(
                "deploy --", len("deploy --")
            )
        ]
        job_flags = [
            _item_main(it)
            for it in autocomplete._command_mode_candidates(
                "deploy ship --", len("deploy ship --")
            )
        ]

        assert "--env" in group_flags
        assert "--dry-run" in group_flags
        assert any("--count" in flag for flag in job_flags)
        assert clicks == []
        assert not any("deploy_mod" in m for m in sys.modules)
