"""Route one parcel through the installed Jev decision provider."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from functualize.app import FunctualizeApp
from functualize.app.utils import ScopeStore, decision_record
from functualize.job import RunStatus
from functualize.types import RunRequest
from functualize.workflow import (
    END,
    ChoiceDecision,
    ConditionalEdge,
    Edge,
    FromStep,
    Gate,
    Step,
    workflow,
)

_SCOPE = "parcel-example"


class RouteChoice(BaseModel):
    route: Literal["shipping", "human_review"]


def main() -> None:
    app = FunctualizeApp(name="parcel-route")

    def intake() -> str:
        return "My parcel was delivered to the wrong address."

    def shipping() -> str:
        return "shipping"

    def human_review() -> str:
        return "human_review"

    @workflow(
        steps=[
            Step("intake"),
            Gate(
                name="route",
                awaits=RouteChoice,
                decide=ChoiceDecision(
                    field="route",
                    instructions="Route this parcel request to its owner.",
                    options={
                        "shipping": "the parcel's journey",
                        "human_review": "a person should inspect this request",
                    },
                    state=FromStep("intake"),
                    accept_at=0.70,
                    min_margin=0.10,
                    fallback="human_review",
                ),
            ),
            Step("shipping"),
            Step("human_review"),
        ],
        edges=[
            Edge("intake", "route"),
            ConditionalEdge(
                source="route",
                condition=lambda answer: answer["route"],
                targets={
                    "shipping": "shipping",
                    "human_review": "human-review",
                },
            ),
            Edge("shipping", END),
            Edge("human-review", END),
        ],
    )
    def parcel_route() -> str:
        return "routed"

    app.register_dynamic_job("intake", intake)
    app.register_dynamic_job("shipping", shipping)
    app.register_dynamic_job("human_review", human_review)
    app.register_dynamic_job("parcel_route", parcel_route)

    result = app.execute(
        RunRequest(
            job_name="parcel_route",
            surface="app.execute",
            workflow_scope_id=_SCOPE,
        )
    )
    if result.status is not RunStatus.SUCCESS:
        raise SystemExit(f"parcel route did not finish: {result.status.value}")

    record = decision_record(ScopeStore(app.substrate), _SCOPE, "route")
    if record is None:
        raise SystemExit("parcel route has no decision record")
    print(f"route={record['route']}  decided_by={record['decided_by']}")
    reason = record["reason"]
    if isinstance(reason, str) and "not_configured" in reason:
        print(f"detail={reason.removeprefix('decision: ')}")


if __name__ == "__main__":
    main()
