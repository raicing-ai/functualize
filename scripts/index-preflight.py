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
    one language, **the cache is not older than the newest eligible source**,
    **and the cache answers**. Presence is not freshness: a cache older than the
    source still parses, and a probe can resolve a symbol out of a snapshot
    weeks behind the tree — so a cache whose newest file predates the newest
    eligible source is ``stale`` before the probe is paid for. Otherwise the
    probe is an MCP session against the project's own server — the only surface
    that resolves a symbol; serena's CLI has no such subcommand — and it asks
    the tool layer to resolve ``serena.probe_symbol`` from
    ``<root>/index-contract.json`` within a bound
    (``INDEX_PREFLIGHT_SERENA_TIMEOUT``, default 60 s, because the session pays
    a language-server start and a first-run package resolution). A timeout, an
    error, an empty answer, or a resolution pointing outside this working tree
    is ``stale``; a cache with no probe symbol declared, or a probe skipped by
    ``INDEX_PREFLIGHT_SERENA_PROBE=0``, is ``unproven`` — never ``fresh``. An
    absent cache is still ``missing``, so the probe is never paid for a tree
    that has nothing to load.
``zvec``
    ``<root>/.zvec-grep/`` exists, its manifest names exactly this absolute
    root (a manifest pointing at another checkout silently answers about that
    checkout), its embedding is the configured model, and its content stamp
    matches. ``index-finalize.py`` writes ``<root>/.zvec-grep/freshness.json``
    with the eligible-file hashes it indexed; an equal fingerprint is ``fresh``,
    a different one is ``stale`` naming how many paths moved. An index without
    a stamp — every index built before the contract — falls back to the legacy
    mtime test and is reported ``stale`` regardless: mtimes are rewritten by
    every branch switch and rebase, so they can neither prove nor disprove
    freshness.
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
    INDEX_PREFLIGHT_SERENA       command prefix replacing the default
                                 ``uvx --from git+... serena start-mcp-server``
                                 invocation; it must speak MCP on stdio
    INDEX_PREFLIGHT_SERENA_TIMEOUT
                                 seconds the whole probe session may take
                                 (default 60)
    INDEX_PREFLIGHT_SERENA_PROBE  set to 0 to skip the probe and report the
                                 cache as ``unproven``: the session hook does
                                 this, because a language-server start is far
                                 too slow to hold session start hostage
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

MANIFEST = "manifest.json"
FRESHNESS = "freshness.json"
ZVEC_DIR = ".zvec-grep"
SERENA_DIR = ".serena"
GRAPHIFY_DIR = "graphify-out"
GRAPH = "graph.json"
GRAPH_REPORT = "GRAPH_REPORT.md"
INDEX_CONTRACT = "index-contract.json"
REBUILD_MARKER = ".rebuild-in-progress"

DEFAULT_EMBEDDING = "local/potion-code-16m-v2"
DEFAULT_TOLERANCE = 0
#: The probe starts a language server before it can answer, and pays a `uvx`
#: package resolution on the first run of a machine: measured 15.3 s warm on
#: the 8-core host, so a 20 s bound would report a healthy cache ``stale``
#: whenever the run is cold. The probe is overridable, and this is the one
#: number whose default is a guess about someone else's machine.
DEFAULT_SERENA_TIMEOUT = 60.0
#: The probe is an MCP session, not a one-shot command: serena's CLI exposes
#: the language server to agents over MCP (``start-mcp-server``) and has no
#: ``find_symbol`` subcommand, so the only surface that can answer "does this
#: symbol resolve in this tree" is the project's own tool set. ``--project ->
#: from-cwd`` binds the session to the checked-out root, the three dashboard
#: switches keep a probe from opening a browser or a GUI window.
#:
#: Pinned to the release whose project template matches the tracked
#: ``.serena/project.yml``. An unpinned ``git+https://…/serena`` resolves the
#: tip of the default branch, and serena treats a project config lacking a
#: field in its template as incomplete: loading the project then re-saves
#: ``.serena/project.yml``. A read-only check (or the detached session ensure)
#: would therefore rewrite a tracked file. Bump this pin together with the
#: tracked config, never ahead of it.
SERENA_SOURCE = "git+https://github.com/oraios/serena@v2.1.0"
SERENA_PROBE = (
    f"uvx --from {SERENA_SOURCE} serena start-mcp-server "
    "--transport stdio --project-from-cwd "
    "--enable-web-dashboard false --enable-gui-log-window false "
    "--open-web-dashboard false"
)
#: The MCP tool the probe calls, and the protocol revision it negotiates.
PROBE_TOOL = "find_symbol"
MCP_PROTOCOL = "2024-11-05"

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


