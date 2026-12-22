"""A `@workflow` job refuses an unbindable launch argument before it walks.

A workflow's kwargs bind to its *epilogue*, which runs after the graph. So an
argument the function cannot accept used to run every step, block at the gate,
wait for a person to approve the release, and only then raise — spending the
approval on a run that could never have succeeded.

The assertion that matters is **not** that the call fails. Both the old and the
new behaviour return a status, so `status is FAILURE` alone would pass against
an implementation that ran the whole graph and failed afterwards. What separates
them is the state store: before the fix a nonsense kwarg wrote four step records
and published a gate. After it, nothing is written at all.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from functualize._primitives.argument_binding import BindRefusal
from functualize._primitives.scope_store import ScopeStore
from functualize._types.enums import RunStatus
from functualize.app.core import request_for
from functualize.types import RunRequest


@pytest.mark.parametrize("effecting", [False, True])
def test_boot_refuses_effecting_nested_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, effecting: bool
) -> None:
    from functualize._types.errors import WorkflowDeclarationError
    from functualize.app import FunctualizeApp, JobSources

    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "nested.py").write_text(
        "from functualize import workflow\n"
        "from functualize.workflow import Step\n"
        "@workflow(steps=[], edges=[])\n"
        "def child(): pass\n"
        f"@workflow(steps=[Step(child, effecting={effecting})], edges=[])\n"
        "def parent(): pass\n"
    )
    monkeypatch.chdir(tmp_path)
    if effecting:
        with pytest.raises(WorkflowDeclarationError, match="Effecting step 'child'"):
            FunctualizeApp("nested", job_sources=JobSources(directories=["jobs"]))
    else:
        FunctualizeApp("nested", job_sources=JobSources(directories=["jobs"]))


_JOBS = '''
from pydantic import BaseModel, Field

from functualize import workflow
from functualize.job import Log, RunContext, job
from functualize.workflow import END, Edge, Gate, Step


class Approval(BaseModel):
    note: str = Field(description="why this is approved")


@job
def alpha(log: Log) -> str:
    log("alpha ran")
    return "a"


@job
def omega(log: Log) -> str:
    log("omega ran")
    return "z"


@job
def caller(log: Log, rc: RunContext) -> str:
    """Invokes the workflow below with an argument it cannot accept.

    `rc.invoke` *returns* a JobResult rather than raising, so this job reports
    what it got back. A caller that ignored the result would succeed, which is
    correct and is exactly why the assertion has to look at the inner status.
    """
    inner = rc.invoke("walk", zzz_nonsense=1)
    return f"{inner.status.value}:{type(inner.exception).__name__}"


@workflow(
    steps=[Step(alpha), Gate(name="pause", awaits=Approval), Step(omega)],
    edges=[Edge("alpha", "pause"), Edge("pause", "omega"), Edge("omega", END)],
)
def walk(log: Log) -> str:
    """DI-only signature: every parameter here is filled by the engine."""
    log("walk complete")
    return "done"
'''


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A project with one gated walk, with the cwd pointed at it.

    The engine resolves its state store from the working directory, so the
    chdir is what makes `ScopeStore.for_project(tmp_path)` below read the same
    file the run wrote.
    """
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "w.py").write_text(_JOBS)
    monkeypatch.chdir(tmp_path)

    from functualize.app import FunctualizeApp, JobSources

    return FunctualizeApp("w", job_sources=JobSources(directories=["jobs"])), tmp_path


def _scope(root: Path, scope_id: str) -> dict:
    """The persisted scope record, or an empty one if nothing was written."""
    return ScopeStore.for_project(root).get_scope(scope_id) or {}


