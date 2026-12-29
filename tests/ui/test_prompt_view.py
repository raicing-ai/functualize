"""PromptView — one Textual presentation per intent (spec B4, B5; AC-8, K-T1).

Pilot tests drive real keys and assert the B4 value and source; the snapshot
baselines record every intent at 80 and 40 columns. A harness app hosts the view
and records ``PromptView.Answered``, exactly as the inline app, the dock and the
modal do.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("textual")

from textual.app import App, ComposeResult  # noqa: E402

from functualize._types.interactivity import (  # noqa: E402
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptResponse,
    PromptSeverity,
)
from functualize.ui._prompt_widgets import PromptView  # noqa: E402

PI = PromptIntent

CHOICES = [
    PromptChoice(value="eu", label="Europe", description="Frankfurt"),
    PromptChoice(value="us", label="United States", disabled=True),
    PromptChoice(value="ap", label="Asia Pacific"),
]


class Harness(App[None]):
    def __init__(self, request: PromptRequest) -> None:
        super().__init__()
        self.request = request
        self.responses: list[PromptResponse] = []

    def compose(self) -> ComposeResult:
        yield PromptView(self.request)

    def on_prompt_view_answered(self, message: PromptView.Answered) -> None:
        self.responses.append(message.response)


def req(intent: PromptIntent, default: Any = None, **kw: Any) -> PromptRequest:
    return PromptRequest(
        question="Deploy to which region?", intent=intent, default=default, **kw
    )


async def drive(request: PromptRequest, *keys: str) -> list[PromptResponse]:
    app = Harness(request)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        for key in keys:
            await pilot.press(key)
        await pilot.pause()
    return app.responses


# ── answers, empties, cancel — per intent ─────────────────────────────────


@pytest.mark.parametrize(
    ("request_", "keys", "expected"),
    [
        (req(PI.CONFIRM_DESTRUCTIVE), ["y", "e", "s", "enter"], (True, "user")),
        (req(PI.CONFIRM_DESTRUCTIVE), ["y", "enter"], (False, "user")),
        (req(PI.CONFIRM_DESTRUCTIVE, default=True), ["enter"], (False, "user")),
        (req(PI.CONFIRM_NEUTRAL), ["n", "enter"], (False, "user")),
        (req(PI.CONFIRM_NEUTRAL), ["enter"], (True, "user")),
        (req(PI.CONFIRM_PROCEED, default=False), ["enter"], (False, "default")),
        (req(PI.SELECT, choices=CHOICES), ["down", "enter"], ("ap", "user")),
        (req(PI.SELECT, default="ap", choices=CHOICES), ["enter"], ("ap", "default")),
        (
            req(PI.MULTI_SELECT, default=[], choices=CHOICES),
            ["tab", "enter"],
            ([], "default"),
        ),
        (
            req(PI.MULTI_SELECT, choices=CHOICES),
            ["space", "down", "space", "tab", "enter"],
            (["eu", "ap"], "user"),
        ),
        (req(PI.MULTI_SELECT, choices=CHOICES), ["tab", "enter"], ([], "user")),
        (
            req(PI.MULTI_SELECT, default=["eu"], choices=CHOICES),
            ["tab", "enter"],
            (["eu"], "default"),
        ),
        (
            req(PI.MULTI_SELECT, default=["eu"], choices=CHOICES),
            ["space", "tab", "enter"],
            ([], "user"),
        ),
        (req(PI.TEXT_INPUT), ["h", "i", "enter"], ("hi", "user")),
        (req(PI.TEXT_INPUT), ["enter"], ("", "user")),
        (req(PI.TEXT_INPUT, default="eu"), ["enter"], ("eu", "default")),
        (req(PI.SECRET_INPUT), ["p", "w", "enter"], ("pw", "user")),
        (req(PI.SECRET_INPUT, default="s"), ["enter"], ("s", "default")),
        (req(PI.ACKNOWLEDGE), ["enter"], (True, "user")),
        (req(PI.TEXT_INPUT, default="d"), ["ctrl+d"], (None, "cancelled")),
        (req(PI.TEXT_INPUT), ["a", "b", "left", "ctrl+d", "enter"], ("a", "user")),
    ],
    ids=lambda v: v.intent.value if isinstance(v, PromptRequest) else None,
)
async def test_answer_by_keys(
    request_: PromptRequest, keys: list[str], expected: tuple[Any, str]
) -> None:
    assert await drive(request_, *keys) == [PromptResponse(*expected)]


@pytest.mark.parametrize("intent", list(PromptIntent))
@pytest.mark.parametrize("key", ["escape", "ctrl+c"])
async def test_cancel_is_never_a_guessed_default(
    intent: PromptIntent, key: str
) -> None:
    request = req(
        intent, default="eu" if intent is PI.SELECT else None, choices=CHOICES
    )
    assert await drive(request, key) == [PromptResponse(None, "cancelled")]


async def test_select_skips_a_disabled_choice() -> None:
    # eu → (us is disabled, skipped) → ap
    responses = await drive(req(PI.SELECT, choices=CHOICES), "down", "enter")
    assert responses[0].value == "ap"


async def test_answered_posts_once() -> None:
    responses = await drive(req(PI.TEXT_INPUT), "a", "enter", "escape")
    assert responses == [PromptResponse("a", "user")]


async def test_question_wraps_at_40_columns() -> None:
    long_q = "Deploy the release candidate to every region in the fleet tonight?"
    app = Harness(PromptRequest(question=long_q, intent=PI.CONFIRM_NEUTRAL))
    async with app.run_test(size=(40, 20)) as pilot:
        await pilot.pause()
        question = app.query_one(".prompt-question")
        assert question.size.width <= 40
        assert question.size.height >= 2  # wrapped, not truncated
        await pilot.press("y", "enter")
        await pilot.pause()
    assert app.responses == [PromptResponse(True, "user")]


# ── snapshots — every intent at 80 and 40 columns ─────────────────────────


@pytest.fixture(autouse=True)
def _colour_is_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    """Baselines record colour; see tests/_cli/test_snapshot_baseline.py."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")


