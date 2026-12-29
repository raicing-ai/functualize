"""The inline TUI answers a PANEL job's prompt in its own panel (spec B2 H4,
B3 live in PANEL, B6; AC-2 pilot half, AC-7 PANEL half, AC-11 H4).

Every run goes through the real ``run_job`` → worker thread →
``execute_job_sync`` path. ``builtins.input`` is replaced by a spy that fails
the test, and every Textual ``App`` constructed during the run is counted —
neither patches away the routing under test.
"""

from __future__ import annotations

import asyncio
import builtins
import threading
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("textual")

from pydantic import BaseModel  # noqa: E402
from textual.app import App  # noqa: E402

from functualize._cli.tui.app import FunctualizeInlineTUI  # noqa: E402, TC001
from functualize._engine.surface_routing import active_collector  # noqa: E402
from functualize._gate._context import GateContext  # noqa: E402
from functualize._gate.prompt_strategy import PromptGateResolver  # noqa: E402
from functualize._types.interactivity import PromptRequest  # noqa: E402
from functualize._types.run_request import RunRequest  # noqa: E402

# Runtime imports: the jobs below are resolved by DI from these annotations.
from functualize.job import Live, RunContext  # noqa: E402, TC001
from functualize.ui._prompt_widgets import PromptView  # noqa: E402
from tests._cli._tui_fixtures import make_tui_app  # noqa: E402


@pytest.fixture
def no_input(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbidden(*_a: Any, **_k: Any) -> str:
        pytest.fail("a PANEL prompt must never call input()")

    monkeypatch.setattr(builtins, "input", _forbidden)


@pytest.fixture
def apps_constructed(monkeypatch: pytest.MonkeyPatch) -> list[App[Any]]:
    seen: list[App[Any]] = []
    original = App.__init__

    def counting(self: App[Any], *a: Any, **k: Any) -> None:
        seen.append(self)
        original(self, *a, **k)

    monkeypatch.setattr(App, "__init__", counting)
    return seen


async def _wait_for(predicate: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            pytest.fail("timed out waiting for the TUI")
        await asyncio.sleep(0.02)


def _prompt_focused(tui: FunctualizeInlineTUI) -> bool:
    focused = tui.focused
    return focused is not None and any(
        isinstance(node, PromptView) for node in focused.ancestors_with_self
    )


async def _run(tui: FunctualizeInlineTUI, pilot: Any, command: str) -> None:
    tui._smart_bar.value = command
    await pilot.pause()
    tui.action_execute()


def _tui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **jobs: Any
) -> FunctualizeInlineTUI:
    return make_tui_app(tmp_path, monkeypatch, jobs=jobs)


async def test_panel_prompt_is_answered_inside_the_tui(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_input: None,
    apps_constructed: list[App[Any]],
) -> None:
    got: list[str] = []

    def ask(rc: RunContext) -> None:
        got.append(rc.prompts.choice("Which region?", ["eu", "ap"]))

    tui = _tui(tmp_path, monkeypatch, ask=ask)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        before = len(apps_constructed)
        await _run(tui, pilot, "ask")
        await _wait_for(lambda: _prompt_focused(tui))
        assert tui.is_running
        await pilot.press("down", "enter")
        await tui.workers.wait_for_complete()
        await pilot.pause()
        assert tui.is_running
        assert not tui.query(PromptView)
        assert not tui.query(".panel-prompt")
        assert len(apps_constructed) == before  # no second App for the run
    assert got == ["ap"]


async def test_gate_prompt_is_answered_the_same_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    """R7: the prompt gate strategy reads the same ladder (`active_collector`)."""

    class Target(BaseModel):
        region: str

    got: list[Any] = []

    def gated(rc: RunContext) -> None:
        resolver = PromptGateResolver(
            app=tui._func_app, collector_factory=active_collector
        )
        got.append(
            resolver.resolve(
                GateContext(
                    model_class=Target,
                    resolved_fields={},
                    unresolved_fields=["region"],
                    all_fields=["region"],
                    force_gate=False,
                    # The gate asks for its own run: the dock answers that run.
                    run_request=rc._parent_request,
                )
            )
        )

    tui = _tui(tmp_path, monkeypatch, gated=gated)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "gated")
        await _wait_for(lambda: _prompt_focused(tui))
        await pilot.press("e", "u", "enter")
        await tui.workers.wait_for_complete()
        await pilot.pause()
    assert got == [Target(region="eu")]


