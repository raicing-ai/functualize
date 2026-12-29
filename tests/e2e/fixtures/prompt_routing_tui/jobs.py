"""Jobs driven through bare `func` by the real-terminal TUI acceptance tests."""

from pathlib import Path
from threading import Thread, Timer
from time import sleep
from typing import Any

from functualize.job import TTY, Live, RunContext
from functualize.job.decorators import surface_hint


def panel(rc: RunContext) -> None:
    region = rc.prompts.choice("Panel region?", ["eu", "ap"])
    Path("panel-answer.txt").write_text(region)


@surface_hint("stdout")
def stdout_handoff(rc: RunContext) -> None:
    region = rc.prompts.choice("Handoff region?", ["eu", "ap"])
    Path("handoff-answer.txt").write_text(region)


@surface_hint("stdout")
def stdout_handoff_text(rc: RunContext) -> None:
    label = rc.prompts.text("Handoff label?", default="Sage")
    Path("handoff-text-answer.txt").write_text(label)


def _modal_prompt(rc: RunContext, question: str, marker: str) -> Any:
    from textual.widgets import Static

    from functualize.ui import TextualApp

    class PromptingApp(TextualApp[None]):
        def compose(self):  # noqa: ANN201
            yield Static("job-owned terminal")

        def on_mount(self) -> None:
            def ask() -> None:
                try:
                    answer = rc.prompts.text(question)
                except BaseException as exc:
                    Path("modal-error.txt").write_text(repr(exc))
                    raise
                Path(marker).write_text(answer)
                self.call_from_thread(self.exit)

            self.set_timer(0.2, lambda: Thread(target=ask, daemon=True).start())

    return PromptingApp()


def required_tty(rc: RunContext, tty: TTY) -> None:
    tty.run(_modal_prompt(rc, "Exclusive name?", "required-answer.txt"))


def optional_plain(tty: TTY | None) -> None:
    Path("optional-plain.txt").write_text("handle" if tty is not None else "none")


def optional_modal(rc: RunContext, tty: TTY | None) -> None:
    if tty is None:
        Path("optional-modal.txt").write_text("none")
        return
    tty.run(_modal_prompt(rc, "Optional name?", "optional-modal.txt"))


class _Phase:
    value = "before"

    def __rich__(self) -> str:
        return f"phase={self.value}"


def _update_during_the_prompt(phase: _Phase, handle: Any) -> None:
    """Change the live output while the question is open; it must stay hidden."""

    def update() -> None:
        phase.value = "during"
        handle.update()

    Timer(0.5, update).start()


def live_panel(rc: RunContext, live: Live) -> None:
    phase = _Phase()
    handle = live.panel(phase)
    handle.update()
    sleep(0.3)
    _update_during_the_prompt(phase, handle)
    answer = rc.prompts.text("Panel live name?")
    phase.value = "after"
    handle.update()
    sleep(0.3)
    Path("live-panel.txt").write_text(answer)


@surface_hint("stdout")
def live_stdout(rc: RunContext, live: Live) -> None:
    phase = _Phase()
    handle = live.add(phase)
    handle.update()
    sleep(0.3)
    _update_during_the_prompt(phase, handle)
    answer = rc.prompts.text("Stdout live name?")
    phase.value = "after"
    handle.update()
    sleep(0.3)
    Path("live-stdout.txt").write_text(answer)


@surface_hint("stdout")
def live_stdout_select(rc: RunContext, live: Live) -> None:
    phase = _Phase()
    handle = live.add(phase)
    handle.update()
    sleep(0.3)
    answer = rc.prompts.choice("Stdout live region?", ["eu", "ap"])
    phase.value = "after"
    handle.update()
    sleep(0.3)
    Path("live-stdout-select.txt").write_text(answer)
