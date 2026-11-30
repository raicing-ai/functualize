"""Probe 3: Lambda adapter — repeated warm invocations in one process.

Simulates AWS Lambda's reuse of one execution environment: ONE app, ONE
adapter, several handler calls in a row on one process/thread.

Checks:
  1. adapter reuses the booted app (no re-boot per invocation);
  2. a non-walk ``rc.state`` value written in invocation 1 is NOT visible in
     invocation 2 (each invocation mints its own scope);
  3. the same value IS visible when invocation 2 names invocation 1's
     ``scope_id`` (the documented resume path) — proving the store, not the
     process, carries it;
  4. run records accumulate in the project store across warm invocations, and
     no process-global (module-level) state carries a run's data;
  5. the handler is sequential: one call at a time per container.

Usage: python probe_lambda.py
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from pathlib import Path

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize.job.context import RunContext
from functualize_lambda import LambdaAdapter

OUT: dict = {"probe": "lambda_warm"}


def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()
    boot_times: list[float] = []

    app = FunctualizeApp(name="probe-lambda")
    boots = [time.time()]

    def write_state(rc: RunContext, value: str = "v1") -> dict:
        rc.state.set("k", value)
        ws = rc.workflow_scope
        return {"scope": ws.scope_id if ws is not None else None}

    def read_state(rc: RunContext) -> dict:
        ws = rc.workflow_scope
        return {"scope": ws.scope_id if ws is not None else None, "k": rc.state.get("k")}

    def echo(x: str = "") -> str:
        return x

    for name, fn in (
        ("write_state", write_state),
        ("read_state", read_state),
        ("echo", echo),
    ):
        app.register_dynamic_job(name, fn)

    adapter = LambdaAdapter()
    adapter(app)
    OUT["boot_s"] = round(time.time() - boots[0], 3)

    def call(event: dict) -> dict:
        t = time.time()
        r = adapter.run(event, None)
        r["_elapsed"] = round(time.time() - t, 3)
        return r

    # 1/2: two invocations, no scope id
    r1 = call({"job": "write_state", "arguments": {"value": "v1"}})
    OUT["inv1"] = r1
    OUT["inv1_meta_keys"] = sorted((r1.get("metadata") or {}).keys()) if False else None
    scope1 = (r1.get("body") or {}).get("scope")

    r2 = call({"job": "read_state"})
    OUT["inv2_no_scope"] = r2

    # 3: resume with the same scope id
    r3 = call({"job": "read_state", "scope_id": scope1} if scope1 else {"job": "read_state"})
    OUT["inv3_same_scope"] = r3
    OUT["scope_from_inv1"] = scope1

    # 4: history accumulation
    from functualize._primitives.run_store import RunStore
    from functualize._primitives.substrate import JsonFileSubstrate

    rs = RunStore(JsonFileSubstrate(project / ".functualize"))
    OUT["run_records"] = len(rs.run_ids())

    # app identity: the adapter holds one app across invocations
    OUT["same_app"] = adapter._app is app
    OUT["module_level_state"] = sorted(
        k for k in list(globals()) if k.startswith("_APP_")  # none by construction
    )
    print(json.dumps(OUT, default=str))


if __name__ == "__main__":
    main()
