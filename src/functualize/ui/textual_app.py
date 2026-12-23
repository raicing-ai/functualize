"""TextualApp — the batteries-included Surface + PromptCollector base class.

``Surface`` is the contract; ``TextualApp`` is the one correct Textual
implementation of it. Subclass it for a job-owned UI (a ``tty: TTY`` job) and
the two hard parts are solved for you:

- **Engine events are marshaled onto the loop thread.** ``handle_event`` is
  called from the job's worker thread; it posts a :class:`FuncEvent` onto the
  Textual message pump (thread-safe) rather than touching widgets directly.
  Override :meth:`on_func_event` to render — it runs on the loop thread, so no
  marshaling of your own. Events that arrive before mount are buffered and
  flushed on mount (skip this and the first log lines silently vanish).
- **Prompts are answered by a modal.** ``collect`` (PromptCollector) pushes a
  :class:`~functualize.ui._prompt_modal.PromptModal` through the shared
  worker-thread bridge (``ui/_threaded_prompt.py``) and blocks the worker until
  the user answers, the request's timeout elapses, or the app stops — so
  ``rc.prompt_*()`` Just Works, and the job never knows a modal was involved. A
  second prompt while one is open is refused as busy, never stacked.

Lives in ``functualize.ui`` (the ``[cli]`` extra); imports Textual at load.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Generic, TypeVar

from textual import events, on
from textual.app import App
from textual.message import Message

from functualize.ui._prompt_modal import MODAL_CSS, PromptModal
from functualize.ui._threaded_prompt import ThreadedPrompt

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize._events.bus import StructuredEvent
    from functualize._types.interactivity import PromptRequest, PromptResponse

__all__ = ["FuncEvent", "TextualApp"]

ReturnT = TypeVar("ReturnT")


class FuncEvent(Message):
    """A functualize ``StructuredEvent`` delivered onto the Textual message pump.

    ``handle_event`` posts one of these from the worker thread; the loop thread
    dispatches it to :meth:`TextualApp.on_func_event`.
    """

    def __init__(self, event: StructuredEvent) -> None:
        self.event = event
        super().__init__()


class TextualApp(App[ReturnT], Generic[ReturnT]):
    """Textual ``App`` that satisfies both ``Surface`` and ``PromptCollector``.

    See the module docstring for the threading and buffering contract.
    Subclasses that define their own ``CSS`` must include ``MODAL_CSS`` (or set
    ``CSS_PATH``) so the prompt modal is styled — this base sets it by default.
    """

    CSS = MODAL_CSS

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._funcapp_mounted = False
        self._funcapp_pre_mount: list[StructuredEvent] = []
        self._funcapp_bridge = ThreadedPrompt(self, _ModalPresenter(self))

    # ─── Mount hook (via @on so it never clashes with a subclass on_mount) ──

    @on(events.Mount)
    def _funcapp_on_mount(self) -> None:
        self._funcapp_mounted = True
        buffered, self._funcapp_pre_mount = self._funcapp_pre_mount, []
        for event in buffered:
            self.post_message(FuncEvent(event))

    # ─── Surface ────────────────────────────────────────────────────────

    def handle_event(self, event: StructuredEvent) -> None:
        """Deliver an engine event onto the loop thread (buffered pre-mount).

        Called from the job's worker thread. Never touch widgets here — render
        in :meth:`on_func_event` instead.
        """
        if not self._funcapp_mounted:
            self._funcapp_pre_mount.append(event)
            return
        self.post_message(FuncEvent(event))

    def on_func_event(self, message: FuncEvent) -> None:  # noqa: B027 — intentional no-op hook
        """Render one engine event. Override point; runs on the loop thread."""

    # ─── PromptCollector ────────────────────────────────────────────────

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Answer a prompt with a modal, blocking the worker thread until done.

        Unmounted, the app cannot draw: the request's default, labelled
        ``default``.
        """
        from functualize._types.interactivity import PromptResponse

        if not self._funcapp_mounted:
            return PromptResponse(value=request.default, source="default")
        return self._funcapp_bridge.collect(request)


class _ModalPresenter:
    """Draws the bridge's prompt as a :class:`PromptModal` on ``app``."""

    def __init__(self, app: App[Any]) -> None:
        self._app = app

    def show_prompt(
        self, request: PromptRequest, answer: Callable[[PromptResponse], None]
    ) -> None:
        from functualize._types.interactivity import PromptResponse

        modal = PromptModal(
            question=request.question,
            intent=request.intent.value,
            severity=request.severity.value,
            choices=request.choices,
            default=request.default,
            context_message=request.context_message,
            context_data=request.context_data,
            placeholder=request.placeholder,
            help_text=request.help_text,
        )

        def _on_dismiss(result: dict[str, Any] | None) -> None:
            if result is None:
                answer(PromptResponse(value=None, source="cancelled"))
            else:
                answer(
                    PromptResponse(
                        value=result.get("value"), source=result.get("source", "user")
                    )
                )

        self._app.push_screen(modal, callback=_on_dismiss)

    def dismiss_prompt(self) -> None:
        if len(self._app.screen_stack) > 1 and isinstance(
            self._app.screen, PromptModal
        ):
            self._app.pop_screen()
