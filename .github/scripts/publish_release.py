#!/usr/bin/env python3
"""Publish a GitHub release so that running the workflow again is harmless.

    python .github/scripts/publish_release.py keep --tag v0.6.0 --dir release \
        --new-sums new-files.sha256
    python .github/scripts/publish_release.py publish --tag v0.6.0 --dir release

A release run is repeated whenever one platform had no free runner, and by then
the release is public: people have read its notes and downloaded its files. So
a repeat may only add what is missing.

``keep`` runs before the checksums are computed. A repeated run can rebuild a
binary that is already out, and a rebuild is never byte-identical. ``keep``
puts the published copy of each such file back into ``--dir``, so ``SHA256SUMS``
describes the files people can download. Files the release does not hold yet are
listed in ``--new-sums``, which is what the workflow attests: this run did not
build the others. With nothing new, that file is not written.

``publish`` creates the release when there is none. Its notes are
``--notes-file``, the version's section of ``CHANGELOG.md`` that
``changelog_notes.py`` wrote; GitHub's generated list of pull requests is the
fallback when no file is given or it is missing.
When there is one it leaves the title, the notes and the flags alone, uploads
the files it lacks, and then replaces ``SHA256SUMS`` if its content changed.
That is the only file it ever replaces. It refuses to upload anything when a
published file does not match the new ``SHA256SUMS``.

A draft is not published. ``keep`` ignores it, and ``publish`` completes one
that an interrupted run left behind.

Both commands call ``gh``, which needs ``GH_TOKEN`` and ``GITHUB_REPOSITORY``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

SUMS = "SHA256SUMS"


class ReleaseError(Exception):
    """The release is not in a state this script can safely add to."""


def _gh(*args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed program, no shell
        ["gh", *args],  # noqa: S607 - the runner's own gh
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise ReleaseError(f"gh {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def _published_release(repo: str, tag: str) -> dict[str, Any] | None:
    """The public release for ``tag``. This endpoint never returns a draft."""
    try:
        found: dict[str, Any] = json.loads(
            _gh("api", f"repos/{repo}/releases/tags/{tag}")
        )
    except ReleaseError as error:
        # Only "there is none" may read as absent. Any other failure would make
        # a repeated run treat published files as new.
        if "HTTP 404" in str(error):
            return None
        raise
    return found


def _has_draft(repo: str, tag: str) -> bool:
    releases = json.loads(_gh("api", f"repos/{repo}/releases?per_page=100"))
    return any(r["draft"] and r["tag_name"] == tag for r in releases)


def _assets(release: dict[str, Any] | None) -> dict[str, str | None]:
    """Name to sha256 of each complete asset; None where GitHub has no digest."""
    if release is None:
        return {}
    return {
        asset["name"]: (asset.get("digest") or "").removeprefix("sha256:") or None
        for asset in release["assets"]
        if asset["state"] == "uploaded"
    }


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.is_file() and p.name != SUMS)


def keep(repo: str, tag: str, directory: Path, new_sums: Path) -> None:
    published = _assets(_published_release(repo, tag))
    published.pop(SUMS, None)
    for name, digest in published.items():
        _gh(
            *("release", "download", tag, "--repo", repo, "--pattern", name),
            *("--dir", str(directory), "--clobber"),
        )
        if digest is not None and _sha256(directory / name) != digest:
            raise ReleaseError(f"{name} did not download intact")
        print(f"already published, kept: {name}")

    lines = [
        f"{_sha256(path)}  {path.name}\n"
        for path in _files(directory)
        if path.name not in published
    ]
    if lines:
        new_sums.write_text("".join(lines), encoding="utf-8")
    print(f"{len(lines)} new, {len(published)} already published")


def _read_sums(path: Path) -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, name = line.split(maxsplit=1)
        sums[name.removeprefix("*")] = digest
    return sums


def publish(
    repo: str, tag: str, directory: Path, notes_file: Path | None = None
) -> None:
    files = _files(directory)
    sums = directory / SUMS
    if files and not sums.is_file():
        raise ReleaseError(f"{directory} holds files but no {SUMS}")

    release = _published_release(repo, tag)
    if release is None:
        everything = [str(p) for p in (*files, sums)] if files else []
        if _has_draft(repo, tag):
            if everything:
                _gh("release", "upload", tag, *everything, "--repo", repo, "--clobber")
            _gh("release", "edit", tag, "--repo", repo, "--draft=false")
            print(f"completed the draft of {tag}")
            return
        # A candidate (`vX.Y.ZrcN`) is a prerelease: `releases/latest`, which
        # `self update` reads, skips it, so no installed binary is offered one.
        flags = ["--prerelease"] if "rc" in tag else []
        if notes_file is not None and notes_file.is_file():
            notes = ["--notes-file", str(notes_file)]
        else:
            print(f"no release notes file; {tag} gets GitHub's generated notes")
            notes = ["--generate-notes"]
        _gh(
            *("release", "create", tag, *everything, "--repo", repo),
            *("--title", tag, *notes, "--verify-tag", *flags),
        )
        print(f"created {tag} with {len(everything)} files")
        return

    if not files:
        print(f"{tag} exists and this run built no files; nothing to add")
        return

    published = _assets(release)
    published_sums = published.pop(SUMS, None)
    expected = _read_sums(sums)
    wrong = [
        name
        for name, digest in published.items()
        if name not in expected or digest not in (None, expected[name])
    ]
    if wrong:
        raise ReleaseError(
            f"{SUMS} does not describe these published files: {', '.join(wrong)}. "
            "Run the checksums job again."
        )

    missing = [p for p in files if p.name not in published]
    if missing:
        # An upload that was cut off leaves an unusable asset under the name.
        cut_off = {a["name"] for a in release["assets"] if a["state"] != "uploaded"}
        clobber = ["--clobber"] if cut_off & {p.name for p in missing} else []
        _gh("release", "upload", tag, *map(str, missing), "--repo", repo, *clobber)
    if published_sums != _sha256(sums):
        _gh("release", "upload", tag, str(sums), "--repo", repo, "--clobber")
    print(f"{tag} exists: added {len(missing)} files, kept {len(published)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("keep", "publish"):
        command = commands.add_parser(name)
        command.add_argument("--tag", required=True)
        command.add_argument("--dir", type=Path, required=True)
        if name == "keep":
            command.add_argument("--new-sums", type=Path, required=True)
        else:
            command.add_argument("--notes-file", type=Path)
    args = parser.parse_args(argv)

    repo = os.environ["GITHUB_REPOSITORY"]
    try:
        if args.command == "keep":
            keep(repo, args.tag, args.dir, args.new_sums)
        else:
            publish(repo, args.tag, args.dir, args.notes_file)
    except ReleaseError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
