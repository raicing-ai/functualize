"""Delivery inputs travel to nested runs (found by review, not by the suite).

`--emit-format`, `--prompt-gates` and `--force` describe how *this invocation of the
program* behaves, not how one job behaves. So a workflow step, a dependency and
an `rc.invoke` child must answer them the way the run the user started does.

**This regressed and no test noticed.** Before `run-request-entry` these lived on
the app as process-globals (`app._output_format` and friends), so nesting
inherited them by accident of storage. Making them per-request made the
inheritance something the code has to *say* — and for a while it did not:

    $ func --emit-format none outer      # outer invokes child
    {"from":"child"}                # the flag stopped at the first hop

Every one of the four nesting sites built its `RunRequest` from scratch, so all
three fields took their defaults. An adversarial review found it by reading the
constructors; the suite could not, because nothing asserted across a hop.
"""

from __future__ import annotations

from types import MappingProxyType

import pytest

from functualize._app.state import AppState
from functualize._types.run_request import (
    EmissionRecord,
    RunRequest,
    nested_request,
    request_from_envelope,
)
from functualize.app import FunctualizeApp
from functualize.job import GroupOptions, RunContext, RunStatus


def _parent(**kw: object) -> RunRequest:
    base = {
        "job_name": "outer",
        "surface": "func.job",
        "kwargs": {"a": 1},
        "prompt_gates": True,
        "output_format": "none",
        "force": True,
        "workflow_scope_id": "scope-1",
        "group_option_values": {"env": "prod"},
    }
    base.update(kw)
    return RunRequest(**base)  # type: ignore[arg-type]


class TestTheDeliveryInputsTravelDown:
    @pytest.mark.parametrize(
        "surface", ["engine.step", "engine.dependency", "invoke", "invoke.parallel"]
    )
    def test_every_nesting_site_inherits_all_three(self, surface: str) -> None:
        child = nested_request(_parent(), job_name="child", surface=surface)

        assert child.prompt_gates is True
        assert child.output_format == "none"
        assert child.force is True
        assert child.surface == surface


class TestEverythingElseResets:
    """A child's arguments, scope and dependency policy are its own."""

    def test_the_parents_arguments_do_not_leak(self) -> None:
        child = nested_request(_parent(), job_name="child", surface="invoke")

        assert child.kwargs == {}

    def test_scope_and_group_options_reset(self) -> None:
        child = nested_request(_parent(), job_name="child", surface="invoke")

        assert child.workflow_scope_id is None
        assert child.parent_scope is None
        assert child.group_option_values is None

    def test_a_site_that_states_a_field_overrides_the_reset(self) -> None:
        """A workflow step *does* join the parent's scope, and says so."""
        child = nested_request(
            _parent(),
            job_name="step",
            surface="engine.step",
            workflow_scope_id="scope-1",
            run_dependencies=False,
        )

        assert child.workflow_scope_id == "scope-1"
        assert child.run_dependencies is False
        assert child.output_format == "none", "stating one field must not drop the rest"

    def test_capture_resets(self) -> None:
        """Capture belongs to the invocation that asked for it (B7)."""
        parent = _parent(capture=EmissionRecord(emitted=["one"], writes=["x"]))
        child = nested_request(parent, job_name="child", surface="invoke")

        assert child.capture is None

    def test_collector_resets_until_child_is_explicitly_granted(self) -> None:
        class Collector:
            def collect(self, request: object) -> object:
                return request

        collector = Collector()
        parent = _parent(input_collector=collector)
        child = nested_request(parent, job_name="child", surface="invoke")
        assert child.input_collector is None
        grandchild = nested_request(child, job_name="grandchild", surface="invoke")
        assert grandchild.input_collector is None
        granted = nested_request(
            parent, job_name="granted", surface="invoke", input_collector=collector
        )
        assert granted.input_collector is collector
        assert (
            nested_request(granted, job_name="next", surface="invoke").input_collector
            is None
        )

    def test_a_site_that_states_capture_keeps_it(self) -> None:
        """The invoke wiring hands the child its own record, and says so."""
        record = EmissionRecord()
        child = nested_request(
            _parent(),
            job_name="child",
            surface="invoke",
            capture=record,
        )

        assert child.capture is record
        assert child.output_format == "none", "stating one field must not drop the rest"


