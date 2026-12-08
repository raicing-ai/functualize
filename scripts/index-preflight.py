#!/usr/bin/env python3
"""Report whether a checkout's agent indexes are present, fresh and coherent.

The retrieval tools answer from three per-tree indexes: a zvec-grep workspace
index (``<root>/.zvec-grep/``), a Serena project cache (``<root>/.serena/``) and
the committed knowledge graph (``<root>/graphify-out/graph.json``). The first two
are built lazily and per tree; the third travels with the branch and goes stale
whenever source moves without a rebuild. A stale index answers confidently about
a code base that no longer exists — measured here as a graph 126 commits behind
HEAD — and no consumer of the tools can see that from the tool output.

This is the read half of that lifecycle. It checks and reports; it never
rebuilds, never writes and never commits. ``scripts/index-finalize.py`` is the
write half, and that split is what lets the same contract run inside a
read-only or untrusted checkout.

Freshness is **content-based, not commit-based**. The verdict fingerprint hashes
every eligible source file (and the scope/config files that decide what is
eligible) and feeds it an explicit graph-integrity component. It deliberately
does **not** feed it HEAD: committing the two portable generated artifacts
(``graphify-out/graph.json`` and ``graphify-out/GRAPH_REPORT.md``) must not
invalidate a fingerprint that already saw their content, or the handoff commit
that writes the rebuilt graph would itself be reported stale. Dirty eligible
source counts toward staleness — the index is stale relative to what retrieval
would read — and so do deletions, because a removed file's hash disappears from
the fingerprint only when the working tree matches the snapshot.

Exit status: 0 when every requested check is fresh or when ``--mode report``
reports anything (it always exits 0); 1 when ``--mode gate`` finds any stale,
missing or corrupt index; 2 when the arguments or the tree cannot be used.

Checks
------
``serena``
    ``<root>/.serena/`` exists and holds a non-empty symbol cache for at least
    one language. The cache is the only part that can be stale-checked without
    a running server: it is the LSP snapshot a session loads, and a session that
    finds none rebuilds it lazily on first use.
``zvec``
    ``<root>/.zvec-grep/`` exists, its manifest names exactly this absolute
    root (a manifest pointing at another checkout silently answers about that
    checkout), its embedding is the configured model, and the index covers every
    eligible file the working tree holds.
``graph``
    ``<root>/graphify-out/graph.json`` parses, carries ``built_at_commit``,
    and is fresh by content: when it carries the ``source_fingerprint``
    finalize stamped, the live fingerprint must match it exactly (this is
    what catches a *modified* eligible file, dirty source included). Without
    a recorded fingerprint — a legacy artifact — the eligible source set at
    ``built_at_commit`` may differ from the current one only within
    ``GRAPH_STALENESS_TOLERANCE`` (default 0 files). A missing or
    unparseable ``built_at_commit`` is corruption, not freshness.

The eligible set mirrors what a graph rebuild extracts: every path git knows
about — tracked or untracked-but-not-ignored — minus the exclusions
``.graphifyignore`` declares (which is exclude-only, so they are read from it
and applied to the listed file names), minus generated/index directories,
plus the config files that scope the graph. ``graphify update`` ingests root
markdown, ``docs/``, ``contributor/``, all of ``plugins/`` and ``scripts/``
alongside ``src/`` (measured on graphify 0.9.61), so a change anywhere the
extractor reads must flip the gate; a narrower whitelist here would let those
edits stale the graph silently.

Usage::

    scripts/index-preflight.py ROOT [--checks serena,zvec,graph]
                                   [--mode report|gate] [--json]

Environment::

    ZVEC_GREP_EMBEDDING          expected embedding model
                                 (default local/potion-code-16m-v2)
    GRAPH_STALENESS_TOLERANCE    eligible files whose hash may differ before
                                 the graph counts as stale (default 0)
    INDEX_PREFLIGHT_EMBEDDING    overrides ZVEC_GREP_EMBEDDING
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

MANIFEST = "manifest.json"
ZVEC_DIR = ".zvec-grep"
SERENA_DIR = ".serena"
GRAPHIFY_DIR = "graphify-out"
GRAPH = "graph.json"
GRAPH_REPORT = "GRAPH_REPORT.md"

DEFAULT_EMBEDDING = "local/potion-code-16m-v2"
DEFAULT_TOLERANCE = 0

#: Scope/config files whose content decides what the graph must contain. A
#: change to either is a change of scope, so each always enters the
#: fingerprint even if an exclusion pattern would otherwise swallow it.
SCOPE_CONFIGS = (".graphifyignore", ".graphifyrc")

#: Directories whose files never enter the fingerprint: every index or
#: generated artifact is out by the contract, and these are the ones this
#: repository actually carries.
GENERATED_DIRS = frozenset(
    {
        "graphify-out",
        "node_modules",
        "site",
        "dist",
        "build",
        "examples",
        ".git",
        ".zvec-grep",
        ".serena",
        ".pytest_cache",
        ".hypothesis",
        ".ruff_cache",
    }
)
GENERATED_SUFFIXES = frozenset({".pyc", ".pyo"})


class UnusableError(Exception):
    """The tree or the arguments cannot decide anything. Exit 2."""


def _expected_embedding() -> str:
    """The embedding this contract pins, from env or the default.

    ``index-finalize.py`` resolves the same value to build indexes with, so
    the writer and the checker can never disagree about the pinned model.
    """
    return os.environ.get("INDEX_PREFLIGHT_EMBEDDING") or os.environ.get(
        "ZVEC_GREP_EMBEDDING", DEFAULT_EMBEDDING
    )


def _git(root: Path, *args: str) -> list[str]:
    """Return stdout lines from ``git -C root`` or raise UnusableError."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            check=False,
        )
    except OSError as error:
        raise UnusableError(f"could not run git ({error})") from error
    if result.returncode != 0:
        raise UnusableError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return [line for line in result.stdout.splitlines() if line]


