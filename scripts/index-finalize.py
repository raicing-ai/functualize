#!/usr/bin/env python3
"""Rebuild a checkout's agent indexes and publish the portable graph artifacts.

This is the write half of the index lifecycle ``scripts/index-preflight.py``
describes. It rebuilds only what is stale (or everything, under ``--force``),
stamps the graph artifact with the freshness contract, and — when asked —
commits exactly the two portable artifacts so the rebuilt knowledge graph
travels with the branch while every per-tree cache stays local.

Targets
-------
``graph``
    ``graphify update ROOT --no-cluster`` then
    ``graphify cluster-only ROOT --no-label --no-viz`` (code extraction, no
    paid labels), run with ``GRAPHIFY_VIZ_NODE_LIMIT=12000`` and
    ``PYTHONHASHSEED=0`` so a rebuild is reproducible and node-level. After the
    rebuild the artifact is stamped in place, with a surgical key insertion so
    the diff carries the stamp and nothing else:

    - ``built_at_commit`` — backfilled from ``git rev-parse HEAD`` only when
      graphify did not stamp it itself;
    - ``source_fingerprint`` — the content fingerprint of the eligible source
      set plus the graph's integrity component (node/link counts), which is
      what ``index-preflight.py`` compares against later. ``graphify-out/`` is
      generated and never enters the hashed set, so the stamp cannot
      self-invalidate.

``zvec``
    ``zg index ROOT --embedding <model>``; with an existing manifest the run
    passes ``--rebuild`` so the rebuilt index is coherent rather than
    incremental. The model comes from the same resolution the checker uses
    (``INDEX_PREFLIGHT_EMBEDDING`` > ``ZVEC_GREP_EMBEDDING`` > the default),
    so writer and checker cannot diverge.

``serena``
    ``uvx --from git+https://github.com/oraios/serena serena project index
    ROOT --name <basename> --ls python --ls bash`` — a local symbol cache
    build. Local-only: never committed.

After every rebuild the corresponding preflight check runs again and its
verdict — not the tool's exit status — is the reported outcome.

Modes
-----
Default: rebuild stale targets in place, write nothing else.
``--read-only``
    Plan only: report what each stale target would run. Zero writes, zero
    commits (read-only runs must not touch tracked state). Always exits 0
    unless the tree itself is unusable.
``--commit``
    After the targets run, stage EXACTLY ``graphify-out/graph.json`` and
    ``graphify-out/GRAPH_REPORT.md`` and create one handoff commit. Nothing
    else is ever staged: ``.zvec-grep/``, ``.serena/``, memories and
    ``graphify-out/{cache,manifest.json}`` are local state. With
    ``--read-only``, commit is ignored. When the stage set is empty the commit
    is skipped and reported as such.

Exit status: 0 when every requested target ends fresh (or planned, in
read-only mode); 1 when a rebuild fails or a check still reports stale,
missing or corrupt afterwards; 2 when the arguments or the tree cannot be
used.

Usage::

    scripts/index-finalize.py ROOT [--targets graph,zvec,serena]
                                   [--read-only] [--commit] [--force] [--json]

Environment::

    INDEX_PREFLIGHT_EMBEDDING    expected embedding model (see preflight)
    ZVEC_GREP_EMBEDDING          fallback embedding model
    INDEX_FINALIZE_GRAPHIFY      command prefix replacing ``graphify``
    INDEX_FINALIZE_ZG            command prefix replacing ``zg``
    INDEX_FINALIZE_SERENA        command prefix replacing the ``uvx ...``
                                 serena invocation

The command-prefix overrides exist so tests (and other repositories adopting
this contract) can substitute stub or pinned tool builds without touching the
code. They are split with shell-like quoting. The contract itself is
repository-agnostic: ROOT is a parameter, every path is derived from it, and
nothing here names a machine or a checkout.

Commits made by this script follow the repository's conventional-commit rules
and never name a tracker, a run or an agent; pass ``--commit-message`` to
choose the subject.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

GRAPHIFY_ENV = {"GRAPHIFY_VIZ_NODE_LIMIT": "12000", "PYTHONHASHSEED": "0"}
DEFAULT_COMMIT_MESSAGE = "chore(index): refresh committed knowledge graph artifacts"
PORTABLE_ARTIFACTS = ("graphify-out/graph.json", "graphify-out/GRAPH_REPORT.md")


def _load_preflight() -> object:
    """The sibling checker module, loaded out-of-tree under a name of its own.

    Shared helpers (``eligible_files``, ``fingerprint``, ``_graph_integrity``,
    ``_expected_embedding``, ``_git``, the check functions and the path
    constants) live there and are imported here — writer and checker must not
    drift apart, so there is exactly one implementation.
    """
    name = "_fz_index_preflight"
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().with_name("index-preflight.py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        del sys.modules[name]
        raise
    return module


pf = _load_preflight()


class TargetFailureError(Exception):
    """A rebuild command failed; carries the detail reported to the caller."""


def _tool_command(env_var: str, default: str) -> list[str]:
    override = os.environ.get(env_var)
    return shlex.split(override) if override else shlex.split(default)


def _run_tool(cmd: list[str], root: Path) -> None:
    """Run one rebuild command to completion; raise on non-zero exit."""
    env = dict(os.environ)
    if Path(cmd[0]).name == "graphify":
        env.update(GRAPHIFY_ENV)
    try:
        result = subprocess.run(
            [*cmd], cwd=root, env=env, capture_output=True, text=True
        )
    except OSError as error:
        raise TargetFailureError(f"could not run {cmd[0]} ({error})") from error
    if result.returncode != 0:
        tail = [ln for ln in result.stderr.splitlines() if ln.strip()]
        detail = tail[-1] if tail else f"exit {result.returncode}"
        raise TargetFailureError(f"{' '.join(cmd)} failed: {detail}")


def _verdict(check: object, root: Path) -> dict[str, object]:
    try:
        return check(root)  # type: ignore[operator]
    except pf.UnusableError as error:
        return {"state": "corrupt", "detail": str(error)}


def _stamp_graph(root: Path) -> dict[str, str]:
    """Insert the freshness-contract keys into graph.json, surgically.

    The artifact is megabytes of generated JSON; a parse-and-rewrite round
    trip would churn its whole format for a two-line diff. Instead the keys
    are inserted (or their values replaced) textually and the result is
    re-parsed and compared, so a failed surgery raises instead of publishing
    a graph whose recorded fingerprint is wrong.
    """
    path = root / pf.GRAPHIFY_DIR / pf.GRAPH
    try:
        text = path.read_text(encoding="utf-8")
        graph = json.loads(text)
    except (OSError, json.JSONDecodeError) as error:
        raise TargetFailureError(
            f"graph.json unreadable after rebuild ({error})"
        ) from error
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        raise TargetFailureError("graph.json has no node list after rebuild")
    keys: dict[str, str] = {}
    built_at = graph.get("built_at_commit")
    if not isinstance(built_at, str) or not built_at:
        head = pf._git(root, "rev-parse", "HEAD")
        if not head:
            raise TargetFailureError("cannot resolve HEAD to stamp built_at_commit")
        keys["built_at_commit"] = head[0]
    keys["source_fingerprint"] = pf.fingerprint(root, pf._graph_integrity(graph))
    for key, value in keys.items():
        dumped = json.dumps(value)
        if re.search(rf'"{re.escape(key)}"\s*:', text):
            text = re.sub(
                rf'("{re.escape(key)}"\s*:\s*)"(?:[^"\\]|\\.)*"',
                lambda m, _d=dumped: m.group(1) + _d,
                text,
                count=1,
            )
        else:
            at = text.index("{") + 1
            text = text[:at] + f'\n  "{key}": {dumped},\n  ' + text[at:]
    path.write_text(text, encoding="utf-8")
    try:
        check = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise TargetFailureError(f"stamp broke graph.json ({error})") from error
    for key, value in keys.items():
        if not isinstance(check, dict) or check.get(key) != value:
            raise TargetFailureError(f"could not stamp {key} into graph.json")
    return keys


def _rebuild_graph(root: Path) -> str:
    graphify = _tool_command("INDEX_FINALIZE_GRAPHIFY", "graphify")
    for args in (
        ("update", str(root), "--no-cluster"),
        ("cluster-only", str(root), "--no-label", "--no-viz"),
    ):
        _run_tool([*graphify, *args], root)
    stamped = _stamp_graph(root)
    return f"stamped {', '.join(sorted(stamped))}"


def _rebuild_zvec(root: Path) -> str:
    zg = _tool_command("INDEX_FINALIZE_ZG", "zg")
    args = ["index", str(root)]
    if (root / pf.ZVEC_DIR / pf.MANIFEST).is_file():
        args.append("--rebuild")
    args += ["--embedding", pf._expected_embedding()]
    _run_tool([*zg, *args], root)
    return f"zg {' '.join(args[1:])}"


def _rebuild_serena(root: Path) -> str:
    serena = _tool_command(
        "INDEX_FINALIZE_SERENA",
        "uvx --from git+https://github.com/oraios/serena serena",
    )
    args = [
        "project",
        "index",
        str(root),
        "--name",
        root.name,
        "--ls",
        "python",
        "--ls",
        "bash",
    ]
    _run_tool([*serena, *args], root)
    return f"serena {' '.join(args[:2])} {root.name}"


def _planned_graph(root: Path) -> list[str]:
    graphify = _tool_command("INDEX_FINALIZE_GRAPHIFY", "graphify")
    return [
        " ".join([*graphify, "update", str(root), "--no-cluster"]),
        " ".join([*graphify, "cluster-only", str(root), "--no-label", "--no-viz"]),
        "stamp graph.json with built_at_commit + source_fingerprint",
    ]


def _planned_zvec(root: Path) -> list[str]:
    zg = _tool_command("INDEX_FINALIZE_ZG", "zg")
    args = ["index", str(root)]
    if (root / pf.ZVEC_DIR / pf.MANIFEST).is_file():
        args.append("--rebuild")
    args += ["--embedding", pf._expected_embedding()]
    return [" ".join([*zg, *args])]


def _planned_serena(root: Path) -> list[str]:
    serena = _tool_command(
        "INDEX_FINALIZE_SERENA",
        "uvx --from git+https://github.com/oraios/serena serena",
    )
    return [
        " ".join([*serena, "project", "index", str(root), "--name", root.name]),
    ]


TARGETS: dict[str, tuple[object, object, object]] = {
    "graph": (pf.check_graph, _rebuild_graph, _planned_graph),
    "zvec": (pf.check_zvec, _rebuild_zvec, _planned_zvec),
    "serena": (pf.check_serena, _rebuild_serena, _planned_serena),
}


def _commit(root: Path, message: str) -> dict[str, object]:
    """Stage exactly the portable artifacts and commit them, if they changed.

    Refuses when eligible source is dirty: the stamp records the fingerprint of
    the tree as it stands, so a change left uncommitted here would be described
    by a fingerprint that never matches any commit — and the next preflight
    gate would flag the very artifacts this just published. Commit the source
    first, then finalize.
    """
    dirty = [
        line.split(None, 1)[1]
        for line in pf._git(root, "status", "--porcelain", "--untracked-files=all")
        if len(line.split(None, 1)) == 2
    ]
    offenders = [rel for rel in dirty if rel.strip('"') not in PORTABLE_ARTIFACTS]
    if offenders:
        raise pf.UnusableError(
            "eligible source is dirty; commit source before finalizing "
            f"({', '.join(sorted(offenders)[:5])}"
            f"{', …' if len(offenders) > 5 else ''})"
        )
    pf._git(root, "add", "--", *PORTABLE_ARTIFACTS)
    staged = pf._git(root, "diff", "--cached", "--name-only")
    if not staged:
        return {"state": "nothing", "detail": "portable artifacts unchanged"}
    pf._git(root, "commit", "-m", message)
    head = pf._git(root, "rev-parse", "HEAD")
    return {
        "state": "committed",
        "detail": f"{len(staged)} artifact(s)",
        "sha": head[0],
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="index-finalize",
        description="rebuild stale agent indexes and publish portable graph artifacts",
    )
    parser.add_argument("root", help="the checkout whose indexes are rebuilt")
    parser.add_argument(
        "--targets",
        default="graph,zvec,serena",
        help="comma-separated subset of graph,zvec,serena (default: all)",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="plan only: no writes, no commits; always exits 0",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="commit exactly graphify-out/graph.json + GRAPH_REPORT.md",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="rebuild every target even when its check reports fresh",
    )
    parser.add_argument(
        "--commit-message",
        default=DEFAULT_COMMIT_MESSAGE,
        help="subject for the --commit handoff commit",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir() or not (root / ".git").exists():
        print(f"index-finalize: not a git checkout: {root}", file=sys.stderr)
        return 2
    names = [name.strip() for name in args.targets.split(",") if name.strip()]
    unknown = [name for name in names if name not in TARGETS]
    if unknown:
        print(
            f"index-finalize: unknown target(s): {', '.join(unknown)}", file=sys.stderr
        )
        return 2
    results: dict[str, dict[str, object]] = {}
    failed = False
    for name in names:
        check, rebuild, planned = TARGETS[name]
        before = _verdict(check, root)
        if before["state"] == "fresh" and not args.force:
            results[name] = {
                "state": "skipped",
                "detail": f"already fresh ({before['detail']})",
                "actions": [],
            }
            continue
        if args.read_only:
            results[name] = {
                "state": "planned",
                "detail": f"would rebuild ({before['state']}: {before['detail']})",
                "actions": planned(root),  # type: ignore[operator]
            }
            continue
        actions = planned(root)  # type: ignore[operator]
        try:
            note = rebuild(root)  # type: ignore[operator]
        except TargetFailureError as error:
            results[name] = {
                "state": "failed",
                "detail": str(error),
                "actions": actions,
            }
            failed = True
            continue
        after = _verdict(check, root)
        if after["state"] == "fresh":
            results[name] = {
                "state": "fresh",
                "detail": f"{after['detail']}; {note}",
                "actions": actions,
            }
        else:
            results[name] = {
                "state": "failed",
                "detail": (
                    f"rebuilt but check reports {after['state']}: {after['detail']}"
                ),
                "actions": actions,
            }
            failed = True
    commit: dict[str, object] | None = None
    if args.commit and not args.read_only:
        try:
            commit = _commit(root, args.commit_message)
        except pf.UnusableError as error:
            commit = {"state": "failed", "detail": str(error)}
            failed = True
    payload = {
        "root": str(root),
        "read_only": bool(args.read_only),
        "targets": results,
        "commit": commit,
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"index-finalize: {root}{' (read-only)' if args.read_only else ''}")
        for name in names:
            result = results[name]
            print(f"  {name:7s} {result['state']:8s} {result['detail']}")
            for action in result["actions"]:  # type: ignore[index]
                print(f"          $ {action}")
        if commit is not None:
            print(f"  commit  {commit['state']:8s} {commit['detail']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