class TestTheGraphDoesNotRun:
    """A1 — the assertion a status check cannot make."""

    def test_a_refused_launch_writes_no_scope_state(
        self, project: tuple[object, Path]
    ) -> None:
        app, root = project

        result = app.execute(
            RunRequest(
                job_name="walk",
                surface="app.execute",
                kwargs={"zzz_nonsense": 1},
                workflow_scope_id="a1",
            )
        )  # type: ignore[attr-defined]

        assert result.status is RunStatus.INVALID

        scope = _scope(root, "a1")
        assert not scope.get("steps"), "a step ran; the graph was walked"
        assert not scope.get("gates"), "a gate was published; the walk reached it"
        assert scope.get("position") is None, "the walk recorded a position"

    def test_the_same_walk_does_reach_the_gate_when_launched_cleanly(
        self, project: tuple[object, Path]
    ) -> None:
        """The control for the test above.

        Without it, an implementation that refused *every* launch would satisfy
        A1 perfectly. This is the cell that says the fixture can actually walk.
        """
        app, root = project

        result = app.execute(
            RunRequest(
                job_name="walk", surface="app.execute", workflow_scope_id="control"
            )
        )  # type: ignore[attr-defined]

        assert result.status is RunStatus.BLOCKED
        scope = _scope(root, "control")
        assert scope.get("steps"), "the walk recorded no steps"
        assert "pause" in scope.get("gates", {})
        assert scope.get("position") == "pause"


class TestParityWithAPlainJob:
    """A2 — the two kinds of job answer the same way."""

    def test_workflow_and_plain_job_refuse_identically(
        self, project: tuple[object, Path]
    ) -> None:
        """Compared against each other, never against a frozen string.

        The wording comes from CPython, so pinning a literal here would be a
        second source of truth for it. If the message ever changes, both sides
        change together and this still means what it says.
        """
        app, _ = project

        from_workflow = app.execute(
            RunRequest(
                job_name="walk",
                surface="app.execute",
                kwargs={"zzz_nonsense": 1},
                workflow_scope_id="a2",
            )
        )  # type: ignore[attr-defined]
        from_plain = app.execute(request_for("alpha", zzz_nonsense=1))  # type: ignore[attr-defined]

        assert from_workflow.status is from_plain.status is RunStatus.INVALID
        assert (
            type(from_workflow.exception) is type(from_plain.exception) is BindRefusal
        )

        for result in (from_workflow, from_plain):
            assert "zzz_nonsense" in str(result.exception)

    def test_the_message_survives_a_warm_boot(
        self, project: tuple[object, Path]
    ) -> None:
        """RK3 — the function name is right on both the cold and warm paths.

        The message is built from `function.__name__`, and the engine reaches
        the function two ways: directly from the registry, or by materializing
        a lazy entry at invoke. A second app over the now-warm discovery cache
        takes the path the first did not.
        """
        _, root = project
        from functualize.app import FunctualizeApp, JobSources

        cold = FunctualizeApp("w", job_sources=JobSources(directories=["jobs"]))
        cold_error = cold.execute(request_for("walk", zzz_nonsense=1)).exception

        warm = FunctualizeApp("w", job_sources=JobSources(directories=["jobs"]))
        warm_error = warm.execute(request_for("walk", zzz_nonsense=1)).exception

        assert str(cold_error) == str(warm_error)
        assert "zzz_nonsense" in str(warm_error)
        assert not _scope(root, "unused")

    def test_neither_raises(self, project: tuple[object, Path]) -> None:
        """The invariant the refusal shape exists to preserve.

        A refusal that escaped as an exception would reach the CLI as a raw
        traceback instead of a rendered failure panel — the reason config
        resolution was moved inside this handler in the first place.
        """
        app, _ = project

        for job_name in ("walk", "alpha"):
            result = app.execute(request_for(job_name, zzz_nonsense=1))  # type: ignore[attr-defined]
            assert result.exception is not None


