"""Example: a job-owned app that answers prompts in a dock instead of a modal.

`TextualApp` answers `rc.prompts.*` with a modal that covers the screen. An app
whose prompt is about something on screen — a log it is showing, a table — can
mount a `PromptDock` in its layout and answer there instead: delegate `collect`
to the dock. The job does not change; it still calls `rc.prompts.choice(...)`.

The test drives the example the way a job would: from a worker thread.
"""

import threading

import pytest

pytest.importorskip("textual")

from textual.widgets import RichLog  # noqa: E402

from functualize.plugin import PromptRequest  # noqa: E402
from functualize.ui import PromptDock, TextualApp  # noqa: E402


class DockedApp(TextualApp[None]):
    """A job-owned app whose prompts appear under its log, not in a modal."""

    def compose(self):
        self.dock = PromptDock()
        yield RichLog(id="log")
        yield self.dock

    def collect(self, request):
        return self.dock.collect(request)


async def test_docked_app_answers_in_place():
    app = DockedApp()
    answers = []
    async with app.run_test(size=(80, 20)) as pilot:
        await pilot.pause()
        job = threading.Thread(
            target=lambda: answers.append(
                app.collect(PromptRequest(question="Who?", timeout=5))
            )
        )
        job.start()
        await pilot.pause(0.3)
        assert len(app.screen_stack) == 1  # no modal was pushed
        await pilot.press("a", "d", "a", "enter")
        await pilot.pause()
        job.join(timeout=5)
    assert answers[0].value == "ada"