class TestCaptureStaysOutOfIdentity:
    """A live collector on a value object is not part of its identity (S1)."""

    def test_differing_only_in_capture_compare_equal_and_hash_equal(self) -> None:
        left = _parent(capture=EmissionRecord(emitted=["one"]))
        right = _parent(capture=EmissionRecord())

        assert left == right
        assert hash(left) == hash(right)


class TestNoParent:
    def test_a_run_with_no_parent_takes_the_defaults(self) -> None:
        """`None` only for a context built outside `run()` — defaults are right."""
        child = nested_request(None, job_name="child", surface="invoke")

        assert child.prompt_gates is False
        assert child.output_format == "auto"
        assert child.force is False


def test_direct_app_execution_keeps_legacy_route_without_collecting(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request survives the real app seam while this wave stays contract-only."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".functualize").mkdir()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key, suffix in (
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_DATA_HOME", ".local/share"),
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_STATE_HOME", ".local/state"),
    ):
        monkeypatch.setenv(key, str(home / suffix))
    monkeypatch.setattr(type(tmp_path), "home", lambda: home)

    class Collector:
        calls = 0

        def collect(self, request: object) -> object:
            self.calls += 1
            raise AssertionError("collector must remain inert in this wave")

        def __repr__(self) -> str:
            return "SECRET_COLLECTOR"

    AppState.reset()
    collector = Collector()
    app = FunctualizeApp(name="contract-only")
    app.register_dynamic_job("ping", lambda: "pong")
    try:
        result = app.execute(
            RunRequest(
                job_name="ping", surface="app.execute", input_collector=collector
            )
        )
        assert result.status is RunStatus.SUCCESS
        assert result.return_value == "pong"
        assert collector.calls == 0
        assert "SECRET_COLLECTOR" not in repr(result)
    finally:
        AppState.reset()


class TestRunTagsTravelDown:
    @pytest.mark.parametrize(
        ("kind", "surface"),
        [
            ("workflow step", "engine.step"),
            ("nested workflow", "engine.step"),
            ("Invoke", "invoke"),
            ("rc.invoke_parallel", "invoke.parallel"),
            ("dependency", "engine.dependency"),
        ],
    )
    def test_each_child_kind_keeps_the_frozen_map(
        self, kind: str, surface: str
    ) -> None:
        tags = MappingProxyType({"harness": "claude"})
        parent = _parent(run_tags=tags)
        child = nested_request(parent, job_name=kind, surface=surface)

        assert child.run_tags == {"harness": "claude"}
        assert child.run_tags is tags
        assert parent.run_tags == child.run_tags
        with pytest.raises(TypeError):
            child.run_tags["harness"] = "other"  # type: ignore[index]
        with pytest.raises(TypeError):
            child.run_tags["new"] = "value"  # type: ignore[index]

    def test_caller_stated_override_replaces_the_whole_map(self) -> None:
        parent = _parent(run_tags=MappingProxyType({"harness": "claude"}))
        replacement = MappingProxyType({"session": "other"})
        child = nested_request(
            parent, job_name="child", surface="invoke", run_tags=replacement
        )
        assert child.run_tags is replacement
        assert parent.run_tags == {"harness": "claude"}

    def test_unstated_child_tags_are_neither_added_changed_nor_removed(self) -> None:
        tags = MappingProxyType({"a": "1", "b": "2"})
        parent = _parent(run_tags=tags)
        child = nested_request(parent, job_name="child", surface="invoke")
        grandchild = nested_request(child, job_name="grandchild", surface="invoke")
        assert child.run_tags == grandchild.run_tags == parent.run_tags

    def test_wire_payload_cannot_supply_tags(self) -> None:
        request = request_from_envelope(
            {"arguments": {}, "run_tags": {"harness": "other"}},
            job_name="job",
            surface="http",
        )
        assert request.run_tags == {}
        with pytest.raises(TypeError):
            request.run_tags["new"] = "value"  # type: ignore[index]

    def test_tags_do_not_change_request_hash(self) -> None:
        first = _parent(run_tags=MappingProxyType({"harness": "claude"}))
        second = _parent(run_tags=MappingProxyType({"harness": "other"}))
        assert first != second
        assert hash(first) == hash(second)


class _ParentOpts(GroupOptions, group="parent_opts"):
    env: str = "dev"


