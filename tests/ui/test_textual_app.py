"""TextualApp base class: Surface/PromptCollector conformance + threading.

Uses Textual's ``run_test`` pilot. asyncio_mode=auto (pyproject) means the
async tests need no decorator.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest

from functualize._types.interactivity import (
    InputNotAvailable,
    PromptChoice,
    PromptCollector,
    PromptIntent,
    PromptRequest,
    PromptResponse,
    Surface,
)

pytest.importorskip("textual")

from functualize.ui import FuncEvent, PromptModal, TextualApp  # noqa: E402


class _FakeEvent:
    """Minimal StructuredEvent stand-in (handle_event only reads event_name)."""

    def __init__(self, name: str) -> None:
        self.event_name = name
        self.resource = ""


class _RecordingApp(TextualApp[None]):
    def __init__(self) -> None:
        super().__init__()
        self.received: list[str] = []

    def on_func_event(self, message: FuncEvent) -> None:
        self.received.append(message.event.event_name)


def test_textualapp_satisfies_both_protocols() -> None:
    app = _RecordingApp()
    assert isinstance(app, Surface)
    assert isinstance(app, PromptCollector)


async def test_pre_mount_events_buffer_and_flush() -> None:
    app = _RecordingApp()
    # Events arriving before mount must not be lost.
    app.handle_event(_FakeEvent("first"))
    app.handle_event(_FakeEvent("second"))
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.received == ["first", "second"]


async def test_post_mount_event_delivered_to_on_func_event() -> None:
    app = _RecordingApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.handle_event(_FakeEvent("live"))
        await pilot.pause()
        assert "live" in app.received


def test_collect_returns_default_when_not_mounted() -> None:
    app = _RecordingApp()
    resp = app.collect(
        PromptRequest(question="?", intent=PromptIntent.TEXT_INPUT, default="d")
    )
    assert resp.value == "d"
    assert resp.source == "default"


async def test_collect_answers_via_modal() -> None:
    app = _RecordingApp()
    async with app.run_test() as pilot:
        await pilot.pause()

        captured: dict[str, object] = {}

        def worker() -> None:
            captured["resp"] = app.collect(
                PromptRequest(
                    question="Name?",
                    intent=PromptIntent.TEXT_INPUT,
                    default="x",
                    timeout=5.0,
                )
            )

        t = threading.Thread(target=worker)
        t.start()

        # Let the worker schedule the modal onto the loop, then answer it.
        await pilot.pause(0.2)
        await pilot.press("h", "i")
        await pilot.press("enter")

        t.join(timeout=5.0)
        assert not t.is_alive()
        resp = captured["resp"]
        assert resp.value == "hi"  # type: ignore[attr-defined]
        assert resp.source == "user"  # type: ignore[attr-defined]


# ── 3.3: the modal on the shared presentation, through the bridge ─────────────

_CHOICES = [PromptChoice("eu"), PromptChoice("us", disabled=True), PromptChoice("ap")]


async def _ask_from_worker(
    app: TextualApp[Any], request: PromptRequest, keys: list[str], wait: float = 0.3
) -> PromptResponse:
    captured: list[PromptResponse] = []
    async with app.run_test() as pilot:
        await pilot.pause()
        t = threading.Thread(target=lambda: captured.append(app.collect(request)))
        t.start()
        await pilot.pause(wait)
        for key in keys:
            await pilot.press(key)
        await pilot.pause()
        t.join(timeout=5.0)
        assert not t.is_alive()
        assert not isinstance(app.screen, PromptModal)
    return captured[0]


@pytest.mark.parametrize(
    ("request_", "keys", "expected"),
    [
        (
            PromptRequest("Wipe?", intent=PromptIntent.CONFIRM_DESTRUCTIVE),
            ["y", "enter"],
            (False, "user"),
        ),
        (
            PromptRequest("Go?", intent=PromptIntent.CONFIRM_NEUTRAL, default=False),
            ["enter"],
            (False, "default"),
        ),
        (
            PromptRequest("Go?", intent=PromptIntent.CONFIRM_PROCEED),
            ["enter"],
            (True, "user"),
        ),
        (
            PromptRequest("Where?", intent=PromptIntent.SELECT, choices=_CHOICES),
            ["down", "enter"],
            ("ap", "user"),
        ),
        (
            PromptRequest("Which?", intent=PromptIntent.MULTI_SELECT, choices=_CHOICES),
            ["tab", "enter"],
            ([], "user"),
        ),
        (PromptRequest("Name?", default="d"), ["enter"], ("d", "default")),
        (
            PromptRequest("Token?", intent=PromptIntent.SECRET_INPUT),
            ["k", "enter"],
            ("k", "user"),
        ),
        (
            PromptRequest("Read this.", intent=PromptIntent.ACKNOWLEDGE),
            ["enter"],
            (True, "user"),
        ),
        (PromptRequest("Name?", default="d"), ["escape"], (None, "cancelled")),
    ],
    ids=lambda v: v.intent.value if isinstance(v, PromptRequest) else None,
)
async def test_modal_answers_per_intent_match_the_shared_table(
    request_: PromptRequest, keys: list[str], expected: tuple[Any, str]
) -> None:
    assert await _ask_from_worker(_RecordingApp(), request_, keys) == PromptResponse(
        *expected
    )


async def test_modal_timeout_returns_the_default_and_closes() -> None:
    request = PromptRequest(
        "Where?",
        intent=PromptIntent.SELECT,
        choices=_CHOICES,
        default="eu",
        timeout=0.3,
    )
    response = await _ask_from_worker(_RecordingApp(), request, [], wait=0.8)
    assert response == PromptResponse("eu", "timeout")


async def test_a_second_concurrent_prompt_is_busy() -> None:
    app = _RecordingApp()
    first: list[PromptResponse] = []
    async with app.run_test() as pilot:
        await pilot.pause()
        t = threading.Thread(
            target=lambda: first.append(app.collect(PromptRequest("First?", timeout=5)))
        )
        t.start()
        await pilot.pause(0.3)
        assert isinstance(app.screen, PromptModal)
        second: list[Any] = []

        def ask_second() -> None:
            try:
                second.append(
                    app.collect(PromptRequest("Second?", source_job="deploy"))
                )
            except InputNotAvailable as exc:
                second.append(exc)

        t2 = threading.Thread(target=ask_second)
        t2.start()
        t2.join(timeout=2.0)
        assert not t2.is_alive()
        assert isinstance(second[0], InputNotAvailable)
        assert "busy" in str(second[0]) and "Second?" in str(second[0])
        await pilot.press("o", "k", "enter")
        await pilot.pause()
        t.join(timeout=5.0)
    assert first == [PromptResponse("ok", "user")]


def test_h6_tty_run_routes_the_jobs_prompt_to_the_app_modal(monkeypatch) -> None:
    """H6/H7: inside `tty.run(app)` the job's prompt is answered by that app's
    modal — through the real routing (`Prompt.ask → active_collector`), with no
    other collector anywhere on the ladder."""
    import asyncio
    import contextlib
    from types import SimpleNamespace

    from functualize._engine import surface_routing
    from functualize._engine.capabilities.tty import TTY
    from functualize._engine.surface_routing import active_collector
    from functualize.app.utils import RunRequest, with_interaction

    # A terminal run: both streams are TTYs and the app's terminal owner grants
    # the claim, so the routing reaches the pushed modal and nothing else.
    monkeypatch.setattr(surface_routing, "_isatty", lambda _stream: True)

    class _Owner:
        @contextlib.contextmanager
        def claim(self, _stdin: Any) -> Any:
            yield None

        def refusal_reason(self, _state: Any) -> None:
            return None

    host = SimpleNamespace(
        _surfaces=[], _surface_stack=[], _surface_lineages=[], _terminal_owner=_Owner()
    )

    def _push(s: Any, *, lineage: object = None) -> None:
        host._surface_stack.append(s)
        host._surface_lineages.append(lineage)

    def _pop(s: Any = None) -> None:
        i = host._surface_stack.index(s)
        del host._surface_stack[i]
        del host._surface_lineages[i]

    host.push_surface = _push
    host.pop_surface = _pop
    request = with_interaction(RunRequest(job_name="h6", surface="func.job"))

    answers: list[Any] = []

    class JobApp(_RecordingApp):
        def run(self) -> None:  # headless stand-in for App.run at a terminal
            async def drive() -> None:
                async with self.run_test() as pilot:
                    await pilot.pause()

                    def job_body() -> None:
                        collector = active_collector(host, request)
                        if collector is None:
                            answers.append("nobody answers")
                            return
                        answers.append(
                            collector.collect(PromptRequest("Name?", timeout=5))
                        )

                    t = threading.Thread(target=job_body)
                    t.start()
                    await pilot.pause(0.3)
                    await pilot.press("h", "6", "enter")
                    await pilot.pause()
                    t.join(timeout=5.0)

            asyncio.run(drive())

    TTY(caps={}, available=True, funcapp=host, request=request).run(JobApp())
    assert answers == [PromptResponse("h6", "user")]
    assert host._surface_stack == []
