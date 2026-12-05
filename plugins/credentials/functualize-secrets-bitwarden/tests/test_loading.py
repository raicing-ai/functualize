"""How core loads this plugin, and how it behaves beside everything else
(plugin test standard L1, L2, L3, L5, N1).

- L1: core's own entry-point loader registers both providers.
- L2: installed but unconfigured, the plugin does nothing — no ``bw`` spawned,
  no connection opened, the SDK never imported.
- L3: beside every first-party plugin (the ``[all]`` set and the AWS sources),
  with the entry points loaded forward and reversed, the journey is unchanged.
- L5: an entry point that fails to load is named, the other provider still
  works, and sync reports the declaration it cannot serve.
- N1: ``func --help`` never imports the SDK.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from functualize_secrets_bitwarden import (
    PasswordManagerProvider,
    SecretsManagerProvider,
)

from functualize._config import registry as registry_module
from functualize._config.registry import ProviderRegistry
from functualize.app.utils import ExitCode
from tests._harness.backends import install_bw_shim
from tests._harness.fake_bws import FakeBws, Secret
from tests._harness.project import JourneyProject, digest
from tests.conftest import SESSION_KEY

_VALUE = "LOADING-value-5d1e-never-rendered"  # gitleaks:allow
_FIRST_PARTY_REMOTE = {"aws-sm", "aws-ssm", "bws", "bwpm"}
_BWS_TOKEN = "0.loading-machine-account.access-token-never-rendered"  # gitleaks:allow
_BWS_ORG = "11111111-2222-3333-4444-555555555555"

#: The child-process shim that boots `func` as if this plugin were not
#: installed, or as if one of its entry points could not be imported (AC-10,
#: AC-13). See the module for the two modes.
REGISTRY_SHIM = Path(__file__).resolve().parent / "_harness" / "registry_shim"

#: A job that declares nothing: AC-10's job run in a project with no
#: ``bws://``/``bwpm://`` declaration.
_PLAIN_JOB = """\
from functualize.job.decorators import job


@job
def plain() -> str:
    print("plain job ran")
    return "plain"
"""


def _bwpm_project(tmp_path: Path) -> JourneyProject:
    item = {
        "id": str(uuid.uuid4()),
        "name": "loading",
        "type": 1,
        "login": {"password": _VALUE, "uris": []},
    }
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{item['id']}/password"
    )
    shim = install_bw_shim(project.fakes / "bw", items=[item], session=SESSION_KEY)
    return project.use(shim.env()).with_env_key()


def test_cores_loader_registers_both_providers() -> None:
    registry = ProviderRegistry()
    registry.discover_entry_points()
    providers = registry.list_remote_providers()

    assert isinstance(providers["bws"], SecretsManagerProvider)
    assert isinstance(providers["bwpm"], PasswordManagerProvider)


def _bws_project(tmp_path: Path) -> JourneyProject:
    secret_id = str(uuid.uuid4())
    project = JourneyProject.create(tmp_path / "journey", source=f"bws://{secret_id}")
    bws = FakeBws(project.fakes / "bws").add_account(
        _BWS_TOKEN, _BWS_ORG, [Secret(secret_id, "LOADING_KEY", _VALUE)]
    )
    return (
        project.use(bws.env())
        .use({"BWS_ACCESS_TOKEN": _BWS_TOKEN, "BWS_ORGANIZATION_ID": _BWS_ORG})
        .with_env_key()
    )


def test_installed_but_unconfigured_is_inert(tmp_path: Path) -> None:
    """AC-10: with no ``bws://``/``bwpm://`` declaration the plugin changes
    nothing a user can see — ``func --help``, a job run and ``vault sync``
    produce the same stdout with the plugin installed and without it, no ``bw``
    is spawned, and the SDK is never imported."""
    project = JourneyProject.create(tmp_path / "journey", source="unused://nothing")
    (project.project / "config.base.toml").write_text("")
    (project.project / "jobs" / "deploy.py").unlink()
    (project.project / "jobs" / "plain.py").write_text(_PLAIN_JOB)
    shim = install_bw_shim(project.fakes / "bw")
    project.use(shim.env()).with_env_key()

    surfaces = {
        "help": ("--help",),
        "job": ("plain",),
        "sync": ("builtin", "vault", "sync"),
    }
    unplugged = {"REGISTRY_SHIM_MODE": "absent"}
    installed = {
        name: project.func(*argv, extra_env={"PYTHONPROFILEIMPORTTIME": "1"})
        for name, argv in surfaces.items()
    }
    absent = {
        name: project.func(*argv, python_path=(REGISTRY_SHIM,), extra_env=unplugged)
        for name, argv in surfaces.items()
    }

    for name, run in installed.items():
        assert run.returncode == 0, f"{name}: {run.stderr[-800:]}"
        assert run.stdout == absent[name].stdout, (
            f"{name}: the plugin changed what an unconfigured project prints"
        )
        assert "bitwarden_sdk" not in run.stderr, (
            f"{name}: the SDK was imported by a run that declares nothing"
        )
    assert "plain job ran" in installed["job"].stdout
    assert "Nothing to sync" in installed["sync"].stdout
    assert shim.invocations == [], "an unconfigured project spawned `bw`"


@pytest.mark.parametrize("order", ["forward", "reversed"])
def test_beside_every_first_party_plugin_in_either_order(
    order: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workspace environment holds the whole ``[all]`` set and the AWS
    sources. Registration order must not change what is registered or what a
    journey reads."""
    real = registry_module.entry_points

    def ordered(*args: Any, **kwargs: Any) -> Any:
        found = list(real(*args, **kwargs))
        return found[::-1] if order == "reversed" else found

    monkeypatch.setattr(registry_module, "entry_points", ordered)
    registry = ProviderRegistry()
    registry.discover_entry_points()
    assert set(registry.list_remote_providers()) >= _FIRST_PARTY_REMOTE

    project = _bwpm_project(tmp_path)
    with project.in_process(monkeypatch):
        assert project.app_sync().ok
        run = project.app_run()
    assert run.received() == digest(_VALUE), run.stderr[-800:]


