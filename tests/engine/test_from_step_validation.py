"""Boot validation of every declared walk-local reader position."""

from __future__ import annotations

from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from functualize._app.state import AppState
from functualize._engine.workflow_validation import validate_workflow_declarations
from functualize._types.errors import WorkflowDeclarationError
from functualize.app.core import FunctualizeApp, request_for
from functualize.job import FromJob, PromptIfMissing
from functualize.workflow import (
    END,
    ConditionalEdge,
    Edge,
    FromStep,
    Gate,
    Step,
    Tool,
    workflow,
)


class Answer(BaseModel):
    ok: bool


@pytest.fixture(autouse=True)
def _reset_state():
    AppState.reset()
    yield
    AppState.reset()


def _run(**jobs: object) -> None:
    app = FunctualizeApp(name="validation")
    for name, function in jobs.items():
        app.register_dynamic_job(name, function)
    app.execute(request_for("walk"))


def test_step_may_read_an_earlier_gate() -> None:
    def act(answer: Annotated[Answer, FromStep("approve")]) -> bool:
        return answer.ok

    @workflow(
        steps=[Gate("approve", awaits=Answer), Step(act)],
        edges=[Edge("approve", "act"), Edge("act", END)],
    )
    def walk() -> None:
        pass

    _run(act=act, walk=walk)


def test_gate_tool_may_bind_an_earlier_step() -> None:
    def plan() -> str:
        return "plan"

    def inspect(allowed: str) -> str:
        return allowed

    @workflow(
        steps=[
            Step(plan),
            Gate(
                "approve",
                awaits=Answer,
                tools=[Tool(inspect, allowed=FromStep("plan"))],
            ),
        ],
        edges=[Edge("plan", "approve"), Edge("approve", END)],
    )
    def walk() -> None:
        pass

    _run(plan=plan, inspect=inspect, walk=walk)


def test_epilogue_may_read_any_declared_node() -> None:
    def plan() -> str:
        return "plan"

    @workflow(steps=[Step(plan)], edges=[Edge("plan", END)])
    def walk(value: Annotated[str, FromStep("plan")] = "default") -> str:
        return value

    _run(plan=plan, walk=walk)


def test_epilogue_unknown_name_is_refused() -> None:
    def plan() -> str:
        return "plan"

    @workflow(steps=[Step(plan)], edges=[Edge("plan", END)])
    def walk(value: Annotated[str, FromStep("other")] = "default") -> str:
        return value

    with pytest.raises(WorkflowDeclarationError) as caught:
        _run(plan=plan, walk=walk)
    message = str(caught.value)
    assert "FromStep('other')" in message
    assert "value" in message and "walk" in message


def test_step_cannot_read_itself() -> None:
    def act(value: Annotated[str, FromStep("act")]) -> str:
        return value

    @workflow(steps=[Step(act)], edges=[Edge("act", END)])
    def walk() -> None:
        pass

    with pytest.raises(WorkflowDeclarationError) as caught:
        _run(act=act, walk=walk)
    message = str(caught.value)
    assert "FromStep('act')" in message
    assert "value" in message and "act" in message


def test_mixed_sources_are_refused() -> None:
    def plan() -> str:
        return "plan"

    def act(value: Annotated[str, FromJob("plan"), FromStep("plan")]) -> str:
        return value

    @workflow(
        steps=[Step(plan), Step(act)],
        edges=[Edge("plan", "act"), Edge("act", END)],
    )
    def walk() -> None:
        pass

    with pytest.raises(WorkflowDeclarationError) as caught:
        _run(plan=plan, act=act, walk=walk)
    assert "value" in str(caught.value)
    assert "FromJob and FromStep" in str(caught.value)