def _digest(files: dict[str, str], graph_integrity: str = "") -> str:
    """The fingerprint of an already-hashed eligible set.

    Split from :func:`fingerprint` so a caller that also needs the per-path
    hashes (the zvec content check, to say *how many* paths moved) hashes the
    tree once. ``graph_integrity`` is folded in so that a corrupt or truncated
    artifact cannot pass a fingerprint that only saw unchanged source.
    """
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


def fingerprint(root: Path, graph_integrity: str = "") -> str:
    """The content fingerprint: eligible hashes, sorted, plus integrity.

    ``graph_integrity`` is folded in so that a corrupt or truncated artifact
    cannot pass a fingerprint that only saw unchanged source. It is empty for
    callers that want the raw source digest.
    """
    return _digest(eligible_files(root), graph_integrity)


def _zvec_manifest(root: Path) -> dict[str, object]:
    path = root / ZVEC_DIR / MANIFEST
    if not path.is_file():
        return {}
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return manifest if isinstance(manifest, dict) else {}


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


def _zvec_stamp(root: Path) -> dict[str, object]:
    """The content stamp ``index-finalize.py`` wrote, or empty when absent."""
    path = root / ZVEC_DIR / FRESHNESS
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _changed_paths(recorded: object, live: dict[str, str]) -> int:
    """How many eligible paths the index no longer matches: added, removed or
    rewritten. A stamp without the per-path map cannot attribute the change, so
    every live path counts — never zero."""
    if not isinstance(recorded, dict):
        return len(live)
    return sum(
        1 for rel in set(recorded) | set(live) if recorded.get(rel) != live.get(rel)
    )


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
    stamp = _zvec_stamp(root)
    stamp_root = stamp.get("root")
    if stamp and stamp_root is not None and stamp_root != str(root):
        return {
            "state": "corrupt",
            "detail": f"freshness stamp root {stamp_root!r} is not {str(root)!r}",
        }
    recorded = stamp.get("fingerprint")
    if isinstance(recorded, str) and recorded:
        live = eligible_files(root)
        if _digest(live) == recorded:
            return {"state": "fresh", "detail": f"content stamp {recorded[:12]}"}
        return {
            "state": "stale",
            "detail": (
                f"{_changed_paths(stamp.get('files'), live)} "
                "eligible file(s) changed since the index was built"
            ),
        }
    # Legacy layer: an index finalized before the content stamp existed. The
    # mtime test is the only signal it leaves, and mtimes are rewritten by
    # every branch switch, so neither answer proves content — report the
    # detail honestly and never `fresh`.
    if _zvec_covers(root, manifest):
        return {
            "state": "stale",
            "detail": f"no {ZVEC_DIR}/{FRESHNESS} content stamp; mtime signal only",
        }
    return {
        "state": "stale",
        "detail": "eligible source newer than the index (legacy mtime signal)",
    }


def _serena_probe_symbol(root: Path) -> str | None:
    """The committed probe symbol, or ``None`` when the contract declares none."""
    path = root / INDEX_CONTRACT
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    serena = data.get("serena") if isinstance(data, dict) else None
    symbol = serena.get("probe_symbol") if isinstance(serena, dict) else None
    if isinstance(symbol, str) and symbol.strip():
        return symbol.strip()
    return None


class _ProbeError(Exception):
    """The probe produced no answer; the message is the verdict's detail."""


def _serena_timeout() -> float:
    raw = os.environ.get("INDEX_PREFLIGHT_SERENA_TIMEOUT")
    if not raw:
        return DEFAULT_SERENA_TIMEOUT
    try:
        return float(raw)
    except ValueError as error:
        raise UnusableError(
            f"INDEX_PREFLIGHT_SERENA_TIMEOUT is not a number ({error})"
        ) from error