class TestARefusedResumeDisturbsNothing:
    """A4 — the case where a human approval has already been spent."""

    def test_a_bad_kwarg_leaves_a_blocked_scope_byte_identical(
        self, project: tuple[object, Path]
    ) -> None:
        app, root = project
        store = ScopeStore.for_project(root)

        assert (
            app.execute(
                RunRequest(
                    job_name="walk", surface="app.execute", workflow_scope_id="a4"
                )
            ).status
            is RunStatus.BLOCKED
        )  # type: ignore[attr-defined]
        assert store.deposit_gate_payload("a4", "pause", {"note": "approved"})

        before = _scope(root, "a4")
        result = app.execute(
            RunRequest(
                job_name="walk",
                surface="app.execute",
                kwargs={"zzz_nonsense": 1},
                workflow_scope_id="a4",
            )
        )  # type: ignore[attr-defined]
        after = _scope(root, "a4")

        assert result.status is RunStatus.INVALID
        assert after == before, "a refused resume advanced the run"

    def test_the_scope_is_still_resumable_afterwards(
        self, project: tuple[object, Path]
    ) -> None:
        """The refusal must not have consumed the approval it declined to use."""
        app, root = project
        store = ScopeStore.for_project(root)

        app.execute(
            RunRequest(job_name="walk", surface="app.execute", workflow_scope_id="a4b")
        )  # type: ignore[attr-defined]
        store.deposit_gate_payload("a4b", "pause", {"note": "approved"})
        app.execute(
            RunRequest(
                job_name="walk",
                surface="app.execute",
                kwargs={"zzz_nonsense": 1},
                workflow_scope_id="a4b",
            )
        )  # type: ignore[attr-defined]

        resumed = app.execute(
            RunRequest(job_name="walk", surface="app.execute", workflow_scope_id="a4b")
        )  # type: ignore[attr-defined]

        assert resumed.status is RunStatus.SUCCESS
        assert resumed.return_value == "done"


