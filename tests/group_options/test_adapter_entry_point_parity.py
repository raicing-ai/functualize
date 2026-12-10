"""The surface `tests/group_options/` could not see: an app's own entry point.

Every other probe in this package drives `functualize._cli.main` — the `func`
command. A standalone app does not go through it. `CliAdapter` builds a real
nested ``click.Group`` tree and click owns the parse, so mid-path flags never
reach ``walk_group_path`` at all:

    func deploy --env prod web run v1.2   →  env = prod
    glab deploy --env prod web run v1.2   →  Error: No such option '--env'

Nothing caught it because "CLI parity" was six probes over one CLI. The
adapter is a *second* CLI, and `examples/standalone/group_options_lab/`
ships a `glab` script whose README says the two are interchangeable.

The probes here run the adapter directly rather than the console script, so
they need no install step — the tree under test is the one
``register_discovered_jobs`` builds either way.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

_GROUP_MODULE = """\
from typing import Annotated

from functualize.job import GroupOptions, Option
from functualize.types import Secret


class DeployOptions(GroupOptions, group="deploy"):
    env: Annotated[str, Option("-e")] = "staging"
    dry_run: Annotated[bool, Option("--dry-run")] = False
    token: Secret[str] = Secret("default-token")


class WebOptions(GroupOptions, group="deploy.web"):
    region: str = "us-east-1"
"""

_WEB_JOB = '''\
from typing import Annotated
from pydantic import BaseModel

from functualize.job import Arg, job
from functualize.types import Secret

from _group import DeployOptions, WebOptions

JOB_GROUP = "deploy.web"

class RunConfig(BaseModel):
    job_token: Secret[str] = Secret("default-job-token")


@job
def run(
    image: Annotated[str, Arg()],
    replicas: int = 1,
    opts: DeployOptions = None,
    web: WebOptions = None,
    config: RunConfig = None,
):
    """Deploy the web tier."""
    print(f"image={image} replicas={replicas} env={opts.env} region={web.region} token={opts.token.get_secret_value()} job_token={config.job_token.get_secret_value()}")
    return image
'''

_CONFIG = """\
[deploy]
env = "from-file"
token = "file-token"

[deploy.web]
region = "region-from-file"
"""


@pytest.fixture(autouse=True)
def _isolate_job_modules(clean_sys_modules: None) -> None:
    """Boot this probe's project with no resident ``_group``/``web`` namesake.

    ``web.py`` imports ``_group`` as a plain top-level module, and Python
    resolves that through ``sys.modules`` *first* — so a ``_group`` left
    resident by another probe's tmp project wins over the sibling this fixture
    just wrote. The variants are not interchangeable:
    ``tests/integration/test_surface_feature_matrix.py::TestGroupOptions``
    declares only ``DeployOptions``, and against it this file's
    ``from _group import DeployOptions, WebOptions`` raises
    ``ImportError: cannot import name 'WebOptions'``, which discovery swallows
    into ``web.py not loaded`` — five probes then fail with the group's flags
    missing, and which variant is resident is a function of how xdist split the
    suite. That is why this file is green alone and red in the wider run.

    ``clean_sys_modules`` alone does not cover it: it snapshots at setup, so a
    namesake already resident is *in* the snapshot and comes back at teardown.
    Evicting before the project boots is what defends against prior pollution;
    the snapshot is what stops this module's ``_group``/``web`` from becoming
    the next probe's stale entry.
    """
    for name in ("_group", "web"):
        sys.modules.pop(name, None)


@pytest.fixture()
def app_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """An app built the way a standalone project builds one, plus a runner."""
    from functualize.app import FunctualizeApp, JobSources
    from functualize.app.adapters import CliAdapter

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "_group.py").write_text(_GROUP_MODULE, encoding="utf-8")
    (jobs / "web.py").write_text(_WEB_JOB, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "vault-parity"\nversion = "0.1.0"\ndependencies = []\n',
        encoding="utf-8",
    )
    (tmp_path / ".functualize.toml").write_text(
        'jobs_directories = ["jobs"]\n', encoding="utf-8"
    )
    (tmp_path / "config.base.toml").write_text(_CONFIG, encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    app = FunctualizeApp(
        name="glab", job_sources=JobSources(directories=[str(jobs)], lazy=True)
    )
    adapter = CliAdapter()
    adapter(app)

    def run(args: list[str]):
        return CliRunner().invoke(adapter._cli_group, args, catch_exceptions=False)

    run.app = app
    return run


class TestMidPathFlagsReachAnAppsOwnEntryPoint:
    def test_dotted_group_token_is_refused_but_spaced_flags_still_run(
        self, app_cli
    ) -> None:
        dotted = app_cli(["deploy.web", "run", "v1.2"])
        assert dotted.exit_code != 0
        assert "navigate groups with spaces" in dotted.output
        spaced = app_cli(["deploy", "--env", "prod", "web", "run", "v1.2"])
        assert spaced.exit_code == 0, spaced.output
        assert "env=prod" in spaced.output

    def test_the_outer_groups_flag_is_accepted_mid_path(self, app_cli) -> None:
        result = app_cli(["deploy", "--env", "prod", "web", "run", "v1.2"])
        assert result.exit_code == 0, result.output
        assert "env=prod" in result.output

    def test_both_levels_in_one_invocation(self, app_cli) -> None:
        result = app_cli(
            ["deploy", "--env", "prod", "web", "--region", "eu-west-1", "run", "v1.2"]
        )
        assert result.exit_code == 0, result.output
        assert "env=prod" in result.output
        assert "region=eu-west-1" in result.output

    def test_a_bool_presence_flag_does_not_eat_the_next_segment(self, app_cli) -> None:
        """`--dry-run web` must not bind `web` as the flag's value."""
        result = app_cli(["deploy", "--dry-run", "web", "run", "v1"])
        assert result.exit_code == 0, result.output
        assert "image=v1" in result.output


