"""Completion data extraction, and what it must never get wrong (T44a).

The extraction is the boot-once half of the direnv completion model: read the
app's descriptors and trie, produce partition-correct word lists, hand them to a
static shell script. The tests that matter are not "does it list `run`" — they
are the two ways a completion surface has historically leaked:

* the **injection point** (`opts: DeployOptions`) must not appear as a flag; it
  is settable nowhere, and every prior surface that leaked did so by mistaking
  it for a field;
* a **group option** (`--env`, declared on `deploy`) must appear on the leaf
  job that inherits it, because that is where a user types it — and its enum
  values must come with it, or `--env <TAB>` offers nothing.

Both are asserted against a fixture whose shape (group + group options + a job
with its own flags and an inherited enum) is the minimal reproduction of the
partition.
"""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest

from functualize._app.state import AppState
from functualize._cli.completions.data import extract_completion_data
from functualize._discovery.filter_factory import discovery_hash_from_config
from functualize._primitives.cache_format import CACHE_VERSION
from functualize._types.effective_inputs import InputReach, OwnerKind
from functualize.app import FunctualizeApp
from functualize.app.config import DiscoveryConfig
from functualize.app.utils import (
    auto_discover,
    build_discovery_cache_provider,
    discovery_hash_for,
    read_group_options_from_cache,
    read_routing_names_from_cache,
    read_routing_rows_from_cache,
    resolve_cache_path,
)

_DEPLOY = textwrap.dedent("""
    from enum import Enum
    from typing import Annotated
    from pydantic import BaseModel
    from functualize.job import job, GroupOptions, Option

    class Env(str, Enum):
        dev = "dev"
        prod = "prod"

    class DeployOptions(GroupOptions, group="deploy"):
        env: Annotated[Env, Option("-e")] = Env.dev
        dry_run: bool = False

    class RunConfig(BaseModel):
        image: str = "nginx"
        replicas: int = 1

    @job(group="deploy")
    def run(config: RunConfig, opts: DeployOptions = None):
        print(config.image)
""")


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    jobs_dir = tmp_path / ".functualize" / "jobs"
    jobs_dir.mkdir(parents=True)
    (jobs_dir / "deploy.py").write_text(_DEPLOY)
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    dr = auto_discover(tmp_path)
    app = FunctualizeApp(name="functualize", job_sources=dr.job_sources)
    result = extract_completion_data(app)
    AppState.reset()
    return result


class TestCommandStructure:
    def test_top_level_lists_groups_and_builtin(self, data) -> None:
        assert "deploy" in data.command_tree[""]
        assert "builtin" in data.command_tree[""]

    def test_a_group_lists_its_jobs(self, data) -> None:
        assert data.command_tree["deploy"] == ["run"]

    def test_builtin_lists_its_subcommands(self, data) -> None:
        assert "cache" in data.command_tree["builtin"]
        assert data.command_tree["builtin cache"] == [
            "show",
            "clear",
            "rebuild",
            "check",
        ]


class TestThePartition:
    def test_a_job_offers_its_own_flags(self, data) -> None:
        flags = data.command_tree["deploy run"]
        assert "--image" in flags
        assert "--replicas" in flags

    def test_a_job_offers_the_group_flags_it_inherits(self, data) -> None:
        """`--env` is declared on `deploy`, and `deploy run` inherits it — this
        is where the user types it."""
        flags = data.command_tree["deploy run"]
        assert "--env" in flags
        assert "-e" in flags
        assert "--dry-run" in flags

    def test_the_injection_point_is_never_a_flag(self, data) -> None:
        """`opts` is the parameter that *receives* the resolved group options;
        it is settable nowhere and must appear on no surface. Every prior
        completion leak was exactly this mistake."""
        flags = data.command_tree["deploy run"]
        assert "--opts" not in flags
        assert not any("opt" in f for f in flags)

    def test_an_enum_group_flag_carries_its_choices(self, data) -> None:
        assert data.flag_choices["deploy run"]["--env"] == ["dev", "prod"]


