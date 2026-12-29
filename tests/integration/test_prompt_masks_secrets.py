"""A question never shows a value the run knows to be secret.

A job may hand its whole options model to a prompt as ``context_data``. The
fields marked secret must reach whoever draws the prompt already masked, while
everything that is an *answer* stays exactly as the job wrote it.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from functualize._types.interactivity import (
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)
from functualize._types.redaction import MASK, Secret
from functualize._types.run_request import RunRequest
from functualize.app import FunctualizeApp
from functualize.job import GroupOptions, Prompt, RunContext

FAKE = "made-up-secret-d48r"


class Options(BaseModel):
    token: str = Field(FAKE, json_schema_extra={"secret": True})
    region: str = "local"


class WrappedOptions(BaseModel):
    token: Secret = Secret(FAKE)
    region: str = "local"


class DeployOptions(GroupOptions, group="deploy"):
    token: str = Field(FAKE, json_schema_extra={"secret": True})
    region: str = "local"


class _Recorder:
    needs_terminal = False

    def __init__(self) -> None:
        self.requests: list[PromptRequest] = []

    def handle_event(self, event: Any) -> None:
        pass

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.requests.append(request)
        return PromptResponse(value=request.default, source="default")


def _run(job: Any, config_class: Any = None) -> tuple[PromptRequest, Any]:
    recorder = _Recorder()
    app = FunctualizeApp(name="t")
    app._surfaces.append(recorder)
    app.register_dynamic_job("ask", job, config_class=config_class)
    result = app.execute(RunRequest(job_name="ask", surface="app.execute"))
    assert result.status.value == "Success", result
    (request,) = recorder.requests
    return request, result.return_value


def test_options_passed_as_context_data_are_masked() -> None:
    def ask(options: Options, rc: RunContext) -> bool:
        return rc.prompts.confirm(
            "Go?",
            default=False,
            context_data={"options": options.model_dump(), "whole": options},
        )

    request, _ = _run(ask, Options)
    assert FAKE not in str(request)
    assert request.context_data is not None
    assert request.context_data["options"] == {"token": MASK, "region": "local"}


def test_the_injected_prompt_and_a_wrapped_secret_are_masked() -> None:
    def ask(options: WrappedOptions, prompt: Prompt) -> str:
        return prompt.text(
            f"Use {options.token.get_secret_value()}?",
            default="x",
            context_message=f"token={options.token.get_secret_value()}",
        )

    request, _ = _run(ask, WrappedOptions)
    assert FAKE not in str(request)
    assert request.question == f"Use {MASK}?"


def test_group_options_are_masked() -> None:
    def ask(options: DeployOptions, rc: RunContext) -> bool:
        return rc.prompts.confirm(
            "Go?", default=False, context_data=options.model_dump()
        )

    request, _ = _run(ask)
    assert request.context_data == {"token": MASK, "region": "local"}


def test_an_answer_that_is_a_secret_reaches_the_job_unmasked() -> None:
    def ask(options: Options, rc: RunContext) -> str:
        response = rc.prompts.ask(
            PromptRequest(
                "Which?",
                intent=PromptIntent.SELECT,
                choices=[PromptChoice(options.token), PromptChoice("other")],
                default=options.token,
            )
        )
        return "same" if response.value == options.token else "changed"

    request, output = _run(ask, Options)
    assert request.choices is not None
    assert [c.label for c in request.choices] == [MASK, "other"]
    assert output == "same"


def test_a_job_without_secrets_shows_its_data_untouched() -> None:
    data = {"where": ("a", "b"), "count": 3}

    def ask(rc: RunContext) -> bool:
        return rc.prompts.confirm("Go?", default=False, context_data=data)

    request, _ = _run(ask)
    assert request.context_data is data


def test_the_mask_is_readable_inside_nested_data() -> None:
    from functualize.ui._prompt_widgets import _format_context

    assert _format_context({"o": {"token": MASK}}) == f'o: {{"token": "{MASK}"}}'
