"""Probe 2d: two independent MCP sessions over the real HTTP transport.

If the two calls overlap, the HTTP transport does NOT serialise and the
blocking seen in-process is an artefact of the in-memory transport (or of a
per-session lock). If they serialise, a running job blocks every session.

Usage: python probe_mcp_http_two.py
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
from pathlib import Path

from fastmcp import Client

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize_mcp._config import MCPConfig
from functualize_mcp._server import MCPServer

SLEEP = 1.5


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


async def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()

    app = FunctualizeApp(name="probe-mcp-http2")
    marks: list = []
    ticks: list[float] = []
    t0 = time.time()

    def sleepy(tag: str = "x") -> str:
        marks.append((round(time.time() - t0, 2), f"enter-{tag}", threading.get_ident()))
        time.sleep(SLEEP)
        marks.append((round(time.time() - t0, 2), f"exit-{tag}", threading.get_ident()))
        return tag

    def quick(x: int = 1) -> int:
        return x * 2

    async def ticker(stop):
        while not stop.is_set():
            ticks.append(time.time())
            await asyncio.sleep(0.02)

    app.register_dynamic_job("sleepy", sleepy)
    app.register_dynamic_job("quick", quick)

    server = MCPServer(app, config=MCPConfig(job_tools="all"))
    server._register_tools()
    port = free_port()
    srv_task = asyncio.create_task(
        server._mcp.run_async(transport="http", host="127.0.0.1", port=port)
    )
    await asyncio.sleep(1.5)
    url = f"http://127.0.0.1:{port}/mcp"
    out: dict = {"probe": "mcp_http_two_sessions"}
    try:
        async with Client(url) as c1, Client(url) as c2:
            await c1.list_tools()
            await c2.list_tools()
            stop = asyncio.Event()
            tk = asyncio.create_task(ticker(stop))
            await asyncio.sleep(0.2)
            t = time.time()
            a, b = await asyncio.gather(
                c1.call_tool("sleepy", {"tag": "a"}),
                c2.call_tool("sleepy", {"tag": "b"}),
            )
            out["two_sessions_wall_s"] = round(time.time() - t, 3)
            stop.set()
            await tk
            gaps = [round(ticks[i + 1] - ticks[i], 3) for i in range(len(ticks) - 1)]
            out["marks"] = marks
            out["max_loop_tick_gap_s"] = max(gaps) if gaps else None
            out["both_ok"] = not (a.is_error or b.is_error)
    finally:
        srv_task.cancel()
    print(json.dumps(out))


if __name__ == "__main__":
    asyncio.run(main())
