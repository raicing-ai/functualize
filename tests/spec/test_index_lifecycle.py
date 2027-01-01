"""Repository index lifecycle: what must be true of preflight and finalize.

`scripts/index-preflight.py` reports whether a checkout's indexes — the
committed knowledge graph, the zvec grep index, the Serena symbol cache —
track its source tree. `scripts/index-finalize.py` rebuilds the stale ones and
publishes the portable graph artifacts. Together they are the contract a
worktree runs before trusting retrieval and before handing a branch off, so
every case here pins one observable of that contract.

Two invariants carry the design and get the most attention:

* **The fingerprint must not self-invalidate.** The handoff commit touches
  exactly `graphify-out/graph.json` and `graphify-out/GRAPH_REPORT.md`. If
  committing those ever flipped the recorded `source_fingerprint`, every
  finalize would flag its own output stale and CI would gate every PR red —
  so a generated-only commit is asserted to leave the graph fresh.

* **The workflow cannot silently stop checking.** `index-freshness` is not a
  required context (that is the external ruleset's decision), so its only
  power is that it runs and fails visibly. The last class pins the job's
  condition and command as text in `ci.yml`, the same way
  `tests/spec/test_message_hygiene_check.py` pins the workflows it guards.

* **Freshness is content, never a timestamp.** Each index carries a stamp of
  the eligible-file hashes it was built from, and a stampless index is never
  `fresh`. The classes below pin the stamps, the serena probe that has to
  answer, the per-checkout lease that serialises rebuilds, and the session
  entrypoint the hook runs.

Most cases call `main()` in-process against throwaway git repositories; one
runs preflight as a process so the exit code a shell sees is pinned too. The
rebuild tools are stubs invoked through `INDEX_FINALIZE_*` prefixes: what is
under test is the orchestration — skip, plan, rebuild, verify, commit — not
graphify's extractor.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_PREFLIGHT = _ROOT / "scripts" / "index-preflight.py"
_FINALIZE = _ROOT / "scripts" / "index-finalize.py"
_SESSION = _ROOT / "scripts" / "index-session.py"
_HOOK = _ROOT / ".claude" / "hooks" / "index_session.py"
_CI_WORKFLOW = _ROOT / ".github" / "workflows" / "ci.yml"
_CLEANUP_PREDECESSOR = _ROOT / ".github" / "scripts" / "verify_cleanup_predecessor.py"

GRAPH = "graphify-out/graph.json"
REPORT = "graphify-out/GRAPH_REPORT.md"
MANIFEST = ".zvec-grep/manifest.json"
STAMP = ".zvec-grep/freshness.json"
MARKER = "graphify-out/.rebuild-in-progress"


def _load(name: str, path: Path) -> Any:
    """Load one script out-of-tree, under a name of its own.

    Registered in `sys.modules` before execution for the reason
    `tests/spec/test_message_hygiene_check.py::_checker` records.
    """
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        del sys.modules[name]
        raise
    return module


def _preflight() -> Any:
    return _load("_fz_index_preflight", _PREFLIGHT)


def _excluded() -> Any:
    """`_excluded` rebinds `_exclusions` through module globals, so the
    behavior under test must come from the live module, not a snapshot."""
    return _preflight()._excluded  # noqa: SLF001 - test-only introspection


def _finalize() -> Any:
    return _load("_fz_index_finalize", _FINALIZE)


def _session() -> Any:
    return _load("_fz_index_session", _SESSION)


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "--no-verify", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


def _graph_payload(root: Path, commit: str, *, stamped: bool) -> dict[str, Any]:
    graph: dict[str, Any] = {
        "built_at_commit": commit,
        "nodes": [{"id": 1}],
        "links": [{"source": 1, "target": 1}],
    }
    if stamped:
        graph["source_fingerprint"] = _preflight().fingerprint(
            root, _preflight()._graph_integrity(graph)
        )
    return graph


def _write_graph(root: Path, graph: dict[str, Any]) -> None:
    _write(root, GRAPH, json.dumps(graph))


def _manifest(root: Path, *, updated_ms: int | None = None) -> dict[str, Any]:
    return {
        "updatedTime": int(time.time() * 1000) if updated_ms is None else updated_ms,
        "rootPaths": [{"absolutePath": str(root)}],
        "embedding": {"provider": "local", "model": "potion-code-16m-v2"},
    }


def _write_manifest(root: Path, manifest: dict[str, Any]) -> None:
    _write(root, MANIFEST, json.dumps(manifest))


def _write_serena(root: Path) -> None:
    _write(root, ".serena/cache/python/symbols.txt", "symbols\n")


def _write_stamp(root: Path, *, recorded_root: str | None = None) -> None:
    """Record the content stamp the way ``index-finalize.py`` writes it."""
    pf = _preflight()
    files = pf.eligible_files(root)
    _write(
        root,
        STAMP,
        json.dumps(
            {
                "root": recorded_root if recorded_root is not None else str(root),
                "fingerprint": pf._digest(files),
                "embedding": pf._expected_embedding(),
                "files": files,
                "built_at_commit": None,
                "updated_at": int(time.time()),
            }
        ),
    )


def _stub_script(anchor: Path, name: str, body: str) -> Path:
    """An executable POSIX-sh stub beside the fixture tree, never inside it."""
    directory = anchor.parent / f"{anchor.name}-stubs"
    directory.mkdir(exist_ok=True)
    path = directory / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _scratch(repo: Path) -> Path:
    return repo.parent / f"{repo.name}-scratch"


_MCP_STUB = """import json, sys, time

mode = sys.argv[1]
relative = sys.argv[2] if len(sys.argv) > 2 else "src/a.py"
name = sys.argv[3] if len(sys.argv) > 3 else "functualize/FunctualizeApp"


def _content(*, text=None, entries=None):
    body = text if text is not None else json.dumps(entries, indent=None)
    return {"content": [{"type": "text", "text": body}]}


def answer(request_id):
    if mode == "ok":
        return {"content": [{"type": "text", "text": json.dumps(
            [{"name_path": name, "kind": "Class", "relative_path": relative}])}]}
    if mode == "collision":
        return _content(entries=[
            {"name_path": name + "Factory", "kind": "Class",
             "relative_path": relative}])
    if mode == "absent":
        return _content(entries=[
            {"name_path": "functualize/SomethingElse", "kind": "Class",
             "relative_path": relative}])
    if mode == "foreign":
        return _content(entries=[
            {"name_path": name, "kind": "Class", "relative_path": "../x.py"}])
    if mode == "empty":
        return _content(text="")
    if mode == "prose":
        return _content(text="I could not find that symbol.")
    if mode == "is-error":
        return _content(text="symbol not found") | {"isError": True}
    raise SystemExit(2)


for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {},
                  "serverInfo": {"name": "stub", "version": "0"}}
        reply = {"jsonrpc": "2.0", "id": message["id"], "result": result}
        print(json.dumps(reply), flush=True)
    elif method == "tools/call":
        if mode == "timeout":
            time.sleep(30)
            sys.exit(0)
        if mode == "exit":
            sys.exit(7)
        if mode == "rpc-error":
            reply = {"jsonrpc": "2.0", "id": message["id"],
                     "error": {"code": -32601, "message": "unknown tool"}}
        else:
            result = answer(message["id"])
            reply = {"jsonrpc": "2.0", "id": message["id"], "result": result}
        print(json.dumps(reply), flush=True)
