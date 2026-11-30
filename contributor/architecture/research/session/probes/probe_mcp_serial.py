"""Probe 2c: MCP serialisation, isolating client-session effects.

In-process (no sockets) with TWO independent FastMCP Client sessions, so a
per-session message lock cannot explain serialisation.

  A. client1.call(sleepy) and client2.call(sleepy) concurrently.
  B. a ticker coroutine on the *server's* event loop, printing jitter, while a
     job runs: if the loop is blocked the ticker stalls for the whole job.
  C. ping() on client2 while client1's job runs (in-process; measures whether
     the loop can service another session at all).

Usage: python probe_mcp_serial.py
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from fastmcp import Client

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize_mcp._config import MCPConfig
from functualize_mcp._server import MCPServer

SLEEP = 1.5


async def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()

    app = FunctualizeApp(name="probe-mcp")
    marks: list[tuple[float, str]] = []
    t_start = time.time()

    def sleepy(tag: str = "x") -> str:
        marks.append((time.time() - t_start, f"enter-{tag}"))
        time.sleep(SLEEP)
        marks.append((time.time() - t_start, f"exit-{tag}"))
        return tag

    app.register_dynamic_job("sleepy", sleepy)
    server = MCPServer(app, config=MCPConfig(job_tools="all"))
    server._register_tools()

    out: dict = {"probe": "mcp_serial"}
    ticks: list[float] = []

    async def ticker(stop: asyncio.Event) -> None:
        while not stop.is_set():
            t = time.time()
            ticks.append(t)
            await asyncio.sleep(0.02)

    async with Client(server._mcp) as c1, Client(server._mcp) as c2:
        # A: two sessions, concurrent calls
        t0 = time.time()
        a, b = await asyncio.gather(
            c1.call_tool("sleepy", {"tag": "a"}), c2.call_tool("sleepy", {"tag": "b"})
        )
        out["two_sessions_wall_s"] = round(time.time() - t0, 3)
        out["overlap"] = (
            marks[0][1].endswith("a")
            and marks[1][1].endswith("b")
            and marks[2][1] != marks[3][1]
        )
        out["marks"] = [(round(t, 2), m) for t, m in marks]

        # B: server-loop ticker during a job
        marks.clear()
        stop = asyncio.Event()
        tk = asyncio.create_task(ticker(stop))
        await asyncio.sleep(0.1)
        t1 = time.time()
        await c1.call_tool("sleepy", {"tag": "c"})
        job_s = time.time() - t1
        stop.set()
        await tk
        gaps = [round((ticks[i + 1] - ticks[i]), 3) for i in range(len(ticks) - 1)]
        out["job_s"] = round(job_s, 3)
        out["max_tick_gap_s"] = max(gaps) if gaps else None
        out["ticks_during_job"] = sum(1 for t in ticks if t >= t1)

    print(json.dumps(out))


if __name__ == "__main__":
    asyncio.run(main())
