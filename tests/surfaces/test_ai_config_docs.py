"""Boot projects from the AI documentation's actual TOML and env examples.

Production paths: boot_standard -> boot_domain_registry -> merged framework
settings for provider selection; boot_standard -> ResolutionChain ->
configuration.resolve_model("ai", AIConfig) for the plugin's behavior.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("functualize_ai_pydantic")
pytest.importorskip("functualize_tasks_local")

REPO = Path(__file__).resolve().parents[2]
GUIDE = Path("docs/guides/ai.md")
DOMAINS = Path("docs/guides/domain-sdks.md")
README = Path("plugins/domains/functualize-ai-pydantic/README.md")

pytestmark = pytest.mark.installed_plugins

PROBE = """
import json
from functualize.app import FunctualizeApp, JobSources
from functualize_ai import AIConfig, resolve_ai_provider

app = FunctualizeApp("ai-doc-probe", job_sources=JobSources(directories=["jobs"]))
ai = app.domain_registry.get("ai")
tasks = app.domain_registry.get("tasks")
config = app.configuration.resolve_model("ai", AIConfig)
try:
    resolve_ai_provider(app)
    resolve = "ok"
except Exception as exc:
    resolve = f"{type(exc).__name__}: {exc}"
print("AI_DOC_PROBE=" + json.dumps({
    "ai_active": ai.active_provider_name if ai else None,
    "ai_configured": ai.configured_provider_name if ai else None,
    "tasks_active": tasks.active_provider_name if tasks else None,
    "tasks_configured": tasks.configured_provider_name if tasks else None,
    "config": config.model_dump(),
    "resolve": resolve,
}))
"""


def _fence(doc: Path, marker: str, language: str) -> str:
    source = (REPO / doc).read_text(encoding="utf-8")
    pattern = rf"<!-- ai-config:{marker} -->\s*```{language}\n(.*?)\n```"
    matches = re.findall(pattern, source, flags=re.DOTALL)
    assert len(matches) == 1, (doc, marker, matches)
    return matches[0]


def _toml(doc: Path, marker: str) -> tuple[str, dict[str, Any], str]:
    snippet = _fence(doc, marker, "toml")
    filename = re.search(r"^# (\S+\.toml)$", snippet, flags=re.MULTILINE)
    assert filename, (doc, marker)
    return filename.group(1), tomllib.loads(snippet), snippet


def _boot(
    tmp_path: Path,
    *,
    files: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
    root: bool = True,
    user_data: tuple[Path, str] | None = None,
) -> dict[str, Any]:
    project = tmp_path / "project"
    project.mkdir()
    (project / "jobs").mkdir()
    (project / "jobs" / "work.py").write_text("def ping(): return 'pong'\n")
    (project / ".functualize").mkdir()
    settings = "root = true\n" if root else ""
    if files and ".functualize.toml" in files:
        settings += files[".functualize.toml"]
    (project / ".functualize.toml").write_text(settings, encoding="utf-8")
    if files and "pyproject.toml" in files:
        # The probe's pyproject.toml stands in for a real project file, so it
        # carries the same root boundary marker the synthesized
        # .functualize.toml gets — without it the probe would inherit settings
        # from outside the fixture. The documented lines are preserved verbatim
        # below the marker.
        first, _, rest = files["pyproject.toml"].partition("\n")
        (project / "pyproject.toml").write_text(
            f"{first}\n[tool.functualize]\nroot = true\n{rest}", encoding="utf-8"
        )
    if files and "config.base.toml" in files:
        (project / "config.base.toml").write_text(
            files["config.base.toml"], encoding="utf-8"
        )

    home = tmp_path / "home"
    home.mkdir()
    if user_data is not None:
        path, text = user_data
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    clean_env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        **(env or {}),
    }
    env_binary = shutil.which("env")
    assert env_binary
    result = subprocess.run(
        [
            env_binary,
            "-i",
            *(f"{key}={value}" for key, value in clean_env.items()),
            sys.executable,
            "-c",
            PROBE,
        ],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    lines = [
        line for line in result.stdout.splitlines() if line.startswith("AI_DOC_PROBE=")
    ]
    assert len(lines) == 1, (result.stdout, result.stderr)
    return json.loads(lines[0].removeprefix("AI_DOC_PROBE="))


@pytest.mark.parametrize(
    ("doc", "marker"),
    [(GUIDE, "provider"), (DOMAINS, "providers"), (README, "provider")],
)
def test_documented_provider_selection_boots(
    tmp_path: Path, doc: Path, marker: str
) -> None:
    filename, parsed, snippet = _toml(doc, marker)
    assert parsed["ai"]["provider"] == "pydantic"
    observed = _boot(tmp_path, files={filename: snippet})
    assert (observed["ai_active"], observed["ai_configured"]) == (
        "pydantic",
        "pydantic",
    )
    if "tasks" in parsed:
        assert parsed["tasks"]["provider"] == "local"
        assert (observed["tasks_active"], observed["tasks_configured"]) == (
            "local",
            "local",
        )


@pytest.mark.parametrize(("doc", "marker"), [(GUIDE, "settings"), (README, "settings")])
def test_documented_ai_settings_resolve(tmp_path: Path, doc: Path, marker: str) -> None:
    filename, parsed, snippet = _toml(doc, marker)
    observed = _boot(tmp_path, files={filename: snippet})
    for key, expected in parsed["ai"].items():
        assert observed["config"][key] == expected, (doc, key, observed)


@pytest.mark.parametrize(
    ("doc", "marker"),
    [
        (GUIDE, "pyproject"),
        (DOMAINS, "providers-pyproject"),
        (README, "provider-pyproject"),
    ],
)
def test_documented_pyproject_provider_selection_boots(
    tmp_path: Path, doc: Path, marker: str
) -> None:
    filename, parsed, snippet = _toml(doc, marker)
    ai = parsed["tool"]["functualize"]["ai"]
    assert ai["provider"] == "pydantic"
    observed = _boot(tmp_path, files={filename: snippet})
    assert (observed["ai_active"], observed["ai_configured"]) == (
        "pydantic",
        "pydantic",
    )
    if "tasks" in parsed["tool"]["functualize"]:
        assert parsed["tool"]["functualize"]["tasks"]["provider"] == "local"
        assert (observed["tasks_active"], observed["tasks_configured"]) == (
            "local",
            "local",
        )


def test_documented_pyproject_shadows_dot_functualize_in_same_directory(
    tmp_path: Path,
) -> None:
    _, pyproject, snippet = _toml(GUIDE, "pyproject")
    assert pyproject["tool"]["functualize"]["ai"]["provider"] == "pydantic"
    observed = _boot(
        tmp_path,
        files={
            "pyproject.toml": snippet,
            ".functualize.toml": '[ai]\nprovider = "nosuch"\n',
        },
    )
    # The pyproject table wins in one directory: the .functualize.toml
    # provider is never read.
    assert (observed["ai_active"], observed["ai_configured"]) == (
        "pydantic",
        "pydantic",
    )


def test_documented_pyproject_absent_provider_leaves_dot_functualize_unread(
    tmp_path: Path,
) -> None:
    filename, pyproject, snippet = _toml(GUIDE, "pyproject")
    assert pyproject["tool"]["functualize"]["ai"]["provider"] == "pydantic"
    # Drop the documented [tool.functualize.ai] table: [tool.functualize] stays
    # present but declares no provider.
    trimmed = snippet.split("[tool.functualize.ai]")[0]
    observed = _boot(
        tmp_path,
        files={
            filename: trimmed,
            ".functualize.toml": '[ai]\nprovider = "nosuch"\n',
        },
    )
    # The absent key is not filled from the shadowed file: the decoy provider
    # is unread, not merely outranked.
    assert observed["ai_configured"] is None
    assert observed["ai_active"] == "pydantic"


def test_documented_pyproject_root_boundary_excludes_ancestor_settings(
    tmp_path: Path,
) -> None:
    (tmp_path / ".functualize.toml").write_text(
        '[tasks]\nprovider = "nosuch"\n', encoding="utf-8"
    )
    filename, _, snippet = _toml(GUIDE, "pyproject")
    observed = _boot(tmp_path, files={filename: snippet})
    # The probe's pyproject table carries the boundary marker _boot injects,
    # so ancestor settings stop at the project instead of leaking into it.
    assert observed["tasks_configured"] is None
    assert observed["tasks_active"] == "local"


def test_documented_user_data_is_the_trailing_walk_layer(tmp_path: Path) -> None:
    filename, parsed, snippet = _toml(GUIDE, "user-data")
    assert parsed["ai"]["provider"] == "pydantic"
    # The fence's own path decides where the probe writes, so a wrong path in
    # the prose fails here instead of passing against a hard-coded location.
    prefix = "$XDG_DATA_HOME/functualize/"
    assert filename.startswith(prefix), filename
    rel = filename.removeprefix(prefix)
    files = {".functualize.toml": 'jobs_directories = ["jobs"]\n'}
    # Without root = true the walk reaches the trailing user data layer. The
    # configured name is what proves the layer was read — the active provider
    # is the installed one either way.
    unrooted = tmp_path / "noroot"
    unrooted.mkdir()
    user_data = (unrooted / "home" / "data" / "functualize" / rel, snippet)
    observed = _boot(unrooted, files=files, root=False, user_data=user_data)
    assert observed["ai_configured"] == "pydantic"
    # Boundary: root = true in the project file excludes the trailing layer
    # outright, so nothing is configured and the installed provider is active.
    rooted = tmp_path / "root"
    rooted.mkdir()
    boundary = _boot(
        rooted,
        files=files,
        user_data=(rooted / "home" / "data" / "functualize" / rel, snippet),
    )
    assert boundary["ai_configured"] is None
    assert boundary["ai_active"] == "pydantic"


def test_user_data_directory_is_searched_for_the_same_three_declarations(
    tmp_path: Path,
) -> None:
    # The trailing directory is searched for the same three candidates as any
    # project directory: with only pyproject.toml present — no .functualize.toml
    # in that directory at all — the walk still reads it. The declared name is
    # what proves the layer was read.
    unrooted = tmp_path / "noroot"
    unrooted.mkdir()
    observed = _boot(
        unrooted,
        files={".functualize.toml": 'jobs_directories = ["jobs"]\n'},
        root=False,
        user_data=(
            unrooted / "home" / "data" / "functualize" / "pyproject.toml",
            '[tool.functualize.ai]\nprovider = "pydantic"\n',
        ),
    )
    assert observed["ai_configured"] == "pydantic"
    assert observed["ai_active"] == "pydantic"


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("model", "gpt-4o"),
        ("max_tokens", 2048),
        ("budget_usd", 5.0),
        ("timeout_seconds", 120),
    ],
)
def test_documented_ai_environment_spelling_resolves(
    tmp_path: Path, key: str, expected: object
) -> None:
    fence = _fence(GUIDE, "environment", "bash")
    export_lines = len(re.findall(r"^export ", fence, re.M))
    exports = dict(re.findall(r"^export (AI_[A-Z_]+)=(\S+)$", fence, re.M))
    # Every export line must be its own parsed spelling: a second non-AI_*
    # line or a duplicate key would otherwise slip past the dict unnoticed.
    assert export_lines == len(exports), fence
    spelling = f"AI_{key.upper()}"
    assert spelling in exports
    observed = _boot(tmp_path, env={spelling: exports[spelling]})
    assert observed["config"][key] == expected


def test_prefixed_ai_environment_spellings_do_not_resolve(tmp_path: Path) -> None:
    observed = _boot(
        tmp_path,
        env={
            "FUNCTUALIZE_AI_MODEL": "wrong-model",
            "FUNCTUALIZE_AI_PROVIDER": "nosuch",
            "TASKS_PROVIDER": "nosuch",
        },
    )
    # Neither boot-time selection nor the SDK path sees the prefixed spelling:
    # the AIConfig provider stays at its default and resolves.
    assert observed["config"]["model"] != "wrong-model"
    assert observed["config"]["provider"] == "pydantic"
    assert observed["resolve"] == "ok"
    assert observed["ai_configured"] is None
    assert observed["ai_active"] == "pydantic"
    assert observed["tasks_configured"] is None
    assert observed["tasks_active"] == "local"


def test_documented_provider_environment_reaches_the_ai_sdk_only(
    tmp_path: Path,
) -> None:
    fence = _fence(GUIDE, "provider-environment", "bash")
    assert len(re.findall(r"^export ", fence, re.M)) == 1, fence
    exports = dict(re.findall(r"^export (AI_[A-Z_]+)=(\S+)$", fence, re.M))
    assert len(exports) == 1, exports
    spelling, value = next(iter(exports.items()))
    # A decoy in the application configuration file makes the documented
    # spelling carry the weight: only an environment rung that the application
    # configuration chain actually reads can outrank it. Boot-time selection,
    # which reads the framework settings file only, stays untouched either way.
    decoy = {"config.base.toml": '[ai]\nprovider = "nosuch"\n'}
    with_env = tmp_path / "with-env"
    with_env.mkdir()
    observed = _boot(with_env, files=decoy, env={spelling: value})
    assert observed["config"]["provider"] == value
    assert observed["resolve"] == "ok"
    assert observed["ai_configured"] is None
    assert observed["ai_active"] == "pydantic"
    # Control: identical files without the documented export — the decoy wins
    # and the resolver errors, so the assertions above came from the variable.
    without_env = tmp_path / "without-env"
    without_env.mkdir()
    control = _boot(without_env, files=decoy)
    assert control["config"]["provider"] == "nosuch"
    assert control["resolve"].startswith("AINotAvailableError")


def test_documented_provider_environment_names_an_uninstalled_provider_errors(
    tmp_path: Path,
) -> None:
    # Not a fence value: pins the measured divergence directly — the SDK path
    # sees AI_PROVIDER, and an uninstalled name errors in resolve_ai_provider.
    observed = _boot(tmp_path, env={"AI_PROVIDER": "nosuch"})
    assert observed["config"]["provider"] == "nosuch"
    assert observed["ai_configured"] is None
    assert observed["resolve"].startswith("AINotAvailableError")
    assert "nosuch" in observed["resolve"]


def test_provider_in_chain_is_ignored_by_selection(tmp_path: Path) -> None:
    observed = _boot(
        tmp_path, files={"config.base.toml": '[ai]\nprovider = "nosuch"\n'}
    )
    assert observed["ai_active"] == "pydantic"
    assert observed["ai_configured"] is None
    assert observed["config"]["provider"] == "nosuch"


def test_provider_in_framework_settings_controls_selection(tmp_path: Path) -> None:
    observed = _boot(
        tmp_path, files={".functualize.toml": '[ai]\nprovider = "nosuch"\n'}
    )
    assert observed["ai_active"] is None
    assert observed["ai_configured"] == "nosuch"
