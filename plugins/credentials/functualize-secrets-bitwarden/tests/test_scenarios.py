"""The ``ci`` scenario manifest, run as published (plugin test standard S1, S2).

``scenarios/bitwarden.toml`` holds the commands the README and the examples
print. This runs them through the repository's own scenario runner, from a
copy of the package's tracked files (what a clean clone holds), with ``HOME``
and every ``XDG_*`` root isolated and the project venv first on ``PATH``.

They run against the real ``bw`` CLI and a throwaway Vaultwarden account only.
Published commands such as ``bw lock`` or ``bw get password`` mean nothing
against the fake, so without a Vaultwarden this skips (and fails under
``FUNCTUALIZE_REQUIRE_EMULATOR=1``, as the CI row sets).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from tests._harness.project import VAULT_KEY

PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parents[2]
RUNNER = REPO / ".agents" / "skills" / "doc-verify" / "scripts" / "run-scenario"
MANIFEST = PACKAGE / "scenarios" / "bitwarden.toml"

#: Fixed and not a secret: the manifest asserts its fingerprint, 0a675f884107.
SCENARIO_VALUE = "scenario-deploy-token-not-a-secret"  # gitleaks:allow


def _clean_copy(dest: Path) -> Path:
    """The package as a clone holds it: tracked and not-ignored files only."""
    listed = subprocess.run(  # noqa: S603
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "."],  # noqa: S607
        cwd=PACKAGE,
        capture_output=True,
        check=True,
    ).stdout.decode()
    for name in filter(None, listed.split("\0")):
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PACKAGE / name, target)
    return dest


def _isolated_env(root: Path, backend_env: dict[str, str]) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("FUNCTUALIZE_", "XDG_", "BWS_", "BW_", "PYTHON_KEYRING"))
    }
    venv_bin = str(Path(sys.executable).parent)
    env.update(
        HOME=str(root / "home"),
        XDG_DATA_HOME=str(root / "data"),
        XDG_CACHE_HOME=str(root / "cache"),
        XDG_CONFIG_HOME=str(root / "config"),
        XDG_STATE_HOME=str(root / "state"),
        PATH=os.pathsep.join((venv_bin, env.get("PATH", ""))),
        PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring",
        FUNCTUALIZE_VAULT_KEY=VAULT_KEY,
        **backend_env,
    )
    return env


def test_the_manifest_names_its_tier_and_every_manual_owner() -> None:
    data = tomllib.loads(MANIFEST.read_text())
    assert data["scenario"]["tier"] == "ci"
    for entry in data["manual"]:
        assert entry["tier"] in {"ci", "manual", "credential-live"}, entry
        assert entry["reason"].strip(), entry
    live = tomllib.loads((MANIFEST.parent / "bitwarden-live.toml").read_text())
    assert live["scenario"]["tier"] == "credential-live"


def test_the_ci_scenarios_pass_from_a_clean_copy(
    vaultwarden: Any, tmp_path: Path
) -> None:
    if not RUNNER.is_file():
        pytest.skip("the scenario runner ships with the repository, not the sdist")
    vaultwarden.unlock()
    item_id = vaultwarden.add_item(
        {
            "name": "deploy-token",
            "type": 1,
            "login": {"username": "deployer", "password": SCENARIO_VALUE, "uris": []},
        }
    )
    copy = _clean_copy(tmp_path / "clone" / PACKAGE.name)
    try:
        result = subprocess.run(  # noqa: S603
            [
                sys.executable,
                str(RUNNER),
                "scenarios/bitwarden.toml",
                "--engine",
                "shell",
                "--report",
                "final",
            ],
            cwd=copy,
            env=_isolated_env(tmp_path, vaultwarden.env()),
            capture_output=True,
            text=True,
            timeout=500,
            check=False,
        )
    finally:
        # A step ran `bw lock`; the fixture does not know, so say so.
        vaultwarden.locked = True
        vaultwarden.unlock()
        vaultwarden.delete_item(item_id)

    report = result.stdout + result.stderr
    assert result.returncode == 0, report[-3000:]
    steps = len(tomllib.loads(MANIFEST.read_text())["steps"])
    assert report.count("✅ [shell]") == steps, report[-3000:]
