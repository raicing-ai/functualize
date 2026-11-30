"""Probe 5: app-wide _surface_stack under two concurrent runs.

Run A ("owner") pushes a recording Surface + PromptCollector on the app's
surface stack for the 2 s its body runs. Run B ("asker"), concurrent, asks a
prompt and emits a custom event. If routing were run-scoped, B's prompt would
go to the default (no collector -> default answer) and A's recorder would see
only A's events.

Measured: who answered B's prompt, and which events A's recorder saw.

Usage: python probe_surface_stack.py
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize.job.context import RunContext
from functualize.types import RunRequest
from functualize._types.interactivity import PromptRequest

OUT: dict = {"probe": "surface_stack"}


class Recorder:
    """A Surface + PromptCollector that records everything it is handed."""

    needs_terminal = False

    def __init__(self, name: str) -> None:
        self.name = name
        self.events: list[tuple[str, str]] = []
        self.collected: list[tuple[str, int]] = []
        self.lock = threading.Lock()

    def handle_event(self, event: object) -> None:
        with self.lock:
            kind = getattr(event, "kind", None) or getattr(event, "name", "?")
            self.events.append((str(kind), threading.current_thread().name))

    def collect(self, request: PromptRequest) -> object:
        with self.lock:
            self.collected.append((request.question, threading.get_ident()))
        from functualize._types.interactivity import PromptResponse

        return PromptResponse(value=f"answered-by-{self.name}", source="user")


def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()

    app = FunctualizeApp(name="probe-surface")
    rec = Recorder("A")
    out = OUT

    def owner(rc: RunContext) -> str:
        app.push_surface(rec)
        try:
            rc.log("owner-marker")
            rc.events.emit("owner.event", resource="owner")
            time.sleep(2.0)
        finally:
            app.pop_surface(rec)
        return "owner-done"

    def asker(rc: RunContext) -> dict:
        time.sleep(0.5)  # owner's push is on the stack by now
        r = rc.prompts.ask(
            PromptRequest(question="asker-question", default="default-value", required=True)
        )
        rc.log("asker-marker")
        rc.events.emit("asker.event", resource="asker")
        return {"value": r.value, "source": r.source}

    app.register_dynamic_job("owner", owner)
    app.register_dynamic_job("asker", asker)

    results: dict = {}

    def run(name: str) -> None:
        results[name] = app.execute(
            RunRequest(job_name=name, surface="app.execute", kwargs={})
        )

    ta = threading.Thread(target=run, args=("owner",), name="owner-thread")
    tb = threading.Thread(target=run, args=("asker",), name="asker-thread")
    ta.start()
    time.sleep(0.2)
    tb.start()
    ta.join(60)
    tb.join(60)

    out["asker_exc"] = repr(getattr(results["asker"], "exception", None))
    out["owner_exc"] = repr(getattr(results["owner"], "exception", None))
    out["asker_result"] = results["asker"].return_value
    out["asker_status"] = str(results["asker"].status)
    out["collector_got"] = rec.collected
    out["recorder_event_count"] = len(rec.events)
    out["recorder_threads"] = sorted({t for _, t in rec.events})
    out["owner_status"] = str(results["owner"].status)
    out["stack_after"] = len(getattr(app, "_surface_stack", []))
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
