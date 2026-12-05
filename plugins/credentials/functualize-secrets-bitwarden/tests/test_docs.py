"""What the documentation says, checked against the code (standard D1–D4, S1, P7).

- D1: the README follows the Tier-1 template in ``plugins/PUBLISHING.md``.
- D2: every Python block in the README and the examples parses, and imports
  only names that exist.
- D3: what ``docs/**`` says about this plugin matches the code.
- D4: ``examples/README.md`` names every example and how to see it work.
- S1: every fenced shell command the README and the examples publish is in the
  scenario manifest, either run there or listed with its owner.
- P7: every public name has a caller under ``examples/``.
- The README's remedy table covers every refusal the plugin can raise, word for
  word with the refusal guide's.
"""

from __future__ import annotations

import ast
import importlib
import re
import sys
import tomllib
from importlib.metadata import entry_points
from pathlib import Path

import functualize_secrets_bitwarden as plugin
import pytest

PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parents[2]
README = PACKAGE / "README.md"
EXAMPLES = PACKAGE / "examples"
GUIDE_DIR = EXAMPLES / "refusal_guide"
MANIFEST = PACKAGE / "scenarios" / "bitwarden.toml"

_FENCE = re.compile(r"^```(\w*)[^\n]*\n(.*?)^```", re.S | re.M)


def _blocks(path: Path, *languages: str) -> list[str]:
    return [
        body for lang, body in _FENCE.findall(path.read_text()) if lang in languages
    ]


def _published_docs() -> list[Path]:
    return [README, *sorted(EXAMPLES.rglob("README.md"))]


def _guide() -> object:
    sys.path.insert(0, str(GUIDE_DIR))
    try:
        return importlib.import_module("refusal_guide")
    finally:
        sys.path.remove(str(GUIDE_DIR))


def _schemes() -> set[str]:
    found = entry_points(group="functualize.remote_providers")
    return {ep.name for ep in found if ep.value.startswith(plugin.__name__ + ":")}


# --- D1 -------------------------------------------------------------------------


def test_the_readme_follows_the_tier_one_template() -> None:
    text = README.read_text()
    headings = set(re.findall(r"^#{2,3} (.+)$", text, re.M))
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text())

    assert len(text.splitlines()) >= 30
    assert re.search(r"^> \*\*Status: ", text, re.M), "no status banner"
    assert {
        "Installation",
        "Quick Start",
        "Features",
        "API Reference",
        "Development",
    } <= headings
    features = text.split("## Features", 1)[1].split("\n## ", 1)[0]
    assert len(re.findall(r"^- ", features, re.M)) >= 3
    assert f"pip install {pyproject['project']['name']}" in text


def test_the_banner_claims_no_more_than_the_tier_it_has() -> None:
    """Published is claimed in the final commit only, with its evidence."""
    banner = next(
        line
        for line in README.read_text().splitlines()
        if line.startswith("> **Status: ")
    )
    publishing = (REPO / "plugins" / "PUBLISHING.md").read_text()
    row = next(
        line
        for line in publishing.splitlines()
        if line.startswith("| functualize-secrets-bitwarden | ")
    )
    if "Published" in banner:
        assert "| 1 — " in row, row
    else:
        assert "Tier 1 candidate" in banner


def test_the_api_reference_names_every_public_name() -> None:
    reference = README.read_text().split("## API Reference", 1)[1].split("\n## ", 1)[0]
    missing = [name for name in plugin.__all__ if f"`{name}" not in reference]
    assert missing == []


# --- D2 -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "doc", _published_docs(), ids=lambda p: str(p.relative_to(PACKAGE))
)
def test_every_python_block_parses_and_imports_what_exists(doc: Path) -> None:
    local = {p.stem for p in doc.parent.glob("*.py")}
    for block in _blocks(doc, "python"):
        tree = ast.parse(block)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module in local:
                    module = _guide() if node.module == "refusal_guide" else None
                    assert module is not None, node.module
                else:
                    module = importlib.import_module(node.module)
                for alias in node.names:
                    assert hasattr(module, alias.name), f"{node.module}.{alias.name}"
                if node.module == plugin.__name__:
                    assert {a.name for a in node.names} <= set(plugin.__all__)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    importlib.import_module(alias.name)


# --- D3 -------------------------------------------------------------------------


def test_the_configuration_guide_names_the_schemes_the_plugin_registers() -> None:
    guide = (REPO / "docs" / "guides" / "configuration.md").read_text()
    line = next(
        line
        for line in guide.splitlines()
        if line.startswith("pip install functualize-secrets-bitwarden")
    )
    named = set(re.findall(r"\b(bws|bwpm)\b", line.split("#", 1)[1]))

    assert named == _schemes() == {"bws", "bwpm"}
    assert "musl" in line
    dependencies = tomllib.loads((PACKAGE / "pyproject.toml").read_text())["project"][
        "dependencies"
    ]
    assert any(d.startswith("bitwarden-sdk") for d in dependencies), (
        "the musl note's reason is gone"
    )


def test_the_configuration_guide_examples_parse_and_unknown_options_are_refused() -> (
    None
):
    guide = (REPO / "docs" / "guides" / "configuration.md").read_text()
    for source in re.findall(r"bws://([^\s\"|]+)", guide):
        assert plugin.parse_reference(source).key == "DB_PASSWORD"
    assert "refuse an unknown option rather than ignoring it" in guide
    with pytest.raises(plugin.InvalidReferenceError):
        plugin.parse_reference("DB_PASSWORD?nope=1")
    with pytest.raises(plugin.InvalidReferenceError):
        plugin.parse_pm_reference("deploy-token/password?nope=1")


