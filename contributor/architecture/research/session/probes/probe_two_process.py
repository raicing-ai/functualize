"""Probe 7: two processes on the same project store, concurrently.

Two `func` processes (separate interpreters, same cwd/project) run jobs at the
same moment. Checks: exit codes, wall time (overlap, not serialisation), the
run records both processes wrote, and any substrate lock warning.

Usage: python probe_two_process.py [--store=file|sqlite] [job] [seconds]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

STORE = "sqlite" if "--store=sqlite" in sys.argv else "file"
JOB = next((a for a in sys.argv[1:] if not a.startswith("--")), "slow")
SECS = sys.argv[-1] if sys.argv[-1].replace(".", "").isdigit() else "1"
FUNC = str(Path(__file__).resolve().parents[2] / "concprobe/.venv/bin/func")
PROJECT = Path(os.environ["PROBE_PROJECT"])
if STORE == "sqlite":
    (PROJECT / ".functualize.toml").write_text('[runtime_store]\nurl = "sqlite:"\n')


def one(i: int) -> dict:
    t = time.time()
    p = subprocess.run(
        [FUNC, JOB, "--seconds", SECS],
        cwd=PROJECT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return {
        "i": i,
        "rc": p.returncode,
        "elapsed": round(time.time() - t, 3),
        "out": p.stdout.strip().splitlines()[-3:],
        "err": [ln for ln in p.stderr.splitlines() if "lock" in ln.lower() or "busy" in ln.lower()][:5],
    }


def main() -> None:
    out: dict = {"probe": "two_processes", "store": STORE, "job": JOB}
    projects = PROJECT / ".functualize"
    before = sorted(p.name for p in projects.rglob("*"))[:5]
    t = time.time()
    with ThreadPoolExecutor(max_workers=2) as ex:
        res = list(ex.map(one, range(2)))
    out["wall_s"] = round(time.time() - t, 3)
    out["procs"] = res

    from functualize._primitives.run_store import RunStore
    from functualize._primitives.substrate import JsonFileSubstrate

    try:
        rs = RunStore(JsonFileSubstrate(projects))
        ids = rs.run_ids()
        out["run_records_file_store"] = len(ids)
    except Exception as e:  # noqa: BLE001
        out["run_store_error"] = repr(e)
    db = list(projects.rglob("*.db")) + list(projects.rglob("*.sqlite*"))
    out["store_files"] = [str(p.relative_to(projects)) for p in db]
    out["store_file_sizes"] = {str(p.name): p.stat().st_size for p in db}
    out["before_sample"] = before
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
