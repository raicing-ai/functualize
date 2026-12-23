#!/usr/bin/env python3
"""Check a release tag against the tree, and stamp a release candidate's version.

    python .github/scripts/release_version.py check --tag v0.6.0rc1
    python .github/scripts/release_version.py stamp --tag v0.6.0rc1

A release tag is either a final, ``vX.Y.Z``, or a release candidate,
``vX.Y.ZrcN``. Both point at a tree whose version declarations say ``X.Y.Z``:
the version bump rides the feature PR that carries the cut (the release skill,
Phase 0), and nothing is committed between a candidate and its final. So the
same commit can be tagged ``v0.6.0rc1`` and later ``v0.6.0``, and the final
ships exactly the tree that was tested as the candidate.

The candidate's version therefore cannot come from the tree. ``stamp`` writes
it into the checkout the release workflow builds from -- every workspace
``pyproject.toml`` and ``__version__`` -- and never into a commit. Without it
the candidate's wheels would carry the final's version, PyPI would hold
``X.Y.Z`` before anyone had tested it, and ``__version__`` (which
``self update`` compares against the latest release) would claim to be the
final already.

``check`` is what both commands run first, and it refuses:

1. a tag that is neither form (``v0.6.0-rc1``, ``v0.6.0a1``, ``0.6.0``);
2. a tree whose declarations disagree with each other -- the lockstep rule;
3. a tag whose ``X.Y.Z`` is not the tree's version. Without this the workflow
   published whatever the tree said under whatever the tag said;
4. a first-party ``functualize`` requirement that does not admit the version
   being released. A plugin floor of ``>=0.6.0`` excludes ``0.6.0rc1`` (a
   pre-release sorts below its final), so the candidate's plugins could not be
   installed beside its core -- the release skill's step 4 says to set
   ``>=X.Y.0rc1`` at a minor bump, and this is where forgetting it shows up.

Exit 0 when everything holds, 1 with every problem listed otherwise. ``stamp``
prints the version it wrote, for the workflow to pass on.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

try:
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.version import Version
except ImportError:  # pragma: no cover - the workflow runs this with packaging
    sys.exit(
        "release_version.py needs `packaging`: "
        "uv run --no-project --with packaging python .github/scripts/release_version.py"
    )

ROOT = Path(__file__).resolve().parents[2]

#: ``vX.Y.Z`` or ``vX.Y.ZrcN``. Nothing else: no ``a``/``b``/``dev``/``post``,
#: no separator before ``rc`` and no leading zero on N. PEP 440 would normalise
#: ``v0.6.0-rc1`` to the same version, but the tag is also a GitHub release
#: name and a directory in people's notes, and one spelling is easier to find.
TAG = re.compile(r"^v(?P<base>\d+\.\d+\.\d+)(?:rc(?P<rc>[1-9]\d*))?$")

_PYPROJECT_VERSION = re.compile(r'^version = "(?P<v>[^"]+)"$', re.MULTILINE)
_DUNDER_VERSION = re.compile(r'^__version__ = "(?P<v>[^"]+)"$', re.MULTILINE)


class ReleaseError(Exception):
    """One or more reasons the tag cannot be released from this tree."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Tag:
    """A parsed release tag."""

    base: str
    rc: int | None

    @property
    def version(self) -> str:
        """The PEP 440 version this tag releases."""
        return self.base if self.rc is None else f"{self.base}rc{self.rc}"

    @property
    def is_candidate(self) -> bool:
        return self.rc is not None


def parse_tag(tag: str) -> Tag:
    """``v0.6.0rc1`` -> ``Tag("0.6.0", 1)``; refuses every other spelling."""
    match = TAG.match(tag)
    if match is None:
        raise ReleaseError(
            [
                f"tag {tag!r} is not a release tag: expected vX.Y.Z or vX.Y.ZrcN "
                "(for example v0.6.0 or v0.6.0rc1)"
            ]
        )
    rc = match.group("rc")
    return Tag(base=match.group("base"), rc=int(rc) if rc else None)