def _probe_send(proc: subprocess.Popen[str], message: dict[str, object]) -> None:
    assert proc.stdin is not None
    try:
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
    except (BrokenPipeError, OSError) as error:
        raise _ProbeError(f"probe stopped accepting input ({error})") from error


def _probe_await(
    proc: subprocess.Popen[str],
    lines: queue.Queue[str | None],
    wanted: int,
    deadline: float,
    timeout: float,
) -> dict[str, object]:
    """The JSON-RPC response to ``wanted``, or a failure.

    Everything the server writes that is not that response — log notifications,
    progress events — is skipped: each step of the session asks one question and
    needs the answer carrying its own id. The deadline spans the whole session,
    so a server that answers ``initialize`` and then stalls still fails inside
    the timeout the operator configured.
    """
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _ProbeError(f"probe timed out after {timeout:g}s")
        try:
            line = lines.get(timeout=remaining)
        except queue.Empty as error:
            raise _ProbeError(f"probe timed out after {timeout:g}s") from error
        if line is None:
            code: int | None
            try:
                code = proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                code = proc.poll()
            raise _ProbeError(f"probe exited {code} without answering")
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(message, dict) or message.get("id") != wanted:
            continue
        if "error" in message:
            raise _ProbeError(f"probe error: {message['error']}")
        result = message.get("result")
        return result if isinstance(result, dict) else {}


def _mcp_session(
    argv: list[str], root: Path, symbol: str, timeout: float
) -> dict[str, object]:
    """Run one MCP session: initialize, then ask the tool for ``symbol``."""
    deadline = time.monotonic() + timeout
    try:
        proc = subprocess.Popen(
            argv,
            cwd=root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except OSError as error:
        raise _ProbeError(f"probe could not run ({error})") from error
    lines: queue.Queue[str | None] = queue.Queue()

    def _pump() -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                lines.put(line)
        finally:
            lines.put(None)

    threading.Thread(target=_pump, daemon=True).start()
    try:
        _probe_send(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL,
                    "capabilities": {},
                    "clientInfo": {"name": "index-preflight", "version": "1"},
                },
            },
        )
        _probe_await(proc, lines, 1, deadline, timeout)
        _probe_send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        _probe_send(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": PROBE_TOOL,
                    "arguments": {
                        "name_path_pattern": symbol,
                        "substring_matching": True,
                        "include_body": False,
                        "depth": 0,
                    },
                },
            },
        )
        return _probe_await(proc, lines, 2, deadline, timeout)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def _probe_text(result: dict[str, object]) -> str:
    content = result.get("content")
    if not isinstance(content, list):
        return ""
    for block in content:
        if isinstance(block, dict) and isinstance(block.get("text"), str):
            return str(block["text"])
    return ""


def _probe_resolution(text: str, symbol: str, root: Path) -> str | None:
    """The file the tool resolved ``symbol`` to, when it resolved it in this tree.

    A match is a name whose final component is the symbol and a path that the
    working tree actually holds. Either alone is not enough: a stale cache
    answers about files this checkout has deleted, and a substring match on a
    longer name is not the symbol the contract declared.
    """
    try:
        entries = json.loads(text)
    except json.JSONDecodeError:
        return None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name_path")
        relative = entry.get("relative_path")
        if not isinstance(name, str) or not isinstance(relative, str):
            continue
        if name.rsplit("/", 1)[-1] == symbol and (root / relative).is_file():
            return relative
    return None


def _serena_cache_mtime(root: Path) -> int | None:
    """Newest modification time among the non-empty files of the symbol cache."""
    cache = root / SERENA_DIR / "cache"
    newest: int | None = None
    for lang_dir in sorted(cache.iterdir()):
        if not lang_dir.is_dir():
            continue
        for path in lang_dir.rglob("*"):
            if not path.is_file():
                continue
            try:
                stat_result = path.stat()
            except OSError:
                continue
            if stat_result.st_size > 0 and (
                newest is None or stat_result.st_mtime_ns > newest
            ):
                newest = stat_result.st_mtime_ns
    return newest


