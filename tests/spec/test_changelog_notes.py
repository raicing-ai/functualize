"""One changelog section feeds the GitHub Release and the docs site.

ADR-051: towncrier collates `changelog.d/` fragments into `CHANGELOG.md`, and
`.github/scripts/changelog_notes.py` publishes a version's section from there,
as the release body (`release-notes`) and as the docs site's Changelog page
(the mkdocs hook). These tests run the script the way `release.yml` and
`mkdocs build` do.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / ".github" / "scripts" / "changelog_notes.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("changelog_notes", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


notes = _load()

CHANGELOG = """\
# Changelog

## [Unreleased]

Pointer prose.

<!-- towncrier release notes start -->

## [0.6.0] - 2027-01-10

### Breaking changes

- **A thing moved.** See [ADR-052](contributor/adr/052-x.md) and
  [the guide](https://example.com/guide).

## [0.5.1] - 2026-12-25

### Fixed

- **Last one.** Fixed.

[Unreleased]: https://github.com/raicing-ai/functualize/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/raicing-ai/functualize/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/raicing-ai/functualize/compare/v0.5.0...v0.5.1
"""

_BLOB = "https://github.com/raicing-ai/functualize/blob"


class TestSection:
    def test_it_ends_at_the_next_version(self) -> None:
        body = notes.section(CHANGELOG, "0.6.0")
        assert body.startswith("### Breaking changes")
        assert "0.5.1" not in body

    def test_the_last_section_leaves_the_link_references_out(self) -> None:
        assert (
            notes.section(CHANGELOG, "0.5.1") == "### Fixed\n\n- **Last one.** Fixed."
        )

    def test_an_unknown_version_has_none(self) -> None:
        assert notes.section(CHANGELOG, "0.7.0") is None


class TestReleaseNotes:
    def test_a_final_gets_its_section_with_links_at_its_tag(self) -> None:
        body = notes.release_notes(CHANGELOG, "v0.6.0")
        assert body.startswith("### Breaking changes")
        assert f"]({_BLOB}/v0.6.0/contributor/adr/052-x.md)" in body
        assert "](https://example.com/guide)" in body
        assert body.rstrip().endswith(
            "https://github.com/raicing-ai/functualize/compare/v0.5.1...v0.6.0"
        )

    def test_a_candidate_says_so_and_compares_to_its_own_tag(self) -> None:
        body = notes.release_notes(CHANGELOG, "v0.6.0rc2")
        first = body.splitlines()[0]
        assert first.startswith("**Release candidate 2 for 0.6.0**")
        assert "functualize[all]==0.6.0rc2" in first
        assert "### Breaking changes" in body
        assert f"]({_BLOB}/v0.6.0rc2/contributor/adr/052-x.md)" in body
        assert body.rstrip().endswith("compare/v0.5.1...v0.6.0rc2")

    def test_a_version_without_a_section_is_refused(self) -> None:
        with pytest.raises(notes.NotesError, match=r"## \[0\.7\.0\]"):
            notes.release_notes(CHANGELOG, "v0.7.0")

    @pytest.mark.parametrize("tag", ["0.6.0", "v0.6", "v0.6.0-rc1", "v0.6.0rc0"])
    def test_a_tag_of_another_shape_is_refused(self, tag: str) -> None:
        with pytest.raises(notes.NotesError, match="is not"):
            notes.release_notes(CHANGELOG, tag)

    def test_the_command_writes_the_file_or_exits_1(self, tmp_path: Path) -> None:
        changelog = tmp_path / "CHANGELOG.md"
        changelog.write_text(CHANGELOG)
        out = tmp_path / "notes.md"

        def run(tag: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [
                    *(sys.executable, str(_SCRIPT), "release-notes", "--tag", tag),
                    *("--changelog", str(changelog), "--out", str(out)),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

        assert run("v0.6.0").returncode == 0
        assert out.read_text() == notes.release_notes(CHANGELOG, "v0.6.0")
        missing = run("v0.7.0")
        assert missing.returncode == 1
        assert "towncrier build --version 0.7.0 --keep" in missing.stderr


def _towncrier_project(root: Path, *fragments: tuple[str, str]) -> Path:
    """A project with this repository's towncrier settings and template."""
    pyproject = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    settings = pyproject[pyproject.index("[tool.towncrier]") :]
    settings = settings[: settings.index("[tool.ruff]")]
    (root / "pyproject.toml").write_text(settings)
    (root / "changelog.d").mkdir()
    shutil.copy(_ROOT / "changelog.d" / "template.md", root / "changelog.d")
    shutil.copy(_ROOT / "changelog.d" / "README.md", root / "changelog.d")
    (root / "CHANGELOG.md").write_text(CHANGELOG)
    for name, text in fragments:
        (root / "changelog.d" / name).write_text(text)
    return root


class TestTheDocsPage:
    def test_coming_next_shows_the_unreleased_fragments(self, tmp_path: Path) -> None:
        root = _towncrier_project(
            tmp_path,
            ("212.fixed.md", "**A bug is gone.** It was there.\n"),
            ("+orphan.breaking.md", "**A thing broke.**\n"),
        )
        block = notes.coming_next(root)
        assert block.startswith("## Coming next")
        assert "[next]" not in block
        assert block.index("### Breaking changes") < block.index("### Fixed")
        assert "- **A bug is gone.** It was there. ([#212](" in block

    def test_coming_next_says_when_nothing_is_waiting(self, tmp_path: Path) -> None:
        block = notes.coming_next(_towncrier_project(tmp_path))
        assert "Nothing has been merged since the last release." in block

    def test_the_page_holds_every_release_and_no_unreleased_prose(
        self, tmp_path: Path
    ) -> None:
        released = notes.released(CHANGELOG)
        assert released.startswith("## [0.6.0] - 2027-01-10")
        assert "## [0.5.1]" in released
        assert "Pointer prose." not in released
        assert "[0.5.1]: https://" in released  # the headings stay links

    def test_the_hook_fills_only_the_changelog_page(self, tmp_path: Path) -> None:
        page = SimpleNamespace(file=SimpleNamespace(src_uri="index.md"))
        assert (
            notes.on_page_markdown("<!-- changelog -->", page) == "<!-- changelog -->"
        )

    def test_the_hook_refuses_a_page_that_lost_its_marker(self) -> None:
        page = SimpleNamespace(file=SimpleNamespace(src_uri=notes.PAGE))
        with pytest.raises(notes.NotesError, match="lost"):
            notes.on_page_markdown("# Changelog\n", page)


class TestTheRepository:
    """The real files are wired the way the script expects."""

    def test_the_unreleased_block_holds_no_entries(self) -> None:
        text = (_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        assert text.count(notes.START_MARKER) == 1
        unreleased = text[
            text.index("## [Unreleased]") : text.index(notes.START_MARKER)
        ]
        assert "\n### " not in unreleased, "write a fragment in changelog.d/ instead"
        assert "\n- " not in unreleased, "write a fragment in changelog.d/ instead"

    def test_the_docs_site_runs_the_hook_on_its_changelog_page(self) -> None:
        mkdocs = (_ROOT / "mkdocs.yml").read_text(encoding="utf-8")
        assert "  - .github/scripts/changelog_notes.py" in mkdocs
        assert "Changelog: changelog.md" in mkdocs
        page = (_ROOT / "docs" / notes.PAGE).read_text(encoding="utf-8")
        assert notes.PAGE_MARKER in page

    def test_the_release_workflow_publishes_the_notes(self) -> None:
        workflow = (_ROOT / ".github/workflows/release.yml").read_text("utf-8")
        assert "changelog_notes.py release-notes" in workflow
        assert "--notes-file notes/release-notes.md" in workflow

    def test_every_fragment_collates(self) -> None:
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "towncrier",
                "build",
                "--draft",
                "--version",
                "next",
            ],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
