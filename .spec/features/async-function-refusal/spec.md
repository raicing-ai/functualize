# Async functions are refused, and MCP runs jobs off its event loop

## Problem

1. The kernel is synchronous (CONSTITUTION, *Kernel / Delivery Separation*). Calling an
   `async def` job returns a coroutine that never runs, and the engine records that as success.
   Hooks and event subscribers have the same defect. No surface says so except a Python
   `RuntimeWarning`, and the terminal UI shows none.
2. The way to use async code, `asyncio.run(...)` inside an ordinary job, fails over MCP:
   `run_job`, the per-job tools, `resume_workflow` and `call_gate_tool` execute the job on the
   server's event loop. The same call blocks every other request until the job ends.

## Behaviour

- **AC-1** Running an `async def` job (or async generator) returns a `FAILURE` result whose
  `AsyncJobError` (a `TypeError`) names the job and says to call `asyncio.run()` inside a normal job. The body, its
  dependencies and its `PRE_EXECUTE` / `BEFORE_JOB` hooks do not run.
  The command line prints the message as one `Error:` line and exits with 1.
- **AC-2** A synchronous callable that *returns* a coroutine or async generator (a decorator that
  forwards the call) fails the same way, and leaves no "never awaited" warning.
- **AC-3** A synchronous wrapper that runs the coroutine itself is an ordinary job.
- **AC-4** A workflow with an async body, or with an async step whose function is loaded, is
  refused before its first step. A step named by string whose module is not imported yet is
  refused when the walk reaches it; it is not imported early, because a branch may never reach it.
- **AC-5** Registering an async hook, event subscriber or middleware raises `TypeError`.
- **AC-6** One async function in a file does not stop the other jobs in it from being discovered
  and run. An `async def` helper beside the job that calls it is the recommended pattern.
- **AC-7** Every MCP tool that executes a job runs it on a worker thread, so `asyncio.run()` works
  in it and the server answers other requests meanwhile.

## Out of scope

Awaiting jobs in the kernel. Serializing concurrent runs that name one workflow scope: that is
an existing engine limit which HTTP and `run_job_async` already meet.
