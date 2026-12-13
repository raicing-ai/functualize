"""Standalone public-API example for opt-in PromptIfMissing input collection."""

from __future__ import annotations

from typing import Annotated

from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize.app.core import FunctualizeApp
from functualize.job import GroupOptions, PromptIfMissing, RunStatus
from functualize.types import RunRequest


class DeployGroup(GroupOptions, group="deploy"):
    """Shared deployment options across the deploy group."""

    token: Annotated[str, PromptIfMissing()]
    dry_run: bool = False


class ScriptedCollector:
    """Explicit collector passed per RunRequest when interactive collection is allowed."""

    def __init__(self, answers: dict[str, str]) -> None:
        self._answers = dict(answers)
        self.requests: list[PromptRequest] = []

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.requests.append(request)
        field = str(request.context_data.get("field") or "")
        if field not in self._answers:
            return PromptResponse(value=None, source="cancelled")
        return PromptResponse(value=self._answers[field], source="prompt")


def build_demo_app() -> FunctualizeApp:
    """Build an isolated app showing marked vs unmarked missing-input behavior."""
    app = FunctualizeApp(name="input-collection-demo")

    def marked_ship(
        target: Annotated[str, PromptIfMissing()],
        opts: DeployGroup = None,  # type: ignore[assignment]
    ) -> str:
        return f"ship:{target}:dry_run={opts.dry_run}"

    def unmarked_ship(target: str) -> str:
        return f"unmarked:{target}"

    app.register_dynamic_job("marked-ship", marked_ship)
    app.register_dynamic_job("unmarked-ship", unmarked_ship)
    return app


def main() -> None:
    app = build_demo_app()

    refused = app.execute(RunRequest(job_name="marked-ship", surface="app.execute"))
    assert refused.status is RunStatus.INVALID

    collector = ScriptedCollector({"target": "prod", "token": "tok-123"})
    succeeded = app.execute(
        RunRequest(
            job_name="marked-ship",
            surface="app.execute",
            input_collector=collector,
        )
    )
    assert succeeded.status is RunStatus.SUCCESS
    assert succeeded.return_value == "ship:prod:dry_run=False"

    unmarked_collector = ScriptedCollector({"target": "prod"})
    unmarked = app.execute(
        RunRequest(
            job_name="unmarked-ship",
            surface="app.execute",
            input_collector=unmarked_collector,
        )
    )
    assert unmarked.status is RunStatus.INVALID
    assert unmarked_collector.requests == []


if __name__ == "__main__":
    main()