@pytest.mark.parametrize("broken", ["bwpm", "bws"])
def test_a_provider_that_fails_to_load_is_named_and_the_rest_still_work(
    broken: str, tmp_path: Path
) -> None:
    """AC-13: one entry point that cannot be imported, in a real boot.

    ``func`` names it in the log, an unrelated command still runs, the *other*
    provider still syncs, and the declaration the broken provider alone can
    serve is reported ``MISSING … no plugin registers <id>`` with exit code
    ``REFUSED`` — not a traceback, and not a silent drop.
    """
    other = "bws" if broken == "bwpm" else "bwpm"
    projects = {
        "bwpm": _bwpm_project(tmp_path / "bwpm"),
        "bws": _bws_project(tmp_path / "bws"),
    }
    broken_env = {"REGISTRY_SHIM_MODE": f"broken:{broken}"}

    affected = projects[broken].func(
        "builtin", "vault", "sync", python_path=(REGISTRY_SHIM,), extra_env=broken_env
    )
    unrelated = projects[broken].func(
        "builtin", "vault", "status", python_path=(REGISTRY_SHIM,), extra_env=broken_env
    )
    survivor = projects[other].func(
        "builtin", "vault", "sync", python_path=(REGISTRY_SHIM,), extra_env=broken_env
    )

    assert affected.returncode == ExitCode.REFUSED, affected.stdout + affected.stderr
    assert f"no plugin registers {broken}" in affected.stderr, affected.stderr[-800:]
    assert f"Failed to load remote provider entry point '{broken}'" in affected.stderr
    assert "Traceback" not in affected.stdout + affected.stderr

    assert unrelated.returncode == 0, unrelated.stderr[-800:]
    listed = next(
        line for line in unrelated.stdout.splitlines() if line.startswith("Providers:")
    )
    registered = [name.strip() for name in listed.split(":", 1)[1].split(",")]
    assert other in registered, unrelated.stdout
    assert broken not in registered, unrelated.stdout

    assert survivor.returncode == 0, survivor.stderr[-800:]
    assert "1 synced" in survivor.stdout


#: N1's stated budget for what this plugin adds to a cold boot. Measured at
#: about 8 ms on a workstation, stdlib it is first to import included; the
#: SDK is not imported. The margin is for slow CI runners, not for growth: a
#: module-level SDK import fails the test outright.
BOOT_BUDGET_MS = 50


def test_the_plugin_adds_less_than_its_budget_to_a_cold_boot() -> None:
    """What importing the plugin costs once core is already loaded, the way
    core's loader imports it, measured by ``-X importtime``."""
    import subprocess
    import sys

    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-X",
            "importtime",
            "-c",
            "import functualize._config.registry; import functualize_secrets_bitwarden",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    lines = [line for line in result.stderr.splitlines() if line.count("|") == 2]
    assert not any("bitwarden_sdk" in line for line in lines), "the SDK was imported"
    # The package's cumulative time: its own modules and every module it was
    # first to import, stdlib included.
    (cumulative_us,) = (
        int(line.split("|")[1])
        for line in lines
        if line.split("|")[2].strip() == "functualize_secrets_bitwarden"
    )
    assert cumulative_us < BOOT_BUDGET_MS * 1000, f"{cumulative_us / 1000:.1f} ms"