async def test_cancel_closes_only_the_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    got: list[bool] = []

    def wipe(rc: RunContext) -> None:
        got.append(rc.prompts.confirm("Wipe staging?", destructive=True))

    tui = _tui(tmp_path, monkeypatch, wipe=wipe)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "wipe")
        await _wait_for(lambda: _prompt_focused(tui))
        await pilot.press("escape")
        await tui.workers.wait_for_complete()
        await pilot.pause()
        assert tui.is_running
    assert got == [False]


class _Counter:
    """A live construct that records every repaint of its value."""

    def __init__(self) -> None:
        self.value = 0
        self.rendered: list[int] = []

    def __rich__(self) -> str:
        self.rendered.append(self.value)
        return f"count={self.value}"


async def test_live_update_during_the_prompt_shows_after_it_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    counter = _Counter()
    prompt_open = threading.Event()
    seen_after = threading.Event()
    got: list[str] = []

    def tally(rc: RunContext, live: Live) -> None:
        handle = live.add(counter)
        counter.value = 1
        handle.update()  # before the prompt
        prompt_open.set()
        got.append(rc.prompts.text("Label?", default="x"))
        counter.value = 3
        handle.update()  # after the prompt
        seen_after.wait(5)  # keep the run (and its zone) open until it is drawn

    tui = _tui(tmp_path, monkeypatch, tally=tally)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "tally")
        await _wait_for(lambda: _prompt_focused(tui))
        zone = next(s for s in tui._func_app._surface_stack if hasattr(s, "pause"))
        # An update made while the prompt is open is deferred, not drawn.
        rendered_before = list(counter.rendered)
        counter.value = 2
        zone.refresh_live()
        await pilot.pause()
        assert counter.rendered == rendered_before
        await pilot.press("o", "k", "enter")
        await _wait_for(lambda: 3 in counter.rendered)
        seen_after.set()
        await tui.workers.wait_for_complete()
        await pilot.pause()
    assert got == ["ok"]
    assert 2 not in counter.rendered  # the update made during the prompt was held
    assert 1 in counter.rendered
    assert 3 in counter.rendered
    assert counter.rendered.index(1) < counter.rendered.index(3)


async def test_a_job_that_prints_and_asks_shows_both_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    """Printed lines reach the panel before, during and after the question."""

    def lines(tui: FunctualizeInlineTUI) -> list[str]:
        return [strip.text.strip() for strip in tui.query_one("#output-log").lines]

    asked = threading.Event()

    def chatty(rc: RunContext) -> None:
        def meanwhile() -> None:
            asked.wait(5)
            print("while asking")

        other = threading.Thread(target=meanwhile)
        other.start()
        print("before asking")
        region = rc.prompts.text("Region?")
        other.join(5)
        print(f"got {region}")

    tui = _tui(tmp_path, monkeypatch, chatty=chatty)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "chatty")
        await _wait_for(lambda: _prompt_focused(tui))
        await _wait_for(lambda: "before asking" in lines(tui))
        asked.set()
        await _wait_for(lambda: "while asking" in lines(tui))
        await pilot.press("e", "u", "enter")
        await tui.workers.wait_for_complete()
        await _wait_for(lambda: "got eu" in lines(tui))
        shown = [
            line
            for line in lines(tui)
            if line in {"before asking", "while asking", "got eu"}
        ]
    assert shown == ["before asking", "while asking", "got eu"]


async def test_a_second_concurrent_prompt_is_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    from functualize._types.interactivity import InputNotAvailable

    outcome: dict[str, Any] = {}

    def twin(rc: RunContext) -> None:
        def second() -> None:
            time.sleep(0.3)
            try:
                outcome["second"] = rc.prompts.text("Second?")
            except InputNotAvailable as exc:
                outcome["second"] = exc

        t = threading.Thread(target=second)
        t.start()
        outcome["first"] = rc.prompts.text("First?")
        t.join(timeout=5)

    tui = _tui(tmp_path, monkeypatch, twin=twin)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "twin")
        await _wait_for(lambda: _prompt_focused(tui))
        await _wait_for(lambda: "second" in outcome)
        assert len(tui.query(PromptView)) == 1
        await pilot.press("a", "enter")
        await tui.workers.wait_for_complete()
        await pilot.pause()
    assert outcome["first"] == "a"
    assert isinstance(outcome["second"], InputNotAvailable)
    text = str(outcome["second"])
    assert "twin" in text and "Second?" in text and "busy" in text


