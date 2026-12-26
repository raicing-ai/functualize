"""The release-tag check and the release-candidate stamp.

`.github/scripts/release_version.py` runs in `release.yml`'s `build` job before
anything is built. It refuses a tag the tree cannot honestly release, and for a
candidate (`vX.Y.ZrcN`) it writes the candidate's version into the checkout so
the wheels, the binaries and `__version__` all say `X.Y.ZrcN`.

Each test builds a small workspace of its own -- root project, two plugins,
`__version__` -- rather than reading this repository's, so the assertions hold
whatever version master happens to be at. One class reads the real tree and the
real workflow, to keep both wired to the script.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / ".github" / "scripts" / "release_version.py"
_WORKFLOW = _ROOT / ".github" / "workflows" / "release.yml"
_BAKE = _ROOT / ".github" / "scripts" / "bake.sh"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_version", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_version"] = module
    spec.loader.exec_module(module)
    return module


rv = _load()


def _plugin(root: Path, group: str, name: str, version: str, floor: str) -> Path:
    path = root / "plugins" / group / name / "pyproject.toml"
    path.parent.mkdir(parents=True)
    path.write_text(
        "[project]\n"
        f'name = "{name}"\n'
        f'version = "{version}"\n'
        f'dependencies = ["{floor}", "pydantic>=2"]\n',
        encoding="utf-8",
    )
    return path


def _workspace(
    root: Path,
    version: str = "0.6.0",
    floor: str = "functualize>=0.6.0rc1,<0.7.0",
) -> Path:
    (root / "pyproject.toml").write_text(
        "[project]\n"
        'name = "functualize"\n'
        f'version = "{version}"\n'
        'dependencies = ["pydantic>=2.0.0"]\n'
        "\n[tool.ruff]\n"
        'target-version = "py311"\n',
        encoding="utf-8",
    )
    init = root / "src" / "functualize" / "__init__.py"
    init.parent.mkdir(parents=True)
    init.write_text(
        f'"""Docs."""\n\n__version__ = "{version}"\n\n__all__ = ["__version__"]\n',
        encoding="utf-8",
    )
    _plugin(root, "adapters", "functualize-inline", version, floor)
    _plugin(root, "domains", "functualize-ai", version, floor)
    return root


def _check(root: Path, tag: str) -> list[str]:
    try:
        rv.check(root, rv.parse_tag(tag))
    except rv.ReleaseError as exc:
        return list(exc.problems)
    return []


class TestTheTagShape:
    @pytest.mark.parametrize(
        ("tag", "version", "candidate"),
        [
            ("v0.6.0", "0.6.0", False),
            ("v0.6.0rc1", "0.6.0rc1", True),
            ("v1.10.3rc12", "1.10.3rc12", True),
        ],
    )
    def test_a_final_or_a_candidate_is_a_release_tag(
        self, tag: str, version: str, candidate: bool
    ) -> None:
        parsed = rv.parse_tag(tag)
        assert parsed.version == version
        assert parsed.is_candidate is candidate

    @pytest.mark.parametrize(
        "tag",
        [
            "0.6.0",
            "v0.6",
            "v0.6.0-rc1",
            "v0.6.0.rc1",
            "v0.6.0rc0",
            "v0.6.0rc01",
            "v0.6.0a1",
            "v0.6.0b1",
            "v0.6.0.dev1",
            "v0.6.0.post1",
            "v0.6.0rc",
        ],
    )
    def test_every_other_spelling_is_refused(self, tag: str) -> None:
        with pytest.raises(rv.ReleaseError, match="not a release tag"):
            rv.parse_tag(tag)


class TestTheCheck:
    def test_a_final_tag_on_its_own_bump_passes(self, tmp_path: Path) -> None:
        assert _check(_workspace(tmp_path), "v0.6.0") == []

    def test_a_candidate_on_the_bump_it_precedes_passes(self, tmp_path: Path) -> None:
        assert _check(_workspace(tmp_path), "v0.6.0rc2") == []

    def test_a_tag_for_another_version_is_refused(self, tmp_path: Path) -> None:
        """Before this check the workflow published whatever the tree said
        under whatever name the tag gave it."""
        problems = _check(_workspace(tmp_path), "v0.6.1rc1")
        assert len(problems) == 1
        assert "tree declares 0.6.0" in problems[0]

    def test_declarations_out_of_lockstep_are_refused(self, tmp_path: Path) -> None:
        root = _workspace(tmp_path)
        init = root / "src" / "functualize" / "__init__.py"
        init.write_text(init.read_text().replace("0.6.0", "0.5.0"))
        problems = _check(root, "v0.6.0")
        assert any("disagree" in p and "__init__.py=0.5.0" in p for p in problems)

    def test_a_site_with_no_version_is_named(self, tmp_path: Path) -> None:
        root = _workspace(tmp_path)
        init = root / "src" / "functualize" / "__init__.py"
        init.write_text('"""No version here."""\n')
        problems = _check(root, "v0.6.0")
        assert any("__init__.py: declares no version" in p for p in problems)

    def test_a_minor_candidate_under_a_final_floor_is_refused(
        self, tmp_path: Path
    ) -> None:
        """`>=0.6.0` excludes `0.6.0rc1`: a pre-release sorts below its final.
        The candidate's plugins could not be installed beside its core."""
        root = _workspace(tmp_path, floor="functualize>=0.6.0,<0.7.0")
        problems = _check(root, "v0.6.0rc1")
        assert len(problems) == 2
        assert all(">=0.6.0rc1" in p for p in problems)

    def test_the_same_floor_is_fine_for_the_final(self, tmp_path: Path) -> None:
        root = _workspace(tmp_path, floor="functualize>=0.6.0,<0.7.0")
        assert _check(root, "v0.6.0") == []

    def test_a_patch_candidate_needs_no_floor_change(self, tmp_path: Path) -> None:
        """`0.5.1rc1` sits inside `>=0.5.0,<0.6.0`, so a patch candidate ships
        with the floors the minor release set."""
        root = _workspace(tmp_path, version="0.5.1", floor="functualize>=0.5.0,<0.6.0")
        assert _check(root, "v0.5.1rc1") == []

    def test_a_ceiling_excludes_the_next_minors_candidates(
        self, tmp_path: Path
    ) -> None:
        """`<0.6.0` keeps out `0.6.0rc1` as well as `0.6.0` (PEP 440), which is
        why the floors move with the minor rather than per candidate."""
        root = _workspace(tmp_path, floor="functualize>=0.5.0,<0.6.0")
        assert len(_check(root, "v0.6.0rc1")) == 2


