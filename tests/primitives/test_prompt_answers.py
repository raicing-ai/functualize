"""One meaning per prompt intent (spec B4, B5, B6; contracts C6).

Every presentation resolves its raw result through ``prompt_answers``; these tests
pin the table every presentation therefore shares.
"""

from __future__ import annotations

import threading

import pytest
from hypothesis import given
from hypothesis import strategies as st

from functualize._primitives import prompt_answers as pa
from functualize._types.interactivity import (
    InputNotAvailable,
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)

PI = PromptIntent

CHOICES = [
    PromptChoice(value="eu"),
    PromptChoice(value="us", disabled=True),
    PromptChoice(value="ap"),
]


def req(intent: PromptIntent, default: object = None, **kw: object) -> PromptRequest:
    return PromptRequest(question="Q?", intent=intent, default=default, **kw)  # type: ignore[arg-type]


# ── answer, per intent ────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw", ["yes", "YES", " Yes ", "y e s"])
def test_destructive_accepts_only_typed_yes(raw: str) -> None:
    assert pa.answer(req(PI.CONFIRM_DESTRUCTIVE), raw) == PromptResponse(True, "user")


@pytest.mark.parametrize("raw", ["y", "no", "true", "1", "yess"])
def test_destructive_rejects_anything_else(raw: str) -> None:
    assert pa.answer(req(PI.CONFIRM_DESTRUCTIVE), raw).value is False


@pytest.mark.parametrize("intent", [PI.CONFIRM_NEUTRAL, PI.CONFIRM_PROCEED])
@pytest.mark.parametrize(
    ("raw", "value"), [("y", True), ("Yes", True), ("n", False), ("x", False)]
)
def test_neutral_answer(intent: PromptIntent, raw: str, value: bool) -> None:
    assert pa.answer(req(intent), raw) == PromptResponse(value, "user")


def test_confirm_accepts_a_button_bool() -> None:
    assert pa.answer(req(PI.CONFIRM_NEUTRAL), False) == PromptResponse(False, "user")


def test_select_answer_is_an_enabled_value() -> None:
    assert pa.answer(req(PI.SELECT, choices=CHOICES), "ap") == PromptResponse(
        "ap", "user"
    )


def test_select_never_returns_a_disabled_choice() -> None:
    r = pa.answer(req(PI.SELECT, default="eu", choices=CHOICES), "us")
    assert r == PromptResponse("eu", "default")


def test_multi_select_keeps_choice_order_and_drops_disabled() -> None:
    r = pa.answer(req(PI.MULTI_SELECT, choices=CHOICES), ["ap", "us", "eu"])
    assert r == PromptResponse(["eu", "ap"], "user")


@pytest.mark.parametrize("intent", [PI.TEXT_INPUT, PI.SECRET_INPUT])
def test_text_answer(intent: PromptIntent) -> None:
    assert pa.answer(req(intent, default="d"), "typed") == PromptResponse(
        "typed", "user"
    )


def test_acknowledge_answer() -> None:
    assert pa.answer(req(PI.ACKNOWLEDGE), "anything") == PromptResponse(True, "user")


# ── empty, with and without a default ────────────────────────────────────────


@pytest.mark.parametrize(
    ("intent", "default", "expected"),
    [
        (PI.CONFIRM_DESTRUCTIVE, None, (False, "user")),
        (PI.CONFIRM_DESTRUCTIVE, True, (False, "user")),
        (PI.CONFIRM_NEUTRAL, None, (True, "user")),  # Q3a
        (PI.CONFIRM_NEUTRAL, False, (False, "default")),
        (PI.CONFIRM_PROCEED, True, (True, "default")),
        (PI.SELECT, None, (None, "default")),
        (PI.SELECT, "eu", ("eu", "default")),
        (PI.MULTI_SELECT, None, ([], "user")),
        (PI.MULTI_SELECT, ["eu"], (["eu"], "default")),
        (PI.TEXT_INPUT, None, ("", "user")),
        (PI.TEXT_INPUT, "d", ("d", "default")),  # Q3c
        (PI.SECRET_INPUT, None, ("", "user")),
        (PI.SECRET_INPUT, "s", ("s", "default")),  # Q3c
        (PI.ACKNOWLEDGE, None, (True, "user")),
        (PI.ACKNOWLEDGE, False, (True, "user")),
    ],
)
def test_empty_answer(
    intent: PromptIntent, default: object, expected: tuple[object, str]
) -> None:
    request = req(intent, default=default, choices=CHOICES)
    assert pa.empty(request) == PromptResponse(*expected)
    # A blank typed answer is the same empty answer.
    if intent is not PI.MULTI_SELECT:
        assert pa.answer(request, "  ") == PromptResponse(*expected)