class TestSequentialAndParallelChildCollectorPolicy:
    """Task 4.4: sequential invoke/deps receive explicit child grant; parallel withholds."""

    @staticmethod
    def _isolated_app(tmp_path, monkeypatch: pytest.MonkeyPatch) -> FunctualizeApp:
        project = tmp_path / "project"
        (project / ".functualize").mkdir(parents=True)
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.chdir(project)
        monkeypatch.setenv("HOME", str(home))
        AppState.reset()
        return FunctualizeApp(name="nested-collector-policy")

    def test_sequential_invoke_forwards_collector_within_same_scope_and_blocks_mismatch(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Collector:
            def collect(self, request: object) -> object:
                return request

        app = self._isolated_app(tmp_path, monkeypatch)
        collector = _Collector()
        captured: list[RunRequest] = []
        engine = app.execution_engine
        orig_run = engine.run

        def spy_run(req: RunRequest):
            captured.append(req)
            return orig_run(req)

        monkeypatch.setattr(engine, "run", spy_run)

        def child() -> str:
            return "child-ok"

        def parent(rc: RunContext, opts: _ParentOpts = None) -> object:  # type: ignore[assignment]
            return rc.invoke("child").return_value

        app.register_dynamic_job("child", child)
        app.register_dynamic_job("parent", parent)
        res = app.execute(
            RunRequest(
                job_name="parent",
                surface="app.execute",
                group_option_values={"env": "prod"},
                input_collector=collector,
            )
        )
        assert res.status is RunStatus.SUCCESS
        assert res.return_value == "child-ok"
        child_reqs = [r for r in captured if r.surface == "invoke"]
        assert len(child_reqs) == 1
        assert child_reqs[0].input_collector is collector
        assert child_reqs[0].group_option_values is None

        # Cross-scope mismatch refuses forwarding collector
        other_scope = object()
        parent_req = RunRequest(
            job_name="parent",
            surface="app.execute",
            parent_scope=object(),
            input_collector=collector,
        )
        from functualize._engine.capabilities.invoke import WiredInvoke

        wired = WiredInvoke(
            execution_engine=engine,
            workflow_scope=other_scope,  # type: ignore[arg-type]
            parent_request=parent_req,
        )
        wired("child")
        mismatch_req = captured[-1]
        assert mismatch_req.surface == "invoke"
        assert mismatch_req.input_collector is None

    def test_sequential_deps_forwards_collector_within_same_scope(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize.job import Deps, job

        class _Collector:
            def collect(self, request: object) -> object:
                return request

        app = self._isolated_app(tmp_path, monkeypatch)
        collector = _Collector()
        captured: list[RunRequest] = []
        orig_run = app.execution_engine.run

        def spy_run(req: RunRequest):
            captured.append(req)
            return orig_run(req)

        monkeypatch.setattr(app.execution_engine, "run", spy_run)

        def upstream() -> str:
            return "up"

        @job(deps=Deps("upstream"))
        def downstream() -> str:
            return "down"

        app.register_dynamic_job("upstream", upstream)
        app.register_dynamic_job("downstream", downstream)
        res = app.execute(
            RunRequest(
                job_name="downstream",
                surface="app.execute",
                input_collector=collector,
            )
        )
        assert res.status is RunStatus.SUCCESS
        dep_reqs = [r for r in captured if r.surface == "engine.dependency"]
        assert len(dep_reqs) == 1
        assert dep_reqs[0].input_collector is collector

    def test_parallel_invoke_withholds_collector_and_preserves_lineage(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:

        class _Collector:
            def collect(self, request: object) -> object:
                return request

        app = self._isolated_app(tmp_path, monkeypatch)
        collector = _Collector()
        captured: list[RunRequest] = []
        orig_run = app.execution_engine.run

        def spy_run(req: RunRequest):
            captured.append(req)
            return orig_run(req)

        monkeypatch.setattr(app.execution_engine, "run", spy_run)

        def worker(tag: str = "x") -> str:
            return tag

        def batch(rc: RunContext) -> list[object]:
            return [
                r.return_value
                for r in rc.invoke_parallel(
                    [("worker", {"tag": "a"}), ("worker", {"tag": "b"})]
                )
            ]

        app.register_dynamic_job("worker", worker)
        app.register_dynamic_job("batch", batch)
        res = app.execute(
            RunRequest(
                job_name="batch",
                surface="app.execute",
                input_collector=collector,
            )
        )
        assert res.status is RunStatus.SUCCESS
        assert res.return_value == ["a", "b"]
        par_reqs = [r for r in captured if r.surface == "invoke.parallel"]
        assert len(par_reqs) == 2
        for child_req in par_reqs:
            assert child_req.input_collector is None
            assert child_req.parent_run_id is not None
            assert child_req.parent_scope is not None
