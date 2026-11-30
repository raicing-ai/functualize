"""Probe 4a: concurrent app.execute runs in ONE FunctualizeApp.

N threads call app.execute on a 1 s sleeping job (same job, and a mix of
different jobs). Measures overlap and, on the side, whether run records land
distinctly in the run store.

Usage: python probe_app_concurrent.py <N> [--store=file|sqlite] [--same]
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize.types import RunRequest

N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
STORE = "sqlite" if "--store=sqlite" in sys.argv else "file"
SAME = "--same" in sys.argv
SLEEP = 1.0


def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    if STORE == "sqlite":
        (project / ".functualize.toml").write_text(
            '[runtime_store]\nurl = "sqlite:"\n'
        )
    os.chdir(project)
    AppState.reset()

    app = FunctualizeApp(name="probe-app")

    marks: list[tuple[float, str]] = []
    lock = threading.Lock()
    t0 = time.time()

    def sleepy(tag: str = "x") -> str:
        with lock:
            marks.append((round(time.time() - t0, 2), f"enter-{tag}"))
        time.sleep(SLEEP)
        with lock:
            marks.append((round(time.time() - t0, 2), f"exit-{tag}"))
        return tag

    def quick(tag: str = "x") -> str:
        return tag

    app.register_dynamic_job("sleepy", sleepy)
    app.register_dynamic_job("quick", quick)

    results: list[dict] = []
    rlock = threading.Lock()
    barrier = threading.Barrier(N)

    def run(i: int) -> None:
        job = "sleepy" if (SAME or i % 2 == 0) else "quick"
        barrier.wait()
        t = time.time()
        try:
            r = app.execute(
                RunRequest(job_name=job, surface="app.execute", kwargs={"tag": f"t{i}"})
            )
            rec = {
                "i": i,
                "job": job,
                "status": getattr(r.status, "value", str(r.status)),
                "rv": r.return_value,
                "elapsed": round(time.time() - t, 3),
            }
        except Exception as e:  # noqa: BLE001
            rec = {"i": i, "job": job, "error": repr(e), "elapsed": round(time.time() - t, 3)}
        with rlock:
            results.append(rec)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(N)]
    t_start = time.time()
    for th in threads:
        th.start()
    for th in threads:
        th.join(180)
    wall = time.time() - t_start

    out = {
        "probe": "app_concurrent",
        "n": N,
        "store": STORE,
        "same_job": SAME,
        "wall_s": round(wall, 3),
        "statuses": sorted({r.get("status") or r.get("error") for r in results}),
        "max_elapsed": max(r["elapsed"] for r in results),
        "marks_head": marks[:8],
        "mark_order_interleaved": len({m.split("-")[0] for _, m in marks[: 2 * N]}) <= 2,
    }
    try:
        from functualize._primitives.run_store import RunStore
        from functualize._primitives.substrate import JsonFileSubstrate

        rs = RunStore(JsonFileSubstrate(project / ".functualize"))
        out["run_records"] = len(rs.run_ids())
    except Exception as e:  # noqa: BLE001
        out["run_records_error"] = repr(e)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
