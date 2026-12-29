#!/usr/bin/env python3
"""Report, and on request repair, this checkout's agent indexes.

The one entrypoint a session, a hook and a human share:

``--mode report``
    Print one line per target (graph, zvec, serena) and exit 0. Read-only in
    the strongest sense: it takes no lease and writes no file, so it is safe to
    run inside a checkout somebody else is rebuilding, and two runs in a row
    leave ``git status --porcelain`` byte-identical.

``--mode ensure``
    Report, then hand the stale, missing or corrupt targets to the finalize
    path in this same process — same lease, same skip rule, same payload — and
    exit 0 when every one of them ends fresh, or when another process holds the
    lease and this run is queued behind it.

The policy is not repeated here: the checks come from ``index-preflight.py``
and the rebuilds from ``index-finalize.py``, loaded exactly the way finalize
already loads preflight. A second copy of "what counts as fresh" is how a
writer and a checker drift apart.

The serena probe shells out to the language server, so report costs seconds,
not milliseconds; nothing here calls a model. ``--mode ensure`` can cost
minutes when zvec or serena must be rebuilt, which is why the session hook
spawns it detached and never waits for it.

Usage::

    index-session.py [ROOT] --mode report|ensure [--targets graph,zvec,serena]
                     [--json]

``--json`` prints one JSON object instead of the lines: ``root`` and
``checks`` (each target's ``state`` and ``detail``, the shape
``index-preflight.py --json`` uses), plus ``ensured`` with what each rebuilt
target ended as when ``--mode ensure`` rebuilt anything. A caller that has to
decide "all fresh or not" reads ``checks`` instead of parsing the lines.

Exit status: 0 when the report ran or every ensured target ended fresh (or
queued); 1 when a rebuild, or the check after it, failed; 2 when ROOT is not a
git checkout or a target name is unknown.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

DEFAULT_TARGETS = "graph,zvec,serena"


def _load_finalize() -> ModuleType:
    """The sibling writer module, which itself owns the shared checker.

    Loaded out-of-tree under a name of its own, exactly as finalize loads
    preflight, and reached through ``module.pf`` afterwards so both entrypoints
    use one checker instance rather than two copies of the same file.
    """
    key = "_fz_index_finalize"
    if key in sys.modules:
        return sys.modules[key]
    path = Path(__file__).resolve().with_name("index-finalize.py")
    spec = importlib.util.spec_from_file_location(key, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        del sys.modules[key]
        raise
    return module


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="index-session",
        description="report or repair this checkout's agent indexes",
    )
    parser.add_argument("root", help="the checkout to inspect")
    parser.add_argument(
        "--mode",
        choices=("report", "ensure"),
        default="report",
        help="report only, or report then rebuild what is not fresh",
    )
    parser.add_argument(
        "--targets",
        default=DEFAULT_TARGETS,
        help=f"comma-separated subset of {DEFAULT_TARGETS} (default: all)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print one JSON object instead of one line per target",
    )
    return parser


def _line(name: str, result: dict[str, object]) -> str:
    return f"{name:<7} {result['state']:<9} {result['detail']}"


def _print_json(payload: dict[str, object]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir() or not (root / ".git").exists():
        print(f"index-session: not a git checkout: {root}", file=sys.stderr)
        return 2
    names = [name.strip() for name in args.targets.split(",") if name.strip()]
    known = ("graph", "zvec", "serena")
    unknown = [name for name in names if name not in known]
    if unknown:
        print(
            f"index-session: unknown target(s): {', '.join(unknown)}", file=sys.stderr
        )
        return 2
    finalize = _load_finalize()
    checks = finalize.pf.run_checks(root, names)
    out: dict[str, object] = {"root": str(root), "checks": checks}
    if not args.json:
        for name in names:
            print(_line(name, checks[name]))
    needed = [name for name in names if checks[name]["state"] != "fresh"]
    if args.mode == "report" or not needed:
        if args.json:
            _print_json(out)
        return 0
    payload = finalize.finalize(root, needed)
    reported: dict[str, dict[str, object]] = payload["targets"]
    if args.json:
        out["ensured"] = {name: reported[name] for name in needed}
        _print_json(out)
    else:
        for name in needed:
            print(_line(name, reported[name]))
    return (
        0
        if all(
            reported[name]["state"] in {"fresh", "skipped", "queued"} for name in needed
        )
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
