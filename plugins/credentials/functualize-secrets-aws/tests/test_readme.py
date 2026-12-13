"""The README makes claims; these hold it to them (spec B13; D1, D2).

The README is the Tier 1 contract a user reads first, and it went stale once:
its first block taught the inline ``password = "aws-sm://…"`` form that core
now refuses. These check that every Python block parses, every TOML block is a
valid ``[[vault_secret]]`` declaration whose sources the plugin accepts, the
failure table names exactly the plugin's exception classes, and the API
reference names every public symbol.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import functualize_secrets_aws as pkg
import pytest
from functualize_secrets_aws import parse_reference

PACKAGE = Path(__file__).resolve().parents[1]
README = (PACKAGE / "README.md").read_text()

_FENCE = re.compile(r"^```(\w+)\n(.*?)^```", re.M | re.S)


def _blocks(lang: str) -> list[str]:
    return [body for kind, body in _FENCE.findall(README) if kind == lang]


def _section(heading: str) -> str:
    start = README.index(f"\n## {heading}\n")
    end = README.find("\n## ", start + 1)
    return README[start : end if end != -1 else len(README)]


def test_it_has_the_tier_one_shape() -> None:
    assert README.count("\n") >= 30
    assert "> **Status: Published**" in README
    for heading in (
        "Installation",
        "Quick Start",
        "Features",
        "API Reference",
        "Development",
    ):
        assert f"\n## {heading}\n" in README, heading
    features = [
        line for line in _section("Features").splitlines() if line.startswith("- ")
    ]
    assert len(features) >= 3


def test_the_install_line_names_this_distribution() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text())
    assert f"pip install {pyproject['project']['name']}" in README


@pytest.mark.parametrize(
    "block", _blocks("python"), ids=lambda b: b.splitlines()[0][:40]
)
def test_every_python_block_parses_and_imports_only_what_exists(block: str) -> None:
    import importlib

    tree = ast.parse(block)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            module = importlib.import_module(node.module)
            for alias in node.names:
                assert hasattr(module, alias.name), f"{node.module}.{alias.name}"


@pytest.mark.parametrize("block", _blocks("toml"), ids=lambda b: b.splitlines()[1][:40])
def test_every_toml_block_is_a_valid_declaration(block: str) -> None:
    declarations = tomllib.loads(block)["vault_secret"]
    for entry in declarations:
        assert {"field", "source"} <= entry.keys()
        assert entry.keys() & {"job", "group"}
        for source in entry["source"].split("|"):
            scheme, _, reference = source.strip().partition("://")
            assert scheme in {"aws-sm", "aws-ssm"}
            parse_reference(reference)


def test_no_retired_inline_form_is_taught() -> None:
    """`field = "aws-sm://…"` inside a section is refused by core; only a
    `[[vault_secret]]` block's `source` may hold a reference."""
    keys = re.findall(r'^\s*(\w+)\s*=\s*"aws-(?:sm|ssm)://', README, re.M)

    assert keys
    assert set(keys) == {"source"}


def test_the_failure_table_names_exactly_the_plugins_exceptions() -> None:
    rows = re.findall(r"^\| `(\w+)` \|", _section("Failures"), re.M)
    exceptions = {
        name
        for name in pkg.__all__
        if isinstance(getattr(pkg, name), type)
        and issubclass(getattr(pkg, name), Exception)
    }

    assert sorted(rows) == sorted(exceptions)


def test_the_api_reference_names_every_public_symbol() -> None:
    reference = _section("API Reference")
    for name in pkg.__all__:
        assert f"`{name}" in reference, name
    assert "clear_credential_cache()" in reference


def test_the_debug_exposure_is_stated() -> None:
    """Spec D9: botocore's DEBUG wire log passes through, values included."""
    assert "--log-level DEBUG" in README
    assert "secret values" in README
