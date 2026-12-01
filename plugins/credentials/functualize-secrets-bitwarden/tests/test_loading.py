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

import logging
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from functualize_secrets_bitwarden import (
    PasswordManagerProvider,
    SecretsManagerProvider,
)

from functualize._config import registry as registry_module
from functualize._config.registry import ProviderRegistry
from tests._harness.backends import install_bw_shim
from tests._harness.project import JourneyProject, digest
from tests.conftest import SESSION_KEY

if TYPE_CHECKING:
    from pathlib import Path

_VALUE = "LOADING-value-5d1e-never-rendered"  # gitleaks:allow
_FIRST_PARTY_REMOTE = {"aws-sm", "aws-ssm", "bws", "bwpm"}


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


def test_installed_but_unconfigured_does_nothing(tmp_path: Path) -> None:
    project = _bwpm_project(tmp_path)
    (project.project / "config.base.toml").write_text("")  # nothing declared
    project.use({"PYTHONPROFILEIMPORTTIME": "1"})

    synced = project.func("builtin", "vault", "sync", blocked=True)
    help_text = project.func("--help", blocked=True)

    assert synced.returncode == 0, synced.stderr[-800:]
    assert "Nothing to sync" in synced.stdout
    assert project.provider_touches() == []
    for run in (synced, help_text):
        assert "bitwarden_sdk" not in run.stderr, (
            "the SDK was imported by a run that needs none"
        )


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


def test_a_provider_that_fails_to_load_is_named_and_the_rest_still_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = registry_module.entry_points

    class Broken:
        name = "bwpm"
        group = "functualize.remote_providers"

        def load(self) -> Any:
            raise ImportError("simulated: the bwpm provider cannot be imported")

    def with_broken_bwpm(*args: Any, **kwargs: Any) -> Any:
        found = [ep for ep in real(*args, **kwargs) if ep.name != "bwpm"]
        if kwargs.get("group") == "functualize.remote_providers":
            found.append(Broken())
        return found

    monkeypatch.setattr(registry_module, "entry_points", with_broken_bwpm)
    project = _bwpm_project(tmp_path)

    with caplog.at_level(logging.WARNING), project.in_process(monkeypatch):
        report = project.app_sync()

    assert any("'bwpm'" in r.getMessage() for r in caplog.records), caplog.text
    assert not report.ok
    assert [u.providers for u in report.unresolved] == [("bwpm",)]
    registry = ProviderRegistry()
    registry.discover_entry_points()
    assert "bws" in registry.list_remote_providers()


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
