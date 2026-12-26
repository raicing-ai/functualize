"""Repeating a release run only adds what is missing.

`.github/scripts/publish_release.py` runs in `release.yml`: `keep` before the
checksums are computed, `publish` at the end. A release run is repeated when a
platform had no free runner, and the release is public by then. v0.5.1 took four
attempts, and each one appended the generated notes again and replaced every
file, among them four binaries that had been rebuilt with other checksums.

The script talks to GitHub through `gh`, so each test puts a small `gh` of its
own on PATH, backed by a directory that stands in for the release. The tests
run the same commands, in the same order, as the workflow does.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / ".github" / "scripts" / "publish_release.py"
_WORKFLOW = _ROOT / ".github" / "workflows" / "release.yml"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the stand-in `gh` is a shebang script"
)

_FAKE_GH = """#!{python}
import hashlib, json, os, pathlib, shutil, sys

home = pathlib.Path(os.environ["FAKE_GH"])
state_file, store = home / "release.json", home / "assets"
args = sys.argv[1:]
with (home / "calls").open("a") as log:
    log.write(" ".join(args) + "\\n")
if (home / "down").exists():
    sys.exit("gh: Bad gateway (HTTP 502)")
state = json.loads(state_file.read_text()) if state_file.exists() else None


def assets():
    cut_off = state.get("cut_off", [])
    return [
        {{
            "name": p.name,
            "state": "starter" if p.name in cut_off else "uploaded",
            "digest": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest(),
        }}
        for p in sorted(store.iterdir())
    ]


def upload(paths, clobber):
    for path in map(pathlib.Path, paths):
        if (store / path.name).exists() and not clobber:
            sys.exit(f"asset under the same name already exists: {{path.name}}")
        shutil.copy(path, store / path.name)
        if path.name in state.get("cut_off", []):
            state["cut_off"].remove(path.name)


def option(name):
    return args[args.index(name) + 1]


def positional():
    rest, out = args[3:], []
    while rest:
        word = rest.pop(0)
        if word in ("--repo", "--title", "--pattern", "--dir", "--notes-file"):
            rest.pop(0)
        elif not word.startswith("--"):
            out.append(word)
    return out


if args[0] == "api" and "/releases/tags/" in args[1]:
    if state is None or state["draft"]:
        sys.exit("gh: Not Found (HTTP 404)")
    print(json.dumps({{**state, "assets": assets()}}))
elif args[0] == "api":
    print(json.dumps([state] if state else []))
elif args[1] == "create":
    assert state is None, "a second release for the same tag"
    state = {{
        "tag_name": args[2],
        "name": option("--title"),
        "draft": False,
        "prerelease": "--prerelease" in args,
        "body": (
            pathlib.Path(option("--notes-file")).read_text()
            if "--notes-file" in args
            else "generated notes" if "--generate-notes" in args else ""
        ),
    }}
    store.mkdir()
    upload(positional(), False)
elif args[1] == "upload":
    upload(positional(), "--clobber" in args)
elif args[1] == "edit":
    state["draft"] = "--draft=false" not in args
elif args[1] == "download":
    shutil.copy(store / option("--pattern"), option("--dir"))
if state is not None:
    state_file.write_text(json.dumps(state))