SNAPSHOT_REQUESTS = {
    "confirm_destructive": req(
        PI.CONFIRM_DESTRUCTIVE,
        severity=PromptSeverity.DANGER,
        context_message="This deletes 3 environments.",
    ),
    "confirm_neutral": req(PI.CONFIRM_NEUTRAL, default=True),
    "select": req(PI.SELECT, choices=CHOICES),
    "multi_select": req(PI.MULTI_SELECT, choices=CHOICES),
    "text_input": req(PI.TEXT_INPUT, default="eu-west-1"),
    "secret_input": req(PI.SECRET_INPUT, default="never-drawn"),
    "acknowledge": req(PI.ACKNOWLEDGE, help_text="Release notes are in CHANGELOG.md."),
}


@pytest.mark.parametrize("width", [80, 40])
@pytest.mark.parametrize("name", sorted(SNAPSHOT_REQUESTS))
def test_snapshot(snap_compare: Any, name: str, width: int) -> None:
    assert snap_compare(Harness(SNAPSHOT_REQUESTS[name]), terminal_size=(width, 16))


def test_secret_typed_snapshot_holds_no_secret(snap_compare: Any) -> None:
    app = Harness(SNAPSHOT_REQUESTS["secret_input"])
    assert snap_compare(app, press=list("zq9x"), terminal_size=(80, 16))


async def test_secret_never_rendered_in_the_screen() -> None:
    app = Harness(SNAPSHOT_REQUESTS["secret_input"])
    async with app.run_test(size=(80, 16)) as pilot:
        await pilot.pause()
        for key in "zq9x":
            await pilot.press(key)
        await pilot.pause()
        screen_text = app.export_screenshot()
    assert "zq9x" not in screen_text
    assert "never-drawn" not in screen_text
