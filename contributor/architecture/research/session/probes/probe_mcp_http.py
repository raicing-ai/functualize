"""Probe 2b: a running MCP job vs protocol traffic, over the real HTTP transport.

Same process (one event loop) but the client speaks HTTP over a loopback
socket, so anything the server loop cannot schedule shows up as latency.

  A. two concurrent call_tool of a 1.5 s job      -> serialised means blocking
  B. list_tools issued 0.5 s into a running job   -> latency ~= remaining job
  C. list_tools when idle                         -> control

Usage: python probe_mcp_http.py [transport]
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import time
from pathlib import Path

from fastmcp import Client

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize_mcp._config import MCPConfig
from functualize_mcp._server import MCPServer

SLEEP = 1.5
TRANSPORT = "http"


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

    app = FunctualizeApp(name="probe-mcp-http")

    def sleepy(tag: str = "x") -> str:
        time.sleep(SLEEP)
        return tag

    app.register_dynamic_job("sleepy", sleepy)

    def quick(x: int = 1) -> int:
        return x * 2

    app.register_dynamic_job("quick", quick)
    server = MCPServer(app, config=MCPConfig(job_tools="all"))
    server._register_tools()
    port = free_port()
    srv_task = asyncio.create_task(
        server._mcp.run_async(transport=TRANSPORT, host="127.0.0.1", port=port)
    )
    await asyncio.sleep(1.5)

    out: dict = {"probe": "mcp_http_event_loop", "transport": TRANSPORT, "port": port}
    try:
        async with Client(f"http://127.0.0.1:{port}/mcp") as client:
            await client.list_tools()
            t0 = time.time()
            a, b = await asyncio.gather(
                client.call_tool("sleepy", {"tag": "a"}),
                client.call_tool("sleepy", {"tag": "b"}),
            )
            out["two_calls_wall_s"] = round(time.time() - t0, 3)
            out["two_calls_ok"] = not (a.is_error or b.is_error)

            slow_task = asyncio.create_task(client.call_tool("sleepy", {"tag": "c"}))
            await asyncio.sleep(0.5)
            t1 = time.time()
            await client.list_tools()
            out["list_tools_during_job_s"] = round(time.time() - t1, 3)
            t1b = time.time()
            q = await client.call_tool("quick", {"x": 2})
            out["quick_during_job_s"] = round(time.time() - t1b, 3)
            out["quick_ok"] = not q.is_error
            await slow_task

            t2 = time.time()
            await client.list_tools()
            out["list_tools_idle_s"] = round(time.time() - t2, 4)
    finally:
        srv_task.cancel()
    print(json.dumps(out))


if __name__ == "__main__":
    asyncio.run(main())