async def test_a_refused_second_prompt_leaves_the_live_output_paused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    counter = _Counter()
    first_open = threading.Event()
    outcome: dict[str, str] = {}

    def twin(rc: RunContext, live: Live) -> None:
        handle = live.add(counter)
        counter.value = 1
        handle.update()

        def second() -> None:
            first_open.wait(10)
            outcome["second"] = rc.prompts.text("Second?", default="d")
            counter.value = 2
            handle.update()
            outcome["updated"] = "yes"

        t = threading.Thread(target=second)
        t.start()
        outcome["first"] = rc.prompts.text("First?")
        t.join(timeout=5)

    tui = _tui(tmp_path, monkeypatch, twin=twin)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "twin")
        await _wait_for(lambda: _prompt_focused(tui))
        first_open.set()
        await _wait_for(lambda: "updated" in outcome)
        await pilot.pause()
        held = 2 not in counter.rendered
        await pilot.press("a", "enter")
        await tui.workers.wait_for_complete()
        await pilot.pause()
    assert held, "the refused prompt resumed the live output under the open one"
    assert outcome["first"] == "a"
    assert outcome["second"] == "d"


async def test_a_question_left_open_by_a_finished_run_is_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    """The run's window closes with its own thread still asking: the question
    disappears, so that thread must not wait for an answer nobody can give."""
    asked: list[threading.Thread] = []
    sources: list[str] = []
    finish = threading.Event()

    def leaves(rc: RunContext) -> None:
        def ask() -> None:
            sources.append(rc.prompts.ask(PromptRequest("Still here?")).source)

        asked.append(threading.Thread(target=ask, daemon=True))
        asked[0].start()
        finish.wait(10)

    tui = _tui(tmp_path, monkeypatch, leaves=leaves)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "leaves")
        await _wait_for(lambda: _prompt_focused(tui))
        finish.set()
        await tui.workers.wait_for_complete()
        await _wait_for(lambda: not asked[0].is_alive(), timeout=3)
        assert not tui.query(PromptView)
    assert sources == ["cancelled"]


async def test_a_new_run_replaces_the_question_of_an_abandoned_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    sources: list[str] = []

    def ask(rc: RunContext) -> None:
        sources.append(rc.prompts.ask(PromptRequest("Which one?")).source)

    tui = _tui(tmp_path, monkeypatch, ask=ask)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "ask")
        await _wait_for(lambda: _prompt_focused(tui))
        for worker in tui.workers:
            if worker.name == "cmd-exec":
                worker.cancel()
        tui._smart_bar.focus()
        await _run(tui, pilot, "ask")
        await _wait_for(lambda: sources == ["cancelled"])
        await _wait_for(lambda: _prompt_focused(tui))
        assert len(tui.query(PromptView)) == 1
        await pilot.press("a", "enter")
        await _wait_for(lambda: len(sources) == 2)
        await pilot.pause()
    assert sources == ["cancelled", "user"]


async def test_a_headless_run_made_from_a_panel_job_does_not_ask_in_the_panel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_input: None
) -> None:
    """An HTTP or MCP call from inside a job shares the job's lineage, but its
    caller is a program: the question takes its default."""
    answers: list[Any] = []

    def inner(rc: RunContext) -> None:
        answers.append(rc.prompts.ask(PromptRequest("Inner?", default="d")))

    def outer(rc: RunContext) -> None:
        tui._func_app.execute(RunRequest(job_name="inner", surface="http"))

    tui = _tui(tmp_path, monkeypatch, inner=inner, outer=outer)
    async with tui.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await _run(tui, pilot, "outer")
        await _wait_for(lambda: answers or tui.query(PromptView))
        assert not tui.query(PromptView)
        await tui.workers.wait_for_complete()
    assert [(a.value, a.source) for a in answers] == [("d", "default")]