class TestNewJobsNeedNoCacheFile:
    def test_extraction_reflects_the_live_app_not_a_cache(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A job added to the app is completable immediately — the data comes
        from the booted app's descriptors, not a written completion payload."""
        jobs_dir = tmp_path / ".functualize" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "solo.py").write_text("def solo():\n    print('hi')\n")
        monkeypatch.chdir(tmp_path)
        AppState.reset()
        dr = auto_discover(tmp_path)
        app = FunctualizeApp(name="functualize", job_sources=dr.job_sources)

        data = extract_completion_data(app)
        AppState.reset()

        assert "solo" in data.command_tree[""]


_GROUP_FILE = textwrap.dedent("""
    from enum import Enum
    from typing import Annotated
    from functualize.job import GroupOptions, Option

    class Env(str, Enum):
        dev = "dev"
        prod = "prod"

    class DeployOptions(GroupOptions, group="deploy"):
        env: Annotated[Env, Option("-e")] = Env.dev
        dry_run: bool = False
""")

_SHARED_GROUP_FILE = textwrap.dedent("""
    from typing import Annotated
    from functualize.job import GroupOptions, Option

    class SharedOptions(GroupOptions, group="shared"):
        region: Annotated[str, Option("-r")] = "us-east"
""")

_JOBS_FILE = textwrap.dedent("""
    from typing import Annotated
    from pydantic import BaseModel, Field
    from functualize.job import Log, Option, job
    from _group import DeployOptions
    from _shared import SharedOptions

    FACTORY_CALLS: list[str] = []

    def _default_image() -> str:
        FACTORY_CALLS.append("called")
        return "nginx"

    class RunConfig(BaseModel):
        image: str = Field(default_factory=_default_image)
        secret_debug: Annotated[str, Option("--secret-debug", hidden=True)] = ""

    @job(group="deploy")
    def run(
        config: RunConfig,
        no_cache: Log,
        cache: bool = True,
        opts: DeployOptions = None,
        shared: SharedOptions = None,
    ) -> str:
        return config.image

    @job(group="deploy")
    def plain(count: int = 1) -> int:
        return count

    @job(group="deploy")
    def clash(env: str = "local", opts: DeployOptions = None) -> str:
        return env
""")


def _write_cache_fixture(tmp_path: Path) -> tuple[Path, Path]:
    jobs_dir = tmp_path / ".functualize" / "jobs"
    jobs_dir.mkdir(parents=True)
    (jobs_dir / "_group.py").write_text(_GROUP_FILE, encoding="utf-8")
    (jobs_dir / "_shared.py").write_text(_SHARED_GROUP_FILE, encoding="utf-8")
    (jobs_dir / "deploy_jobs.py").write_text(_JOBS_FILE, encoding="utf-8")
    provider = build_discovery_cache_provider(
        cwd=tmp_path, discovery_config=DiscoveryConfig()
    )
    provider.list_jobs()
    return jobs_dir, resolve_cache_path(tmp_path)


