"""Probe 6/7 worker: boot one app in a project and execute one job.

Modes:
  boot  -> print job names + elapsed + discovery cache state
  run   -> execute the demo job named by argv[2] with scope argv[3] (optional)

Prints one JSON line.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from functualize._app.state import AppState
from functualize.app.core import FunctualizeApp
from functualize.types import RunRequest

mode = sys.argv[1]
project = Path(os.environ["PROBE_PROJECT"])
os.chdir(project)
AppState.reset()
t0 = time.time()
app = FunctualizeApp(name="probe-worker")
boot_s = round(time.time() - t0, 3)

out: dict = {"pid": os.getpid(), "mode": mode, "boot_s": boot_s}
if mode == "boot":
    out["jobs"] = sorted(d.name for d in app.get_jobs())
    try:
        info = app.cache_stats()
        out["cache"] = {
            "entries": getattr(info, "entry_count", None),
            "stale": getattr(info, "stale_count", None),
            "bytes": getattr(info, "file_size_bytes", None),
        }
    except Exception as e:  # noqa: BLE001
        out["cache_error"] = repr(e)
else:
    job = sys.argv[2]
    scope = sys.argv[3] if len(sys.argv) > 3 else None
    kw = {"seconds": float(sys.argv[4])} if len(sys.argv) > 4 else {}
    r = app.execute(
        RunRequest(job_name=job, surface="app.cli", workflow_scope_id=scope, kwargs=kw)
    )
    out["status"] = str(r.status)
    out["return_value"] = r.return_value
    out["elapsed"] = round(time.time() - t0, 3)
print(json.dumps(out, default=str))