def test_the_plugin_list_names_the_schemes_the_plugin_registers() -> None:
    plugins_md = (REPO / "docs" / "guides" / "plugins.md").read_text()
    row = next(
        line
        for line in plugins_md.splitlines()
        if line.startswith("| `functualize-secrets-bitwarden` |")
    )
    assert set(re.findall(r"`(bws|bwpm)`", row)) == _schemes()


def test_the_readme_names_the_variables_the_code_reads() -> None:
    text = README.read_text()
    source = "".join(p.read_text() for p in (PACKAGE / "src").rglob("*.py"))
    for name in set(re.findall(r"`\$?(BWS_[A-Z_]+)`", text)):
        assert f'"{name}"' in source, (
            f"README documents {name}; the code never reads it"
        )
    for name in (plugin.ACCESS_TOKEN_VAR, plugin.ORGANIZATION_VAR):
        assert f"`{name}`" in text


# --- D4 -------------------------------------------------------------------------


def test_the_examples_index_names_every_example_and_how_to_run_it() -> None:
    index = (EXAMPLES / "README.md").read_text()
    examples = sorted(
        p.name
        for p in EXAMPLES.iterdir()
        if p.is_dir() and not p.name.startswith(("_", "."))
    )

    assert examples == ["refusal_guide", "vault_sync_journey"]
    for name in examples:
        assert f"[`{name}/`]({name}/)" in index
        assert (EXAMPLES / name / "README.md").is_file()
        assert list((EXAMPLES / name).glob("test_*.py")), f"{name} has no test"
    assert (
        "uv run pytest plugins/credentials/functualize-secrets-bitwarden/examples/"
        in index
    )


# --- S1 -------------------------------------------------------------------------


def _shell_commands(path: Path) -> list[str]:
    found = []
    for block in _blocks(path, "bash", "sh", "shell"):
        for line in block.splitlines():
            command = line.strip()
            if command and not command.startswith("#"):
                found.append(command)
    return found


#: A line in ``docs/**`` is this plugin's business when it names the package or
#: one of its schemes. Everything else there is core documentation.
_MENTIONS_PLUGIN = re.compile(r"\b(bitwarden|bws|bwpm)\b", re.IGNORECASE)


def _bare(command: str) -> str:
    """A command without its trailing ``#`` comment, whitespace collapsed."""
    return " ".join(re.sub(r"\s+#.*$", "", command).split())


def _docs_commands() -> list[tuple[Path, str]]:
    """Every command ``docs/**`` publishes for this plugin (AC-24).

    Narrowed to lines that name the plugin: the manifest is this package's, and
    a generic core command there is not its to own. A new install or run line
    written for this plugin still cannot escape the manifest.
    """
    return [
        (path, command)
        for path in sorted((REPO / "docs").rglob("*.md"))
        for command in _shell_commands(path)
        if _MENTIONS_PLUGIN.search(command)
    ]


def test_every_published_shell_command_is_in_the_manifest() -> None:
    manifest = tomllib.loads(MANIFEST.read_text())
    covered = [step["command"] for step in manifest["steps"]]
    covered += [entry["command"] for entry in manifest["manual"]]
    lines = {_bare(line) for command in covered for line in command.splitlines()}

    missing = [
        f"{doc.relative_to(PACKAGE)}: {command}"
        for doc in _published_docs()
        for command in _shell_commands(doc)
        if _bare(command) not in lines
    ]
    missing += [
        f"{path.relative_to(REPO)}: {command}"
        for path, command in _docs_commands()
        if _bare(command) not in lines
    ]
    assert missing == []


# --- P7 -------------------------------------------------------------------------


def test_every_public_name_has_an_example_caller() -> None:
    code = "".join(
        p.read_text() for p in EXAMPLES.rglob("*.py") if not p.name.startswith("test_")
    )
    missing = [name for name in plugin.__all__ if not re.search(rf"\b{name}\b", code)]
    assert missing == []


# --- the remedy table -------------------------------------------------------------


def _table() -> dict[str, str]:
    section = (
        README.read_text().split("## When sync refuses", 1)[1].split("\n## ", 1)[0]
    )
    return dict(re.findall(r"^\| `([\w ]+)` \| \w+ \| (.*) \|$", section, re.M))


def _raised_by_fetch() -> set[str]:
    """The classes each provider's ``fetch`` documents under ``Raises:``."""
    names: set[str] = set()
    for provider in (plugin.SecretsManagerProvider, plugin.PasswordManagerProvider):
        doc = provider.fetch.__doc__ or ""
        raises = doc.split("Raises:", 1)[1]
        names |= set(re.findall(r"^\s+(\w+Error):", raises, re.M))
    return names


def test_the_remedy_table_covers_every_refusal_the_plugin_can_raise() -> None:
    exported = {
        name
        for name in plugin.__all__
        if isinstance(getattr(plugin, name), type)
        and issubclass(getattr(plugin, name), Exception)
    }
    table = _table()

    assert _raised_by_fetch() == exported
    assert set(table) == exported | {"not ready"}


def test_the_remedy_table_is_the_refusal_guides_word_for_word() -> None:
    guide = _guide()
    table = _table()
    for error, fix in guide.REMEDIES.items():  # type: ignore[attr-defined]
        assert table[error.__name__] == fix, error.__name__
    assert table["not ready"] == guide.NOT_READY  # type: ignore[attr-defined]
