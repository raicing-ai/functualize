"""Probe 2: does a running MCP job block the FastMCP event loop?

Boots one app, one MCPServer (FastMCP), and drives it through an in-process
``fastmcp.Client``. Two measurements:

  A. two concurrent ``call_tool`` calls of a 1.5 s sleeping job -> wall time.
     Serialised (~3 s) means the tool coroutine blocked the loop.
  B. ``list_tools`` (a pure protocol round trip) issued 0.5 s *after* a
     ``call_tool`` starts -> its latency. If the loop is blocked it waits for
     the job to finish.

Usage: python probe_mcp.py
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

    def sleepy(tag: str = "x") -> str:
        time.sleep(SLEEP)
        return tag

    def quick(x: int = 1) -> int:
        return x * 2

    app.register_dynamic_job("sleepy", sleepy)
    app.register_dynamic_job("quick", quick)

    server = MCPServer(app, config=MCPConfig(job_tools="all"))
    server._register_tools()

    out: dict = {"probe": "mcp_event_loop"}
    async with Client(server._mcp) as client:
        names = sorted(t.name for t in await client.list_tools())
        out["tools"] = [n for n in names if n in {"sleepy", "quick"}]

        # A: two concurrent calls
        t0 = time.time()
        a, b = await asyncio.gather(
            client.call_tool("sleepy", {"tag": "a"}),
            client.call_tool("sleepy", {"tag": "b"}),
        )
        out["two_calls_wall_s"] = round(time.time() - t0, 3)
        out["two_calls_ok"] = not (a.is_error or b.is_error)

        # B: protocol traffic while a job runs
        async def slow() -> None:
            await client.call_tool("sleepy", {"tag": "c"})

        slow_task = asyncio.create_task(slow())
        await asyncio.sleep(0.5)
        t1 = time.time()
        await client.list_tools()
        out["list_tools_latency_s"] = round(time.time() - t1, 3)
        await slow_task

        # C: control -- list_tools when nothing runs
        t2 = time.time()
        await client.list_tools()
        out["list_tools_idle_s"] = round(time.time() - t2, 4)

    print(json.dumps(out))


if __name__ == "__main__":
    asyncio.run(main())