"""


CHANGELOG_NOTES = "### Fixed\n\n- Notes from the changelog.\n"


def _digest(content: str) -> str:
    return sha256(content.encode()).hexdigest()


@dataclass
class _GitHub:
    home: Path
    work: Path
    env: dict[str, str]

    def script(self, command: str, tag: str, *extra: str) -> Any:
        return subprocess.run(
            [
                *(sys.executable, str(_SCRIPT), command),
                *("--tag", tag, "--dir", "release", *extra),
            ],
            cwd=self.work,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def attempt(self, tag: str = "v0.6.0", notes: bool = True, **built: str) -> Any:
        """One run of the workflow's last two jobs over freshly built files.

        ``notes`` writes the file the build job makes from ``CHANGELOG.md``.
        """
        release = self.work / "release"
        release.mkdir(exist_ok=True)
        for old in (*release.iterdir(), self.work / "new.sha256"):
            old.unlink(missing_ok=True)
        for name, content in built.items():
            (release / name).write_text(content)
        kept = self.script("keep", tag, "--new-sums", "new.sha256")
        assert kept.returncode == 0, kept.stderr
        if built:
            subprocess.run(
                ["bash", "-c", "sha256sum * > SHA256SUMS"], cwd=release, check=True
            )
        notes_file = self.work / "notes.md"
        notes_file.unlink(missing_ok=True)
        if notes:
            notes_file.write_text(CHANGELOG_NOTES)
        return self.script("publish", tag, "--notes-file", "notes.md")

    def attested(self) -> set[str]:
        listed = self.work / "new.sha256"
        if not listed.exists():
            return set()
        return {line.split()[1] for line in listed.read_text().splitlines()}

    def state(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads((self.home / "release.json").read_text())
        return loaded

    def change(self, **fields: Any) -> None:
        (self.home / "release.json").write_text(json.dumps(self.state() | fields))

    def files(self) -> dict[str, str]:
        return {
            p.name: p.read_text()
            for p in (self.home / "assets").iterdir()
            if p.name != "SHA256SUMS"
        }

    def sums(self) -> dict[str, str]:
        text = (self.home / "assets" / "SHA256SUMS").read_text()
        return {n: d for d, n in (line.split() for line in text.splitlines())}

    def writes(self) -> list[str]:
        calls = (self.home / "calls").read_text().splitlines()
        return [c for c in calls if re.match(r"release (create|upload|edit)", c)]


@pytest.fixture
def github(tmp_path: Path) -> _GitHub:
    home, work, path = tmp_path / "github", tmp_path / "work", tmp_path / "bin"
    for directory in (home, work, path):
        directory.mkdir()
    gh = path / "gh"
    gh.write_text(_FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    env = os.environ | {
        "PATH": f"{path}{os.pathsep}{os.environ['PATH']}",
        "FAKE_GH": str(home),
        "GITHUB_REPOSITORY": "owner/repo",
    }
    return _GitHub(home, work, env)


class TestTheFirstRun:
    def test_it_creates_the_release_with_notes_and_every_file(
        self, github: _GitHub
    ) -> None:
        done = github.attempt(linux="linux 1", wheel="wheel 1")

        assert done.returncode == 0, done.stderr
        assert github.state()["body"] == CHANGELOG_NOTES
        assert github.state()["name"] == "v0.6.0"
        assert github.files() == {"linux": "linux 1", "wheel": "wheel 1"}
        assert github.sums() == {
            "linux": _digest("linux 1"),
            "wheel": _digest("wheel 1"),
        }
        assert github.attested() == {"linux", "wheel"}

    @pytest.mark.parametrize(
        ("tag", "prerelease"), [("v0.6.0", False), ("v0.6.0rc1", True)]
    )
    def test_only_a_candidate_is_a_prerelease(
        self, github: _GitHub, tag: str, prerelease: bool
    ) -> None:
        github.attempt(tag, linux="linux 1")
        assert github.state()["prerelease"] is prerelease

    def test_without_any_files_the_release_still_has_its_notes(
        self, github: _GitHub
    ) -> None:
        done = github.attempt()
        assert done.returncode == 0, done.stderr
        assert github.state()["body"] == CHANGELOG_NOTES
        assert not (github.home / "assets" / "SHA256SUMS").exists()

    def test_without_a_notes_file_github_generates_them(self, github: _GitHub) -> None:
        done = github.attempt(notes=False, linux="linux 1")
        assert done.returncode == 0, done.stderr
        assert github.state()["body"] == "generated notes"


class TestARepeatedRun:
    def test_it_leaves_notes_that_were_edited_by_hand(self, github: _GitHub) -> None:
        github.attempt(linux="linux 1")
        github.change(body=f"An announcement.\n\n{CHANGELOG_NOTES}")

        done = github.attempt(linux="linux 1", mac="mac 1")

        assert done.returncode == 0, done.stderr
        assert github.state()["body"] == f"An announcement.\n\n{CHANGELOG_NOTES}"

    def test_it_adds_the_missing_file_and_keeps_the_published_ones(
        self, github: _GitHub
    ) -> None:
        github.attempt(linux="linux 1", wheel="wheel 1")

        # The repeat got its Mac, and rebuilt Linux to different bytes.
        done = github.attempt(linux="linux 2", wheel="wheel 1", mac="mac 1")

        assert done.returncode == 0, done.stderr
        assert github.files() == {
            "linux": "linux 1",
            "wheel": "wheel 1",
            "mac": "mac 1",
        }
        assert github.sums() == {n: _digest(c) for n, c in github.files().items()}
        assert github.attested() == {"mac"}

    def test_a_published_file_this_run_did_not_build_stays_in_the_checksums(
        self, github: _GitHub
    ) -> None:
        github.attempt(linux="linux 1", mac="mac 1")
        github.attempt(linux="linux 1")
        assert set(github.sums()) == {"linux", "mac"}

    def test_with_nothing_missing_it_changes_nothing(self, github: _GitHub) -> None:
        github.attempt(linux="linux 1")
        before = github.writes()

        done = github.attempt(linux="linux 2")

        assert done.returncode == 0, done.stderr
        assert github.writes() == before
        assert github.attested() == set()

    def test_an_upload_that_was_cut_off_is_replaced(self, github: _GitHub) -> None:
        github.attempt(linux="linux 1", mac="ma")
        github.change(cut_off=["mac"])

        done = github.attempt(linux="linux 1", mac="mac 1")

        assert done.returncode == 0, done.stderr
        assert github.files() == {"linux": "linux 1", "mac": "mac 1"}
        assert github.sums()["mac"] == _digest("mac 1")

    def test_a_leftover_draft_is_completed(self, github: _GitHub) -> None:
        github.attempt(linux="linux 1")
        github.change(draft=True)

        done = github.attempt(linux="linux 2", mac="mac 1")

        assert done.returncode == 0, done.stderr
        assert github.state()["draft"] is False
        assert github.files() == {"linux": "linux 2", "mac": "mac 1"}
        assert github.attested() == {"linux", "mac"}


class TestItRefuses:
    def test_checksums_that_do_not_match_a_published_file(
        self, github: _GitHub
    ) -> None:
        github.attempt(linux="linux 1")
        before = github.writes()
        # A bundle computed without `keep`: it describes the rebuilt Linux.
        release = github.work / "release"
        (release / "mac").write_text("mac 1")
        (release / "SHA256SUMS").write_text(
            f"{_digest('linux 2')}  linux\n{_digest('mac 1')}  mac\n"
        )

        done = github.script("publish", "v0.6.0")

        assert done.returncode == 1
        assert "linux" in done.stderr
        assert github.writes() == before

    @pytest.mark.parametrize("command", ["keep", "publish"])
    def test_an_outage_is_not_read_as_no_release(
        self, github: _GitHub, command: str
    ) -> None:
        github.attempt(linux="linux 1")
        before = github.writes()
        (github.home / "down").touch()
        extra = ("--new-sums", "new.sha256") if command == "keep" else ()

        done = github.script(command, "v0.6.0", *extra)

        assert done.returncode == 1
        assert "HTTP 502" in done.stderr
        assert github.writes() == before


class TestTheWorkflow:
    def test_it_keeps_before_it_computes_and_attests_only_new_files(self) -> None:
        text = _WORKFLOW.read_text(encoding="utf-8")
        order = [
            text.index("publish_release.py keep"),
            text.index("sha256sum * > SHA256SUMS"),
            text.index("subject-checksums: new-files.sha256"),
            text.index("publish_release.py publish"),
        ]
        assert order == sorted(order)
        assert "--new-sums new-files.sha256" in text

    def test_nothing_else_writes_the_release(self) -> None:
        text = _WORKFLOW.read_text(encoding="utf-8")
        assert not re.search(r"action-gh-release|gh release|softprops", text)
