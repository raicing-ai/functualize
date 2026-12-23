"""PromptDock — prompts answered in place inside a layout (spec B2 H4, B6; AC-8)."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest

pytest.importorskip("textual")

from textual.app import App, ComposeResult  # noqa: E402
from textual.widgets import Input, OptionList  # noqa: E402

from functualize._types.interactivity import (  # noqa: E402
    InputNotAvailable,
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)
from functualize.ui import PromptDock  # noqa: E402
from functualize.ui._prompt_widgets import PromptView  # noqa: E402


class DockHost(App[None]):
    def compose(self) -> ComposeResult:
        yield Input(id="command")
        self.dock = PromptDock()
        yield self.dock

    def on_mount(self) -> None:
        self.query_one("#command").focus()


def _ask(dock: PromptDock, request: PromptRequest, out: list[Any]) -> threading.Thread:
    def run() -> None:
        try:
            out.append(dock.collect(request))
        except InputNotAvailable as exc:
            out.append(exc)

    t = threading.Thread(target=run)
    t.start()
    return t


async def _await_focused_options(
    pilot: Any, app: DockHost, options: OptionList
) -> None:
    """The view can exist before its on_mount callback focuses its options."""
    async with asyncio.timeout(5):  # same bound as the prompt request below
        while app.focused is not options:
            await pilot.pause()


async def test_worker_prompt_answered_by_keys_and_focus_returns() -> None:
    app = DockHost()
    out: list[Any] = []
    async with app.run_test(size=(80, 20)) as pilot:
        await pilot.pause()
        assert not app.dock.display or not app.dock.has_class("-open")
        t = _ask(
            app.dock,
            PromptRequest(
                "Region?",
                intent=PromptIntent.SELECT,
                choices=[PromptChoice("eu"), PromptChoice("ap")],
                timeout=5,
            ),
            out,
        )
        await pilot.pause(0.3)
        assert app.dock.has_class("-open")
        assert app.query(PromptView)
        options = app.query_one("#prompt-options", OptionList)
        await _await_focused_options(pilot, app, options)
        assert app.focused is options
        await pilot.press("down")
        assert options.highlighted == 1
        await pilot.press("enter")
        await pilot.pause()
        t.join(timeout=5)
        assert out == [PromptResponse("ap", "user")]
        assert not app.query(PromptView)
        assert not app.dock.has_class("-open")
        assert app.focused is app.query_one("#command")


async def test_second_concurrent_prompt_is_busy() -> None:
    app = DockHost()
    first: list[Any] = []
    second: list[Any] = []
    async with app.run_test(size=(80, 20)) as pilot:
        await pilot.pause()
        t1 = _ask(app.dock, PromptRequest("First?", timeout=5), first)
        await pilot.pause(0.3)
        t2 = _ask(app.dock, PromptRequest("Second?", source_job="deploy"), second)
        t2.join(timeout=2)
        assert isinstance(second[0], InputNotAvailable)
        assert "busy" in str(second[0])
        assert len(app.query(PromptView)) == 1
        await pilot.press("o", "k", "enter")
        await pilot.pause()
        t1.join(timeout=5)
    assert first == [PromptResponse("ok", "user")]


async def test_timeout_returns_the_default_and_closes() -> None:
    app = DockHost()
    out: list[Any] = []
    async with app.run_test(size=(80, 20)) as pilot:
        await pilot.pause()
        t = _ask(app.dock, PromptRequest("Name?", default="d", timeout=0.3), out)
        await pilot.pause(0.8)
        t.join(timeout=5)
        assert out == [PromptResponse("d", "timeout")]
        assert not app.query(PromptView)


async def test_cancel_closes_only_the_prompt() -> None:
    app = DockHost()
    out: list[Any] = []
    async with app.run_test(size=(80, 20)) as pilot:
        await pilot.pause()
        t = _ask(app.dock, PromptRequest("Name?", timeout=5), out)
        await pilot.pause(0.3)
        await pilot.press("escape")
        await pilot.pause()
        t.join(timeout=5)
        assert out == [PromptResponse(None, "cancelled")]
        assert app.is_running


def test_unmounted_dock_has_no_owner() -> None:
    dock = PromptDock()
    assert dock.collect(PromptRequest("Q?", default="d")) == PromptResponse(
        "d", "default"
    )
    with pytest.raises(InputNotAvailable):
        dock.collect(PromptRequest("Q?", source_job="j"))


@pytest.fixture
def _colour_is_pinned(monkeypatch: pytest.MonkeyPatch) -> None:
    """Baselines record colour; see tests/_cli/test_snapshot_baseline.py."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")


@pytest.mark.usefixtures("_colour_is_pinned")
def test_docked_prompt_snapshot_at_40_columns(snap_compare: Any) -> None:
    app = DockHost()

    async def open_prompt(pilot: Any) -> None:
        await pilot.pause()
        request = PromptRequest(
            "Deploy the release candidate to which region tonight?",
            intent=PromptIntent.SELECT,
            choices=[PromptChoice("eu", label="Europe"), PromptChoice("ap")],
        )
        app.dock.show_prompt(request, lambda _r: None)
        await pilot.pause()

    assert snap_compare(app, terminal_size=(40, 16), run_before=open_prompt)