class TestStaleGenerationRejection:
    """D12: all app/utils cache readers reject stale version, runtime, filter, or source."""

    @pytest.fixture(autouse=True)
    def _clean_modules(self, clean_sys_modules: None) -> None:
        pass

    def test_readers_reject_mutated_version_runtime_and_discovery_hash(
        self, tmp_path: Path
    ) -> None:
        from functualize.app.utils import read_command_projections_from_cache

        _jobs_dir, cache_path = _write_cache_fixture(tmp_path)
        valid_hash = discovery_hash_from_config(DiscoveryConfig())
        wrong_hash = discovery_hash_from_config(
            DiscoveryConfig(exclude_patterns=("nothing*.py",))
        )

        # Baseline valid reads succeed
        assert (
            read_routing_names_from_cache(cache_path, discovery_hash=valid_hash)
            is not None
        )
        assert (
            read_routing_rows_from_cache(cache_path, discovery_hash=valid_hash)
            is not None
        )
        assert (
            read_group_options_from_cache(cache_path, discovery_hash=valid_hash)
            is not None
        )
        assert (
            read_command_projections_from_cache(cache_path, discovery_hash=valid_hash)
            is not None
        )

        # Wrong discovery_hash rejected
        assert (
            read_routing_names_from_cache(cache_path, discovery_hash=wrong_hash) is None
        )
        assert (
            read_routing_rows_from_cache(cache_path, discovery_hash=wrong_hash) is None
        )
        assert (
            read_group_options_from_cache(cache_path, discovery_hash=wrong_hash) is None
        )
        assert (
            read_command_projections_from_cache(cache_path, discovery_hash=wrong_hash)
            is None
        )

        original = json.loads(cache_path.read_text(encoding="utf-8"))
        for field_name, stale_value in (
            ("version", CACHE_VERSION - 1),
            ("functualize_version", "0.0.0-stale"),
            ("python_version", "2.7.0"),
        ):
            mutated = dict(original)
            mutated[field_name] = stale_value
            cache_path.write_text(json.dumps(mutated), encoding="utf-8")
            assert (
                read_routing_names_from_cache(cache_path, discovery_hash=valid_hash)
                is None
            )
            assert (
                read_routing_rows_from_cache(cache_path, discovery_hash=valid_hash)
                is None
            )
            assert (
                read_group_options_from_cache(cache_path, discovery_hash=valid_hash)
                is None
            )
            assert (
                read_command_projections_from_cache(
                    cache_path, discovery_hash=valid_hash
                )
                is None
            )

    def test_readers_reject_modified_or_deleted_source_file(
        self, tmp_path: Path
    ) -> None:
        jobs_dir, cache_path = _write_cache_fixture(tmp_path)
        valid_hash = discovery_hash_from_config(DiscoveryConfig())

        # Modify source file content on disk without updating cache
        (jobs_dir / "deploy_jobs.py").write_text(
            _JOBS_FILE + "\n# modified on disk\n", encoding="utf-8"
        )
        assert (
            read_routing_names_from_cache(cache_path, discovery_hash=valid_hash) is None
        )
        assert (
            read_routing_rows_from_cache(cache_path, discovery_hash=valid_hash) is None
        )
        assert (
            read_group_options_from_cache(cache_path, discovery_hash=valid_hash) is None
        )

        # Restore original content → valid again, then delete _group.py → rejected
        (jobs_dir / "deploy_jobs.py").write_text(_JOBS_FILE, encoding="utf-8")
        from functualize.app.utils import read_command_projections_from_cache

        assert (
            read_command_projections_from_cache(cache_path, discovery_hash=valid_hash)
            is not None
        )
        (jobs_dir / "_group.py").unlink()
        assert (
            read_routing_rows_from_cache(cache_path, discovery_hash=valid_hash) is None
        )
        assert (
            read_group_options_from_cache(cache_path, discovery_hash=valid_hash) is None
        )
        assert (
            read_command_projections_from_cache(cache_path, discovery_hash=valid_hash)
            is None
        )

    def test_minimal_synthetic_cache_without_headers_remains_accepted(
        self, tmp_path: Path
    ) -> None:
        cache_path = tmp_path / "cache.json"
        cache_path.write_text(
            json.dumps(
                {
                    "version": CACHE_VERSION,
                    "entries": {"solo": {"name": "solo", "group": None}},
                }
            ),
            encoding="utf-8",
        )
        assert read_routing_rows_from_cache(cache_path) == [(None, "solo", "job")]