"""


def _mcp_probe(
    anchor: Path,
    mode: str = "ok",
    *,
    relative: str = "src/a.py",
    name: str = "functualize/FunctualizeApp",
) -> str:
    """A serena stand-in that speaks the MCP handshake the probe performs.

    The probe is a session, not a one-shot command: it initializes and then
    asks its single ``tools/call``. The stub answers exactly that, and ``mode``
    chooses the answer, so each test asserts the verdict rather than the wire
    format. Written in Python because the payload is JSON with nested quotes,
    and beside the tree because an untracked file inside it is source.
    """
    directory = anchor.parent / f"{anchor.name}-stubs"
    directory.mkdir(exist_ok=True)
    script = directory / "mcp_stub.py"
    script.write_text(_MCP_STUB, encoding="utf-8")
    return f"{sys.executable} {script} {mode} {relative} {name}"


def _graphify_stub(repo: Path) -> str:
    """The graphify command the `stubbed` fixture installed."""
    return f"{sys.executable} {_scratch(repo) / 'stub_tool.py'} graphify"


def _run(
    capsys: pytest.CaptureFixture[str], module: Any, *argv: str
) -> tuple[int, Any]:
    code = module.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else {}


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A committed repository with one source file, and no indexes."""
    _git(tmp_path, "init", "-q", "-b", "master")
    _git(tmp_path, "config", "user.email", "tester@example.invalid")
    _git(tmp_path, "config", "user.name", "Tester")
    _write(tmp_path, ".graphifyignore", "graphify-out/\n.zvec-grep/\n.serena/\n")
    # Same reason the real repository ignores them: an untracked index is not
    # source, and `--commit` refuses to publish artifacts over a dirty tree.
    _write(tmp_path, ".gitignore", ".zvec-grep/\n.serena/\n")
    # The serena check resolves a committed symbol; declare one, as the real
    # checkout does, so the probe has something to ask for.
    _write(
        tmp_path,
        "index-contract.json",
        json.dumps({"serena": {"probe_symbol": "FunctualizeApp"}}),
    )
    _write(tmp_path, "src/a.py", "x = 1\n")
    _commit(tmp_path, "chore: base")
    # Leases live outside the tree; keep each test's in its own place so a
    # leftover file from one case can never read as another's recovery.
    runtime = tmp_path.parent / f"{tmp_path.name}-runtime"
    runtime.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture()
