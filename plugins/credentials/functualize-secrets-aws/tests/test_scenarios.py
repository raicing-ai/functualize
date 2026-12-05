"""Every published command is run in CI or owned by a named tier (S1, S2).

`scenarios.toml` holds the runnable commands as doc-verify steps and the rest as
`[[manual]]` entries with an owning tier. This module runs the steps through the
repository's own scenario runner, from a fresh copy of the package with an
isolated home, and checks that no command in the README, an example README or a
docs page about this plugin is missing from both tables.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from ._emulator import credentials_env

PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parents[2]
RUNNER = REPO / ".agents" / "skills" / "doc-verify" / "scripts" / "run-scenario"
MANIFEST = tomllib.loads((PACKAGE / "scenarios.toml").read_text())
TIERS = {"ci", "ci-job", "release-pass", "workstation-manual", "credential-live"}

_BASH = re.compile(r"^```bash\n(.*?)^```", re.M | re.S)


def _published_commands() -> list[tuple[str, str]]:
    sources = [PACKAGE / "README.md", *sorted(PACKAGE.glob("examples/*/README.md"))]
    docs = [p for p in (REPO / "docs").rglob("*.md") if "secrets-aws" in p.read_text()]
    found = []
    for path in [*sources, *docs]:
        for block in _BASH.findall(path.read_text()):
            joined = re.sub(r"\\\n\s*", " ", block)
            for line in joined.splitlines():
                command = line.split(" #", 1)[0].strip()
                if not command or command.startswith("#"):
                    continue
                if path in docs and "secrets-aws" not in command:
                    continue  # a docs page's other commands belong to core's scenarios
                found.append((path.relative_to(REPO).as_posix(), command))
    return found


def _owned(command: str) -> bool:
    known = [s["command"] for s in MANIFEST["steps"]] + [
        m["command"] for m in MANIFEST["manual"]
    ]
    return any(k in command or command in k for k in known)


@pytest.mark.parametrize(("where", "command"), _published_commands())
def test_every_published_command_has_an_owner(where: str, command: str) -> None:
    assert _owned(command), (
        f"{where}: {command!r} is in neither [[steps]] nor [[manual]]"
    )


def test_every_manual_entry_names_a_known_tier() -> None:
    for entry in MANIFEST["manual"]:
        assert entry["tier"] in TIERS, entry
        assert entry["why"].strip(), entry


@pytest.mark.integration
def test_the_ci_scenarios_pass_from_a_clean_copy(
    tmp_path: Path, emulator_url: str
) -> None:
    package = tmp_path / "package"
    shutil.copytree(
        PACKAGE,
        package,
        ignore=shutil.ignore_patterns("__pycache__", "tests", "src", ".pytest_cache"),
    )
    home = tmp_path / "home"
    home.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("AWS_", "FUNCTUALIZE_", "XDG_", "DBUS_SESSION_BUS_ADDRESS")
        )
    }
    env.update(
        credentials_env(emulator_url),
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local" / "share"),
        XDG_CACHE_HOME=str(home / ".cache"),
        XDG_STATE_HOME=str(home / ".local" / "state"),
        AWS_CONFIG_FILE=str(home / ".aws" / "config"),
        AWS_SHARED_CREDENTIALS_FILE=str(home / ".aws" / "credentials"),
        PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring",
        PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
    )

    done = subprocess.run(
        (
            sys.executable,
            str(RUNNER),
            "scenarios.toml",
            "--engine",
            "shell",
            "--report",
            "final",
        ),
        cwd=package,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )

    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
