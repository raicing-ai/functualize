"""Probe 4: concurrent app.execute runs in ONE app, on the file and sqlite stores.

Modes:
  jobs  (default) N threads run a 1 s sleeping job (same job / mixed) — overlap
  state N threads run `bump`, which does rc.state.get('n')+1 under ONE shared
        workflow_scope_id — a lost-update test for the state store.

Store is chosen the way the sqlite plugin's own suite does it (an explicit
DefaultSource + explicit plugin), because a bare FunctualizeApp does not read
project config files.

Usage: python probe_app_concurrent2.py <mode> <N> [file|sqlite]
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize._config.chain import ResolutionChain
from functualize._config.sources import DefaultSource
from functualize.app.config import ConfigSources, JobSources, PluginSources
from functualize.job.context import RunContext
from functualize.types import RunRequest

MODE = sys.argv[1] if len(sys.argv) > 1 else "jobs"
N = int(sys.argv[2]) if len(sys.argv) > 2 else 4
STORE = sys.argv[3] if len(sys.argv) > 3 else "file"
SLEEP = 1.0

marks: list = []
mlock = threading.Lock()
t0 = time.time()


def sleepy(tag: str = "x") -> str:
    with mlock:
        marks.append((round(time.time() - t0, 2), f"enter-{tag}"))
    time.sleep(SLEEP)
    with mlock:
        marks.append((round(time.time() - t0, 2), f"exit-{tag}"))
    return tag


def bump(rc: RunContext) -> int:
    n = (rc.state.get("n") or 0) + 1
    time.sleep(0.05)  # widen the read-modify-write window
    rc.state.set("n", n)
    return n


def build() -> FunctualizeApp:
    kwargs: dict = {"job_sources": JobSources(functions=[sleepy, bump])}
    if STORE == "sqlite":
        from functualize_substrate_sqlite import SQLiteSubstratePlugin

        kwargs["config_sources"] = ConfigSources(
            config_resolution_chain=ResolutionChain(
                [DefaultSource({"runtime_store": {"url": "sqlite:"}})]
            )
        )
        kwargs["plugin_sources"] = PluginSources(
            entry_point_group="", explicit_plugins=[SQLiteSubstratePlugin()]
        )
    return FunctualizeApp("probe-app", **kwargs)


def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()
    app = build()

    results: list = []
    rlock = threading.Lock()
    barrier = threading.Barrier(N)
    scope = "shared-scope" if MODE == "state" else None

    def run(i: int) -> None:
        job = "bump" if MODE == "state" else "sleepy"
        barrier.wait()
        t = time.time()
        try:
            r = app.execute(
                RunRequest(
                    job_name=job,
                    surface="app.execute",
                    workflow_scope_id=scope,
                    kwargs={} if job == "bump" else {"tag": f"t{i}"},
                )
            )
            rec = {
                "i": i,
                "status": getattr(r.status, "value", str(r.status)),
                "rv": r.return_value,
                "exc": repr(getattr(r, "exception", None)) if getattr(r, "exception", None) else None,
                "elapsed": round(time.time() - t, 3),
            }
        except Exception as e:  # noqa: BLE001
            rec = {"i": i, "error": repr(e), "elapsed": round(time.time() - t, 3)}
        with rlock:
            results.append(rec)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(N)]
    t_start = time.time()
    for th in threads:
        th.start()
    for th in threads:
        th.join(300)
    wall = time.time() - t_start

    out = {
        "probe": "app_concurrent2",
        "mode": MODE,
        "n": N,
        "store": STORE,
        "wall_s": round(wall, 3),
        "statuses": sorted({str(r.get("status") or r.get("error")) for r in results}),
        "errors": [r for r in results if "error" in r][:5],
        "max_elapsed": max(r["elapsed"] for r in results),
        "marks": marks[:6],
    }
    if MODE == "state":
        out["counter_values"] = sorted(
            r.get("rv") for r in results if r.get("rv") is not None
        )
        out["failures"] = [r for r in results if r.get("exc") or r.get("error")]
    try:
        out["run_store_type"] = type(app._execution_engine._runtime_store).__name__
        out["substrate_type"] = type(app.substrate).__name__
    except Exception as e:  # noqa: BLE001
        out["store_introspection_error"] = repr(e)
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