class TestVarKeywordIsRefused:
    """A5 — unknown keys have no contract even when the callable has **kwargs."""

    def test_a_workflow_declaring_kwargs_refuses_unknown_keys(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        jobs = tmp_path / "jobs"
        jobs.mkdir()
        (jobs / "w.py").write_text(
            _JOBS.replace("def walk(log: Log)", "def walk(log: Log, **extra)")
        )
        monkeypatch.chdir(tmp_path)

        from functualize.app import FunctualizeApp, JobSources

        app = FunctualizeApp("w", job_sources=JobSources(directories=["jobs"]))
        result = app.execute(
            RunRequest(
                job_name="walk",
                surface="app.execute",
                kwargs={"anything_at_all": 1},
                workflow_scope_id="a5",
            )
        )

        assert result.status is RunStatus.INVALID
        assert "anything_at_all" in str(result.exception)
        assert not _scope(tmp_path, "a5").get("steps")


_NESTED = (
    _JOBS
    + '''

@workflow(
    steps=[Step("walk")],
    edges=[Edge("walk", END)],
)
def outer(log: Log) -> str:
    """A workflow whose only step is another workflow."""
    log("outer complete")
    return "outer done"
'''
)


class TestANestedWorkflowIsUnaffected:
    """RK4 — the check is a no-op for a workflow reached as a `Step`.

    `run_step` invokes a step with `kwargs={}`, so an inner workflow can never
    see a launch argument and can never be refused for one. Proven rather than
    reasoned: the risk was that refusing the outer launch would also break the
    inner walk's ability to block and resume.
    """

    @pytest.fixture
    def nested(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        jobs = tmp_path / "jobs"
        jobs.mkdir()
        (jobs / "w.py").write_text(_NESTED)
        monkeypatch.chdir(tmp_path)

        from functualize.app import FunctualizeApp, JobSources

        return FunctualizeApp(
            "w", job_sources=JobSources(directories=["jobs"])
        ), tmp_path

    def test_the_outer_launch_is_still_refused(
        self, nested: tuple[object, Path]
    ) -> None:
        app, root = nested

        result = app.execute(
            RunRequest(
                job_name="outer",
                surface="app.execute",
                kwargs={"zzz_nonsense": 1},
                workflow_scope_id="rk4",
            )
        )  # type: ignore[attr-defined]

        assert result.status is RunStatus.INVALID
        assert not _scope(root, "rk4").get("steps")

    def test_a_clean_nested_walk_still_blocks_and_resumes(
        self, nested: tuple[object, Path]
    ) -> None:
        app, root = nested
        store = ScopeStore.for_project(root)

        assert (
            app.execute(
                RunRequest(
                    job_name="outer", surface="app.execute", workflow_scope_id="rk4b"
                )
            ).status
            is RunStatus.BLOCKED
        )  # type: ignore[attr-defined]

        # The inner workflow owns a derived scope, not the parent's (§A.7).
        inner = "rk4b::walk"
        assert store.deposit_gate_payload(inner, "pause", {"note": "ok"})

        resumed = app.execute(
            RunRequest(
                job_name="outer", surface="app.execute", workflow_scope_id="rk4b"
            )
        )  # type: ignore[attr-defined]

        assert resumed.status is RunStatus.SUCCESS
        assert resumed.return_value == "outer done"


class TestTheInMemoryScopeRegistry:
    """An invalid launch is refused before the graph creates a scope."""

    def test_a_refused_launch_has_no_scope_attempt_or_body(
        self, project: tuple[object, Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize._engine.effect_recovery import EffectRecovery
        from functualize.workflow import END, Edge, Step, workflow

        app, root = project
        body_calls = []
        attempt_calls = []
        begin = EffectRecovery.begin

        def action() -> None:
            body_calls.append("step")

        @workflow(
            steps=[Step("rk5-action", effecting=True)], edges=[Edge("rk5-action", END)]
        )
        def guarded() -> None:
            body_calls.append("epilogue")

        def record_attempt(self, name, previous):
            attempt_calls.append(name)
            return begin(self, name, previous)

        monkeypatch.setattr(EffectRecovery, "begin", record_attempt)
        app.register_dynamic_job("rk5-action", action)  # type: ignore[attr-defined]
        app.register_dynamic_job("rk5-guarded", guarded)  # type: ignore[attr-defined]
        result = app.execute(
            RunRequest(
                job_name="rk5-guarded",
                surface="app.execute",
                kwargs={"zzz_nonsense": 1},
                workflow_scope_id="rk5",
            )
        )  # type: ignore[attr-defined]

        assert "rk5" not in app._scope_registry  # type: ignore[attr-defined]
        assert ScopeStore.for_project(root).get_scope("rk5") is None
        assert attempt_calls == []
        assert body_calls == []
        assert result.status is RunStatus.INVALID


_CONFIG_WORKFLOW = '''
from pydantic import BaseModel, Field

from functualize import workflow
from functualize.job import Log, RunContext, job
from functualize.workflow import END, Edge, Gate, Step


class Cfg(BaseModel):
    city: str = Field(default="Tokyo", description="City to check")


class Approval(BaseModel):
    note: str = Field(description="why this is approved")


@job
def forecast(config: Cfg, log: Log) -> str:
    return f"{config.city}: sunny"


@workflow(
    steps=[Step(forecast), Gate(name="pause", awaits=Approval)],
    edges=[Edge("forecast", "pause"), Edge("pause", END)],
)
def trip(config: Cfg, log: Log) -> str:
    """A workflow whose launch arguments are config fields, not parameters."""
    return f"done: {config.city}"
'''


class TestConfigModelFieldsAreLegitimate:
    """The regression the full suite caught, and the feature's own gap.

    `--city Tokyo` reaches `execute()` as `city="Tokyo"`, and `city` is a
    parameter of *nothing*: `_resolve_config_model` pops each config field out
    of `call_kwargs` and replaces them with the built model. The first
    implementation of the launch check saw only the signature and refused the
    CLI's own spelling of a documented flag.

    Every A1-A5 fixture above declares a DI-only workflow with no config model,
    which is exactly why none of them could see this. The cells here are the
    shape those were missing.
    """

    @pytest.fixture
    def configured(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        jobs = tmp_path / "jobs"
        jobs.mkdir()
        (jobs / "w.py").write_text(_CONFIG_WORKFLOW)
        monkeypatch.chdir(tmp_path)

        from functualize.app import FunctualizeApp, JobSources

        return (
            FunctualizeApp("w", job_sources=JobSources(directories=["jobs"])),
            tmp_path,
        )

    def test_a_config_field_is_accepted_and_reaches_the_walk(
        self, configured: tuple[object, Path]
    ) -> None:
        app, root = configured

        result = app.execute(
            RunRequest(
                job_name="trip",
                surface="app.execute",
                kwargs={"city": "Kyoto"},
                workflow_scope_id="cfg",
            )
        )  # type: ignore[attr-defined]

        assert result.status is RunStatus.BLOCKED, (
            "a config field was refused as an unknown launch argument"
        )
        assert _scope(root, "cfg").get("position") == "pause"

    def test_an_unknown_name_is_still_refused(
        self, configured: tuple[object, Path]
    ) -> None:
        """The control: accepting config fields must not accept everything."""
        app, root = configured

        result = app.execute(
            RunRequest(
                job_name="trip",
                surface="app.execute",
                kwargs={"nonsense": 1},
                workflow_scope_id="cfg2",
            )
        )  # type: ignore[attr-defined]

        assert result.status is RunStatus.INVALID
        assert "nonsense" in str(result.exception)
        assert not _scope(root, "cfg2").get("steps")

    def test_the_plain_job_beneath_it_agrees(
        self, configured: tuple[object, Path]
    ) -> None:
        """A plain job sharing the config model answers the same way.

        Parity here is what says the launch check reproduced the existing rule
        rather than inventing a stricter one for workflows only.
        """
        app, _ = configured

        assert (
            app.execute(request_for("forecast", city="Osaka")).status
            is RunStatus.SUCCESS
        )  # type: ignore[attr-defined]
        assert (
            app.execute(request_for("forecast", nonsense=1)).status is RunStatus.INVALID
        )  # type: ignore[attr-defined]


class TestTheOtherDeclaredEntryPoints:
    """Surfaces `contracts.md` claims but the feature's own cells did not reach.

    Found by the verify phase's declared-surface walk: a green suite is
    necessary and not sufficient, and both of these are stated guarantees that
    nothing exercised.
    """

    def test_a_job_invoking_a_workflow_is_refused_too(
        self, project: tuple[object, Path]
    ) -> None:
        """`rc.invoke` reaches the same engine entry point as `app.execute`.

        The contract says so; nothing proved it. A job that invokes a workflow
        job with an argument it cannot accept must have that inner call refused
        at launch, not after the graph has run.

        The *caller* succeeds — `invoke` returns a result rather than raising,
        so a job that ignores it is fine. That is why this asserts on the inner
        status the caller reports back, and on the state store, rather than on
        the caller's own status.
        """
        app, root = project

        result = app.execute(  # type: ignore[attr-defined]
            RunRequest(
                job_name="caller",
                surface="app.execute",
                workflow_scope_id="invoke-probe",
            )
        )

        assert result.status is RunStatus.SUCCESS, result.exception
        assert result.return_value == "Invalid:BindRefusal", (
            f"the inner workflow launch was not refused: {result.return_value}"
        )
        assert not _scope(root, "invoke-probe").get("steps"), (
            "the inner walk ran despite an unbindable argument"
        )

    def test_the_cli_refuses_an_unknown_flag_before_the_engine(
        self, cli_run, project_tree
    ) -> None:
        """The surface that could *not* reach the defect, pinned.

        click rejects an unknown option at parse time, which is why this bug
        survived to be found: the surface everyone develops against is the one
        that was already safe. Asserting it keeps that true.
        """
        root = project_tree(jobs={"w.py": _JOBS})

        result = cli_run(["walk", "--zzz-nonsense", "1"], cwd=root)

        assert result.exit_code != 0
        assert "zzz" in (result.stdout + result.stderr).lower()