def test_skipped_branch_from_step_with_prompt_if_missing_is_refused_before_side_effects() -> (
    None
):
    effects: list[str] = []

    def decide() -> str:
        effects.append("decide")
        return "skip"

    def skipped(value: Annotated[str, FromStep("decide"), PromptIfMissing()]) -> str:
        effects.append("skipped")
        return value

    def done() -> str:
        effects.append("done")
        return "done"

    @workflow(
        steps=[Step(decide), Step(skipped), Step(done)],
        edges=[
            ConditionalEdge(
                source="decide",
                condition=lambda _: "done",
                targets={"done": "done", "skipped": "skipped"},
            ),
            Edge("skipped", "done"),
            Edge("done", END),
        ],
    )
    def walk() -> None:
        pass

    with pytest.raises(WorkflowDeclarationError) as caught:
        _run(decide=decide, skipped=skipped, done=done, walk=walk)
    assert effects == []
    message = str(caught.value)
    assert "skipped" in message
    assert "value" in message
    assert "FromStep" in message and "PromptIfMissing" in message


def test_epilogue_from_step_with_prompt_if_missing_is_refused_before_side_effects() -> (
    None
):
    effects: list[str] = []

    def plan() -> str:
        effects.append("plan")
        return "plan"

    @workflow(steps=[Step(plan)], edges=[Edge("plan", END)])
    def walk(
        value: Annotated[str, FromStep("plan"), PromptIfMissing()] = "default",
    ) -> str:
        effects.append("walk")
        return value

    app = FunctualizeApp(name="validation")
    app.register_dynamic_job("plan", plan)
    app.register_dynamic_job("walk", walk)

    with pytest.raises(WorkflowDeclarationError) as caught:
        validate_workflow_declarations(app)
    assert effects == []
    message = str(caught.value)
    assert "walk" in message
    assert "value" in message
    assert "FromStep" in message and "PromptIfMissing" in message

    result = app.execute(request_for("walk"))
    assert effects == []
    assert result.status.value == "Invalid"
    assert "PromptIfMissing" in str(result.exception)


def test_eager_from_step_with_prompt_if_missing_is_refused_before_side_effects() -> (
    None
):
    effects: list[str] = []

    def decide() -> str:
        effects.append("decide")
        return "skip"

    namespace: dict[str, object] = {
        "Annotated": Annotated,
        "FromStep": FromStep,
        "PromptIfMissing": PromptIfMissing,
        "effects": effects,
    }
    exec(
        compile(
            "def skipped(value: Annotated[str, FromStep('decide'), PromptIfMissing()]) -> str:\n"
            "    effects.append('skipped')\n"
            "    return value\n",
            "<eager>",
            "exec",
            dont_inherit=True,
        ),
        namespace,
    )
    skipped = namespace["skipped"]
    assert not isinstance(skipped.__annotations__["value"], str)  # type: ignore[attr-defined]

    def done() -> str:
        effects.append("done")
        return "done"

    @workflow(
        steps=[Step(decide), Step(skipped), Step(done)],  # type: ignore[arg-type]
        edges=[
            ConditionalEdge(
                source="decide",
                condition=lambda _: "done",
                targets={"done": "done", "skipped": "skipped"},
            ),
            Edge("skipped", "done"),
            Edge("done", END),
        ],
    )
    def walk() -> None:
        pass

    with pytest.raises(WorkflowDeclarationError) as caught:
        _run(decide=decide, skipped=skipped, done=done, walk=walk)
    assert effects == []
    assert "FromStep" in str(caught.value)
    assert "PromptIfMissing" in str(caught.value)


def test_step_field_metadata_is_still_allowed() -> None:
    effects: list[str] = []

    def plan() -> str:
        effects.append("plan")
        return "plan"

    def act(
        value: Annotated[str, FromStep("plan"), Field(description="Step value")],
    ) -> str:
        effects.append("act")
        return value

    @workflow(
        steps=[Step(plan), Step(act)],
        edges=[Edge("plan", "act"), Edge("act", END)],
    )
    def walk() -> None:
        pass

    _run(plan=plan, act=act, walk=walk)
    assert effects == ["plan", "act"]