def _newest_eligible_source(root: Path) -> tuple[str, int] | None:
    """The newest eligible source file, as ``(relative path, mtime_ns)``."""
    newest: tuple[str, int] | None = None
    for rel in eligible_files(root):
        try:
            mtime = (root / rel).stat().st_mtime_ns
        except OSError:
            continue
        if newest is None or mtime > newest[1]:
            newest = (rel, mtime)
    return newest


def _serena_probe(root: Path, cache_mtime: int) -> dict[str, object]:
    """Ask the project's language server to resolve the committed probe symbol.

    A cache that parses is not evidence the symbol data tracks the source, so
    the only honest check is the one a session performs: resolve a symbol
    through the tool layer the session would use. A cache older than the newest
    eligible source cannot describe this tree either, and is rejected before
    the language server is started. Any answer other than a resolved one is
    ``stale`` — never ``fresh``.
    """
    symbol = _serena_probe_symbol(root)
    if symbol is None:
        return {
            "state": "unproven",
            "detail": f"no serena.probe_symbol in {INDEX_CONTRACT}",
        }
    if os.environ.get("INDEX_PREFLIGHT_SERENA_PROBE") == "0":
        # Unproven, not fresh: skipping the probe proves nothing. A caller that
        # needs the answer runs again without this, which is what the repair
        # pass does.
        return {
            "state": "unproven",
            "detail": "probe skipped by INDEX_PREFLIGHT_SERENA_PROBE=0",
        }
    newest = _newest_eligible_source(root)
    if newest is not None and newest[1] > cache_mtime:
        return {
            "state": "stale",
            "detail": f"symbol cache older than newest eligible source {newest[0]}",
        }
    override = os.environ.get("INDEX_PREFLIGHT_SERENA")
    argv = shlex.split(override) if override else shlex.split(SERENA_PROBE)
    timeout = _serena_timeout()
    try:
        result = _mcp_session(argv, root, symbol, timeout)
    except _ProbeError as failure:
        return {"state": "stale", "detail": str(failure)}
    if result.get("isError"):
        detail = _probe_text(result).splitlines()
        suffix = f": {detail[0]}" if detail else ""
        return {"state": "stale", "detail": f"probe reported an error{suffix}"}
    text = _probe_text(result)
    if not text.strip():
        return {
            "state": "stale",
            "detail": f"probe returned no answer for {symbol}",
        }
    relative = _probe_resolution(text, symbol, root)
    if relative is None:
        return {
            "state": "stale",
            "detail": f"probe resolved no {symbol} in this tree",
        }
    return {"state": "fresh", "detail": f"probe resolved {symbol} in {relative}"}


def check_serena(root: Path) -> dict[str, object]:
    cache = root / SERENA_DIR / "cache"
    if not (root / SERENA_DIR).is_dir():
        return {"state": "missing", "detail": f"no {SERENA_DIR}/ directory"}
    if not cache.is_dir():
        return {"state": "missing", "detail": f"no {SERENA_DIR}/cache"}
    cache_mtime = _serena_cache_mtime(root)
    if cache_mtime is None:
        return {"state": "missing", "detail": "symbol cache is empty"}
    return _serena_probe(root, cache_mtime)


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
    # Checked before anything else: an interrupted rebuild may leave the
    # previous graph.json in place, which would otherwise pass every integrity
    # test while the extractor was killed mid-write. The marker is the only
    # witness to that state, and it is cleared only after the new stamp.
    if (root / GRAPHIFY_DIR / REBUILD_MARKER).exists():
        return {
            "state": "corrupt",
            "detail": f"rebuild interrupted ({REBUILD_MARKER}); rerun finalize",
        }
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
        # The fingerprint is part of the report, so a tree it cannot read is
        # as unusable as one the checks cannot read: both are the caller's
        # error to see as a message and exit 2, not a traceback.
        stamp = fingerprint(root)
    except UnusableError as error:
        print(f"index-preflight: {error}", file=sys.stderr)
        return 2
    payload = {"root": str(root), "fingerprint": stamp, "checks": results}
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