def stubbed(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Rebuild tools as recording stubs, injected through the env prefixes.

    Test output stays outside `repo`: an untracked file in the tree is an
    eligible source file, and would itself flip the fingerprint. The zvec
    stub writes `updatedTime` at millisecond resolution, as `zg` does —
    second-resolution output reads as "index older than source" and the
    check reports stale.
    """
    # Scratch lives beside the repo, not in it: the repo is the fixture tree
    # under measurement and `repo.parent` is shared across every test in the
    # session. An untracked file in the tree is an eligible source file.
    scratch = repo.parent / f"{repo.name}-scratch"
    scratch.mkdir()
    out = scratch / "stub-out"
    out.mkdir()
    calls = out / "calls.log"
    stub = scratch / "stub_tool.py"
    # The stub is Python, not sh: the JSON the zg branch writes has nested
    # quotes, and `sh` (dash) silently drops backslash-escapes inside single
    # quotes, which produced an unparseable manifest and a graph.json the
    # stamper rejected as corrupt. Python has no such layer. It also creates
    # the serena cache directory itself — the check reads that directory's
    # existence, so a stub that only wrote the file would fail on mkdir.
    _write(
        scratch,
        "stub_tool.py",
        "import json, pathlib, subprocess, sys, time\n"
        # index-finalize runs each tool with cwd=<repo>, so the repo is the
        # working directory, not an argument: argv[1] is the tool name and
        # argv[2] is the tool's own subcommand ('update', 'index', ...).
        "tool = sys.argv[1]\n"
        "root = pathlib.Path.cwd()\n"
        f"calls = pathlib.Path({str(calls)!r})\n"
        "calls.parent.mkdir(parents=True, exist_ok=True)\n"
        "with calls.open('a') as fh:\n"
        "    fh.write(tool + ' ' + ' '.join(sys.argv[2:]) + '\\n')\n"
        "if tool == 'graphify':\n"
        "    (root / 'graphify-out').mkdir(exist_ok=True)\n"
        "    graph = root / 'graphify-out' / 'graph.json'\n"
        "    if not graph.exists():\n"
        "        head = subprocess.run(\n"
        "            ['git', '-C', str(root), 'rev-parse', 'HEAD'],\n"
        "            check=True, capture_output=True, text=True,\n"
        "        ).stdout.strip()\n"
        "        graph.write_text(json.dumps(\n"
        "            {'built_at_commit': head, 'nodes': [{'id': 1}], 'links': []}))\n"
        "    (root / 'graphify-out' / 'GRAPH_REPORT.md').write_text('report\\n')\n"
        "elif tool == 'zg':\n"
        "    (root / '.zvec-grep').mkdir(exist_ok=True)\n"
        "    (root / '.zvec-grep' / 'manifest.json').write_text(json.dumps({\n"
        "        'updatedTime': int(time.time() * 1000),\n"
        "        'rootPaths': [{'absolutePath': str(root)}],\n"
        "        'embedding': {'provider': 'local', 'model': 'potion-code-16m-v2'},\n"
        "    }))\n"
        "else:\n"
        "    cache = root / '.serena' / 'cache' / 'python'\n"
        "    cache.mkdir(parents=True, exist_ok=True)\n"
        "    (cache / 'symbols.txt').write_text('symbols\\n')\n",
    )
    stub.chmod(0o755)
    python = sys.executable
    # The serena check is a probe now, not a presence test: give it a stub that
    # resolves the committed symbol so a populated cache reads fresh without
    # launching the real language server (and without needing the network).
    monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo))
    monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
    monkeypatch.setenv("INDEX_FINALIZE_GRAPHIFY", f"{python} {stub} graphify")
    monkeypatch.setenv("INDEX_FINALIZE_ZG", f"{python} {stub} zg")
    monkeypatch.setenv("INDEX_FINALIZE_SERENA", f"{python} {stub} serena")
    return repo


def _ci_job(text: str, name: str) -> str:
    """The block of one job in `ci.yml`, from its key to the next at the same
    indent. Jobs are two-space indented under `jobs:`, so a line starting with
    exactly two spaces and a non-blank, non-comment character begins a job."""
    block = text.split(f"\n  {name}:\n", 1)[1]
    lines = []
    for line in block.splitlines():
        if line.startswith("  ") and not line.startswith("   ") and line.strip():
            break
        lines.append(line)
    return "\n".join(lines)


def _calls(repo: Path) -> list[list[str]]:
    calls = repo.parent / f"{repo.name}-scratch" / "stub-out" / "calls.log"
    if not calls.is_file():
        return []
    return [
        line.split()
        for line in calls.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestTheGraphCheckReadsSourceNotHistory:
    """The fingerprint layer decides; git history is a legacy fallback only."""

    def test_a_missing_graph_is_missing(self, repo: Path) -> None:
        assert _preflight().check_graph(repo)["state"] == "missing"

    def test_an_unparseable_graph_is_corrupt(
        self, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _write(repo, GRAPH, "{not json")
        code, _ = _run(capsys, _preflight(), str(repo), "--checks", "graph", "--json")
        assert code == 1

    def test_a_graph_without_a_node_list_is_corrupt(self, repo: Path) -> None:
        _write(repo, GRAPH, json.dumps({"built_at_commit": "0" * 40, "nodes": {}}))
        verdict = _preflight().check_graph(repo)
        assert verdict["state"] == "corrupt"
        assert "node list" in verdict["detail"]

    def test_a_stamped_graph_needs_no_git_history(self, repo: Path) -> None:
        """A shallow clone can still verify: the stamped path reads no history."""
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_a_stale_stamped_graph_reports_stale(self, repo: Path) -> None:
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(repo, "src/a.py", "x = 2\n")
        verdict = _preflight().check_graph(repo)
        assert verdict["state"] == "stale"
        assert "source content changed" in verdict["detail"]

    def test_a_silently_truncated_graph_flips_the_fingerprint(self, repo: Path) -> None:
        """Integrity is folded into the stamp: a shrink inside a parseable
        graph is a change, and the checker must not trust the old stamp."""
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        graph = json.loads((repo / GRAPH).read_text(encoding="utf-8"))
        graph["nodes"] = []
        (repo / GRAPH).write_text(json.dumps(graph), encoding="utf-8")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_a_legacy_graph_with_unreadable_history_is_corrupt(
        self, repo: Path
    ) -> None:
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=False))
        verdict = _preflight().check_graph(repo)
        assert verdict["state"] == "corrupt"
        assert "built_at_commit unreadable" in verdict["detail"]

    def test_a_legacy_graph_compares_names(self, repo: Path) -> None:
        head = _git(repo, "rev-parse", "HEAD").strip()
        _write_graph(repo, _graph_payload(repo, head, stamped=False))
        assert _preflight().check_graph(repo)["state"] == "fresh"
        _write(repo, "src/new.py", "y = 1\n")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_a_deleted_source_file_stales_the_graph(self, repo: Path) -> None:
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        (repo / "src" / "a.py").unlink()
        assert _preflight().check_graph(repo)["state"] == "stale"


class TestTheGeneratedArtifactsCannotInvalidateTheirOwnStamp:
    """The handoff commit must never read as a source change."""

    def test_committing_the_portable_artifacts_keeps_the_graph_fresh(
        self, stubbed: Path
    ) -> None:
        repo = stubbed
        code, payload = _finalize_run(repo, "--targets", "graph", "--commit")
        assert code == 0, payload
        assert payload["commit"]["state"] == "committed"
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_the_handoff_commit_touches_only_the_two_artifacts(
        self, stubbed: Path
    ) -> None:
        repo = stubbed
        code, payload = _finalize_run(repo, "--targets", "graph", "--commit")
        assert code == 0, payload
        sha = payload["commit"]["sha"]
        changed = _git(repo, "show", "--name-only", "--format=", sha).split()
        assert sorted(changed) == sorted([GRAPH, REPORT])

    def test_a_second_handoff_commits_nothing(self, stubbed: Path) -> None:
        repo = stubbed
        _finalize_run(repo, "--targets", "graph", "--commit")
        code, payload = _finalize_run(repo, "--targets", "graph", "--commit")
        assert code == 0, payload
        assert payload["commit"]["state"] == "nothing"

    def test_only_the_stale_target_is_rebuilt(self, stubbed: Path) -> None:
        repo = stubbed
        _finalize_run(repo, "--targets", "graph", "--commit")
        (repo / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
        # Stamp zvec after the edit, so it genuinely covers the new content and
        # a rebuild of it would be waste rather than a repair.
        _write_manifest(repo, _manifest(repo))
        _write_stamp(repo)
        _write_serena(repo)
        _commit(repo, "chore: change source")
        before = len(_calls(repo))
        code, payload = _finalize_run(repo, "--commit")
        assert code == 0, payload
        assert payload["targets"]["graph"]["state"] == "fresh"
        assert payload["targets"]["zvec"]["state"] == "skipped"
        assert payload["targets"]["serena"]["state"] == "skipped"
        new_calls = _calls(repo)[before:]
        assert new_calls
        assert all(call[0] == "graphify" for call in new_calls)


def _finalize_run(repo: Path, *argv: str) -> tuple[int, Any]:
    """Run finalize's `main` and capture its JSON.

    `--json` is appended so the payload is machine-readable regardless of the
    caller's other flags; capture with `redirect_stdout` because these runs
    are driven from helper methods with no pytest capture fixture in scope.
    """
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = _finalize().main([str(repo), *argv, "--json"])
    out = buffer.getvalue()
    return code, json.loads(out) if out.strip() else {}


class TestTheFinalizeOrchestrationIsObservable:
    """Skip, plan, rebuild, verify, fail — each state is asserted, not implied."""

    def test_a_wrong_root_is_rejected(self, tmp_path: Path) -> None:
        import contextlib
        import io

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = _finalize().main([str(tmp_path), "--read-only"])
        assert code == 2
        assert "not a git checkout" in err.getvalue()

    def test_read_only_plans_without_writing(self, stubbed: Path) -> None:
        repo = stubbed
        code, payload = _finalize_run(repo, "--read-only", "--json")
        assert code == 0, payload
        assert all(
            result["state"] == "planned" for result in payload["targets"].values()
        )
        assert payload["commit"] is None
        assert not _calls(repo)
        assert not (repo / "graphify-out").exists()
        assert not (repo / MANIFEST).exists()
        # A lease file is a write, and a read-only plan must be safe to run
        # beside a live rebuild: it takes no lease at all.
        assert not _finalize()._lease_dir(repo).exists()

    def test_a_fresh_target_is_skipped_without_a_rebuild(self, stubbed: Path) -> None:
        repo = stubbed
        _finalize_run(repo, "--targets", "graph")
        code, payload = _finalize_run(repo, "--targets", "graph", "--json")
        assert code == 0, payload
        assert payload["targets"]["graph"]["state"] == "skipped"

    def test_the_serena_plan_names_the_pinned_source(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An unpinned serena resolves the branch tip; a release whose template
        gained a field re-saves the tracked ``.serena/project.yml`` on load.
        The probe and the rebuild both name the pinned release."""
        pf = _preflight()
        assert "@" in pf.SERENA_SOURCE
        assert pf.SERENA_SOURCE in pf.SERENA_PROBE
        monkeypatch.delenv("INDEX_FINALIZE_SERENA", raising=False)
        module = _finalize()
        planned = module._planned_serena(stubbed)
        assert any(pf.SERENA_SOURCE in action for action in planned), planned
        captured: list[list[str]] = []
        monkeypatch.setattr(
            module, "_run_tool", lambda argv, root: captured.append(list(argv))
        )
        module._rebuild_serena(stubbed)
        assert captured and pf.SERENA_SOURCE in " ".join(captured[0]), captured

    def test_a_serena_rebuild_leaves_the_cache_current(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Serena rewrites a cache file only when its contents changed, so a
        rebuild of an unchanged tree leaves the old mtime. The age gate must
        not keep a just-rebuilt cache stale: finalize marks it current after
        the index command succeeds."""
        repo = stubbed
        _write_serena(repo)
        old = time.time() - 23 * 86400
        for path in (repo / ".serena" / "cache").rglob("*"):
            if path.is_file():
                os.utime(path, (old, old))
        noop = _stub_script(repo, "serena-noop.sh", "exit 0\n")
        monkeypatch.setenv("INDEX_FINALIZE_SERENA", str(noop))
        code, payload = _finalize_run(repo, "--targets", "serena")
        assert code == 0, payload
        assert payload["targets"]["serena"]["state"] == "fresh"

    def test_a_rebuild_that_leaves_the_check_stale_fails(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The stamp is written from the tree as it stands, so the verdict after
        a rebuild normally passes; an artifact that cannot be stamped at all
        must fail the target rather than publish a graph nobody can verify."""
        repo = stubbed
        scratch = repo.parent / f"{repo.name}-scratch"
        failing = scratch / "failing-tool.sh"
        _write(
            scratch,
            "failing-tool.sh",
            "#!/bin/sh\n"
            f'printf \'{{"built_at_commit": "bad", "nodes": \' '
            f'> "{repo}/graphify-out/graph.json"\n',
        )
        failing.chmod(0o755)
        monkeypatch.setenv("INDEX_FINALIZE_GRAPHIFY", str(failing))
        code, payload = _finalize_run(repo, "--targets", "graph", "--json")
        assert code == 1
        assert payload["targets"]["graph"]["state"] == "failed"
        assert "unreadable after rebuild" in payload["targets"]["graph"]["detail"]

    def test_a_rebuild_the_check_still_rejects_fails(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The post-rebuild verdict, not the tool's exit status, decides. A
        writer that produces an index for another tree leaves a check that still
        says ``corrupt``, and finalize must report that."""
        repo = stubbed
        scratch = repo.parent / f"{repo.name}-scratch"
        elsewhere = scratch / "elsewhere-zg.py"
        elsewhere.write_text(
            "import json, pathlib\n"
            "directory = pathlib.Path('.zvec-grep')\n"
            "directory.mkdir(exist_ok=True)\n"
            "(directory / 'manifest.json').write_text(json.dumps({\n"
            "    'updatedTime': 1,\n"
            "    'rootPaths': [{'absolutePath': '/somewhere/else'}],\n"
            "    'embedding': {'provider': 'local', 'model': 'potion-code-16m-v2'},\n"
            "}))\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("INDEX_FINALIZE_ZG", f"{sys.executable} {elsewhere}")
        code, payload = _finalize_run(repo, "--targets", "zvec", "--json")
        assert code == 1
        assert payload["targets"]["zvec"]["state"] == "failed"
        assert "reports corrupt" in payload["targets"]["zvec"]["detail"]

    def test_a_tool_failure_is_reported_and_exit_nonzero(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = stubbed
        scratch = repo.parent / f"{repo.name}-scratch"
        failing = scratch / "crashing-tool.sh"
        _write(
            scratch,
            "crashing-tool.sh",
            "#!/bin/sh\nexit 3\n",
        )
        failing.chmod(0o755)
        monkeypatch.setenv("INDEX_FINALIZE_GRAPHIFY", str(failing))
        code, payload = _finalize_run(repo, "--targets", "graph", "--json")
        assert code == 1
        assert payload["targets"]["graph"]["state"] == "failed"

    def test_a_dirty_tree_refuses_the_handoff_commit(self, stubbed: Path) -> None:
        """The stamp records the fingerprint of the tree as it stands. A
        change left uncommitted would be described by a fingerprint that never
        matches any commit, and the next gate would flag the artifacts this
        publishes — so finalize refuses instead of committing a lie, leaves
        HEAD where it was, and exits 2 because the tree cannot be used."""
        repo = stubbed
        (repo / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
        head_before = _git(repo, "rev-parse", "HEAD")
        commits_before = _git(repo, "rev-list", "--count", "HEAD")
        code, payload = _finalize_run(repo, "--targets", "graph", "--commit")
        assert code == 2
        assert payload["commit"]["state"] == "refused"
        assert "commit source before finalizing" in payload["commit"]["detail"]
        assert _git(repo, "rev-parse", "HEAD") == head_before
        assert _git(repo, "rev-list", "--count", "HEAD") == commits_before


class TestTheZvecCheckReadsItsContentStamp:
    """``manifest.json`` says an index exists and names its root; only the
    hashes ``finalize`` records say *what* it covers. A stampless index is
    therefore never ``fresh``: mtimes are rewritten by every branch switch and
    rebase, so they can neither prove nor disprove content."""

    def test_a_missing_manifest_is_missing(self, repo: Path) -> None:
        assert _preflight().check_zvec(repo)["state"] == "missing"

    def test_a_manifest_pointing_elsewhere_is_corrupt(
        self, repo: Path, tmp_path: Path
    ) -> None:
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        _write_manifest(repo, _manifest(elsewhere))
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "corrupt"
        assert "is not" in verdict["detail"]

    def test_an_unexpected_embedding_is_stale(self, repo: Path) -> None:
        manifest = _manifest(repo)
        manifest["embedding"] = {"provider": "local", "model": "other-model"}
        _write_manifest(repo, manifest)
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "stale"
        assert "embedding" in verdict["detail"]

    def test_a_matching_stamp_is_fresh(self, repo: Path) -> None:
        _write_manifest(repo, _manifest(repo))
        _write_stamp(repo)
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "fresh"
        assert "content stamp" in verdict["detail"]

    def test_a_stamp_for_other_content_is_stale_and_names_the_paths(
        self, repo: Path
    ) -> None:
        _write_manifest(repo, _manifest(repo))
        _write_stamp(repo)
        (repo / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "stale"
        assert verdict["detail"].startswith("1 eligible file(s) changed")

    def test_a_new_file_counts_as_a_changed_path(self, repo: Path) -> None:
        _write_manifest(repo, _manifest(repo))
        _write_stamp(repo)
        _write(repo, "src/new.py", "y = 1\n")
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "stale"
        assert verdict["detail"].startswith("1 eligible file(s) changed")

    def test_a_stamp_for_another_tree_is_corrupt(self, repo: Path) -> None:
        _write_manifest(repo, _manifest(repo))
        _write_stamp(repo, recorded_root="/somewhere/else")
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "corrupt"
        assert "freshness stamp root" in verdict["detail"]

    def test_an_unstamped_index_is_never_fresh(self, repo: Path) -> None:
        """The legacy index: coherent manifest, nothing newer than it, and the
        verdict is still not ``fresh`` — nothing proves what it covers."""
        _write_manifest(repo, _manifest(repo))
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "stale"
        assert "content stamp" in verdict["detail"]

    def test_an_unstamped_index_older_than_the_source_says_so(self, repo: Path) -> None:
        _write_manifest(repo, _manifest(repo, updated_ms=1))
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "stale"
        assert "mtime" in verdict["detail"]

    def test_the_stamp_never_enters_the_graph_fingerprint(self, repo: Path) -> None:
        """`.zvec-grep/` is generated: writing the zvec evidence must not stale
        the artifact that shares the tree with it."""
        pf = _preflight()
        _write_manifest(repo, _manifest(repo))
        before = pf.fingerprint(repo)
        _write_stamp(repo)
        assert (repo / STAMP).is_file()
        assert pf.fingerprint(repo) == before


class TestASerenaCacheMustAnswer:
    """A cache directory that parses is not evidence its symbols track source.

    The check runs a session against the project's language server and asks its
    tool layer to resolve the committed probe symbol. Every answer other than a
    resolution inside this working tree is ``stale``: a session that cannot
    start, times out, errors, answers in prose, or names a symbol or a file that
    is not here must never read as ``fresh``.
    """

    def test_an_absent_cache_is_missing_without_a_probe(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A command that cannot run would report `stale`; `missing` proves the
        # probe was never paid for a tree with nothing to load.
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", "/nonexistent/serena-probe")
        assert _preflight().check_serena(repo)["state"] == "missing"

    def test_an_empty_cache_is_missing(self, repo: Path) -> None:
        (repo / ".serena/cache/python").mkdir(parents=True)
        assert _preflight().check_serena(repo)["state"] == "missing"

    def test_a_session_resolving_the_symbol_is_fresh(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "fresh"
        assert "probe resolved FunctualizeApp in src/a.py" in verdict["detail"]

    def test_a_session_that_cannot_start_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", "/nonexistent/serena-probe")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "could not run" in verdict["detail"]

    def test_a_session_that_times_out_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "timeout"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "0.5")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "timed out after 0.5s" in verdict["detail"]

    def test_a_session_that_exits_without_answering_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "exit"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "without answering" in verdict["detail"]

    def test_a_session_that_returns_a_jsonrpc_error_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "rpc-error"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "unknown tool" in verdict["detail"]

    def test_a_tool_error_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "is-error"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "reported an error: symbol not found" in verdict["detail"]

    def test_an_empty_answer_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "empty"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "no answer for FunctualizeApp" in verdict["detail"]

    def test_prose_instead_of_a_symbol_list_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "prose"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "resolved no FunctualizeApp in this tree" in verdict["detail"]

    def test_a_longer_name_is_not_the_symbol(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Substring matches are not the declared symbol: a probe that answers
        about `FunctualizeAppFactory` proves nothing about `FunctualizeApp`."""
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "collision"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "resolved no FunctualizeApp in this tree" in verdict["detail"]

    def test_a_resolution_outside_the_tree_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A cache that still names a deleted or foreign file is answering
        about a tree that no longer exists."""
        _write_serena(repo)
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", _mcp_probe(repo, "foreign"))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "resolved no FunctualizeApp in this tree" in verdict["detail"]

    def test_a_cache_with_no_committed_probe_symbol_is_unproven(
        self, repo: Path
    ) -> None:
        """Unproven, not fresh: a tree that declares nothing to resolve has no
        way to show its cache tracks the source."""
        _write_serena(repo)
        (repo / "index-contract.json").unlink()
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "unproven"
        assert "probe_symbol" in verdict["detail"]

    def test_a_skipped_probe_is_unproven_and_never_spawns(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Skipping the probe proves nothing, so it can never read as fresh —
        and the command is never run, which is what makes the skip cheap."""
        _write_serena(repo)
        marker = repo.parent / "probe-skipped-marker"
        probe = _stub_script(repo, "probe-marker.sh", f"touch {marker}\n")
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", str(probe))
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_PROBE", "0")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "unproven"
        assert "INDEX_PREFLIGHT_SERENA_PROBE=0" in verdict["detail"]
        assert not marker.exists()

    def test_a_cache_older_than_the_newest_eligible_source_is_stale(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A probe can resolve a symbol out of a snapshot older than the tree
        it is supposed to describe. Age is compared against the newest eligible
        source, the stale verdict costs no language-server start, and the gate
        exits non-zero."""
        _write_serena(repo)
        marker = repo.parent / "probe-paid-for-stale-cache"
        probe = _stub_script(repo, "probe-marker.sh", f"touch {marker}\n")
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA", str(probe))
        old = time.time() - 23 * 86400
        for path in (repo / ".serena" / "cache").rglob("*"):
            if path.is_file():
                os.utime(path, (old, old))
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "stale"
        assert "older than newest eligible source" in verdict["detail"]
        gate = subprocess.run(
            [
                sys.executable,
                str(_PREFLIGHT),
                str(repo),
                "--checks",
                "serena",
                "--mode",
                "gate",
            ],
            capture_output=True,
            text=True,
        )
        assert gate.returncode == 1
        assert "stale" in gate.stdout
        assert not marker.exists()

    def test_the_declared_symbol_is_what_the_probe_asks_for(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The contract file decides the question; a stale cache can only be
        caught if the stub is asked for the symbol the tree declares."""
        _write(
            repo,
            "index-contract.json",
            json.dumps({"serena": {"probe_symbol": "SomethingElse"}}),
        )
        # Written after the contract edit: the cache must not predate the
        # newest eligible source, or the age check answers before the probe.
        _write_serena(repo)
        monkeypatch.setenv(
            "INDEX_PREFLIGHT_SERENA",
            _mcp_probe(repo, "ok", name="functualize/SomethingElse"),
        )
        monkeypatch.setenv("INDEX_PREFLIGHT_SERENA_TIMEOUT", "10")
        verdict = _preflight().check_serena(repo)
        assert verdict["state"] == "fresh"
        assert "SomethingElse in src/a.py" in verdict["detail"]


class TestTheGateSurfacesWhatAShellWouldSee:
    """One process run, so the exit codes are pinned as a caller sees them."""

    def test_gate_exits_one_on_stale_and_report_exits_zero(self, repo: Path) -> None:
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(repo, "src/a.py", "x = 2\n")
        gate = subprocess.run(
            [
                sys.executable,
                str(_PREFLIGHT),
                str(repo),
                "--checks",
                "graph",
                "--mode",
                "gate",
            ],
            capture_output=True,
            text=True,
        )
        assert gate.returncode == 1
        report = subprocess.run(
            [
                sys.executable,
                str(_PREFLIGHT),
                str(repo),
                "--checks",
                "graph",
                "--mode",
                "report",
            ],
            capture_output=True,
            text=True,
        )
        assert report.returncode == 0

    def test_an_unknown_check_is_rejected(
        self, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, _ = _run(capsys, _preflight(), str(repo), "--checks", "nope", "--json")
        assert code == 2

    def test_a_non_directory_root_is_rejected(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, _ = _run(capsys, _preflight(), str(tmp_path / "absent"), "--json")
        assert code == 2

    def test_a_tree_outside_git_is_rejected_with_a_message(
        self, tmp_path: Path
    ) -> None:
        """The report carries a fingerprint, so a root git cannot list is as
        unusable as a missing one: a message and exit 2, never a traceback."""
        result = subprocess.run(
            [
                sys.executable,
                str(_PREFLIGHT),
                str(tmp_path),
                "--checks",
                "graph",
                "--json",
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 2
        assert result.stderr.startswith("index-preflight: git ")
        assert "Traceback" not in result.stderr


class TestCleanupArtifactsDoNotInvalidateTheStamp:
    """Both trees the cleanup lane deletes are outside the graph's input scope,
    so clearing them cannot stale the graph: `.spec/` by an explicit exclusion,
    `contributor/architecture/research/` by the pattern this contract added.

    That is the verified behavior behind the CI lane: the cleanup commit runs
    `index-freshness` like every other lane, and it can pass. The trees that
    stay graph-eligible — `docs/`, `contributor/architecture/dependency-graph.md`
    — still stale it, which is why the lane is not exempted.
    """

    def _mirror_real_scope(self, repo: Path) -> None:
        # The production `.graphifyignore` excludes both cleanup trees; the
        # fixture's minimal config must say the same or the tests below would
        # exercise a scope the real repo does not have.
        _write(
            repo,
            ".graphifyignore",
            "graphify-out/\n.zvec-grep/\n.serena/\n.spec/\n"
            "contributor/architecture/research/\n",
        )

    def test_the_spec_tree_is_excluded_at_the_path_level(self) -> None:
        """The freshness invariants below hold only because the exclusion
        operates on the path, not on the file's content or suffix. Pin the
        mechanism directly: a `.spec/` pattern must exclude the whole subtree.
        """
        ex = _excluded()
        assert ex(".spec/features/demo/tasks.md", [".spec/"])
        assert ex(".spec/STATUS.md", [".spec/"])
        assert not ex("docs/index.md", [".spec/"])
        assert not ex("src/a.py", [".spec/"])

    def test_the_real_scope_excludes_the_research_tree_only(self) -> None:
        """Read the shipped config, not a copy of it: the cleanup lane's green
        depends on this exact file listing the research tree and not `docs/`."""
        patterns = _preflight()._exclusions(_ROOT)
        ex = _excluded()
        assert ex("contributor/architecture/research/MCH-1/notes.md", patterns)
        assert ex("contributor/architecture/research/", patterns)
        assert not ex("contributor/architecture/dependency-graph.md", patterns)
        assert not ex("docs/user-guide/index.md", patterns)
        assert not ex("AGENTS.md", patterns)

    def test_the_research_tree_is_excluded_at_the_path_level(self) -> None:
        ex = _excluded()
        assert ex(
            "contributor/architecture/research/demo/evidence.md",
            ["contributor/architecture/research/"],
        )
        assert not ex(
            "contributor/architecture/dependency-graph.md",
            ["contributor/architecture/research/"],
        )

    def test_creating_a_feature_artifact_leaves_the_graph_fresh(
        self, repo: Path
    ) -> None:
        self._mirror_real_scope(repo)
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        assert _preflight().check_graph(repo)["state"] == "fresh"
        _write(repo, ".spec/features/demo/tasks.md", "# Tasks\n")
        _commit(repo, "spec: add feature artifacts")
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_modifying_a_feature_artifact_leaves_the_graph_fresh(
        self, repo: Path
    ) -> None:
        self._mirror_real_scope(repo)
        _write(repo, ".spec/features/demo/tasks.md", "# Tasks\n")
        _commit(repo, "spec: add feature artifacts")
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(repo, ".spec/features/demo/tasks.md", "# Tasks\n\n- [x] done\n")
        _commit(repo, "spec: update feature artifacts")
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_committed_cleanup_deletion_leaves_the_graph_fresh(
        self, repo: Path
    ) -> None:
        """The cleanup lane's own commit: delete both trees after the parent
        landed, and the fingerprint must not move."""
        self._mirror_real_scope(repo)
        _write(repo, ".spec/features/demo/tasks.md", "# Tasks\n")
        _write(repo, "contributor/architecture/research/demo/evidence.md", "# E\n")
        _commit(repo, "spec: add feature and research artifacts")
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _git(repo, "rm", "-r", ".spec/features/demo")
        _git(repo, "rm", "-r", "contributor/architecture/research/demo")
        _commit(repo, "spec: clear feature and research artifacts")
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_a_source_change_stales_the_graph(self, repo: Path) -> None:
        self._mirror_real_scope(repo)
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(repo, "src/a.py", "x = 2\n")
        _commit(repo, "feat: change source")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_a_docs_change_stales_the_graph(self, repo: Path) -> None:
        self._mirror_real_scope(repo)
        _write(repo, "docs/index.md", "# Docs\n")
        _commit(repo, "docs: add docs")
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(repo, "docs/index.md", "# Docs\n\nMore.\n")
        _commit(repo, "docs: edit docs")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_a_docs_deletion_stales_the_graph(self, repo: Path) -> None:
        """The lane stays honest: `docs/` is graph-eligible, so deleting it is
        a source change and the graph must say so."""
        self._mirror_real_scope(repo)
        _write(repo, "docs/index.md", "# Docs\n")
        _commit(repo, "docs: add docs")
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _git(repo, "rm", "docs/index.md")
        _commit(repo, "docs: drop docs")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_deleting_the_dependency_graph_stales_the_graph(self, repo: Path) -> None:
        self._mirror_real_scope(repo)
        _write(repo, "contributor/architecture/dependency-graph.md", "# Deps\n")
        _commit(repo, "docs: add dependency graph")
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _git(repo, "rm", "contributor/architecture/dependency-graph.md")
        _commit(repo, "docs: drop dependency graph")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_a_graphifyignore_change_stales_the_graph(self, repo: Path) -> None:
        self._mirror_real_scope(repo)
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(
            repo,
            ".graphifyignore",
            "graphify-out/\n.zvec-grep/\n.serena/\n.spec/\n"
            "contributor/architecture/research/\n# comment\n",
        )
        _commit(repo, "chore: adjust graphify scope")
        assert _preflight().check_graph(repo)["state"] == "stale"


class TestTheFingerprintIsContentOnly:
    """What enters the hash decides whether the contract can ever be green."""

    def test_generated_directories_are_excluded(self, repo: Path) -> None:
        pf = _preflight()
        before = pf.fingerprint(repo)
        _write(repo, "graphify-out/extra.json", "{}")
        _write(repo, ".zvec-grep/journal", "x")
        _write(repo, ".serena/cache/python/symbols.txt", "y")
        assert pf.fingerprint(repo) == before

    def test_scope_configs_are_always_eligible(self, repo: Path) -> None:
        pf = _preflight()
        before = pf.fingerprint(repo)
        _write(
            repo,
            ".graphifyignore",
            "graphify-out/\n.zvec-grep/\n.serena/\n# now with a comment\n",
        )
        assert pf.fingerprint(repo) != before

    def test_a_dirty_source_file_changes_the_fingerprint(self, repo: Path) -> None:
        pf = _preflight()
        before = pf.fingerprint(repo)
        (repo / "src" / "a.py").write_text("x = 99\n", encoding="utf-8")
        assert pf.fingerprint(repo) != before


class TestConcurrentTreesDoNotShareState:
    """Two checkouts, two verdicts: nothing in the contract is ambient."""

    @staticmethod
    def _other_tree(tmp_path: Path) -> Path:
        other = tmp_path / "other"
        other.mkdir()
        _git(other, "init", "-q", "-b", "master")
        _git(other, "config", "user.email", "tester@example.invalid")
        _git(other, "config", "user.name", "Tester")
        _write(other, ".graphifyignore", "graphify-out/\n.zvec-grep/\n.serena/\n")
        _write(other, "src/a.py", "x = 1\n")
        _commit(other, "chore: base")
        return other

    def test_each_tree_reports_on_its_own_state(
        self, stubbed: Path, tmp_path: Path
    ) -> None:
        repo = stubbed
        other = self._other_tree(tmp_path)
        # Stamp each tree against its own live fingerprint, so a verdict that
        # leaked between the two would flip one of them stale.
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write_graph(other, _graph_payload(other, "0" * 40, stamped=True))
        assert _preflight().check_graph(repo)["state"] == "fresh"
        assert _preflight().check_graph(other)["state"] == "fresh"
        _write(other, "src/a.py", "x = 2\n")
        assert _preflight().check_graph(other)["state"] == "stale"
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_a_manifest_built_for_another_tree_is_corrupt(
        self, stubbed: Path, tmp_path: Path
    ) -> None:
        repo = stubbed
        other = self._other_tree(tmp_path)
        _write_manifest(repo, _manifest(other))
        assert _preflight().check_zvec(repo)["state"] == "corrupt"


class TestTheWorkflowCannotSilentlyStopChecking:
    """Pin the freshness gate in `ci.yml`, as text.

    The job is not a required context, so if a future edit drops it, weakens
    its lane condition, or swaps the gate mode for a report that always
    passes, nothing else notices. These assertions are that notice.
    """

    def test_the_freshness_job_exists_and_runs_the_gate(self) -> None:
        text = _CI_WORKFLOW.read_text(encoding="utf-8")
        assert "index-freshness:" in text
        assert "scripts/index-preflight.py . --checks graph --mode gate" in text

    def test_the_freshness_job_runs_on_every_lane(self) -> None:
        text = _CI_WORKFLOW.read_text(encoding="utf-8")
        job = _ci_job(text, "index-freshness")
        assert "needs: spec-only-change" in job
        assert "outputs.skip != 'true'" not in job
        assert "outputs.no_code" not in job

    def test_the_freshness_job_has_no_path_filter(self) -> None:
        text = _CI_WORKFLOW.read_text(encoding="utf-8")
        job = _ci_job(text, "index-freshness")
        assert "paths" not in job
        assert "paths-ignore" not in job

    def test_the_cleanup_lane_sees_a_red_freshness_gate_as_red(self) -> None:
        """The gate is a report that fails, not a report with an exemption.

        It used to be carved out of the predecessor check, because a cleanup
        whose parent edited an eligible doc left the graph stale by design.
        With both cleanup trees out of the graph's scope that carve-out is dead
        code — and keeping it would let a genuinely stale graph ride a cleanup
        commit into master.
        """
        vcp = _load("_fz_verify_cleanup_predecessor", _CLEANUP_PREDECESSOR)
        assert not hasattr(vcp, "NON_VALIDATION_JOBS")

        def verdicts(freshness: str) -> list[dict[str, object]]:
            jobs = {
                name: {"name": name, "conclusion": "success"}
                for name in vcp.VALIDATION_JOBS
            }
            jobs["spec-artifacts-cleared"] = {
                "name": "spec-artifacts-cleared",
                "conclusion": "failure",
            }
            jobs["research-artifacts-cleared"] = {
                "name": "research-artifacts-cleared",
                "conclusion": "success",
            }
            jobs["index-freshness"] = {
                "name": "index-freshness",
                "conclusion": freshness,
            }
            return list(jobs.values())

        assert vcp.validation_errors(verdicts("success")) == []
        for red in ("failure", "cancelled", "skipped"):
            assert vcp.validation_errors(verdicts(red)) == ["index-freshness"]
        # A red validation job is still red.
        broken = verdicts("success")
        broken.append({"name": "test-fast", "conclusion": "failure"})
        assert "test-fast" in vcp.validation_errors(broken)


def _lease_path(repo: Path) -> Path:
    return _finalize()._lease_dir(repo) / "lease.json"


def _wait_for(predicate: object, timeout: float = 30.0) -> bool:
    """Bounded wait for a child process to reach a state.

    Used only to handshake with a subprocess this test itself started, so the
    deadline is the whole of the synchronisation: no sleep is assumed to be
    long enough, and a state that never arrives fails the assertion after it.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():  # type: ignore[operator]
            return True
        time.sleep(0.02)
    return False


def _dead_pid() -> int:
    """The pid of a process this test already reaped, so it is provably gone."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


class TestARebuildIsSerialisedPerCheckout:
    """One lease per resolved root, outside the tree, held for the rebuild.

    Two rebuilds racing over one `.zvec-grep/` corrupt it; dropping the second
    request loses the caller's intent; and a lease left by a killed process
    must not lock the checkout forever. These cases pin all three.
    """

    def test_the_lease_lives_outside_the_checkout(self, repo: Path) -> None:
        """In-tree it would be eligible source and stale the graph it guards."""
        directory = _finalize()._lease_dir(repo)
        assert not directory.is_relative_to(repo)
        assert directory.name not in _preflight().eligible_files(repo)

    def test_a_read_only_plan_takes_no_lease(self, stubbed: Path) -> None:
        repo = stubbed
        code, payload = _finalize_run(repo, "--read-only")
        assert code == 0, payload
        assert payload["lease"]["state"] == "unclaimed"
        assert not _finalize()._lease_dir(repo).exists()

    def test_a_second_caller_queues_instead_of_racing(self, stubbed: Path) -> None:
        repo = stubbed
        directory = _finalize()._lease_dir(repo)
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / "lease.lock").open("a+", encoding="utf-8")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, payload = _finalize_run(repo, "--targets", "graph", "--commit")
        finally:
            handle.close()
        assert code == 0, payload
        assert payload["lease"]["state"] == "queued"
        assert payload["targets"]["graph"]["state"] == "queued"
        assert payload["commit"]["state"] == "skipped"
        assert _calls(repo) == []
        state = json.loads(_lease_path(repo).read_text(encoding="utf-8"))
        assert state["requested"] is True
        assert state["requested_targets"] == ["graph"]

    def test_the_holder_serves_a_queued_request(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A queued caller is not dropped: the holder rebuilds its targets in
        an extra pass before releasing, so both callers get what they asked."""
        repo = stubbed
        stub = _scratch(repo) / "stub_tool.py"
        slow = _stub_script(
            repo,
            "slow-graphify.sh",
            f'sleep 3\nexec "{sys.executable}" "{stub}" graphify "$@"\n',
        )
        monkeypatch.setenv("INDEX_FINALIZE_GRAPHIFY", str(slow))
        child = subprocess.Popen(
            [sys.executable, str(_FINALIZE), str(repo), "--targets", "graph", "--json"],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert _wait_for(
                lambda: (repo / MARKER).exists() or child.poll() is not None
            )
            assert (repo / MARKER).exists(), "the holder never started its rebuild"
            code, payload = _finalize_run(repo, "--targets", "zvec")
            assert code == 0, payload
            assert payload["lease"]["state"] == "queued"
            assert not any(call[0] == "zg" for call in _calls(repo))
            out, err = child.communicate(timeout=180)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=30)
        assert child.returncode == 0, err
        served = json.loads(out)
        assert served["lease"]["passes"] == 2
        assert served["targets"]["graph"]["state"] == "fresh"
        assert served["targets"]["zvec"]["state"] == "fresh"
        assert any(call[0] == "zg" for call in _calls(repo))
        assert not (repo / MARKER).exists()
        assert not _lease_path(repo).exists()

    def test_a_request_beyond_the_pass_budget_is_left_for_the_next_run(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Three waves arrive in one holder run; only one pass plus two extra
        passes fit the budget. The third request must survive the release in
        `lease.json` and be served by the next holder's first pass, not be
        drained into a `pending` list that is thrown away with the lease."""
        fin = _finalize()
        served: list[list[str]] = []
        waves = [["zvec"], ["serena"], ["graph"]]

        def stand_in(
            root: Path,
            names: list[str],
            *,
            force: bool,
            read_only: bool,
            lease: object,
        ) -> tuple[dict[str, dict[str, object]], bool]:
            wave = len(served)
            served.append(list(names))
            if wave < len(waves):
                # A queued caller arriving during this pass, through the real
                # acquire path: it cannot take the lock, so it records a request.
                fin._lease_acquire(root, waves[wave])
            return (
                {
                    name: {
                        "state": "fresh",
                        "detail": "stand-in",
                        "actions": [],
                    }
                    for name in names
                },
                False,
            )

        monkeypatch.setattr(fin, "_run_pass", stand_in)
        payload = fin.finalize(repo, ["graph"])
        assert served == [["graph"], ["zvec"], ["serena"]]
        assert payload["lease"]["passes"] == 3
        assert _lease_path(repo).exists(), (
            "the third wave's request died with the lease"
        )
        state = json.loads(_lease_path(repo).read_text(encoding="utf-8"))
        assert state["requested"] is True
        assert state["requested_targets"] == ["graph"]
        assert state["released"] is True
        assert state["phase"] == "released"
        assert payload["lease"]["requeued"] == ["graph"]

        handled = fin.finalize(repo, ["zvec"])
        assert served[3] == ["zvec", "graph"]
        assert handled["lease"]["passes"] == 1
        assert handled["lease"]["recovered"] is False
        assert "requeued" not in handled["lease"]
        assert not _lease_path(repo).exists()

    def test_a_lease_left_by_a_dead_process_is_recovered(self, stubbed: Path) -> None:
        repo = stubbed
        directory = _finalize()._lease_dir(repo)
        directory.mkdir(parents=True, exist_ok=True)
        _lease_path(repo).write_text(
            json.dumps(
                {
                    "pid": _dead_pid(),
                    "start_epoch": 1.0,
                    "root": str(repo),
                    "targets": ["graph"],
                    "phase": "graph",
                    "requested": False,
                    "requested_targets": [],
                }
            ),
            encoding="utf-8",
        )
        code, payload = _finalize_run(repo, "--targets", "graph")
        assert code == 0, payload
        assert payload["lease"]["recovered"] is True
        assert not _lease_path(repo).exists()

    def test_a_recycled_pid_is_not_mistaken_for_the_holder(self, stubbed: Path) -> None:
        """A live pid whose start time differs is a different process that
        inherited the number, so the leftover lease is stale, not a blocker."""
        repo = stubbed
        directory = _finalize()._lease_dir(repo)
        directory.mkdir(parents=True, exist_ok=True)
        _lease_path(repo).write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "start_epoch": 12345.0,
                    "root": str(repo),
                    "targets": ["graph"],
                    "phase": "graph",
                    "requested": False,
                    "requested_targets": [],
                }
            ),
            encoding="utf-8",
        )
        code, payload = _finalize_run(repo, "--targets", "graph")
        assert code == 0, payload
        assert payload["lease"]["recovered"] is True

    def test_a_lease_naming_the_live_holder_is_not_a_recovery(
        self, stubbed: Path
    ) -> None:
        repo = stubbed
        directory = _finalize()._lease_dir(repo)
        directory.mkdir(parents=True, exist_ok=True)
        started = _finalize()._proc_started(os.getpid())
        assert started is not None
        _lease_path(repo).write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "start_epoch": started,
                    "root": str(repo),
                    "targets": ["graph"],
                    "phase": "graph",
                    "requested": False,
                    "requested_targets": [],
                }
            ),
            encoding="utf-8",
        )
        code, payload = _finalize_run(repo, "--targets", "graph")
        assert code == 0, payload
        assert payload["lease"]["recovered"] is False

    def test_an_interrupted_rebuild_is_repaired_not_guessed(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """SIGTERM: the child dies, the lease is released, and the graph is
        left marked — so the next check says ``corrupt`` rather than trusting a
        half-written artifact, and the next finalize repairs it with no human
        cleanup."""
        repo = stubbed
        blocked = _stub_script(repo, "blocking-graphify.sh", "sleep 60\n")
        monkeypatch.setenv("INDEX_FINALIZE_GRAPHIFY", str(blocked))
        proc = subprocess.Popen(
            [sys.executable, str(_FINALIZE), str(repo), "--targets", "graph"],
            cwd=str(repo),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert _wait_for(lambda: (repo / MARKER).exists())
            assert (repo / MARKER).exists()
            proc.terminate()
            _, err = proc.communicate(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=30)
        assert proc.returncode == 130, err
        assert "interrupted" in err
        assert not _lease_path(repo).exists()
        verdict = _preflight().check_graph(repo)
        assert verdict["state"] == "corrupt"
        assert "rebuild interrupted" in verdict["detail"]
        # And the repair needs no manual step: the next finalize clears it.
        monkeypatch.setenv("INDEX_FINALIZE_GRAPHIFY", _graphify_stub(repo))
        code, payload = _finalize_run(repo, "--targets", "graph")
        assert code == 0, payload
        assert payload["targets"]["graph"]["state"] == "fresh"
        assert not (repo / MARKER).exists()


class TestTheSessionEntrypointIsTheOnlyPolicy:
    """`scripts/index-session.py` is what a session, a hook and a human run.

    Report is read-only in the strongest sense — no lease, no file, no change
    to `git status` — and ensure reuses finalize's policy rather than a second
    copy of it.
    """

    def _seed_fresh(self, repo: Path) -> None:
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write_manifest(repo, _manifest(repo))
        _write_stamp(repo)
        _write_serena(repo)

    def test_report_lists_every_target_and_exits_zero(
        self, stubbed: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo = stubbed
        self._seed_fresh(repo)
        assert _session().main([str(repo), "--mode", "report"]) == 0
        out = capsys.readouterr().out
        for name in ("graph", "zvec", "serena"):
            assert any(line.startswith(name) for line in out.splitlines()), out
        assert "fresh" in out

    def test_report_writes_nothing_and_leaves_git_status_identical(
        self, stubbed: Path
    ) -> None:
        repo = stubbed
        self._seed_fresh(repo)
        before = _git(repo, "status", "--porcelain")
        assert _session().main([str(repo), "--mode", "report"]) == 0
        assert _session().main([str(repo), "--mode", "report"]) == 0
        assert _git(repo, "status", "--porcelain") == before
        assert not _finalize()._lease_dir(repo).exists()

    def test_ensure_is_a_no_op_when_every_target_is_fresh(self, stubbed: Path) -> None:
        repo = stubbed
        self._seed_fresh(repo)
        assert _session().main([str(repo), "--mode", "ensure"]) == 0
        assert _calls(repo) == []

    def test_ensure_rebuilds_what_is_not_fresh(self, stubbed: Path) -> None:
        repo = stubbed
        self._seed_fresh(repo)
        _write(repo, "src/b.py", "y = 2\n")
        assert _session().main([str(repo), "--mode", "ensure"]) == 0
        assert any(call[0] == "graphify" for call in _calls(repo))
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_report_json_is_one_object_a_caller_can_decide_on(
        self, stubbed: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A post-checkout relay asks for `--mode report --json` and runs
        `ensure` only when `checks` cannot prove every target fresh, so the flag
        must parse and the output must be one JSON object and nothing else."""
        repo = stubbed
        self._seed_fresh(repo)
        assert _session().main([str(repo), "--mode", "report", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["root"] == str(repo.resolve())
        assert set(payload["checks"]) == {"graph", "zvec", "serena"}
        assert payload["checks"]["graph"]["state"] == "fresh"
        assert "ensured" not in payload
        assert not _finalize()._lease_dir(repo).exists()

    def test_report_json_names_a_stale_target(
        self, stubbed: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo = stubbed
        self._seed_fresh(repo)
        _write(repo, "src/b.py", "y = 2\n")
        assert _session().main([str(repo), "--mode", "report", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["checks"]["graph"]["state"] != "fresh"
        assert _calls(repo) == []

    def test_ensure_json_adds_what_each_rebuilt_target_ended_as(
        self, stubbed: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo = stubbed
        self._seed_fresh(repo)
        _write(repo, "src/b.py", "y = 2\n")
        assert _session().main([str(repo), "--mode", "ensure", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["checks"]["graph"]["state"] != "fresh"
        assert payload["ensured"]["graph"]["state"] == "fresh"

    def test_ensure_names_an_unknown_target(
        self, stubbed: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo = stubbed
        assert _session().main([str(repo), "--targets", "nope"]) == 2
        assert "unknown target" in capsys.readouterr().err

    def test_the_hook_forwards_the_report_and_never_writes(self, stubbed: Path) -> None:
        """A SessionStart hook must not fail, must not wait for a rebuild, and
        must not change the tree: the report is all it shows synchronously."""
        repo = stubbed
        self._seed_fresh(repo)
        before = _git(repo, "status", "--porcelain")
        result = subprocess.run(
            [sys.executable, str(_HOOK)],
            input=json.dumps({"cwd": str(repo)}),
            capture_output=True,
            text=True,
            timeout=120,
            env={**os.environ, "INDEX_SESSION_ENSURE": "0"},
        )
        assert result.returncode == 0, result.stderr
        assert "graph" in result.stdout
        assert _git(repo, "status", "--porcelain") == before

    def test_the_hook_reports_the_cache_unproven_without_probing(
        self, tmp_path: Path
    ) -> None:
        """Session start must not wait for a language server. The hook opts the
        report out of the probe, so serena reads `unproven` — and the stub that
        would leave a marker file is never started."""
        repo = tmp_path / "checkout"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "master")
        _write(repo, ".graphifyignore", "graphify-out/\n")
        _write(
            repo,
            "index-contract.json",
            json.dumps({"serena": {"probe_symbol": "FunctualizeApp"}}),
        )
        _write_serena(repo)
        marker = tmp_path / "probe-ran"
        probe = _stub_script(tmp_path, "probe-marker.sh", f"touch {marker}\n")
        result = subprocess.run(
            [sys.executable, str(_HOOK)],
            input=json.dumps({"cwd": str(repo)}),
            capture_output=True,
            text=True,
            timeout=300,
            env={
                **os.environ,
                "INDEX_SESSION_ENSURE": "0",
                "INDEX_PREFLIGHT_SERENA": str(probe),
            },
        )
        assert result.returncode == 0, result.stderr
        assert "serena" in result.stdout, result.stdout
        assert "unproven" in result.stdout, result.stdout
        assert not marker.exists(), "the hook paid for the probe"

    def test_a_non_checkout_cwd_falls_back_to_the_installed_checkout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The session's cwd is where it opened, not where the script lives; a
        subdirectory (or anything without a `.git`) must not be handed to the
        entrypoint as a root, and the hook must not fail over it."""
        # The hook falls back to the installed checkout, so the probe stub
        # resolves a symbol in *that* tree; what is under test is the root the
        # hook passes, not the verdict.
        probe = _mcp_probe(
            tmp_path,
            "ok",
            name="core/FunctualizeApp",
            relative="src/functualize/app/core.py",
        )
        result = subprocess.run(
            [sys.executable, str(_HOOK)],
            input=json.dumps({"cwd": str(tmp_path)}),
            capture_output=True,
            text=True,
            timeout=300,
            env={
                **os.environ,
                "INDEX_SESSION_ENSURE": "0",
                "INDEX_PREFLIGHT_SERENA": probe,
                "INDEX_PREFLIGHT_SERENA_TIMEOUT": "10",
            },
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip(), "the hook reported nothing"
        assert "not a git checkout" not in result.stderr


class TestTheOverheadIsSmall:
    """The gate must stay cheap enough to run on every PR, docs included."""

    def test_a_graph_check_completes_in_under_five_seconds(self, repo: Path) -> None:
        for i in range(40):
            _write(repo, f"src/mod_{i}.py", f"v = {i}\n")
        _commit(repo, "chore: bulk")
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        start = time.perf_counter()
        _preflight().check_graph(repo)
        assert time.perf_counter() - start < 5.0
