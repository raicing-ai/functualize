"""The journey example, run as its README says, through ``func``."""

from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path
from typing import Any

from tests._harness.project import JourneyProject
from tests.conftest import SESSION_KEY

HERE = Path(__file__).resolve().parent


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def _this_example(root: Path) -> JourneyProject:
    """The harness's isolated project, holding exactly this directory's files."""
    project = JourneyProject.create(root, source="unused://replaced-below")
    shutil.rmtree(project.project / "jobs")
    shutil.copytree(HERE / "jobs", project.project / "jobs")
    for name in ("pyproject.toml", "config.base.toml"):
        shutil.copy(HERE / name, project.project / name)
    return project


def test_sync_then_run_then_run_with_bitwarden_out_of_reach(
    bwpm_backend: Any, tmp_path: Path
) -> None:
    value = f"JOURNEY-EXAMPLE-{uuid.uuid4().hex}-never-rendered"
    bwpm_backend.add_item(
        {
            "name": "deploy-token",
            "type": 1,
            "login": {"username": "deployer", "password": value, "uris": []},
        }
    )
    project = _this_example(tmp_path / "journey")
    project.use(bwpm_backend.env()).with_env_key()

    synced = project.func("builtin", "vault", "sync")
    first = project.func("deploy")
    unreachable = project.func("deploy", blocked=True)

    assert synced.returncode == 0, synced.stdout + synced.stderr
    expected = f"deploy: token received, fingerprint {_fingerprint(value)}"
    assert expected in first.stdout, first.stdout + first.stderr[-800:]
    assert expected in unreachable.stdout, unreachable.stderr[-800:]
    assert project.provider_touches() == [], "the second run reached Bitwarden"
    assert project.leaks({"value": value}, synced, first, unreachable) == []


def test_the_readme_describes_these_files(bw_shim: Any, tmp_path: Path) -> None:
    """The prose names these files and these commands — and the commands work
    on the files, so the README cannot drift into instructions nobody runs."""
    readme = (HERE / "README.md").read_text()
    config = (HERE / "config.base.toml").read_text()

    assert 'source = "bwpm://deploy-token/password"' in config
    assert "bwpm://deploy-token/password" in readme
    for command in ("func builtin vault sync", "func deploy"):
        assert command in readme

    value = f"README-{uuid.uuid4().hex}-never-rendered"
    shim = bw_shim(items=[], session=SESSION_KEY)
    shim.add_item(
        {
            "name": "deploy-token",
            "type": 1,
            "login": {"username": "deployer", "password": value, "uris": []},
        }
    )
    project = _this_example(tmp_path / "readme")
    project.use(shim.env()).with_env_key()

    synced = project.func("builtin", "vault", "sync")
    ran = project.func("deploy")

    assert synced.returncode == 0, synced.stdout + synced.stderr[-800:]
    assert "1 synced" in synced.stdout, synced.stdout
    assert f"fingerprint {_fingerprint(value)}" in ran.stdout, (
        ran.stdout + ran.stderr[-800:]
    )
