#!/usr/bin/env python3
"""Classify a pull request's range into the lane `ci.yml` runs, and select the
tests the doc-tests lane runs.

Called by the `spec-only-change` job and by `test-fast`; stdlib only, because
the gate runs before any dependency is installed.

    ci_lanes.py classify     changed paths on stdin, one per line; prints the
                             gate's range outputs as `key=value` lines for
                             `$GITHUB_OUTPUT`
    ci_lanes.py doc-tests    prints the test files the doc-tests lane runs, one per line, sorted; exits 1 on an empty
                             selection

Three lanes are decided here. The fourth, the final artifact-cleanup commit,
is a property of the head commit alone and stays in the workflow.

- **no_code** — every path is on `NO_CODE`: workflow YAML, root markdown,
  LICENSE, NOTICE, the changelog fragments in `changelog.d/`, and the two
  committed knowledge-graph artifacts. The heavy
  jobs skip. `index-freshness` runs on every lane, so a graph-only refresh is
  still checked against the source it claims to describe.
- **doc_tests** — every path is on `NO_CODE` or is a documentation page
  (`docs/**`, `contributor/**/*.md`), and at least one is a page. A few tests
  read those pages — the code map, the config reference, the parameter
  tables — so `test-fast` runs exactly the files `doc_tests()` selects and the
  other heavy jobs skip.
- **full** — anything else, including an empty or unreadable range. Both
  outputs false. A path the lists do not name is code until someone adds it.

The rule a reviewer has to hold: a lane that skips a test which could fail is
the one unacceptable outcome. So both lists are allowlists, the patterns are
anchored, and a path git quotes (an unusual character) matches neither and
lands in the full lane.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

#: Paths that run no test. `graphify-out/` is named file by file: those two are
#: the only portable artifacts `scripts/index-finalize.py` commits, and a new
#: file in that directory is unknown until someone says otherwise.
#:
#: Root markdown stays here although three `tests/spec/` files read
#: `AGENTS.md` or `CONTRIBUTING.md`: moving it is a separate decision.
#:
#: `changelog.d/*.md` are the changelog fragments (ADR-051), which only
#: towncrier reads. The `changelog-fragment` workflow collates them on every
#: pull request, so a fragment that does not parse is still caught.
NO_CODE = re.compile(
    r"^(\.github/workflows/.+"
    r"|[^/]+\.md"
    r"|changelog\.d/[^/]+\.md"
    r"|LICENSE"
    r"|NOTICE"
    r"|graphify-out/graph\.json"
    r"|graphify-out/GRAPH_REPORT\.md)$"
)

#: Documentation pages: read by a handful of tests, never by shipped code.
#: Everything under `docs/` (pages, images, styles: the mkdocs input), and the
#: contributor tree's markdown only; the diagram JSON beside it is unknown and
#: runs the full lane.
DOC_PAGE = re.compile(r"^(docs/.+|contributor/.+\.md)$")

#: A string literal that names a documentation tree as a path: `"docs"` or
#: `"contributor"` as a join segment, or `"docs/..."` / `"contributor/..."`
#: with no whitespace before the closing quote. A prose mention in a docstring
#: or an assertion message does not match, because such a mention reads
#: nothing. `"docs"` also matches the dependency group of that name, which
#: over-selects a test or two and never under-selects one.
DOC_PATH_LITERAL = re.compile(r"""["'](?:docs|contributor)(?:/[^"'\s]*)?["']""")


def classify(paths: Iterable[str]) -> dict[str, bool]:
    """The gate's range outputs for one pull request's changed paths."""
    changed = [path for path in (p.strip() for p in paths) if path]
    no_code = bool(changed) and all(NO_CODE.match(path) for path in changed)
    doc_tests = (
        bool(changed)
        and not no_code
        and all(NO_CODE.match(path) or DOC_PAGE.match(path) for path in changed)
    )
    return {
        "no_code": no_code,
        "doc_tests": doc_tests,
        # The docs site's Changelog page is built from CHANGELOG.md and the
        # fragments, so both count as docs input here.
        "docs_or_workflows": any(
            path.startswith(("docs/", ".github/workflows/", "changelog.d/"))
            or path == "CHANGELOG.md"
            for path in changed
        ),
        "workflows_changed": any(
            path.startswith(".github/workflows/") for path in changed
        ),
    }


def reads_doc_tree(source: str) -> bool:
    """Whether a module's source names a documentation tree as a path."""
    return bool(DOC_PATH_LITERAL.search(source))


def doc_tests(root: Path = ROOT) -> list[str]:
    """Every test file, in the root suite or a plugin's own suite, that names a
    documentation tree as a path.

    Selection is by text, so a new test that opens a page joins the lane by
    writing the path it opens. A helper module that builds the path for a test
    elsewhere would escape it, which is what `tests/spec/test_ci_lanes.py`
    refuses. Plugin suites count because two of them check `docs/` pages
    about their plugin; `test-fast` runs each plugin's files in that plugin's
    own pytest invocation, as the plugin jobs do.
    """
    suites = [root / "tests", *sorted((root / "plugins").glob("*/*/tests"))]
    selected = []
    for suite in suites:
        for path in sorted(suite.rglob("test_*.py")):
            if reads_doc_tree(path.read_text(encoding="utf-8")):
                selected.append(path.relative_to(root).as_posix())
    return selected


def main(argv: list[str]) -> int:
    if argv == ["classify"]:
        for key, value in classify(sys.stdin.read().splitlines()).items():
            print(f"{key}={'true' if value else 'false'}")
        return 0
    if argv == ["doc-tests"]:
        selected = doc_tests()
        if not selected:
            print("ci_lanes: no test names a documentation tree", file=sys.stderr)
            return 1
        print("\n".join(selected))
        return 0
    print("usage: ci_lanes.py classify|doc-tests", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