class TestAdmittedCommandProjection:
    """D09–D11: pure Click-free cold/warm command/owner/spelling projection."""

    @pytest.fixture(autouse=True)
    def _clean_modules(self, clean_sys_modules: None) -> None:
        pass

    def test_cold_and_warm_projection_parity_without_click_imports_or_eval(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize.app.utils import (
            project_command_metadata,
            read_command_projections_from_cache,
        )

        jobs_dir = tmp_path / ".functualize" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "_group.py").write_text(_GROUP_FILE, encoding="utf-8")
        (jobs_dir / "_shared.py").write_text(_SHARED_GROUP_FILE, encoding="utf-8")
        (jobs_dir / "deploy_jobs.py").write_text(_JOBS_FILE, encoding="utf-8")

        monkeypatch.setenv("DEPLOY_RUN__IMAGE", "env-image")
        monkeypatch.setenv("DEPLOY__ENV", "prod")
        monkeypatch.chdir(tmp_path)
        AppState.reset()
        try:
            dr = auto_discover(tmp_path)
            app = FunctualizeApp(name="functualize", job_sources=dr.job_sources)
            disc_hash = discovery_hash_for(app)
            cache_path = resolve_cache_path(tmp_path)
            specs = read_group_options_from_cache(cache_path, discovery_hash=disc_hash)
            assert specs is not None

            # Track factory calls on imported deploy_jobs module (none allowed!)
            deploy_mod = next(
                (m for name, m in sys.modules.items() if name.endswith("deploy_jobs")),
                None,
            )
            factory_calls = (
                getattr(deploy_mod, "FACTORY_CALLS", []) if deploy_mod else []
            )
            factory_calls.clear()

            with (
                patch(
                    "click.Option",
                    side_effect=AssertionError("Click Option must not be constructed"),
                ),
                patch(
                    "click.Argument",
                    side_effect=AssertionError(
                        "Click Argument must not be constructed"
                    ),
                ),
                patch(
                    "click.Command",
                    side_effect=AssertionError("Click Command must not be constructed"),
                ),
            ):
                cold = project_command_metadata(app.get_jobs(), specs)
                assert factory_calls == []

                # Warm read must neither import job modules nor build Click objects
                evicted = [
                    name
                    for name in list(sys.modules)
                    if any(
                        part in name for part in ("deploy_jobs", "_group", "_shared")
                    )
                ]
                for name in evicted:
                    sys.modules.pop(name, None)

                with patch("importlib.import_module") as mock_import:
                    warm = read_command_projections_from_cache(
                        cache_path, discovery_hash=disc_hash
                    )

                assert not mock_import.called
                assert not any(
                    any(part in name for part in ("deploy_jobs", "_group", "_shared"))
                    for name in sys.modules
                )
        finally:
            AppState.reset()

        assert warm == cold
        assert warm is not None

        run_cmd = warm["deploy.run"]
        assert run_cmd.admitted is True
        assert run_cmd.command_path == ("deploy", "run")
        by_key = {
            (opt.owner.kind, opt.owner.path, opt.key): opt for opt in run_cmd.options
        }

        # Own flags: default factory ignored, hidden omitted, injected no_cache absent & negative preserved
        img_opt = by_key[(OwnerKind.JOB, "deploy.run", "image")]
        assert img_opt.reach is InputReach.OWN
        assert img_opt.spellings == ("--image",)

        cache_opt = by_key[(OwnerKind.JOB, "deploy.run", "cache")]
        assert cache_opt.spellings == ("--cache", "--no-cache")
        assert all(opt.key != "no_cache" for opt in run_cmd.options)
        assert all("--secret-debug" not in opt.spellings for opt in run_cmd.options)

        # Path group options: consumed, earliest at ("deploy",), canonical spellings & enum choices
        env_opt = by_key[(OwnerKind.GROUP, "deploy", "env")]
        assert env_opt.reach is InputReach.PATH
        assert env_opt.earliest == ("deploy",)
        assert env_opt.spellings == ("--env", "-e")
        assert env_opt.choices == ("dev", "prod")

        dry_opt = by_key[(OwnerKind.GROUP, "deploy", "dry_run")]
        assert dry_opt.reach is InputReach.PATH
        assert dry_opt.spellings == ("--dry-run", "--no-dry-run")

        # Off-path injected group option: reach OFF_PATH, earliest at command path
        region_opt = by_key[(OwnerKind.GROUP, "shared", "region")]
        assert region_opt.reach is InputReach.OFF_PATH
        assert region_opt.earliest == ("deploy", "run")
        assert region_opt.spellings == ("--region", "-r")

        # No underscore aliases anywhere
        assert all(
            "_" not in spelling for opt in run_cmd.options for spelling in opt.spellings
        )
        assert run_cmd.flag_choices == {"--env": ("dev", "prod")}

        # Unconsumed path GroupOptions are not emitted on deploy.plain
        plain_cmd = warm["deploy.plain"]
        assert plain_cmd.admitted is True
        assert [opt.key for opt in plain_cmd.options] == ["count"]

        # Unadmitted conflict job emits no contested flags
        clash_cmd = warm["deploy.clash"]
        assert clash_cmd.admitted is False
        assert clash_cmd.options == ()
        assert clash_cmd.flag_choices == {}


