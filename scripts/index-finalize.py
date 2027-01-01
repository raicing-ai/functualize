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
    so writer and checker cannot diverge. After the build,
    ``.zvec-grep/freshness.json`` records the eligible-file hashes
    (``{root, fingerprint, embedding, files, built_at_commit, updated_at}``)
    that the index covers; ``.zvec-grep/`` is a generated directory, so the
    sidecar can never enter the graph fingerprint. Without that stamp the
    checker has only mtimes, which every branch switch rewrites.

``serena``
    ``uvx --from git+https://github.com/oraios/serena@v2.1.0 serena project
    index ROOT --name <basename> --ls python --ls bash`` — a local symbol
    cache build. Local-only: never committed. The source is pinned to the
    release whose project template matches the tracked ``.serena/project.yml``:
    serena re-saves a config missing a field its template declares, so an
    unpinned build would rewrite that tracked file. Bump the pin (both here and
    in ``index-preflight.py``) together with the tracked config.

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
    is skipped and reported as such. When eligible source is dirty the commit
    is refused — reported as ``refused`` with HEAD untouched — because the
    stamp describes the tree as it stands and no commit would match it.

Exit status: 0 when every requested target ends fresh (or planned, in
read-only mode); 1 when a rebuild fails or a check still reports stale,
missing or corrupt afterwards; 2 when the arguments or the tree cannot be
used, including a ``--commit`` refused over dirty eligible source; 130 when a
rebuild is interrupted by SIGINT/SIGTERM.

Lease
-----
Rebuilds of one checkout are serialised, and a second request is queued rather
than dropped. One lease per resolved root, keyed ``sha256(realpath(root))``,
lives outside the tree — an in-tree lease file would itself be eligible source
and stale the graph it protects:

