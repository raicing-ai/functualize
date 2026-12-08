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

Most cases call `main()` in-process against throwaway git repositories; one
runs preflight as a process so the exit code a shell sees is pinned too. The
rebuild tools are stubs invoked through `INDEX_FINALIZE_*` prefixes: what is
under test is the orchestration — skip, plan, rebuild, verify, commit — not
graphify's extractor.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_PREFLIGHT = _ROOT / "scripts" / "index-preflight.py"
_FINALIZE = _ROOT / "scripts" / "index-finalize.py"
_CI_WORKFLOW = _ROOT / ".github" / "workflows" / "ci.yml"
_CLEANUP_PREDECESSOR = _ROOT / ".github" / "scripts" / "verify_cleanup_predecessor.py"

GRAPH = "graphify-out/graph.json"
REPORT = "graphify-out/GRAPH_REPORT.md"
MANIFEST = ".zvec-grep/manifest.json"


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
    _write(tmp_path, "src/a.py", "x = 1\n")
    _commit(tmp_path, "chore: base")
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
        _write_manifest(repo, _manifest(repo))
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

    def test_a_fresh_target_is_skipped_without_a_rebuild(self, stubbed: Path) -> None:
        repo = stubbed
        _finalize_run(repo, "--targets", "graph")
        code, payload = _finalize_run(repo, "--targets", "graph", "--json")
        assert code == 0, payload
        assert payload["targets"]["graph"]["state"] == "skipped"

    def test_a_rebuild_that_leaves_the_check_stale_fails(
        self, stubbed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = stubbed
        scratch = repo.parent / f"{repo.name}-scratch"
        failing = scratch / "failing-tool.sh"
        _write(
            scratch,
            "failing-tool.sh",
            "#!/bin/sh\n"
            f'printf \'{{"built_at_commit": "bad", "nodes": [], "links": []}}\' '
            f'> "{repo}/graphify-out/graph.json"\n',
        )
        failing.chmod(0o755)
        monkeypatch.setenv("INDEX_FINALIZE_GRAPHIFY", str(failing))
        code, payload = _finalize_run(repo, "--targets", "graph", "--json")
        assert code == 1
        assert payload["targets"]["graph"]["state"] == "failed"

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
        publishes — so finalize refuses instead of committing a lie."""
        repo = stubbed
        (repo / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
        code, payload = _finalize_run(repo, "--targets", "graph", "--commit")
        assert code == 1
        assert payload["commit"]["state"] == "failed"
        assert "commit source before finalizing" in payload["commit"]["detail"]


class TestTheIndexesAreCheckedHonestly:
    """zvec and serena carry their own staleness and corruption signals."""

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

    def test_an_index_older_than_the_source_is_stale(self, repo: Path) -> None:
        _write_manifest(repo, _manifest(repo, updated_ms=1))
        assert _preflight().check_zvec(repo)["state"] == "stale"

    def test_an_unexpected_embedding_is_stale(self, repo: Path) -> None:
        manifest = _manifest(repo)
        manifest["embedding"] = {"provider": "local", "model": "other-model"}
        _write_manifest(repo, manifest)
        verdict = _preflight().check_zvec(repo)
        assert verdict["state"] == "stale"
        assert "embedding" in verdict["detail"]

    def test_an_empty_serena_cache_is_missing(self, repo: Path) -> None:
        (repo / ".serena/cache/python").mkdir(parents=True)
        assert _preflight().check_serena(repo)["state"] == "missing"

    def test_a_populated_serena_cache_is_fresh(self, repo: Path) -> None:
        _write_serena(repo)
        assert _preflight().check_serena(repo)["state"] == "fresh"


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


class TestCleanupArtifactsDoNotInvalidateTheStamp:
    """`.spec/features/**` is outside the graph's input scope, so clearing it
    cannot stale the graph. This is the verified behavior behind the CI
    lane: a cleanup commit that deletes only `.spec/features/**` artifacts
    leaves freshness unchanged, while eligible source (and the scope config
    itself) does stale it."""

    def _mirror_real_scope(self, repo: Path) -> None:
        # The production `.graphifyignore` excludes `.spec/`; the fixture's
        # minimal config must say the same or the test below would exercise a
        # scope the real repo does not have.
        _write(
            repo,
            ".graphifyignore",
            "graphify-out/\n.zvec-grep/\n.serena/\n.spec/\n",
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
        self._mirror_real_scope(repo)
        _write(repo, ".spec/features/demo/tasks.md", "# Tasks\n")
        _commit(repo, "spec: add feature artifacts")
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _git(repo, "rm", "-r", ".spec/features/demo")
        _commit(repo, "spec: clear feature artifacts")
        assert _preflight().check_graph(repo)["state"] == "fresh"

    def test_a_source_change_stales_the_graph(self, repo: Path) -> None:
        self._mirror_real_scope(repo)
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(repo, "src/a.py", "x = 2\n")
        _commit(repo, "feat: change source")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_a_docs_change_stales_the_graph(self, repo: Path) -> None:
        self._mirror_real_scope(repo)
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(repo, "docs/index.md", "# Docs\n")
        _commit(repo, "docs: change docs")
        assert _preflight().check_graph(repo)["state"] == "stale"

    def test_a_graphifyignore_change_stales_the_graph(self, repo: Path) -> None:
        self._mirror_real_scope(repo)
        _write_graph(repo, _graph_payload(repo, "0" * 40, stamped=True))
        _write(
            repo,
            ".graphifyignore",
            "graphify-out/\n.zvec-grep/\n.serena/\n.spec/\n# comment\n",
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

    def test_the_cleanup_lane_accepts_a_red_freshness_gate(self) -> None:
        """A red `index-freshness` is a truthful report, not a failed
        prerequisite: a cleanup commit whose feature-bearing parent edited an
        eligible doc leaves the graph stale, and the gate says so. Treating
        that red as "the parent did not validate" would punish the cleanup
        lane for the report this change just restored."""
        vcp = _load("_fz_verify_cleanup_predecessor", _CLEANUP_PREDECESSOR)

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

        assert vcp.validation_errors(verdicts("failure")) == []
        assert vcp.validation_errors(verdicts("cancelled")) == []
        # A red validation job is still red — only the report is exempt.
        red = verdicts("success")
        red.append({"name": "test-fast", "conclusion": "failure"})
        assert "test-fast" in vcp.validation_errors(red)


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
