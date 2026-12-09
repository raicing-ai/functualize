"""The shared prompt-request validation boundary (spec S4, contracts C4).

An invalid choice default is an invalid request: the same ``ValueError`` from
every resolution in ``prompt_answers`` — answer, empty, timeout, no owner,
busy — whether or not the default would have been used. Value and source are
asserted separately wherever a response comes back.
"""

from __future__ import annotations

import pytest

from functualize._primitives import prompt_answers as pa
from functualize._types.interactivity import (
    InputNotAvailable,
    PromptChoice,
    PromptIntent,
    PromptRequest,
)

PI = PromptIntent

CHOICES = [
    PromptChoice(value="eu"),
    PromptChoice(value="us", disabled=True),
    PromptChoice(value="ap"),
]


def req(intent: PromptIntent, default: object = None, **kw: object) -> PromptRequest:
    kw.setdefault("choices", CHOICES)
    kw.setdefault("source_job", "deploy")
    return PromptRequest(question="Region?", intent=intent, default=default, **kw)  # type: ignore[arg-type]


INVALID = [
    pytest.param(PI.SELECT, "mars", id="select-unknown"),
    pytest.param(PI.SELECT, "us", id="select-disabled"),
    pytest.param(PI.SELECT, ["eu"], id="select-not-a-value"),
    pytest.param(PI.MULTI_SELECT, ["eu", "mars"], id="multi-one-unknown"),
    pytest.param(PI.MULTI_SELECT, ["eu", "us"], id="multi-one-disabled"),
    pytest.param(PI.MULTI_SELECT, "eu", id="multi-not-a-list"),
]

RESOLUTIONS = [
    pytest.param(lambda r: pa.answer(r, "1"), id="answer"),
    pytest.param(lambda r: pa.answer(r, ""), id="answer-empty"),
    pytest.param(pa.empty, id="empty"),
    pytest.param(pa.timed_out, id="timeout"),
    pytest.param(lambda r: pa.no_owner(r, pa.NO_TERMINAL_OWNER), id="no-owner"),
    pytest.param(lambda r: pa.no_owner(r, pa.TERMINAL_BUSY), id="busy"),
]


@pytest.mark.parametrize(("intent", "default"), INVALID)
def test_validate_request_names_job_question_default_and_enabled_values(
    intent: PromptIntent, default: object
) -> None:
    with pytest.raises(ValueError, match="not an enabled choice") as exc:
        pa.validate_request(req(intent, default))
    text = str(exc.value)
    assert "'deploy'" in text
    assert "'Region?'" in text
    assert repr(default) in text
    assert "enabled: eu, ap" in text


@pytest.mark.parametrize(("intent", "default"), INVALID)
@pytest.mark.parametrize("resolve", RESOLUTIONS)
def test_every_resolution_refuses_an_invalid_default_first(
    intent: PromptIntent, default: object, resolve: object
) -> None:
    with pytest.raises(ValueError, match="not an enabled choice"):
        resolve(req(intent, default))  # type: ignore[operator]


@pytest.mark.parametrize(("intent", "default"), INVALID)
def test_an_invalid_default_is_not_input_unavailability(
    intent: PromptIntent, default: object
) -> None:
    with pytest.raises(ValueError) as exc:
        pa.no_owner(req(intent, default, required=True), pa.NO_TERMINAL_OWNER)
    assert not isinstance(exc.value, InputNotAvailable)


@pytest.mark.parametrize(
    ("intent", "default"),
    [
        (PI.SELECT, None),
        (PI.SELECT, "eu"),
        (PI.MULTI_SELECT, None),
        (PI.MULTI_SELECT, []),
        (PI.MULTI_SELECT, ["eu", "ap"]),
        # Not a choice intent: the default is never checked against choices.
        (PI.TEXT_INPUT, "anything"),
        (PI.CONFIRM_NEUTRAL, True),
    ],
)
def test_valid_requests_pass(intent: PromptIntent, default: object) -> None:
    pa.validate_request(req(intent, default))


def test_absent_and_explicitly_empty_multi_select_defaults_stay_distinct() -> None:
    absent = pa.timed_out(req(PI.MULTI_SELECT, None))
    explicit = pa.timed_out(req(PI.MULTI_SELECT, []))
    assert absent.value is None
    assert absent.source == "timeout"
    assert explicit.value == []
    assert explicit.source == "timeout"


def test_validation_uses_the_runtime_choices_of_the_request() -> None:
    dynamic = [PromptChoice(value=v) for v in ("a", "b")]
    pa.validate_request(req(PI.SELECT, "b", choices=dynamic))
    with pytest.raises(ValueError):
        pa.validate_request(req(PI.SELECT, "eu", choices=dynamic))


def test_the_secret_reason_names_cause_and_never_a_default() -> None:
    request = PromptRequest(
        question="Token?", intent=PI.SECRET_INPUT, source_job="login"
    )
    with pytest.raises(InputNotAvailable) as exc:
        pa.no_owner(request, pa.SECRET_ECHO_UNAVAILABLE)
    text = str(exc.value)
    assert "cannot hide secret input" in text
    assert "default=" in text  # the remedy
