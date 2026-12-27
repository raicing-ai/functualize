**functualize-mcp: a running job no longer blocks the server.** Jobs ran on the
server's event loop, so every other request waited for them, and a job that
calls `asyncio.run()` failed. They now run on a worker thread, as they do over
HTTP. Calls can therefore overlap, as with `run_job_async`.
