import time, json, statistics
t0 = time.perf_counter()
from functualize.app import FunctualizeApp, JobSources
from functualize.types import RunRequest
t1 = time.perf_counter()
app = FunctualizeApp(name="bench", job_sources=JobSources(directories=["jobs"]))
t2 = time.perf_counter()
xs = []
r = None
for _ in range(30):
    a = time.perf_counter()
    r = app.execute(RunRequest(job_name="job_0_0", surface="app.execute"))
    xs.append((time.perf_counter() - a) * 1000)
import sys
print(json.dumps({"import_ms": round((t1 - t0) * 1000, 1), "boot_ms": round((t2 - t1) * 1000, 1),
  "first_execute_ms": round(xs[0], 1), "warm_execute_median_ms": round(statistics.median(xs[1:]), 2),
  "status": str(getattr(r, "status", r)), "output": str(getattr(r, "output", ""))[:60],
  "heavy_mod9_imported": "sqlite3" in sys.modules}))