class TestTheStamp:
    def test_a_candidate_is_written_into_every_site(self, tmp_path: Path) -> None:
        root = _workspace(tmp_path)
        written = rv.stamp(root, rv.parse_tag("v0.6.0rc1"))

        sites = rv.version_sites(root)
        assert sorted(written) == sorted(sites)
        assert {rv.read_version(p) for p in sites} == {"0.6.0rc1"}

    def test_only_the_version_line_changes(self, tmp_path: Path) -> None:
        root = _workspace(tmp_path)
        before = (root / "pyproject.toml").read_text()
        rv.stamp(root, rv.parse_tag("v0.6.0rc1"))
        after = (root / "pyproject.toml").read_text()
        assert after == before.replace('version = "0.6.0"', 'version = "0.6.0rc1"')
        # `target-version` in `[tool.ruff]` is not a version declaration.
        assert 'target-version = "py311"' in after

    def test_a_final_writes_nothing(self, tmp_path: Path) -> None:
        root = _workspace(tmp_path)
        before = {p: p.read_text() for p in rv.version_sites(root)}
        assert rv.stamp(root, rv.parse_tag("v0.6.0")) == []
        assert {p: p.read_text() for p in before} == before

    def test_a_refused_tag_writes_nothing(self, tmp_path: Path) -> None:
        root = _workspace(tmp_path, floor="functualize>=0.6.0,<0.7.0")
        before = {p: p.read_text() for p in rv.version_sites(root)}
        with pytest.raises(rv.ReleaseError):
            rv.stamp(root, rv.parse_tag("v0.6.0rc1"))
        assert {p: p.read_text() for p in before} == before

    def test_the_command_prints_the_version_it_stamped(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _workspace(tmp_path)
        code = rv.main(["stamp", "--tag", "v0.6.0rc3", "--root", str(root)])
        assert code == 0
        assert capsys.readouterr().out.strip() == "0.6.0rc3"

    def test_the_command_reports_every_problem_and_fails(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root = _workspace(tmp_path, floor="functualize>=0.6.0,<0.7.0")
        code = rv.main(["check", "--tag", "v0.6.0rc1", "--root", str(root)])
        assert code == 1
        assert capsys.readouterr().err.count("::error::") == 2


class TestThisRepository:
    """The real tree and the real workflow, so neither drifts from the script."""

    def test_the_tree_releases_its_own_version(self) -> None:
        tree = rv.read_version(_ROOT / "pyproject.toml")
        assert tree is not None
        assert _check(_ROOT, f"v{tree}") == []

    def test_every_workspace_member_is_a_site(self) -> None:
        members = sorted(_ROOT.glob("plugins/*/*/pyproject.toml"))
        assert members, "no workspace members found"
        assert set(members) <= set(rv.version_sites(_ROOT))

    def test_the_build_job_stamps_before_it_builds(self) -> None:
        text = _WORKFLOW.read_text(encoding="utf-8")
        build = text[text.index("\n  build:") : text.index("\n  publish:")]
        stamp_at = build.find("release_version.py stamp")
        assert stamp_at != -1, "build job does not run the stamp"
        assert stamp_at < build.index("uv build --all-packages")

    def test_a_manual_run_publishes_only_when_asked(self) -> None:
        """A rehearsal of the binaries must not be able to upload a wheel."""
        text = _WORKFLOW.read_text(encoding="utf-8")
        trigger = text[text.index("\n  workflow_dispatch:") : text.index("\njobs:")]
        assert re.search(r"^\s*publish:$", trigger, re.MULTILINE)
        assert re.search(r"^\s*default: false$", trigger, re.MULTILINE)
        publish = text[text.index("\n  publish:") : text.index("\n  bake:")]
        assert "(github.event_name == 'push' || inputs.publish)" in publish

    def test_a_candidate_is_published_as_a_prerelease(self) -> None:
        text = _WORKFLOW.read_text(encoding="utf-8")
        release = text[text.index("\n  github-release:") :]
        # The flag itself is set, and tested, in publish_release.py.
        assert re.search(r"publish_release\.py publish --tag \"\$TAG\"", release)

    def test_the_bake_pins_first_party_packages_to_the_built_wheels(self) -> None:
        """Without the pins a candidate's `functualize[all]==X.Y.ZrcN` would
        resolve its plugins from the index -- stable ones that refuse an rc
        core -- and fall back to an unpinned install."""
        text = _BAKE.read_text(encoding="utf-8")
        assert re.search(r"--constraint[ =]\"?\$constraints", text)
