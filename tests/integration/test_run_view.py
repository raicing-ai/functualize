"""The run log is readable — through the projection, the CLI and MCP.

`durable-run-layer`/T3. `runs.json` has been written since T2 and read by
nothing: every run's origin, parentage and outcome was recorded and there was
no way to ask about it.

Most assertions here go through a **real run**. Legacy-shape and sparse-index
cases seed the run log directly, because they need an old record shape or a
precise run order. The live-path tests still check what the engine writes.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from functualize import FunctualizeApp, RunContext
from functualize._engine.capabilities.state import State  # noqa: TC001
from functualize._primitives.document_store import DocumentRuntimeStore
from functualize._primitives.run_store import RunStore
from functualize._primitives.scope_store import ScopeStore
from functualize._types.persistence import RunQuery
from functualize._types.run_request import RunRequest
from functualize.app.utils import (
    RUN_STATES,
    describe_run,
    list_runs,
    provided_run_tags,
    run_events,
    run_tree,
)
from functualize.job import job
from functualize.types import TagQueryError


def _store() -> RunStore:
    return RunStore.for_project(Path.cwd())


@pytest.fixture
def app() -> FunctualizeApp:
    """An app whose jobs exercise every field the projection reports."""
    application = FunctualizeApp(name="run-view")

    def child(rc: RunContext, state: State) -> str:
        state.set("child", 1)
        return "child-ok"

    def parent(rc: RunContext, state: State) -> str:
        state.set("parent", 1)
        rc.invoke("child")
        return "parent-ok"

    def boom(rc: RunContext) -> str:
        raise RuntimeError("nope")

    application.register_dynamic_job("child", child)
    application.register_dynamic_job("parent", parent)
    application.register_dynamic_job("boom", boom)
    return application


def _run(app: FunctualizeApp, job: str, surface: str = "app.execute") -> Any:
    return app.execute(RunRequest(job_name=job, surface=surface))


class TestDocumentRuntimeRunTags:
    def test_legacy_record_reads_empty_without_rewrite(self) -> None:
        store = _store()
        run_id = store.open_run({"job": "legacy", "surface": "app.execute"})
        before = store.get_run(run_id)
        assert before is not None and "run_tags" not in before

        view = DocumentRuntimeStore(store.substrate).runs.run(run_id)
        assert view is not None and view.run_tags == {}
        assert store.get_run(run_id) == before

    def test_two_tag_filter_requires_both_exact_values(
        self, app: FunctualizeApp
    ) -> None:
        app.execute(
            RunRequest(
                job_name="child",
                surface="app.execute",
                run_tags={"host": "laptop", "tier": "2"},
            )
        )
        app.execute(
            RunRequest(
                job_name="child",
                surface="app.execute",
                run_tags={"host": "laptop", "tier": "3"},
            )
        )
        reader = DocumentRuntimeStore(_store().substrate).runs
        matches = reader.recent(RunQuery(tags=(("host", "laptop"), ("tier", "2"))))
        assert len(matches) == 1
        assert matches[0].run_tags == {"host": "laptop", "tier": "2"}
        assert reader.recent(RunQuery(tags=(("host", "Laptop"),))) == ()

    def test_sparse_tag_filter_returns_limited_matches(self) -> None:
        store = _store()
        with store.batch():
            for _ in range(170):
                store.open_run({"job": "sparse", "surface": "app.execute"})
            tagged_ids = [
                store.open_run(
                    {
                        "job": "sparse",
                        "surface": "app.execute",
                        "run_tags": {"match": "yes"},
                    }
                )
                for _ in range(3)
            ]
            for _ in range(30):
                store.open_run({"job": "sparse", "surface": "app.execute"})

        matches = DocumentRuntimeStore(store.substrate).runs.recent(
            RunQuery(tags=(("match", "yes"),), limit=2)
        )
        assert [view.run_id for view in matches] == tagged_ids[-1:-3:-1]

    def test_tag_filter_reaches_beyond_previous_candidate_cap(self) -> None:
        store = _store()
        with store.batch():
            tagged_id = store.open_run(
                {
                    "job": "sparse",
                    "surface": "app.execute",
                    "run_tags": {"match": "yes"},
                }
            )
            for _ in range(70):
                store.open_run({"job": "sparse", "surface": "app.execute"})

        matches = DocumentRuntimeStore(store.substrate).runs.recent(
            RunQuery(tags=(("match", "yes"),), limit=2)
        )
        assert [view.run_id for view in matches] == [tagged_id]
        assert (
            DocumentRuntimeStore(store.substrate).runs.recent(
                RunQuery(tags=(("match", "yes"),), limit=0)
            )
            == ()
        )

    def test_scope_record_has_no_run_tags_while_its_runs_do(
        self, app: FunctualizeApp
    ) -> None:
        app.execute(
            RunRequest(
                job_name="parent",
                surface="app.execute",
                run_tags={"host": "laptop"},
            )
        )
        store = _store()
        records = store.recent_runs()
        scope_id = records[0]["scope_id"]
        scope = ScopeStore.for_project(Path.cwd()).get_scope(scope_id)
        assert scope is not None and "run_tags" not in scope
        views = DocumentRuntimeStore(store.substrate).runs.recent(
            RunQuery(scope_id=scope_id)
        )
        assert {view.job for view in views} == {"parent", "child"}
        assert all(view.run_tags == {"host": "laptop"} for view in views)


#: `_describe`'s keys in their rendering order before run tags existed.
_PRE_TAG_KEYS = [
    "run_id",
    "job",
    "surface",
    "state",
    "status",
    "started_at",
    "ended_at",
    "duration_ms",
    "scope_id",
    "parent_run_id",
    "invoke_depth",
    "runner",
    "args_hash",
    "force",
    "group_option_values",
    "children",
    "event_count",
]


class TestTheProjectionCarriesRunTags:
    """AC21, AC22: every row has `run_tags`; a tag filter runs before the limit."""

    def test_a_tagged_run_reads_its_map(self, app: FunctualizeApp) -> None:
        app.execute(
            RunRequest(
                job_name="child",
                surface="app.execute",
                run_tags={"harness": "claude", "tier": "2"},
            )
        )
        [row] = list_runs(_store())
        assert row["run_tags"] == {"harness": "claude", "tier": "2"}
        assert describe_run(_store(), row["run_id"]) == row

    def test_every_row_carries_the_key_and_a_pre_feature_record_reads_empty(
        self, app: FunctualizeApp
    ) -> None:
        store = _store()
        legacy_id = store.open_run({"job": "legacy", "surface": "app.execute"})
        before = store.get_run(legacy_id)
        assert before is not None and "run_tags" not in before
        _run(app, "child")

        rows = list_runs(_store())
        assert len(rows) == 2
        assert all("run_tags" in row for row in rows)
        assert {row["job"]: row["run_tags"] for row in rows} == {
            "legacy": {},
            "child": {},
        }
        assert _store().get_run(legacy_id) == before, "the read rewrote the record"

    def test_an_untagged_row_differs_from_today_only_by_the_new_keys(
        self, app: FunctualizeApp
    ) -> None:
        _run(app, "child")
        [row] = list_runs(_store())

        expected = list(_PRE_TAG_KEYS)
        expected.insert(expected.index("job") + 1, "group")
        expected[expected.index("force") + 1 : 0] = ["run_tags", "tags"]
        assert list(row) == expected
        assert row["run_tags"] == {}

    def test_scope_two_tags_and_limit_two_returns_the_two_newest_matches(
        self,
    ) -> None:
        """The limit is applied after every filter, the tag filter included."""
        store = _store()
        both = {"harness": "claude", "tier": "2"}

        def seed(name: str, scope: str, tags: dict[str, str] | None) -> str:
            record: dict[str, Any] = {
                "job": name,
                "surface": "app.execute",
                "scope_id": scope,
            }
            if tags is not None:
                record["run_tags"] = tags
            return store.open_run(record)

        seed("match-1", "s1", both)
        seed("one-tag", "s1", {"harness": "claude"})
        seed("match-2", "s1", both)
        seed("other-scope", "s2", both)
        seed("match-3", "s1", {**both, "extra": "x"})
        seed("wrong-case", "s1", {"harness": "Claude", "tier": "2"})
        seed("untagged", "s1", None)

        query = {"scope_id": "s1", "tags": (("harness", "claude"), ("tier", "2"))}
        assert [r["job"] for r in list_runs(_store(), limit=2, **query)] == [
            "match-3",
            "match-2",
        ]
        assert [r["job"] for r in list_runs(_store(), **query)] == [
            "match-3",
            "match-2",
            "match-1",
        ]
        assert list_runs(_store(), tags=(("missing", "x"),)) == []


class TestTheProjectionReportsWhatTheEngineWrote:
    def test_a_successful_run_is_listed(self, app: FunctualizeApp) -> None:
        _run(app, "child")
        rows = list_runs(_store())
        assert len(rows) == 1
        row = rows[0]
        assert row["job"] == "child"
        assert row["state"] == "success"
        assert row["surface"] == "app.execute"
        assert row["duration_ms"] is not None

    def test_a_failing_run_reports_failure(self, app: FunctualizeApp) -> None:
        _run(app, "boom")
        assert list_runs(_store())[0]["state"] == "failure"

    def test_newest_first(self, app: FunctualizeApp) -> None:
        """The opposite order from `list_scopes`, and the reason is the question.

        A scope list answers "what is waiting on me", where order is
        incidental. A run list answers "what just happened", where it is the
        whole question.
        """
        _run(app, "child")
        _run(app, "boom")
        assert [r["job"] for r in list_runs(_store())][:2] == ["boom", "child"]

    def test_a_missing_run_is_none_not_an_error(self, app: FunctualizeApp) -> None:
        """So a caller renders its own not-found with its own exit code."""
        assert describe_run(_store(), "run-does-not-exist") is None
        assert run_events(_store(), "run-does-not-exist") is None
        assert run_tree(_store(), "run-does-not-exist") is None


class TestFilters:
    def test_by_job(self, app: FunctualizeApp) -> None:
        _run(app, "child")
        _run(app, "boom")
        assert [r["job"] for r in list_runs(_store(), job="boom")] == ["boom"]

    def test_by_surface(self, app: FunctualizeApp) -> None:
        """Origin is *carried* by the request, not reconstructed.

        That is what makes it answerable at all — the same job through two
        doors is two rows that differ only here.
        """
        _run(app, "child", surface="app.execute")
        _run(app, "child", surface="app.cli")
        rows = list_runs(_store(), surface="app.cli")
        assert len(rows) == 1
        assert rows[0]["surface"] == "app.cli"

    def test_by_state(self, app: FunctualizeApp) -> None:
        _run(app, "child")
        _run(app, "boom")
        assert [r["job"] for r in list_runs(_store(), state="failure")] == ["boom"]

    def test_by_scope(self, app: FunctualizeApp) -> None:
        """The join between the two projections.

        A workflow that blocked and resumed three times is one scope and four
        runs; this is how the four are found.
        """
        _run(app, "parent")
        rows = list_runs(_store())
        scope_id = rows[0]["scope_id"]
        assert scope_id
        in_scope = list_runs(_store(), scope_id=scope_id)
        assert {r["job"] for r in in_scope} == {"parent", "child"}, (
            "a parent and the child it invoked ran in one scope and must be "
            "findable by it"
        )

    def test_limit_applies_after_filtering(self, app: FunctualizeApp) -> None:
        """Not before, or a narrow filter starves behind unrelated recent runs."""
        for _ in range(5):
            _run(app, "child")
        _run(app, "boom")
        for _ in range(5):
            _run(app, "child")

        assert [r["job"] for r in list_runs(_store(), job="boom", limit=3)] == ["boom"]

    def test_every_declared_state_is_a_legal_filter(self, app: FunctualizeApp) -> None:
        """`RUN_STATES` is what a surface enumerates, so it must be accepted.

        Derived from `RunStatus` rather than hand-written: the first version of
        that tuple guessed six values where there are ten, which would have had
        the CLI reject four legal filters.
        """
        _run(app, "child")
        for state in RUN_STATES:
            list_runs(_store(), state=state)  # must not raise


class TestParentage:
    """What the history ring dropped and the run log keeps."""

    def test_an_invoked_child_names_its_parent(self, app: FunctualizeApp) -> None:
        _run(app, "parent")
        rows = {r["job"]: r for r in list_runs(_store())}
        assert rows["child"]["parent_run_id"] == rows["parent"]["run_id"]
        assert rows["child"]["invoke_depth"] > rows["parent"]["invoke_depth"]

    def test_the_tree_nests_descendants(self, app: FunctualizeApp) -> None:
        _run(app, "parent")
        parent_id = next(
            r["run_id"] for r in list_runs(_store()) if r["job"] == "parent"
        )
        tree = run_tree(_store(), parent_id)
        assert tree is not None
        assert [c["job"] for c in tree["children"]] == ["child"]

    def test_a_leaf_has_an_empty_child_list(self, app: FunctualizeApp) -> None:
        _run(app, "child")
        run_id = list_runs(_store())[0]["run_id"]
        tree = run_tree(_store(), run_id)
        assert tree is not None
        assert tree["children"] == []


class TestTheCliRendersTheProjection:
    """Thin callers: the CLI must not reach past the projection."""

    def test_list_shows_the_rows(self, app: FunctualizeApp) -> None:
        _run(app, "child")
        result = CliRunner().invoke(
            app.cli_command, ["builtin", "run", "list"], catch_exceptions=False
        )
        assert "child" in result.output
        assert "success" in result.output

    def test_list_json_is_the_projection_verbatim(self, app: FunctualizeApp) -> None:
        """The check that stops a second shape appearing.

        A one-line summary is a *rendering* of the shared projection. The
        moment it had its own shape, `--format json` and the MCP survey stopped
        being the same rows — which is the drift these modules exist to end.
        """
        _run(app, "child")
        result = CliRunner().invoke(
            app.cli_command,
            ["builtin", "run", "list", "--format", "json"],
            catch_exceptions=False,
        )
        assert json.loads(result.output)["runs"] == list_runs(_store())

    def test_show_json_is_the_projection_verbatim(self, app: FunctualizeApp) -> None:
        _run(app, "child")
        run_id = list_runs(_store())[0]["run_id"]
        result = CliRunner().invoke(
            app.cli_command,
            ["builtin", "run", "show", run_id, "--format", "json"],
            catch_exceptions=False,
        )
        assert json.loads(result.output) == describe_run(_store(), run_id)

    def test_show_of_a_missing_run_exits_nonzero(self, app: FunctualizeApp) -> None:
        result = CliRunner().invoke(app.cli_command, ["builtin", "run", "show", "nope"])
        assert result.exit_code != 0
        assert "no run" in result.output.lower()

    def test_no_matches_says_so(self, app: FunctualizeApp) -> None:
        result = CliRunner().invoke(
            app.cli_command,
            ["builtin", "run", "list", "--job", "never-ran"],
            catch_exceptions=False,
        )
        assert "No matching runs" in result.output


class TestTheMcpToolsReturnTheSameRows:
    """Decision A3 — verb for verb, over one projection.

    The parity test enumerates that the verbs *exist* on both surfaces. This
    asserts they return the same thing, which parity of signatures cannot.
    """

    @pytest.fixture
    def provider(self, app: FunctualizeApp) -> Any:
        from functualize_mcp._workflow_tools import WorkflowToolProvider

        return WorkflowToolProvider(app)

    @pytest.mark.anyio
    async def test_list_runs_matches_the_projection(
        self, app: FunctualizeApp, provider: Any
    ) -> None:
        _run(app, "child")
        _run(app, "boom")
        assert (await provider._list_runs())["runs"] == list_runs(_store())

    @pytest.mark.anyio
    async def test_get_run_matches_the_projection(
        self, app: FunctualizeApp, provider: Any
    ) -> None:
        _run(app, "child")
        run_id = list_runs(_store())[0]["run_id"]
        assert await provider._get_run(run_id) == describe_run(_store(), run_id)

    @pytest.mark.anyio
    async def test_get_run_refuses_a_missing_run(self, provider: Any) -> None:
        result = await provider._get_run("nope")
        assert result.get("error") == "run_not_found"

    @pytest.mark.anyio
    async def test_get_run_events_refuses_a_missing_run(self, provider: Any) -> None:
        """An empty list and a missing run are different answers."""
        result = await provider._get_run_events("nope")
        assert result.get("error") == "run_not_found"

    @pytest.mark.anyio
    async def test_events_for_a_real_run_is_a_list(
        self, app: FunctualizeApp, provider: Any
    ) -> None:
        _run(app, "child")
        run_id = list_runs(_store())[0]["run_id"]
        result = await provider._get_run_events(run_id)
        assert result["run_id"] == run_id
        assert isinstance(result["events"], list)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# -- Searching runs by tags --------------------------------------------------

_OLD_LOG = Path(__file__).parents[1] / "fixtures" / "runs_written_by_0_5_1.json"


def _jobs(where: str, **filters: Any) -> list[str]:
    rows = list_runs(_store(), where=where, limit=100, **filters)
    return sorted(row["job"] for row in rows)


class TestWhere:
    @pytest.fixture(autouse=True)
    def _runs(self) -> None:
        @job(tags=["team=data", "Data Team"], group="infra")
        def plan() -> None: ...

        @job(tags=["team=web"], group="infra.db")
        def dump() -> None:
            raise RuntimeError("no")

        @job(group="infrared")
        def scan() -> None: ...

        app = FunctualizeApp(name="searched")
        app.register_dynamic_job("infra.plan", plan, group="infra")
        app.register_dynamic_job("infra.db.dump", dump, group="infra.db")
        app.register_dynamic_job("infrared.scan", scan, group="infrared")
        for name, tags in (
            ("infra.plan", {"env": "prod", "nightly": None}),
            ("infra.db.dump", {"env": "prod", "team": "ops"}),
            ("infrared.scan", {}),
        ):
            app.execute(RunRequest(job_name=name, surface="app.execute", run_tags=tags))

    @pytest.mark.parametrize(
        ("where", "expected"),
        [
            ("team=data and env=prod", ["infra.plan"]),
            ("team", ["infra.db.dump", "infra.plan"]),
            ("not team", ["infrared.scan"]),
            ("team!=web", ["infra.plan", "infrared.scan"]),
            ("job/team=web and start/team=ops", ["infra.db.dump"]),
            ("start/team=web", []),
            ("nightly", ["infra.plan"]),
            ('"Data Team"', ["infra.plan"]),
            ("func.group=infra", ["infra.db.dump", "infra.plan"]),
            ("func.status=failure", ["infra.db.dump"]),
            ("func.status in (failure, success)", None),
            ("func.surface=app.execute", None),
            ("func.job=infra.plan", ["infra.plan"]),
        ],
    )
    def test_answers(self, where: str, expected: list[str] | None) -> None:
        every = ["infra.db.dump", "infra.plan", "infrared.scan"]
        assert _jobs(where) == (every if expected is None else expected)

    def test_other_filters_must_match_too(self) -> None:
        assert _jobs("env=prod", tags=[("team", "ops")]) == ["infra.db.dump"]
        assert _jobs("env=prod", state="success") == ["infra.plan"]
        assert _jobs("env=prod", job="infrared.scan") == []

    def test_the_limit_counts_matches(self) -> None:
        rows = list_runs(_store(), where="env=prod", limit=1)
        assert [row["job"] for row in rows] == ["infra.db.dump"]

    def test_a_mistake_is_raised(self) -> None:
        with pytest.raises(TagQueryError):
            list_runs(_store(), where="team=data env=prod")

    def test_a_row_shows_group_tags_and_provided_tags(self) -> None:
        (row,) = list_runs(_store(), where="nightly")
        assert row["group"] == "infra"
        assert row["run_tags"] == {"env": "prod"}
        assert row["tags"] == [
            {"name": "team", "value": "data", "from": "job", "text": "team=data"},
            {"name": None, "value": None, "from": "job", "text": "Data Team"},
            {"name": "env", "value": "prod", "from": "start"},
            {"name": "nightly", "value": None, "from": "start"},
        ]
        assert provided_run_tags(row) == [
            "func.job=infra.plan",
            "func.group=infra",
            "func.surface=app.execute",
            "func.status=success",
        ]


def test_a_row_shows_live_tags_last_and_run_tags_without_them() -> None:
    def check(rc: RunContext) -> None:
        rc.tag("env=x", "degraded")

    app = FunctualizeApp(name="searched")
    app.register_dynamic_job("check", check)
    app.execute(
        RunRequest(job_name="check", surface="app.execute", run_tags={"env": "prod"})
    )

    (row,) = list_runs(_store(), where="live/env=x and start/env=prod")
    assert [(t["from"], t["name"], t["value"]) for t in row["tags"]] == [
        ("start", "env", "prod"),
        ("live", "env", "x"),
        ("live", "degraded", None),
    ]
    assert datetime.fromisoformat(row["tags"][1]["at"]).tzinfo is not None
    assert row["run_tags"] == {"env": "prod"}
    assert list_runs(_store(), tags=[("env", "x")]) == []


def test_the_python_spelling_of_a_job_is_found_by_its_name() -> None:
    app = FunctualizeApp(name="spelled")
    app.register_dynamic_job("load-it", lambda: None)
    app.execute(RunRequest(job_name="load_it", surface="app.execute"))
    assert len(_jobs("func.job=load-it")) == 1


class _WithoutStatus:
    """A store whose runs have neither an end nor a status."""

    def run_ids(self) -> list[str]:
        return ["r1"]

    def get_run(self, run_id: str) -> dict[str, Any]:
        return {"job": "lost", "surface": "app.execute", "runner": "elsewhere"}

    def events_for(self, run_id: str) -> list[dict[str, Any]]:
        return []

    def children_of(self, run_id: str) -> list[str]:
        return []


def test_the_state_that_is_shown_is_the_one_that_is_searched() -> None:
    (row,) = list_runs(_WithoutStatus(), where="func.status=abandoned")
    assert row["state"] == "abandoned"
    assert list_runs(_WithoutStatus(), where="func.status=running") == []


class TestALogWrittenBy051:
    """The file was written by the released 0.5.1, with ``@job(tags=["team=data"])``."""

    @pytest.fixture(autouse=True)
    def _old_log(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        (Path.cwd() / ".functualize").mkdir()
        path = Path.cwd() / ".functualize" / "runs.json"
        path.write_text(_OLD_LOG.read_text())

    def test_start_tags_and_the_tag_filter_still_work(self) -> None:
        tagged = ["crash", "infra.db.dump", "infra.plan"]
        assert _jobs("env=prod") == tagged
        assert _jobs("start/env=prod") == tagged
        rows = list_runs(_store(), tags=[("env", "prod")])
        assert sorted(row["job"] for row in rows) == tagged

    def test_job_tags_are_not_borrowed_from_todays_code(self) -> None:
        assert _jobs("team=data") == []
        assert len(_jobs("not team=data")) == 5

    def test_the_group_comes_from_the_name(self) -> None:
        assert _jobs("func.group=infra") == ["infra.db.dump", "infra.plan"]
        assert {row["job"]: row["group"] for row in list_runs(_store())} == {
            "infra.plan": "infra",
            "infra.db.dump": "infra.db",
            "infrared.scan": "infrared",
            "load": None,
            "crash": None,
        }

    def test_the_state_is_the_one_that_a_row_shows(self) -> None:
        for row in list_runs(_store()):
            assert row["job"] in _jobs(f"func.status={row['state']}")

    def test_a_row_has_its_start_tags(self) -> None:
        (row,) = list_runs(_store(), job="load")
        assert row["tags"] == [{"name": "env", "value": "dev", "from": "start"}]
