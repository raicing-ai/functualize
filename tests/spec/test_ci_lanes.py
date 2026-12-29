"""The CI lane classifier: which pull requests skip which jobs.

`.github/scripts/ci_lanes.py` decides two of the lanes `ci.yml` runs, and the
`spec-only-change` job feeds its outputs to every heavy job's `if:`. The one
outcome that must never happen is a lane that skips a test which could fail,
so most of what is pinned here is the refusal side: a path the allowlists do
not name, an empty or unreadable range, a contributor file that is not
markdown — each lands in the full lane.

The documentation lane runs only the test files that name `docs/` or
`contributor/` as a path. The selection is by text, so the test that matters
most is `test_no_doc_reader_escapes_the_selection`: a helper module or a
plugin test that starts opening pages fails it, instead of leaving the lane
to skip that reader. The set it starts from was measured, not guessed: a run
of the whole root suite with an audit hook on `open` found the files in
`MEASURED_READERS`, and every one is selected.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / ".github" / "scripts" / "ci_lanes.py"
_CI_WORKFLOW = _ROOT / ".github" / "workflows" / "ci.yml"


def _lanes() -> Any:
    """Load the script out-of-tree, under a name of its own, registered in
    `sys.modules` before execution (see `test_message_hygiene_check._checker`)."""
    name = "_fz_ci_lanes"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


lanes = _lanes()

#: Every root-suite test file that opened a page under `docs/` or
#: `contributor/` in an audited run of the whole suite (Dec 2026).
MEASURED_READERS = {
    "tests/test_contributor_docs.py",
    "tests/spec/test_the_contract_count_is_one_number.py",
    "tests/spec/test_config_docs_ratchet.py",
    "tests/cli/test_config_vocabulary.py",
    "tests/integration/test_documented_runtime_store.py",
    "tests/surfaces/test_ai_config_docs.py",
    "tests/surfaces/test_parameter_docs_table.py",
    # Plugin suites, found by the escape check below, then run on their own.
    "plugins/credentials/functualize-secrets-aws/tests/test_scenarios.py",
    "plugins/credentials/functualize-secrets-bitwarden/tests/test_docs.py",
}

FULL = {"no_code": False, "doc_tests": False}
NO_CODE = {"no_code": True, "doc_tests": False}
DOC_TESTS = {"no_code": False, "doc_tests": True}


def _lane(*paths: str) -> dict[str, bool]:
    out = lanes.classify(paths)
    return {"no_code": out["no_code"], "doc_tests": out["doc_tests"]}


class TestTheNoCodeLane:
    @pytest.mark.parametrize(
        "paths",
        [
            (".github/workflows/docs.yml",),
            ("README.md", "CHANGELOG.md"),
            ("LICENSE",),
            ("NOTICE",),
        ],
    )
    def test_the_existing_allowlist_still_skips(self, paths: tuple[str, ...]) -> None:
        assert _lane(*paths) == NO_CODE

    def test_a_graph_only_refresh_skips(self) -> None:
        """The refresh `scripts/index-finalize.py --commit` makes: exactly the
        two portable artifacts. `index-freshness` still runs on this lane."""
        assert (
            _lane("graphify-out/graph.json", "graphify-out/GRAPH_REPORT.md") == NO_CODE
        )

    def test_a_graph_refresh_beside_root_markdown_skips(self) -> None:
        assert _lane("graphify-out/graph.json", "README.md") == NO_CODE

    @pytest.mark.parametrize(
        "path",
        [
            "graphify-out/extra.json",
            "graphify-out/.rebuild-in-progress",
            "src/functualize/app/core.py",
            "tests/test_contributor_docs.py",
            "pyproject.toml",
            "uv.lock",
            ".github/scripts/ci_lanes.py",
            ".graphifyignore",
            "src/functualize/README.md",
            "tests/README.md",
        ],
    )
    def test_anything_else_beside_the_graph_runs_everything(self, path: str) -> None:
        assert _lane("graphify-out/graph.json", path) == FULL


class TestChangelogFragments:
    """ADR-051: `changelog.d/*.md` is read by towncrier alone, which the
    `changelog-fragment` workflow runs on every pull request."""

    @pytest.mark.parametrize(
        "path", ["changelog.d/212.fixed.md", "changelog.d/+slug.added.md"]
    )
    def test_a_fragment_runs_no_test(self, path: str) -> None:
        assert _lane(path) == NO_CODE

    def test_a_fragment_beside_a_docs_page_runs_the_doc_tests(self) -> None:
        assert _lane("changelog.d/212.fixed.md", "docs/guides/shell.md") == DOC_TESTS

    @pytest.mark.parametrize(
        "path", ["changelog.d/sub/212.fixed.md", "changelog.d/212.fixed.rst"]
    )
    def test_anything_else_in_the_folder_runs_everything(self, path: str) -> None:
        assert _lane(path) == FULL

    @pytest.mark.parametrize(
        "path", ["CHANGELOG.md", "changelog.d/212.fixed.md", "changelog.d/template.md"]
    )
    def test_the_changelog_is_docs_input(self, path: str) -> None:
        """The docs site's Changelog page is built from both, so the docs jobs
        run on a change to either."""
        assert lanes.classify([path])["docs_or_workflows"] is True

    def test_other_root_markdown_is_not_docs_input(self) -> None:
        assert lanes.classify(["README.md"])["docs_or_workflows"] is False


class TestTheDocumentationLane:
    def test_a_contributor_page_runs_the_doc_tests(self) -> None:
        assert _lane("contributor/guides/concurrency.md") == DOC_TESTS

    @pytest.mark.parametrize(
        "path",
        [
            "docs/guides/shell.md",
            "docs/api/config.md",
            "docs/diagrams/boot.png",
            "docs/stylesheets/extra.css",
        ],
    )
    def test_a_docs_page_runs_the_doc_tests(self, path: str) -> None:
        """`docs/` used to be no-code, so a docs-only PR skipped the tests
        that check the config reference and parameter tables against the
        code, and a broken page surfaced on master."""
        assert _lane(path) == DOC_TESTS

    def test_a_docs_page_beside_a_graph_refresh_runs_the_doc_tests(self) -> None:
        assert _lane("docs/index.md", "graphify-out/graph.json") == DOC_TESTS

    def test_a_contributor_page_beside_a_graph_refresh_runs_the_doc_tests(self) -> None:
        """The shape that started this: a contributor guide and the graph it
        stales, refreshed again every time master moved."""
        assert (
            _lane(
                "contributor/guides/concurrency.md",
                "graphify-out/graph.json",
                "graphify-out/GRAPH_REPORT.md",
            )
            == DOC_TESTS
        )

    def test_a_contributor_page_beside_docs_and_workflows_runs_the_doc_tests(
        self,
    ) -> None:
        out = lanes.classify(
            ["contributor/adr/001-x.md", "docs/index.md", ".github/workflows/ci.yml"]
        )
        assert out == {
            "no_code": False,
            "doc_tests": True,
            "docs_or_workflows": True,
            "workflows_changed": True,
        }

    @pytest.mark.parametrize(
        "path",
        [
            "contributor/architecture/diagrams/boot-sequence.sequence.json",
            "src/functualize/_engine/executor.py",
            "tests/spec/test_the_contract_count_is_one_number.py",
            "scripts/index-preflight.py",
        ],
    )
    def test_a_contributor_page_beside_anything_unknown_runs_everything(
        self, path: str
    ) -> None:
        assert _lane("contributor/reference/code-map.md", path) == FULL
        assert _lane("docs/index.md", path) == FULL

    def test_the_contributor_tree_root_is_not_a_page(self) -> None:
        assert _lane("contributor.md") == NO_CODE  # a root markdown file
        assert _lane("contributor/") == FULL


class TestAnUnreadableRangeRunsEverything:
    def test_an_empty_range(self) -> None:
        assert lanes.classify([]) == {
            "no_code": False,
            "doc_tests": False,
            "docs_or_workflows": False,
            "workflows_changed": False,
        }

    def test_blank_lines_are_not_paths(self) -> None:
        assert _lane("", "  ") == FULL

    def test_a_path_git_quotes_matches_nothing(self) -> None:
        """`git diff --name-only` quotes a path with an unusual character; the
        quoted form is anchored out of both lists."""
        assert _lane('"docs/caf\\303\\251.md"') == FULL
        assert _lane('"contributor/caf\\303\\251.md"') == FULL


class TestTheCommandLine:
    def test_classify_prints_one_output_per_line(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(_SCRIPT), "classify"],
            input="contributor/guides/a.md\ngraphify-out/graph.json\n",
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.stdout.splitlines() == [
            "no_code=false",
            "doc_tests=true",
            "docs_or_workflows=false",
            "workflows_changed=false",
        ]

    def test_doc_tests_prints_the_selection(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(_SCRIPT), "doc-tests"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.stdout.splitlines() == lanes.doc_tests()

    def test_an_unknown_command_is_a_usage_error(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(_SCRIPT), "lanes"], capture_output=True, text=True
        )
        assert proc.returncode == 2


class TestTheDocTestSelection:
    def test_the_measured_readers_are_selected(self) -> None:
        assert set(lanes.doc_tests()) >= MEASURED_READERS

    def test_an_empty_tree_selects_nothing(self, tmp_path: Path) -> None:
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_a.py").write_text("def test_a(): pass\n")
        assert lanes.doc_tests(tmp_path) == []

    @pytest.mark.parametrize(
        "source",
        [
            'ROOT / "contributor" / "reference" / "code-map.md"',
            "ROOT / 'contributor/architecture/overview.md'",
            'Path("contributor/adr")',
            '"contributor/"',
            '_ROOT / "docs" / "api" / "config.md"',
            '"docs/guides/configuration.md"',
        ],
    )
    def test_a_path_literal_is_a_reader(self, source: str) -> None:
        assert lanes.reads_doc_tree(source)

    @pytest.mark.parametrize(
        "source",
        [
            '"""Per `contributor/guides/wiring-discipline.md`, this ..."""',
            'f"{step} is documented in contributor/reference/x.md "',
            '"contributor/reference/x.md in the same commit"',
            "def test_lists_record_contributors(): ...",
            '"see docs/guides/configuration.md for the table"',
            '"""The `docs/` tree is built by mkdocs."""',
        ],
    )
    def test_a_prose_mention_is_not(self, source: str) -> None:
        assert not lanes.reads_doc_tree(source)

    def test_no_doc_reader_escapes_the_selection(self) -> None:
        """Every Python file that names a documentation tree as a path is a
        root-suite test module the lane runs.

        The lane runs `test_*.py` files of the root suite and of each plugin's
        `tests/`, and nothing else, so a reader anywhere else would be skipped
        by it: a helper that builds the path for a test which never writes it,
        a `conftest.py`, an example's suite. If this fails, either move the
        path into the test that opens it, or widen `ci_lanes.doc_tests` to
        cover the new place — and keep this test the proof that it does.
        """
        selected = set(lanes.doc_tests())
        roots = [
            _ROOT / "tests",
            _ROOT / "examples",
            *(_ROOT / "plugins").glob("*/*/tests"),
            *(_ROOT / "plugins").glob("*/*/examples"),
        ]
        escaped = []
        for root in roots:
            for path in sorted(root.rglob("*.py")):
                relative = path.relative_to(_ROOT).as_posix()
                if relative in selected:
                    continue
                if lanes.reads_doc_tree(path.read_text(encoding="utf-8")):
                    escaped.append(relative)
        assert escaped == [], (
            "these files name a documentation tree as a path, but the "
            f"documentation lane does not run them: {escaped}"
        )


class TestTheWorkflowRunsTheLanes:
    """`ci.yml` read through YAML for the job graph (the bare `on:` key is the
    one thing YAML 1.1 mangles, and nothing here reads it)."""

    #: Jobs that run on every lane, or whose lane condition is pinned below.
    LANE_AWARE = {
        "spec-only-change",
        "index-freshness",
        "spec-artifacts-cleared",
        "research-artifacts-cleared",
        "test-fast",
        "test-full",
        "doc-verify",
        "docs-build",
    }

    @pytest.fixture(scope="class")
    def jobs(self) -> dict[str, Any]:
        doc = yaml.safe_load(_CI_WORKFLOW.read_text(encoding="utf-8"))
        return doc["jobs"]

    def test_the_gate_publishes_the_lane(self, jobs: dict[str, Any]) -> None:
        gate = jobs["spec-only-change"]
        assert gate["outputs"]["doc_tests"] == "${{ steps.detect.outputs.doc_tests }}"
        script = gate["steps"][-1]["run"]
        assert "python3 .github/scripts/ci_lanes.py classify" in script
        assert 'echo "doc_tests=$doc_tests" >> "$GITHUB_OUTPUT"' in script
        # One definition of the allowlists: no inline copy left to drift.
        assert "grep -qvE" not in script.split("no_code=false", 1)[1]

    def test_every_heavy_job_skips_both_light_lanes(self, jobs: dict[str, Any]) -> None:
        heavy = sorted(set(jobs) - self.LANE_AWARE)
        assert heavy, "no heavy jobs found"
        for name in heavy:
            condition = jobs[name]["if"]
            assert "outputs.no_code != 'true'" in condition, name
            assert "outputs.doc_tests != 'true'" in condition, name

    def test_test_fast_runs_the_selection_in_the_doc_tests_lane(
        self, jobs: dict[str, Any]
    ) -> None:
        job = jobs["test-fast"]
        assert "outputs.no_code != 'true'" in job["if"]
        assert "doc_tests" not in job["if"]
        steps = {step.get("name"): step for step in job["steps"]}
        whole = steps["Run fast tests (unit only, no property tests)"]
        assert whole["if"] == "needs.spec-only-change.outputs.doc_tests != 'true'"
        assert whole["run"].strip() == "uv run pytest"
        chosen = steps["Run the tests that read documentation pages"]
        assert chosen["if"] == "needs.spec-only-change.outputs.doc_tests == 'true'"
        assert "python3 .github/scripts/ci_lanes.py doc-tests" in chosen["run"]
        # The fallback runs the whole fast suite, never nothing.
        fallback = chosen["run"].split("else", 1)[1]
        assert "uv run pytest\n" in fallback

    def test_test_full_skips_both_light_lanes(self, jobs: dict[str, Any]) -> None:
        steps = jobs["test-full"]["steps"]
        explain, rest = steps[0], steps[1:]
        assert "outputs.doc_tests == 'true'" in explain["if"]
        for step in rest:
            assert "outputs.no_code != 'true'" in step["if"], step.get("name")
            assert "outputs.doc_tests != 'true'" in step["if"], step.get("name")

    @pytest.mark.parametrize("name", ["doc-verify", "docs-build"])
    def test_the_docs_jobs_run_on_a_docs_change_in_either_light_lane(
        self, jobs: dict[str, Any], name: str
    ) -> None:
        condition = jobs[name]["if"]
        assert "outputs.doc_tests != 'true'" in condition
        assert "outputs.docs_or_workflows == 'true'" in condition

    def test_the_freshness_gate_ignores_the_lane(self, jobs: dict[str, Any]) -> None:
        assert "doc_tests" not in jobs["index-freshness"]["if"]
