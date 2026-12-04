"""Keep the workflow guide's runtime-store example executable."""

import re
import tomllib
from pathlib import Path

from functualize_substrate_sqlite import SQLiteSubstratePlugin

from functualize.app import FunctualizeApp, JobSources, PluginSources


def test_workflow_guide_selects_sqlite_from_its_named_file(tmp_path, monkeypatch):
    guide = (
        Path(__file__).resolve().parents[2] / "docs/guides/workflows.md"
    ).read_text()
    match = re.search(
        r"```toml\n(?P<snippet># [^\n]+\n\[runtime_store\]\n.*?\n)```",
        guide,
        re.DOTALL,
    )
    assert match, "workflow guide must contain the runtime-store TOML example"
    snippet = match.group("snippet")
    filename = snippet.splitlines()[0].removeprefix("# ")
    assert Path(filename).name == filename
    assert tomllib.loads(snippet)["runtime_store"]["url"] == "sqlite:"

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RUNTIME_STORE_URL", raising=False)
    (tmp_path / ".functualize").mkdir()
    (tmp_path / filename).write_text(snippet + "\n")
    app = FunctualizeApp(
        "documented-store",
        job_sources=JobSources(directories=[]),
        plugin_sources=PluginSources(
            entry_point_group="", explicit_plugins=[SQLiteSubstratePlugin()]
        ),
    )
    assert app.workflow_runtime_store().profile.name == "sqlite"