``${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/fz-index/<key>/``
    ``lease.lock``   ``flock`` held for the duration of the rebuild
    ``lease.guard``  short-lived ``flock`` serialising writes to ``lease.json``
    ``lease.json``   ``{pid, start_epoch, root, targets, phase, requested,
                     requested_targets}``

A second caller that cannot take the lock sets ``requested`` and its targets,
prints ``queued`` (exit 0) — no duplicate embedding build, and no lost request:
the holder re-reads ``requested`` after each target and runs one extra pass (at
most two). ``flock`` is released by the kernel on death; a leftover lease
whose ``pid`` is gone, or whose recorded ``start_epoch`` does not match that
pid's real start (PID reuse), is overwritten and the output records
``recovered: true``. An
interrupted graph rebuild is never reported fresh: a marker
(``graphify-out/.rebuild-in-progress``) is written before the extractor runs
and cleared only after the stamp is written, so a killed build reads as
``corrupt`` and the next finalize repairs it without manual cleanup.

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
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any, cast

GRAPHIFY_ENV = {"GRAPHIFY_VIZ_NODE_LIMIT": "12000", "PYTHONHASHSEED": "0"}
DEFAULT_COMMIT_MESSAGE = "chore(index): refresh committed knowledge graph artifacts"
PORTABLE_ARTIFACTS = ("graphify-out/graph.json", "graphify-out/GRAPH_REPORT.md")

LEASE_LOCK = "lease.lock"
LEASE_GUARD = "lease.guard"
LEASE_STATE = "lease.json"
#: One pass serves the caller's own targets; up to two more serve requests that
#: arrived while the lock was held. A request that arrives beyond that budget is
#: put back in ``lease.json`` before the lease is released, and the next holder
#: serves it on its first pass — left for the next run rather than extending
#: one process indefinitely.
LEASE_EXTRA_PASSES = 2

#: The rebuild child currently running, for the interruption handler.
_CHILD: subprocess.Popen[str] | None = None
#: The lease this process holds, if any, for the interruption handler.
_ACTIVE_LEASE: Lease | None = None


def _load_preflight() -> ModuleType:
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


class UnusableTreeError(Exception):
    """The tree cannot be used for the requested operation. Exit 2."""


def _tool_command(env_var: str, default: str) -> list[str]:
    override = os.environ.get(env_var)
    return shlex.split(override) if override else shlex.split(default)


def _run_tool(cmd: list[str], root: Path) -> None:
    """Run one rebuild command to completion; raise on non-zero exit.

    The child is held in ``_CHILD`` rather than run through a blocking
    ``subprocess.run`` so an interrupting signal can stop it before the lease
    is dropped: a rebuild left running after finalize exits would keep
    rewriting the artifact whose stamp it never got to write.
    """
    global _CHILD
    env = dict(os.environ)
    if Path(cmd[0]).name == "graphify":
        env.update(GRAPHIFY_ENV)
    try:
        proc = subprocess.Popen(
            [*cmd],
            cwd=root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as error:
        raise TargetFailureError(f"could not run {cmd[0]} ({error})") from error
    _CHILD = proc
    try:
        _, stderr = proc.communicate()
    finally:
        _CHILD = None
    if proc.returncode != 0:
        tail = [ln for ln in stderr.splitlines() if ln.strip()]
        detail = tail[-1] if tail else f"exit {proc.returncode}"
        raise TargetFailureError(f"{' '.join(cmd)} failed: {detail}")


def _verdict(
    check: Callable[[Path], dict[str, object]], root: Path
) -> dict[str, object]:
    try:
        return check(root)
    except pf.UnusableError as error:
        return {"state": "corrupt", "detail": str(error)}


def _proc_started(pid: int) -> float | None:
    """The kernel's start time for ``pid``, in clock ticks since boot.

    Compared rather than trusted on its own: ``pid`` alone is not an identity,
    because the kernel recycles it, but the pair (pid, start time) is. Returns
    ``None`` when the process is gone or ``/proc`` cannot answer.
    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        # The comm field may contain spaces and parentheses, so split after its
        # closing one; ``starttime`` is field 22, i.e. index 19 from state.
        fields = stat[stat.rindex(")") + 2 :].split()
        return float(fields[19])
    except (ValueError, IndexError):
        return None


def _lease_dir(root: Path) -> Path:
    """Where one checkout's lease lives: outside the tree, keyed by identity.

    In-tree the lease would itself be eligible source and would stale the
    graph it protects, and a path inside the checkout would not survive two
    worktrees of the same repository. ``realpath`` makes two spellings of one
    checkout share a lease.
    """
    base = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("TMPDIR") or "/tmp"
    key = hashlib.sha256(str(root).encode("utf-8", "surrogateescape")).hexdigest()
    return Path(base) / "fz-index" / key


def _lease_stale(state: dict[str, object]) -> bool:
    """Was the lease this file describes left behind by a dead process?"""
    if state.get("released") is True:
        # Handed over on purpose with an unserved request still in the file,
        # not lost by a dead holder.
        return False
    pid = state.get("pid")
    started = state.get("start_epoch")
    if not isinstance(pid, int) or pid <= 0:
        return True
    if not Path("/proc/self/stat").exists():
        # No procfs: the flock is already the whole answer (the kernel drops it
        # on death), and PID reuse cannot be judged without a start time.
        return False
    live = _proc_started(pid)
    if live is None:
        return True
    return isinstance(started, (int, float)) and abs(live - float(started)) > 0.5


class Lease:
    """An exclusive claim on one checkout's rebuild, or a queued request.

    ``held`` False means another process owns ``lease.lock``; this caller
    recorded its targets in ``lease.json`` and must do no rebuilding itself.
    """

    def __init__(
        self,
        root: Path,
        directory: Path,
        *,
        held: bool,
        handle: object | None = None,
        recovered: bool = False,
    ) -> None:
        self.root = root
        self.directory = directory
        self.held = held
        self.recovered = recovered
        self._handle = handle
        #: Targets an earlier holder could not serve, filled by ``begin`` so
        #: the first pass of this run includes them.
        self.carried: list[str] = []

    def _read(self) -> dict[str, object]:
        try:
            data = json.loads(
                (self.directory / LEASE_STATE).read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _store(self, state: dict[str, object]) -> None:
        tmp = self.directory / f"{LEASE_STATE}.{os.getpid()}.tmp"
        tmp.write_text(
            json.dumps(state, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, self.directory / LEASE_STATE)

    def _update(self, mutate: Callable[[dict[str, object]], None]) -> dict[str, object]:
        """Merge a change into ``lease.json`` under the guard, then rename.

        Two processes write this file — the holder rewriting ``phase`` and a
        queued caller setting ``requested`` — so a reader must never catch a
        half-written lease and neither writer may clobber the other's field.
        """
        guard = self.directory / LEASE_GUARD
        with open(guard, "a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                state = self._read()
                mutate(state)
                self._store(state)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
        return state

    def begin(self, targets: list[str]) -> list[str]:
        """Claim the lease for ``targets``; return a request left for this run.

        A holder that spends its pass budget puts the unserved request back in
        ``lease.json`` before releasing (see ``release``). Taking the lease
        returns it, so this run's first pass serves it instead of the request
        dying with the previous holder's file.
        """
        inherited: list[str] = []

        def mutate(state: dict[str, object]) -> None:
            wanted = state.get("requested_targets")
            if state.get("requested") and isinstance(wanted, list):
                inherited.extend(str(name) for name in wanted)
            state.clear()
            state.update(
                {
                    "pid": os.getpid(),
                    "start_epoch": _proc_started(os.getpid()),
                    "root": str(self.root),
                    "targets": list(targets),
                    "phase": "starting",
                    "requested": False,
                    "requested_targets": [],
                }
            )

        self._update(mutate)
        return inherited

    def phase(self, phase: str) -> None:
        def mutate(state: dict[str, object]) -> None:
            state["phase"] = phase

        self._update(mutate)

    def request(self, targets: list[str]) -> None:
        """Record a queued caller's targets, for the holder to serve."""

        def mutate(state: dict[str, object]) -> None:
            wanted = state.get("requested_targets")
            merged = set(wanted) if isinstance(wanted, list) else set()
            merged.update(targets)
            state["requested"] = True
            state["requested_targets"] = sorted(merged)

        self._update(mutate)

    def take_request(self) -> list[str]:
        """Claim the queued request, clearing it so it is served exactly once."""
        taken: list[str] = []

        def mutate(state: dict[str, object]) -> None:
            wanted = state.get("requested_targets")
            if state.get("requested") and isinstance(wanted, list):
                taken.extend(str(name) for name in wanted)
            state["requested"] = False
            state["requested_targets"] = []

        self._update(mutate)
        return taken

    def release(self) -> None:
        """Give up the lease, keeping a request the pass budget could not serve.

        Deleting ``lease.json`` unconditionally would drop a request that
        arrived during the final allowed pass. With one still pending the file
        is rewritten without holder identity and marked ``released`` — an
        orderly hand-over, not a crash — and the next holder serves it on its
        first pass.
        """
        global _ACTIVE_LEASE
        if not self.held:
            return
        guard = self.directory / LEASE_GUARD
        with open(guard, "a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                state = self._read()
                wanted = state.get("requested_targets")
                if state.get("requested") and isinstance(wanted, list) and wanted:
                    state.update(
                        {
                            "pid": 0,
                            "start_epoch": None,
                            "phase": "released",
                            "released": True,
                        }
                    )
                    self._store(state)
                else:
                    (self.directory / LEASE_STATE).unlink(missing_ok=True)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
        if self._handle is not None:
            self._handle.close()  # type: ignore[attr-defined]
            self._handle = None
        if _ACTIVE_LEASE is self:
            _ACTIVE_LEASE = None


def _lease_acquire(root: Path, targets: list[str]) -> Lease:
    """Take the checkout's rebuild lease, or join the queue behind its holder."""
    global _ACTIVE_LEASE
    directory = _lease_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    # The handle is the lease: it outlives this function by design and is
    # closed by `Lease.release`, so it cannot be scoped to a `with` block.
    handle = (directory / LEASE_LOCK).open("a+", encoding="utf-8")  # noqa: SIM115
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        # No lock, so no right to write anything but a request: this is the
        # difference between "the index is being rebuilt" and "two rebuilds
        # raced over one .zvec-grep/".
        lease = Lease(root, directory, held=False)
        lease.request(targets)
        return lease
    recovered = _lease_stale(Lease(root, directory, held=True)._read())
    lease = Lease(root, directory, held=True, handle=handle, recovered=recovered)
    lease.carried = lease.begin(targets)
    _ACTIVE_LEASE = lease
    return lease


def _interrupted(signum: int, _frame: object) -> None:
    """Stop a rebuild honestly: no child, no lease, and the marker left.

    The graph marker is deliberately not removed. It is what makes the next
    check read ``corrupt`` rather than trusting a half-written graph.json, and
    what makes the next finalize rebuild without a human clearing anything.
    """
    child = _CHILD
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
    if _ACTIVE_LEASE is not None:
        _ACTIVE_LEASE.release()
    print(f"index-finalize: interrupted (signal {signum})", file=sys.stderr)
    sys.exit(130)


class _InterruptGuard:
    """Install the SIGINT/SIGTERM handler for the duration of the rebuild."""

    def __init__(self) -> None:
        self._previous: dict[int, Any] = {}

    def __enter__(self) -> None:
        self._previous = {
            sig: signal.signal(sig, _interrupted)
            for sig in (signal.SIGINT, signal.SIGTERM)
        }

    def __exit__(self, *_exc: object) -> None:
        for sig, previous in self._previous.items():
            signal.signal(sig, previous)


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
            literal = dumped

            def _replace(match: re.Match[str], *, _literal: str = literal) -> str:
                return match.group(1) + _literal

            text = re.sub(
                rf'("{re.escape(key)}"\s*:\s*)"(?:[^"\\]|\\.)*"',
                _replace,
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
    marker = root / pf.GRAPHIFY_DIR / pf.REBUILD_MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    # Written before the extractor runs and cleared only after the stamp: a
    # rebuild killed midway leaves an artifact that looks structurally valid
    # but describes a tree that no longer exists, and this marker is the only
    # witness to that. ``graphify-out/`` is generated, so the marker can never
    # enter the fingerprint it guards.
    marker.write_text(f"{os.getpid()}\n", encoding="utf-8")
    for args in (
        ("update", str(root), "--no-cluster"),
        ("cluster-only", str(root), "--no-label", "--no-viz"),
    ):
        _run_tool([*graphify, *args], root)
    stamped = _stamp_graph(root)
    marker.unlink(missing_ok=True)
    return f"stamped {', '.join(sorted(stamped))}"


def _rebuild_zvec(root: Path) -> str:
    zg = _tool_command("INDEX_FINALIZE_ZG", "zg")
    args = ["index", str(root)]
    if (root / pf.ZVEC_DIR / pf.MANIFEST).is_file():
        args.append("--rebuild")
    args += ["--embedding", pf._expected_embedding()]
    _run_tool([*zg, *args], root)
    stamped = _write_zvec_stamp(root)
    return f"zg {' '.join(args[1:])}; {stamped}"


def _write_zvec_stamp(root: Path) -> str:
    """Record which content the index just built covers.

    ``manifest.json`` says the index exists; only the hashes say what it
    covers, so the stamp is the whole of zvec's freshness evidence. It lives in
    ``.zvec-grep/``, a generated directory, so it can never enter the graph
    fingerprint and never stales the artifact it documents.
    """
    files = pf.eligible_files(root)
    try:
        head = pf._git(root, "rev-parse", "HEAD")
    except pf.UnusableError:
        head = []
    stamp = {
        "root": str(root),
        "fingerprint": pf._digest(files),
        "embedding": pf._expected_embedding(),
        "files": files,
        "built_at_commit": head[0] if head else None,
        "updated_at": int(time.time()),
    }
    path = root / pf.ZVEC_DIR / pf.FRESHNESS
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(stamp, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return f"stamped {len(files)} file(s)"


def _mark_serena_cache_current(root: Path) -> None:
    """Touch the symbol cache after a successful index run.

    Serena rewrites a cache file only when its contents changed, so a rebuild
    of an unchanged tree leaves the old mtime. The preflight check compares
    that mtime with the newest eligible source; without this, a cache whose
    mtime was older for any other reason would read stale forever even after
    a full re-index just proved the tree. The index command ran over every
    source file, so the cache now describes this tree.
    """
    cache = root / pf.SERENA_DIR / "cache"
    if not cache.is_dir():
        return
    for path in cache.rglob("*"):
        if path.is_file():
            try:
                os.utime(path, None)
            except OSError:
                continue


def _rebuild_serena(root: Path) -> str:
    serena = _tool_command(
        "INDEX_FINALIZE_SERENA",
        f"uvx --from {pf.SERENA_SOURCE} serena",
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
    _mark_serena_cache_current(root)
    return f"serena {' '.join(args[:2])} {root.name}"


def _planned_graph(root: Path) -> list[str]:
    graphify = _tool_command("INDEX_FINALIZE_GRAPHIFY", "graphify")
    return [
        f"touch {pf.GRAPHIFY_DIR}/{pf.REBUILD_MARKER}",
        " ".join([*graphify, "update", str(root), "--no-cluster"]),
        " ".join([*graphify, "cluster-only", str(root), "--no-label", "--no-viz"]),
        "stamp graph.json with built_at_commit + source_fingerprint",
        f"rm {pf.GRAPHIFY_DIR}/{pf.REBUILD_MARKER}",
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
        f"uvx --from {pf.SERENA_SOURCE} serena",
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
        raise UnusableTreeError(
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


def _run_pass(
    root: Path,
    names: list[str],
    *,
    force: bool,
    read_only: bool,
    lease: Lease | None,
) -> tuple[dict[str, dict[str, object]], bool]:
    """Check, and unless planning only, rebuild each named target once."""
    results: dict[str, dict[str, object]] = {}
    failed = False
    for name in names:
        check, rebuild, planned = TARGETS[name]
        before = _verdict(cast("Callable[[Path], dict[str, object]]", check), root)
        if before["state"] == "fresh" and not force:
            results[name] = {
                "state": "skipped",
                "detail": f"already fresh ({before['detail']})",
                "actions": [],
            }
            continue
        if read_only:
            results[name] = {
                "state": "planned",
                "detail": f"would rebuild ({before['state']}: {before['detail']})",
                "actions": planned(root),  # type: ignore[operator]
            }
            continue
        if lease is not None:
            lease.phase(name)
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
        after = _verdict(cast("Callable[[Path], dict[str, object]]", check), root)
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
    return results, failed


def finalize(
    root: Path,
    names: list[str],
    *,
    force: bool = False,
    read_only: bool = False,
    commit: bool = False,
    commit_message: str = DEFAULT_COMMIT_MESSAGE,
) -> dict[str, object]:
    """Bring the named indexes to fresh, under this checkout's lease.

    The single code path behind both the CLI and ``scripts/index-session.py``:
    a session-triggered ensure and a human finalize take the same lease, apply
    the same skip rule and return the same payload, so the two cannot drift
    into separate policies.
    """
    results: dict[str, dict[str, object]] = {}
    failed = False
    lease_report: dict[str, object]
    if read_only:
        # Planning writes nothing at all, so it takes no lease: a lease file is
        # still a write, and a read-only probe must stay safe to run in a
        # checkout somebody else is rebuilding.
        results, failed = _run_pass(
            root, names, force=force, read_only=True, lease=None
        )
        lease_report = {"state": "unclaimed", "detail": "read-only"}
    else:
        lease = _lease_acquire(root, names)
        if not lease.held:
            lease_report = {
                "state": "queued",
                "detail": "another rebuild holds this checkout's lease",
                "targets": names,
            }
            results = {
                name: {
                    "state": "queued",
                    "detail": "another process is rebuilding; request recorded",
                    "actions": [],
                }
                for name in names
            }
        else:
            passes = 0
            pending = list(names)
            pending.extend(
                name
                for name in lease.carried
                if name in TARGETS and name not in pending
            )
            requeued: list[str] = []
            try:
                with _InterruptGuard():
                    while pending and passes <= LEASE_EXTRA_PASSES:
                        served, pass_failed = _run_pass(
                            root,
                            pending,
                            force=force,
                            read_only=False,
                            lease=lease,
                        )
                        results.update(served)
                        failed = failed or pass_failed
                        passes += 1
                        # A caller that arrived while the lock was held asked
                        # for its own targets; serve them rather than answer
                        # "queued" and let its request evaporate.
                        pending = [
                            name for name in lease.take_request() if name in TARGETS
                        ]
                        if pending:
                            lease.phase("extra pass")
                    if pending:
                        # The pass budget is spent with a request still queued:
                        # put it back so ``release`` hands it over and the next
                        # holder serves it, instead of dropping it with the file.
                        lease.request(pending)
                        requeued = list(pending)
            finally:
                lease.release()
            lease_report = {
                "state": "held",
                "recovered": lease.recovered,
                "passes": passes,
            }
            if requeued:
                lease_report["requeued"] = requeued
    commit_report: dict[str, object] | None = None
    if commit:
        if read_only:
            commit_report = {"state": "skipped", "detail": "read-only"}
        elif lease_report["state"] != "held":
            commit_report = {
                "state": "skipped",
                "detail": "queued behind another rebuild; nothing to commit here",
            }
        else:
            try:
                commit_report = _commit(root, commit_message)
            except UnusableTreeError as error:
                commit_report = {"state": "refused", "detail": str(error)}
                failed = True
            except pf.UnusableError as error:
                commit_report = {"state": "failed", "detail": str(error)}
                failed = True
    return {
        "root": str(root),
        "read_only": bool(read_only),
        "targets": results,
        "lease": lease_report,
        "commit": commit_report,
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


def _actions(result: dict[str, object]) -> list[str]:
    """The planned commands a result carries, as strings, for the human view."""
    actions = result.get("actions")
    return [str(action) for action in actions] if isinstance(actions, list) else []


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
    payload = finalize(
        root,
        names,
        force=args.force,
        read_only=args.read_only,
        commit=args.commit,
        commit_message=args.commit_message,
    )
    results: dict[str, dict[str, object]] = payload["targets"]  # type: ignore[assignment]
    commit: dict[str, object] | None = payload["commit"]  # type: ignore[assignment]
    lease: dict[str, object] = payload["lease"]  # type: ignore[assignment]
    failed = any(result["state"] == "failed" for result in results.values())
    failed = failed or (commit is not None and commit["state"] == "failed")
    refused = commit is not None and commit["state"] == "refused"
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"index-finalize: {root}{' (read-only)' if args.read_only else ''}")
        if lease["state"] == "queued":
            print(f"  lease   queued   {lease['detail']}")
        elif lease.get("recovered"):
            print("  lease   held     recovered a stale lease")
        for name in names:
            result = results[name]
            print(f"  {name:7s} {result['state']:8s} {result['detail']}")
            for action in _actions(result):
                print(f"          $ {action}")
        if commit is not None:
            print(f"  commit  {commit['state']:8s} {commit['detail']}")
    if refused:
        return 2
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
