"""Probe 9: does a domain capability (Tasks) inject into concurrent runs (MCH-299)?

Two runs of a job declaring ``tasks: Tasks`` execute concurrently; each adds a
task and lists what it sees. Records whether injection succeeded and whether
one run's tasks are visible to the other.

Usage: python probe_tasks_concurrent.py
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize.types import RunRequest
from functualize_tasks import Tasks


def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()
    app = FunctualizeApp(name="probe-tasks")

    def add_task(tasks: Tasks, tag: str = "x") -> dict:
        tasks.add(title=f"task-{tag}")
        time.sleep(0.2)
        listed = [getattr(t, "title", str(t)) for t in tasks.list()]
        return {"tag": tag, "count": len(listed), "titles": listed}

    app.register_dynamic_job("add_task", add_task)

    results: list = []
    lock = threading.Lock()

    def run(i: int) -> None:
        try:
            r = app.execute(
                RunRequest(
                    job_name="add_task", surface="app.execute", kwargs={"tag": f"t{i}"}
                )
            )
            rec = {
                "i": i,
                "status": str(r.status),
                "rv": r.return_value,
                "exc": str(r.exception) if getattr(r, "exception", None) else None,
            }
        except Exception as e:  # noqa: BLE001
            rec = {"i": i, "exc": repr(e)}
        with lock:
            results.append(rec)

    ts = [threading.Thread(target=run, args=(i,)) for i in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    print(json.dumps({"probe": "tasks_concurrent", "results": sorted(results, key=lambda r: r["i"])}, default=str))


if __name__ == "__main__":
    main()