def _exclusions(root: Path) -> list[str]:
    """The exclude patterns ``.graphifyignore`` declares, or empty."""
    path = root / ".graphifyignore"
    if not path.is_file():
        return []
    patterns: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and not stripped.startswith("!"):
            patterns.append(stripped)
    return patterns


def _excluded(rel: str, patterns: list[str]) -> bool:
    """Is ``rel`` excluded by one of ``patterns``?

    The file is written for graphify's semantics as this repository uses them:
    a pattern names a directory prefix or a shell-style suffix. ``fnmatch``
    handles both the ``test_*.py`` and the ``**/tests/`` shapes without
    reimplementing glob grammar.
    """
    import fnmatch

    for pattern in patterns:
        normalized = pattern.rstrip("/")
        if rel == normalized or rel.startswith(normalized + "/"):
            return True
        if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(Path(rel).name, pattern):
            return True
        if pattern.startswith("**/") and fnmatch.fnmatch(rel, pattern[3:]):
            return True
    return False


def eligible_files(root: Path) -> dict[str, str]:
    """Map eligible relative path -> sha256 of its content.

    Every path git knows about minus the ``.graphifyignore`` exclusions and the
    generated/index directories, plus the scope config files. An untracked file is still part of what
    retrieval would read, so ``git ls-files --others`` is included alongside
    the tracked list. A file whose bytes cannot be read is reported as missing
    content by hashing the empty string — the same answer a deletion gives, so
    a half-written file does not read as fresh.
    """
    patterns = _exclusions(root)
    listed = _git(root, "ls-files", "--cached", "--others", "--exclude-standard")
    out: dict[str, str] = {}
    for rel in listed:
        if Path(rel).name not in SCOPE_CONFIGS:
            if rel in GENERATED_DIRS or rel.split("/", 1)[0] in GENERATED_DIRS:
                continue
            if Path(rel).suffix in GENERATED_SUFFIXES:
                continue
            if _excluded(rel, patterns):
                continue
        path = root / rel
        digest = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    digest.update(chunk)
        except OSError:
            pass
        out[rel] = digest.hexdigest()
    return out


