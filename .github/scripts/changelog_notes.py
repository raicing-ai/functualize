#!/usr/bin/env python3
"""Publish one version's section of CHANGELOG.md, where readers look for it.

    python .github/scripts/changelog_notes.py release-notes --tag v0.6.0rc1 \
        [--changelog CHANGELOG.md] [--repo owner/name] [--out notes.md]

ADR-051 keeps one source of release notes: the ``## [X.Y.Z]`` section that
towncrier collates into ``CHANGELOG.md``. Two readers are fed from it.

**The GitHub Release.** ``release-notes`` prints the section for the tag's
version as the release body. A candidate (``vX.Y.ZrcN``) is released from the
same commit as its final, so it gets the final's section under a line that says
it is a candidate. The body ends with a link to every change since the previous
release. A missing section is an error: the release workflow checks for it
before anything is built, and ``publish_release.py`` falls back to GitHub's
generated notes only if the check was somehow passed.

**The docs site.** Used as an mkdocs hook (``hooks:`` in ``mkdocs.yml``), this
module fills ``docs/changelog.md``: a *Coming next* block built from the
fragments in ``changelog.d/`` with ``towncrier build --draft``, then every
released section.

Relative links in ``CHANGELOG.md`` point into the repository (ADRs, docs pages).
Neither reader is the repository, so both get them rewritten to GitHub URLs at
the tag (Release) or at ``master`` (docs site).

Stdlib only, apart from the hook's ``towncrier`` call, which the ``docs``
dependency group installs.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPO = "raicing-ai/functualize"
TAG = re.compile(r"^v(?P<version>\d+\.\d+\.\d+)(?:rc(?P<rc>[1-9]\d*))?$")
HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\]", re.MULTILINE)
LINK_REF = re.compile(r"^\[(?P<name>[^\]]+)\]: (?P<url>\S+)\s*$", re.MULTILINE)
#: An inline link or image target that is a path in this repository: not a URL,
#: not an anchor, not a mail address.
RELATIVE_LINK = re.compile(r"\]\((?!https?://|#|mailto:)(?P<path>[^)\s]+)\)")
START_MARKER = "<!-- towncrier release notes start -->"
PAGE = "changelog.md"
PAGE_MARKER = "<!-- changelog -->"


class NotesError(Exception):
    """The changelog cannot give notes for this tag."""


def section(changelog: str, version: str) -> str | None:
    """The body under ``## [version]``, up to the next version heading.

    The link-reference block at the bottom of the file is not part of any
    section, so it is cut from the last one.
    """
    headings = list(HEADING.finditer(changelog))
    for index, match in enumerate(headings):
        if match.group("version") != version:
            continue
        start = changelog.index("\n", match.start()) + 1
        end = (
            headings[index + 1].start() if index + 1 < len(headings) else len(changelog)
        )
        body = LINK_REF.sub("", changelog[start:end])
        return body.strip()
    return None


def link_refs(changelog: str) -> dict[str, str]:
    return {m.group("name"): m.group("url") for m in LINK_REF.finditer(changelog)}


def absolutize(markdown: str, base: str) -> str:
    """Rewrite repository-relative link targets to ``base + path``."""
    return RELATIVE_LINK.sub(lambda m: f"]({base}{m.group('path')})", markdown)


def _compare(changelog: str, version: str, tag: str, repo: str) -> str | None:
    """The compare URL from the previous release to ``tag``.

    The link reference for ``version`` names the previous tag. A candidate's
    compare must end at the candidate's own tag: the final's does not exist yet.
    """
    url = link_refs(changelog).get(version)
    if url is None:
        return None
    previous = re.search(r"/compare/(?P<previous>\S+?)\.\.\.", url)
    if previous is None:
        return None
    return f"https://github.com/{repo}/compare/{previous.group('previous')}...{tag}"


def release_notes(changelog: str, tag: str, repo: str = REPO) -> str:
    """The GitHub Release body for ``tag``."""
    match = TAG.match(tag)
    if match is None:
        raise NotesError(f"{tag} is not vX.Y.Z or vX.Y.ZrcN")
    version, rc = match.group("version"), match.group("rc")
    body = section(changelog, version)
    if not body:
        raise NotesError(
            f"CHANGELOG.md has no `## [{version}]` section with entries. "
            f"Run `towncrier build --version {version} --keep` (release Phase 0)."
        )
    parts = []
    if rc is not None:
        parts.append(
            f"**Release candidate {rc} for {version}**, published for testing. "
            f"The notes below are the ones {version} will ship with. Install "
            f"it with `pip install --pre 'functualize[all]=={version}rc{rc}'`."
        )
    parts.append(absolutize(body, f"https://github.com/{repo}/blob/{tag}/"))
    compare = _compare(changelog, version, tag, repo)
    if compare is not None:
        parts.append(f"**Every change since the last release:** {compare}")
    return "\n\n".join(parts) + "\n"


# --- mkdocs hook -------------------------------------------------------------


def coming_next(root: Path = ROOT) -> str:
    """The fragments not yet released, as ``towncrier build --draft`` renders
    them, under a ``## Coming next`` heading."""
    done = subprocess.run(  # noqa: S603 - fixed program, no shell
        [sys.executable, "-m", "towncrier", "build", "--draft", "--version", "next"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    draft = done.stdout
    # Everything before towncrier's own heading is its banner.
    heading = draft.find("## [next]")
    entries = draft[heading:].split("\n", 1)[1].strip() if heading >= 0 else ""
    if not entries or not re.search(r"^### ", entries, re.MULTILINE):
        entries = "Nothing has been merged since the last release."
    return (
        "## Coming next\n\n"
        "!!! note\n"
        "    Merged on `master` and not released yet. The release that ships\n"
        "    these changes may still reword them.\n\n"
        f"{entries}\n"
    )


def released(changelog: str) -> str:
    """Every released section, from the first version heading on."""
    first = HEADING.search(changelog[changelog.find(START_MARKER) :])
    if first is None:
        return ""
    offset = changelog.find(START_MARKER) + first.start()
    return changelog[offset:].strip() + "\n"


def changelog_page(root: Path = ROOT) -> str:
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    body = f"{coming_next(root)}\n{released(changelog)}"
    return absolutize(body, f"https://github.com/{REPO}/blob/master/")


def on_page_markdown(markdown: str, page: Any, **_: Any) -> str:
    if page.file.src_uri != PAGE:
        return markdown
    if PAGE_MARKER not in markdown:
        raise NotesError(f"docs/{PAGE} has lost its {PAGE_MARKER} line")
    return markdown.replace(PAGE_MARKER, changelog_page())


# --- command line ------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    notes = commands.add_parser("release-notes")
    notes.add_argument("--tag", required=True)
    notes.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    notes.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", REPO))
    notes.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    try:
        text = release_notes(
            args.changelog.read_text(encoding="utf-8"), args.tag, args.repo
        )
    except NotesError as error:
        print(error, file=sys.stderr)
        return 1
    if args.out is None:
        sys.stdout.write(text)
    else:
        args.out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