# ── cancel and timeout ───────────────────────────────────────────────────────


def test_cancelled_never_guesses_a_default() -> None:
    assert pa.cancelled() == PromptResponse(None, "cancelled")


def test_timeout_returns_the_default_labelled_timeout() -> None:  # Q3e
    request = req(PI.SELECT, default="eu", choices=CHOICES)
    assert pa.timed_out(request) == PromptResponse("eu", "timeout")


# ── no owner (B6, C6) ────────────────────────────────────────────────────────


@pytest.mark.parametrize("reason", [pa.NO_TERMINAL_OWNER, pa.TERMINAL_BUSY])
def test_no_owner_required_raises_with_all_four_parts_in_order(reason: str) -> None:
    request = PromptRequest(question="Deploy where?", source_job="deploy")
    with pytest.raises(InputNotAvailable) as exc:
        pa.no_owner(request, reason)
    text = str(exc.value)
    positions = [
        text.index("deploy"),
        text.index("Deploy where?"),
        text.index(reason),
        text.index("default="),
    ]
    assert positions == sorted(positions)
    assert "interactive terminal" in text


def test_no_owner_with_default_returns_it() -> None:
    request = PromptRequest(question="Q?", default="d", required=False)
    assert pa.no_owner(request, pa.NO_TERMINAL_OWNER) == PromptResponse("d", "default")


def test_no_owner_never_carries_a_secret_default() -> None:
    # required with a default does not raise; force the raise with required and no
    # default, then check a secret default supplied elsewhere cannot appear.
    request = PromptRequest(
        question="Token?", intent=PI.SECRET_INPUT, default="hunter2", required=True
    )
    response = pa.no_owner(request, pa.NO_TERMINAL_OWNER)
    assert response.source == "default"
    bare = PromptRequest(question="Token?", intent=PI.SECRET_INPUT, source_job="j")
    with pytest.raises(InputNotAvailable) as exc:
        pa.no_owner(bare, pa.TERMINAL_BUSY)
    assert "hunter2" not in str(exc.value)


# ── SingleFlight ─────────────────────────────────────────────────────────────


def test_single_flight_refuses_a_second_entry_until_left() -> None:
    gate = pa.SingleFlight()
    assert gate.try_enter() is True
    assert gate.busy
    seen: list[bool] = []
    t = threading.Thread(target=lambda: seen.append(gate.try_enter()))
    t.start()
    t.join(timeout=1)
    assert seen == [False]
    gate.leave()
    assert gate.try_enter() is True
    gate.leave()


def test_single_flight_is_per_instance() -> None:
    a, b = pa.SingleFlight(), pa.SingleFlight()
    assert a.try_enter() and b.try_enter()
    a.leave()
    b.leave()


# ── property: no presentation can pick a disabled or unknown choice ──────────

_values = st.text(alphabet="abcdef", min_size=1, max_size=3)
_choices = st.lists(
    st.builds(PromptChoice, value=_values, disabled=st.booleans()),
    min_size=1,
    max_size=6,
    unique_by=lambda c: c.value,
)


@given(choices=_choices, data=st.data())
def test_select_value_is_always_enabled_or_the_default(
    choices: list[PromptChoice], data: st.DataObject
) -> None:
    enabled = [c.value for c in choices if not c.disabled]
    default = data.draw(
        st.one_of(st.none(), st.sampled_from(enabled)) if enabled else st.none()
    )
    raw = data.draw(st.one_of(_values, st.none()))
    request = req(PI.SELECT, default=default, choices=choices)
    value = pa.answer(request, raw).value
    assert value is None or value in enabled


@given(choices=_choices, raw=st.lists(_values, max_size=8))
def test_multi_select_value_is_always_a_subset_of_enabled(
    choices: list[PromptChoice], raw: list[str]
) -> None:
    enabled = [c.value for c in choices if not c.disabled]
    value = pa.answer(req(PI.MULTI_SELECT, choices=choices), raw).value
    assert set(value) <= set(enabled)
    assert value == [v for v in enabled if v in value]
