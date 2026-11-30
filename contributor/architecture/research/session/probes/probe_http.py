"""Probe 1: does functualize-http run requests concurrently?

One booted app, one HttpServerCore on 127.0.0.1:<free port>, N concurrent
POSTs to a job that sleeps SLEEP seconds. If the adapter is concurrent, wall
time ~= SLEEP; if serialised, wall time ~= N*SLEEP.

Clients run on their own ThreadPoolExecutor so they never compete with the
server's default executor (the thing under test).

Usage: python probe_http.py <N> [sleep_seconds]
Prints one JSON line.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize_http import HttpServerCore

N = int(sys.argv[1]) if len(sys.argv) > 1 else 1
SLEEP = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()

    app = FunctualizeApp(name="probe-http")

    def sleepy(tag: str = "x") -> str:
        time.sleep(SLEEP)
        return tag

    app.register_dynamic_job("sleepy", sleepy)
    core = HttpServerCore(app)
    port = free_port()

    def hit(i: int) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/jobs/sleepy/execute",
            data=json.dumps({"arguments": {"tag": f"t{i}"}}).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                body = json.loads(r.read())
            rec = {"i": i, "code": r.status, "ok": body.get("return_value") == f"t{i}"}
        except Exception as e:  # noqa: BLE001
            rec = {"i": i, "error": repr(e), "ok": False}
        rec["elapsed"] = round(time.time() - t0, 3)
        return rec

    async def amain() -> None:
        srv = await asyncio.start_server(core._handle_connection, "127.0.0.1", port)
        loop = asyncio.get_running_loop()
        pool = ThreadPoolExecutor(max_workers=max(N, 1))
        try:
            t0 = time.time()
            results = await asyncio.gather(
                *[loop.run_in_executor(pool, hit, i) for i in range(N)]
            )
            wall = time.time() - t0
        finally:
            pool.shutdown(wait=False)
            srv.close()
            await srv.wait_closed()
        print(
            json.dumps(
                {
                    "probe": "http_concurrency",
                    "n": N,
                    "sleep": SLEEP,
                    "wall_s": round(wall, 3),
                    "elapsed": [r["elapsed"] for r in results],
                    "all_ok": all(r.get("ok") for r in results),
                    "errors": [r for r in results if r.get("error")],
                }
            )
        )

    asyncio.run(amain())


if __name__ == "__main__":
    main()