class TestTheGroupsDefaultDoesNotOutrankItsConfigFile:
    """The trap in giving a group real click params.

    ``group_option_values`` is handed to the engine as the **CLI layer**, which
    outranks the group's config file. click fills every unsupplied option with
    its declared default, so depositing the whole kwargs dict would silently
    replace `[deploy] env = "from-file"` with `"staging"` — a regression with
    no error and no obviously guilty line. Only values click reports as coming
    from the command line are deposited.
    """

    def test_an_unsupplied_flag_leaves_the_file_winning(self, app_cli) -> None:
        result = app_cli(["deploy", "web", "run", "v1.2"])
        assert result.exit_code == 0, result.output
        assert "env=from-file" in result.output
        assert "region=region-from-file" in result.output

    def test_a_supplied_flag_still_beats_the_file(self, app_cli) -> None:
        result = app_cli(["deploy", "--env", "cli-wins", "web", "run", "v1.2"])
        assert result.exit_code == 0, result.output
        assert "env=cli-wins" in result.output

    def test_vault_and_explicit_flag_precedence_on_the_standalone_adapter(
        self, app_cli, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize._config.vault_keys import generate_key
        from functualize.app.vault import VaultIdentity, vault_put

        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", generate_key())
        monkeypatch.setenv("DEPLOY__TOKEN", "environment-token")
        vault_put(
            app_cli.app,
            VaultIdentity("group", "deploy", "token"),
            "vault-token",
        )
        app_cli.app.refresh()

        from_vault = app_cli(["deploy", "web", "run", "v1"])
        explicit = app_cli(["deploy", "--token", "flag-token", "web", "run", "v1"])
        assert from_vault.exit_code == explicit.exit_code == 0
        assert "token=vault-token" in from_vault.output
        assert "token=flag-token" in explicit.output

    @pytest.mark.slow
    def test_nested_job_uses_its_exact_vault_key_on_both_entry_surfaces(
        self, app_cli, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize._config.vault_keys import generate_key
        from functualize.app.vault import VaultIdentity, vault_put

        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", generate_key())
        vault_put(
            app_cli.app,
            VaultIdentity("job", "deploy.web.run", "job_token"),
            "nested-job-token",
        )
        vault_put(
            app_cli.app,
            VaultIdentity("group", "deploy", "token"),
            "nested-group-token",
        )
        app_cli.app.refresh()

        adapter = app_cli(["deploy", "web", "run", "v1"])
        assert adapter.exit_code == 0, adapter.output
        assert "token=nested-group-token job_token=nested-job-token" in adapter.output

        project_root = Path(__file__).parent.parent.parent
        binary = subprocess.run(
            [
                "uv",
                "run",
                "--project",
                str(project_root),
                "func",
                "deploy",
                "web",
                "run",
                "v1",
            ],
            cwd=Path.cwd(),
            env=dict(os.environ),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert binary.returncode == 0, binary.stderr
        assert "token=nested-group-token job_token=nested-job-token" in binary.stdout


class TestARefusalIsStillARefusal:
    def test_a_deeper_groups_flag_is_refused_at_the_shallower_one(
        self, app_cli
    ) -> None:
        """`--region` belongs to `deploy.web`; `deploy` must not accept it."""
        result = app_cli(["deploy", "--region", "eu-west-1", "web", "run", "v1.2"])
        assert result.exit_code != 0
        assert "No such option" in result.output

    def test_an_undeclared_flag_is_refused(self, app_cli) -> None:
        result = app_cli(["deploy", "--nonsense", "x", "web", "run", "v1.2"])
        assert result.exit_code != 0
        assert "No such option" in result.output

    def test_group_flag_after_job_and_repeat_conflict_embedded(self, app_cli) -> None:
        accepted = app_cli(["deploy", "web", "run", "v1.2", "--env", "prod"])
        assert accepted.exit_code == 0, accepted.output
        assert "env=prod" in accepted.output

        conflict = app_cli(
            ["deploy", "--env", "prod", "web", "run", "--env", "staging", "v1.2"]
        )
        assert conflict.exit_code == 2, conflict.output
        assert "Error:" in conflict.output
        assert "image=" not in conflict.output

        underscore = app_cli(["deploy", "--dry_run", "web", "run", "v1.2"])
        assert underscore.exit_code == 2, underscore.output
        assert "Error:" in underscore.output
        assert "--dry-run" in underscore.output
        assert "image=" not in underscore.output