def _spy_click_constructions(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    import click

    calls: list[str] = []
    for cls_name in ("Command", "Option", "Argument"):
        cls = getattr(click, cls_name)
        orig_init = cls.__init__

        def _wrap(orig, label):
            def _wrapped(self, *args, **kwargs):
                calls.append(label)
                orig(self, *args, **kwargs)

            return _wrapped

        monkeypatch.setattr(cls, "__init__", _wrap(orig_init, cls_name))
    return calls


class TestGrammarCompletionCandidates:
    """K5 witnesses: extract_completion_data and grammar_completion_candidates."""

    def test_extract_completion_data_cold_and_warm_zero_click(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        jobs_dir, _cache_path = _write_cache_fixture(tmp_path)
        monkeypatch.chdir(tmp_path)
        AppState.reset()
        try:
            clicks = _spy_click_constructions(monkeypatch)
            from functualize.app.config import JobSources

            app = FunctualizeApp(
                name="k5app", job_sources=JobSources(directories=[str(jobs_dir)])
            )
            cold = extract_completion_data(app)
            cold_clicks = list(clicks)
            clicks.clear()

            # Evict job modules and extract warm from cache with zero imports/Click.
            for mod_name in [
                n
                for n in list(sys.modules)
                if any(p in n for p in ("deploy_jobs", "_group", "_shared"))
            ]:
                sys.modules.pop(mod_name, None)

            AppState.reset()
            warm_app = FunctualizeApp(
                name="k5app", job_sources=JobSources(directories=[str(jobs_dir)])
            )
            with patch("importlib.import_module") as mock_import:
                warm = extract_completion_data(warm_app)

            assert cold_clicks == []
            assert clicks == []
            assert not mock_import.called
            assert warm == cold
            assert "--env" in warm.command_tree["deploy run"]
            assert "--region" in warm.command_tree["deploy run"]
            assert "--no-cache" in warm.command_tree["deploy run"]
            assert "--secret-debug" not in warm.command_tree["deploy run"]
            assert warm.command_tree.get("deploy clash", []) == []
        finally:
            AppState.reset()

    def test_scanner_candidates_honor_owner_placement_repeat_and_literal_tail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize._cli.completions.flag_filtering import (
            grammar_completion_candidates,
        )
        from functualize.app.utils import (
            build_effective_contract,
            build_group_trie,
            discovery_hash_for,
            read_group_options_from_cache,
            resolve_cache_path,
        )

        jobs_dir = tmp_path / ".functualize" / "jobs"
        jobs_dir.mkdir(parents=True)
        (jobs_dir / "_group.py").write_text(_GROUP_FILE, encoding="utf-8")
        (jobs_dir / "nested.py").write_text(
            textwrap.dedent("""
                from typing import Annotated
                from functualize.job import GroupOptions, Log, Option, job
                from _group import DeployOptions

                class WebOptions(GroupOptions, group="deploy.web"):
                    region: str = "us-east"

                @job(group="deploy.web")
                def ship(
                    tags: list[str] = [],  # noqa: B006
                    region: str = "job-default",
                    no_cache: Log = None,  # type: ignore[assignment]
                    cache: bool = True,
                    opts: DeployOptions = None,
                    tags_flag: Annotated[str, Option("-t")] = "v1",
                ) -> str:
                    return region

                @job(group="deploy.web")
                def deploy_clean(
                    tags: list[str] = [],  # noqa: B006
                    cache: bool = True,
                    no_cache: Log = None,  # type: ignore[assignment]
                    opts: DeployOptions = None,
                    web: WebOptions = None,
                ) -> str:
                    return "ok"
            """),
            encoding="utf-8",
        )
        monkeypatch.chdir(tmp_path)
        AppState.reset()
        try:
            clicks = _spy_click_constructions(monkeypatch)
            from functualize.app.config import JobSources

            app = FunctualizeApp(
                name="k5nested", job_sources=JobSources(directories=[str(jobs_dir)])
            )
            jobs = app.get_jobs()
            specs = (
                read_group_options_from_cache(
                    resolve_cache_path(tmp_path),
                    discovery_hash=discovery_hash_for(app),
                )
                or {}
            )
            trie = build_group_trie(
                [(j.group, j.name, "job") for j in jobs],
                [],
                group_options=specs,
            )
            by_name = {j.name: j for j in jobs}

            def _contracts_for(name: str):
                return build_effective_contract(by_name[name], specs)

            # Mid-path at `deploy`: offers `--env` & child `web`, NOT leaf `--tags` or `web`'s `--region`
            at_deploy = grammar_completion_candidates(trie, _contracts_for, ["deploy"])
            assert "--env" in at_deploy
            assert "web" in at_deploy
            assert "--tags" not in at_deploy
            assert "--region" not in at_deploy

            # At `deploy web deploy-clean`: offers own `--cache`/`--no-cache`/`--tags` and inherited `--env`/`--region`
            at_leaf = grammar_completion_candidates(
                trie, _contracts_for, ["deploy", "web", "deploy-clean"]
            )
            assert "--cache" in at_leaf
            assert "--no-cache" in at_leaf
            assert "--tags" in at_leaf
            assert "--env" in at_leaf
            assert "--region" in at_leaf

            # Repeatable `--tags` stays visible after use; scalar `--cache` (via `--no-cache`) hides!
            after_use = grammar_completion_candidates(
                trie,
                _contracts_for,
                ["deploy", "web", "deploy-clean", "--no-cache", "--tags", "a"],
            )
            assert "--tags" in after_use
            assert "--cache" not in after_use
            assert "--no-cache" not in after_use
            assert "--env" in after_use

            # Pending enum value offers choices
            env_choices = grammar_completion_candidates(
                trie,
                _contracts_for,
                ["deploy", "web", "deploy-clean", "--env"],
            )
            assert env_choices == ["dev", "prod"]

            # Literal tail stops flag suggestions
            after_dash_dash = grammar_completion_candidates(
                trie,
                _contracts_for,
                ["deploy", "web", "deploy-clean", "--"],
            )
            assert after_dash_dash == []

            # Owner filter: a sibling scalar whose flag is typed at an unrelated owner's command path
            # must be filtered by `(owner, key)` identity rather than key/spelling string collision.
            used_web_region = grammar_completion_candidates(
                trie,
                _contracts_for,
                ["deploy", "--env", "prod", "web", "deploy-clean"],
            )
            assert "--env" not in used_web_region
            assert "--region" in used_web_region

            # Disabling owner placement (`consumed` / `earliest`) leaks unconsumed or deeper-path options.
            from dataclasses import replace

            base_ec = _contracts_for("deploy.web.deploy-clean")
            sample_item = next(it for it in base_ec.inputs if it.key == "region")
            deeper_item = replace(
                sample_item, earliest=("deploy", "web", "deploy-clean", "extra")
            )
            unconsumed_item = replace(sample_item, consumed=False)
            filtered_ec = replace(
                base_ec,
                inputs=(
                    *[it for it in base_ec.inputs if it.key != "region"],
                    deeper_item,
                    unconsumed_item,
                ),
            )
            with_filtered = grammar_completion_candidates(
                trie,
                lambda _n: filtered_ec,
                ["deploy", "web", "deploy-clean"],
            )
            assert "--region" not in with_filtered
            assert clicks == []
        finally:
            AppState.reset()