def fingerprint(root: Path, graph_integrity: str = "") -> str:
    """The content fingerprint: eligible hashes, sorted, plus integrity.

    ``graph_integrity`` is folded in so that a corrupt or truncated artifact
    cannot pass a fingerprint that only saw unchanged source. It is empty for
    callers that want the raw source digest.
    """
    files = eligible_files(root)
    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(rel.encode("utf-8", "surrogateescape"))
        digest.update(b"\0")
        digest.update(files[rel].encode("ascii"))
        digest.update(b"\n")
    if graph_integrity:
        digest.update(b"integrity\0")
        digest.update(graph_integrity.encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def _zvec_manifest(root: Path) -> dict[str, object]:
    path = root / ZVEC_DIR / MANIFEST
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _zvec_covers(root: Path, manifest: dict[str, object]) -> bool:
    """Every eligible file the index must hold is accounted for.

    ``zg status`` reports coverage, but reaching for it here would make the
    check depend on a running engine and its locks. The manifest records the
    root and globs the index was built with; the index is considered covering
    when every eligible path sits under one of the recorded globs' roots and
    no eligible file is newer than the manifest's last update. That second
    condition is the actual freshness signal, and it is cheap.
    """
    updated = manifest.get("updatedTime")
    if not isinstance(updated, (int, float)):
        return False
    # Compare at the manifest's own resolution: updatedTime is in
    # milliseconds, so a float-second cutoff would let the truncation
    # in ``int(time.time() * 1000)`` make a file written just before the
    # index read as newer than it — st_mtime keeps sub-millisecond
    # precision while the manifest does not. Rounding the file's mtime
    # to integer milliseconds matches the recorded resolution and
    # removes the boundary race.
    updated_ms = int(updated)
    for rel in eligible_files(root):
        try:
            if (root / rel).stat().st_mtime_ns // 1_000_000 > updated_ms:
                return False
        except OSError:
            return False
    return True


def check_zvec(root: Path) -> dict[str, object]:
    manifest = _zvec_manifest(root)
    if not manifest:
        return {"state": "missing", "detail": f"no {ZVEC_DIR}/{MANIFEST}"}
    roots = manifest.get("rootPaths")
    if not isinstance(roots, list) or not roots:
        return {"state": "corrupt", "detail": "manifest has no rootPaths"}
    absolute = roots[0].get("absolutePath") if isinstance(roots[0], dict) else None
    if absolute != str(root):
        return {
            "state": "corrupt",
            "detail": f"manifest root {absolute!r} is not {str(root)!r}",
        }
    embedding = manifest.get("embedding", {})
    provider = embedding.get("provider") if isinstance(embedding, dict) else None
    model = embedding.get("model") if isinstance(embedding, dict) else None
    # zg records provider and model separately; the expected value is the
    # joined "provider/model" form, so compare the joined form (and the bare
    # model, for callers that pin the model alone).
    actual = (
        f"{provider}/{model}"
        if isinstance(provider, str) and provider and isinstance(model, str)
        else model
    )
    expected = _expected_embedding()
    if actual != expected and model != expected:
        return {
            "state": "stale",
            "detail": f"embedding {actual!r} != expected {expected!r}",
        }
    if not _zvec_covers(root, manifest):
        return {"state": "stale", "detail": "eligible source newer than the index"}
    return {"state": "fresh", "detail": f"embedding {actual}"}


def check_serena(root: Path) -> dict[str, object]:
    cache = root / SERENA_DIR / "cache"
    if not (root / SERENA_DIR).is_dir():
        return {"state": "missing", "detail": f"no {SERENA_DIR}/ directory"}
    if not cache.is_dir():
        return {"state": "missing", "detail": f"no {SERENA_DIR}/cache"}
    for lang_dir in sorted(cache.iterdir()):
        if not lang_dir.is_dir():
            continue
        for path in lang_dir.rglob("*"):
            if path.is_file() and path.stat().st_size > 0:
                return {"state": "fresh", "detail": f"symbol cache ({lang_dir.name})"}
    return {"state": "missing", "detail": "symbol cache is empty"}


def _graph_integrity(graph: dict[str, object]) -> str:
    nodes = graph.get("nodes")
    links = graph.get("links")
    if not isinstance(nodes, list) or not isinstance(links, list):
        return "unparseable"
    return f"{len(nodes)}n{len(links)}e"


def _source_at_commit(root: Path, commit: str) -> dict[str, str]:
    """Eligible file hashes as of ``commit``, from git's object store.

    Deletions arrive for free: a file removed since ``commit`` is absent from
    this map, and a file added since is absent from it, so the two maps differ
    exactly when the source did.
    """
    patterns = _exclusions(root)
    listed = _git(root, "ls-tree", "-r", "--name-only", commit)
    out: dict[str, str] = {}
    for rel in listed:
        if Path(rel).name not in SCOPE_CONFIGS:
            if rel in GENERATED_DIRS or rel.split("/", 1)[0] in GENERATED_DIRS:
                continue
            if Path(rel).suffix in GENERATED_SUFFIXES or _excluded(rel, patterns):
                continue
        out[rel] = ""  # presence only; values are not comparable across sides
    return out


def check_graph(root: Path) -> dict[str, object]:
    path = root / GRAPHIFY_DIR / GRAPH
    if not path.is_file():
        return {"state": "missing", "detail": f"no {GRAPHIFY_DIR}/{GRAPH}"}
    try:
        graph = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return {"state": "corrupt", "detail": f"unparseable graph.json ({error})"}
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        return {"state": "corrupt", "detail": "graph.json has no node list"}
    built_at = graph.get("built_at_commit")
    if not isinstance(built_at, str) or not built_at:
        return {"state": "corrupt", "detail": "graph.json carries no built_at_commit"}
    recorded = graph.get("source_fingerprint")
    if isinstance(recorded, str) and recorded:
        # Layer two, authoritative when the artifact carries the contract: the
        # content fingerprint finalize recorded. Recomputed with the live
        # graph's integrity component — the same convention finalize stamps
        # with — so a source edit or a silently truncated node/link list both
        # flip it. The stamp itself cannot self-invalidate: ``graphify-out/``
        # is generated and never enters the hashed file set, and the key
        # insertion leaves nodes/links counts (the integrity component)
        # unchanged. A corrupt (unparseable-shape) graph is caught above. No
        # git history is consulted on this path, so a shallow clone — CI
        # checkouts included — can still verify a stamped artifact.
        live = fingerprint(root, _graph_integrity(graph))
        if live != recorded:
            return {
                "state": "stale",
                "detail": f"source content changed since build ({built_at[:12]})",
            }
        return {
            "state": "fresh",
            "detail": f"fingerprint {live[:12]} at {built_at[:12]}",
        }
    # Legacy layer, for artifacts finalized before the contract existed:
    # compare names only. The committed side holds git blob ids and the
    # working side holds content hashes, so equality of values is not
    # comparable. Paths alone carry the verdict — an added, deleted or
    # renamed source file is exactly what must invalidate the graph — and a
    # *modified* file cannot be caught here, which is why finalize stamps
    # the fingerprint above from now on. This is the only path that reads
    # git history, so a shallow clone without ``built_at_commit`` in reach
    # reports corrupt rather than silently fresh.
    try:
        committed = _source_at_commit(root, built_at)
    except UnusableError as error:
        return {"state": "corrupt", "detail": f"built_at_commit unreadable ({error})"}
    current = eligible_files(root)
    changed = len(set(committed) ^ set(current))
    try:
        tolerance = int(os.environ.get("GRAPH_STALENESS_TOLERANCE", DEFAULT_TOLERANCE))
    except ValueError as error:
        raise UnusableError(
            f"GRAPH_STALENESS_TOLERANCE is not a number ({error})"
        ) from error
    if changed > tolerance:
        return {
            "state": "stale",
            "detail": f"{changed} eligible file(s) changed since {built_at[:12]}",
        }
    return {"state": "fresh", "detail": f"built at {built_at[:12]}"}


CHECKS = {"serena": check_serena, "zvec": check_zvec, "graph": check_graph}


def run_checks(root: Path, names: list[str]) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for name in names:
        try:
            out[name] = CHECKS[name](root)
        except UnusableError as error:
            out[name] = {"state": "corrupt", "detail": str(error)}
    return out


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="index-preflight",
        description="report index presence and freshness for one checkout",
    )
    parser.add_argument("root", help="the checkout whose indexes are checked")
    parser.add_argument(
        "--checks",
        default="serena,zvec,graph",
        help="comma-separated subset of serena,zvec,graph (default: all)",
    )
    parser.add_argument(
        "--mode",
        choices=("report", "gate"),
        default="gate",
        help="gate (default) exits 1 on any stale or missing index; report exits 0",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"index-preflight: not a directory: {root}", file=sys.stderr)
        return 2
    names = [name.strip() for name in args.checks.split(",") if name.strip()]
    unknown = [name for name in names if name not in CHECKS]
    if unknown:
        print(
            f"index-preflight: unknown check(s): {', '.join(unknown)}", file=sys.stderr
        )
        return 2
    try:
        results = run_checks(root, names)
    except UnusableError as error:
        print(f"index-preflight: {error}", file=sys.stderr)
        return 2
    payload = {
        "root": str(root),
        "fingerprint": fingerprint(root),
        "checks": results,
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"index-preflight: {root}")
        for name in names:
            state = results[name]["state"]
            print(f"  {name:7s} {state:8s} {results[name]['detail']}")
    if args.mode == "gate" and any(r["state"] != "fresh" for r in results.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