def version_sites(root: Path) -> list[Path]:
    """Every file that declares the release version.

    Found, not listed: the root project, every workspace member
    (``plugins/*/*`` -- the members glob in the root ``pyproject.toml``), and
    ``__version__``. A plugin added later is a site without anyone editing
    this file.
    """
    sites = [root / "pyproject.toml"]
    sites += sorted(root.glob("plugins/*/*/pyproject.toml"))
    sites.append(root / "src" / "functualize" / "__init__.py")
    return sites


def _pattern(path: Path) -> re.Pattern[str]:
    return _DUNDER_VERSION if path.suffix == ".py" else _PYPROJECT_VERSION


def read_version(path: Path) -> str | None:
    """The version ``path`` declares, or None if it declares none."""
    match = _pattern(path).search(path.read_text(encoding="utf-8"))
    return match.group("v") if match else None


def _first_party_requirements(root: Path) -> list[tuple[Path, str]]:
    """Every ``functualize`` requirement a workspace member publishes."""
    found: list[tuple[Path, str]] = []
    for path in sorted(root.glob("plugins/*/*/pyproject.toml")):
        project = tomllib.loads(path.read_text(encoding="utf-8")).get("project", {})
        groups = [project.get("dependencies", [])]
        groups += list(project.get("optional-dependencies", {}).values())
        for group in groups:
            for raw in group:
                try:
                    requirement = Requirement(raw)
                except InvalidRequirement:
                    continue
                if requirement.name == "functualize":
                    found.append((path, raw))
    return found


def check(root: Path, tag: Tag) -> None:
    """Raise ``ReleaseError`` listing every reason ``tag`` cannot ship."""
    problems: list[str] = []

    declared: dict[Path, str | None] = {p: read_version(p) for p in version_sites(root)}
    missing = [p for p, v in declared.items() if v is None]
    for path in missing:
        problems.append(f"{path.relative_to(root)}: declares no version")

    versions = {v for v in declared.values() if v is not None}
    if len(versions) > 1:
        listing = ", ".join(
            f"{p.relative_to(root)}={v}" for p, v in declared.items() if v is not None
        )
        problems.append(f"version declarations disagree: {listing}")
    elif versions:
        (tree,) = versions
        if tree != tag.base:
            problems.append(
                f"tag v{tag.version} releases {tag.base}, but the tree declares {tree}. "
                f"Tag the commit that carries the {tag.base} bump."
            )

    released = Version(tag.version)
    for path, raw in _first_party_requirements(root):
        specifier = Requirement(raw).specifier
        if not specifier.contains(released, prereleases=True):
            hint = (
                f" At a minor or major bump the floor is >={tag.base}rc1 "
                "(release skill, Phase 0 step 4)."
                if tag.is_candidate
                else ""
            )
            problems.append(
                f"{path.relative_to(root)}: {raw!r} does not admit {tag.version}.{hint}"
            )

    if problems:
        raise ReleaseError(problems)


def stamp(root: Path, tag: Tag) -> list[Path]:
    """Write the candidate's version into every site. A final writes nothing.

    Checks first, so a stamped tree is always one ``check`` accepted. Returns
    the files it rewrote.
    """
    check(root, tag)
    if not tag.is_candidate:
        return []
    written: list[Path] = []
    for path in version_sites(root):
        pattern = _pattern(path)
        text = path.read_text(encoding="utf-8")
        new, count = pattern.subn(
            lambda m: m.group(0).replace(m.group("v"), tag.version), text, count=1
        )
        if count != 1:  # pragma: no cover - check() already found the version
            raise ReleaseError([f"{path.relative_to(root)}: version not found"])
        path.write_text(new, encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["check", "stamp"])
    parser.add_argument("--tag", required=True, help="the release tag, e.g. v0.6.0rc1")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        tag = parse_tag(args.tag)
        if args.command == "check":
            check(args.root, tag)
            print(f"{args.tag}: releases {tag.version} from this tree.")
        else:
            written = stamp(args.root, tag)
            for path in written:
                print(
                    f"stamped {path.relative_to(args.root)} -> {tag.version}",
                    file=sys.stderr,
                )
            print(tag.version)
    except ReleaseError as exc:
        for problem in exc.problems:
            print(f"::error::{problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
