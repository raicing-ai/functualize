"""Probe 6: cold vs warm discovery cache under concurrent first calls.

Deletes `.functualize/cache.json`, launches N `func` processes at once (each
does a full auto_discover), then validates the cache file and repeats warm.

Usage: python probe_discovery.py <N>
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
FUNC = str(Path(__file__).resolve().parents[2] / "concprobe/.venv/bin/func")
if not Path(FUNC).exists():
    FUNC = "func"
PROJECT = Path(os.environ["PROBE_PROJECT"])


def one(_i: int) -> dict:
    t = time.time()
    p = subprocess.run(
        [FUNC], cwd=PROJECT, capture_output=True, text=True, timeout=180
    )
    jobs = [ln.strip() for ln in p.stdout.splitlines() if ln.strip() and " — " not in ln]
    return {
        "rc": p.returncode,
        "elapsed": round(time.time() - t, 3),
        "jobs": sorted(jobs),
        "stderr_tail": p.stderr.strip().splitlines()[-2:] if p.stderr.strip() else [],
    }


def round_of(n: int) -> list[dict]:
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(one, range(n)))


def main() -> None:
    cache = PROJECT / ".functualize" / "cache.json"
    out: dict = {"probe": "discovery_cache", "n": N, "cache": str(cache)}
    if cache.exists():
        cache.unlink()
    t = time.time()
    cold = round_of(N)
    out["cold_wall_s"] = round(time.time() - t, 3)
    out["cold_elapsed"] = [r["elapsed"] for r in cold]
    out["cold_job_sets"] = [r["jobs"] for r in cold]
    out["cold_rcs"] = [r["rc"] for r in cold]
    out["func"] = FUNC
    out["cold_stderr"] = [r["stderr_tail"] for r in cold if r["stderr_tail"]]
    try:
        data = json.loads(cache.read_text())
        out["cache_valid_json"] = True
        if isinstance(data, dict):
            out["cache_top_keys"] = sorted(data.keys())[:8]
            for k in ("jobs", "entries", "modules"):
                v = data.get(k)
                if isinstance(v, (dict, list)):
                    out["cache_len_" + k] = len(v)
    except Exception as e:  # noqa: BLE001
        out["cache_valid_json"] = False
        out["cache_error"] = repr(e)
        out["cache_size"] = cache.stat().st_size if cache.exists() else None

    t = time.time()
    warm = round_of(N)
    out["warm_wall_s"] = round(time.time() - t, 3)
    out["warm_elapsed"] = [r["elapsed"] for r in warm]
    out["warm_job_sets"] = [r["jobs"] for r in warm]
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
