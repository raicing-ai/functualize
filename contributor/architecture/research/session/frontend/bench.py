#!/usr/bin/env python3
"""Time a command N times, report median/min/max/spread. Usage: bench.py N -- cmd..."""
import subprocess, sys, time, statistics, json, os

B = "/home/ubuntu/.hermes/cache/scratch/session-research/boundary"
H = B + "/home"
ENV = dict(os.environ)
ENV.pop("PYTHONPATH", None)
ENV.update(
    HOME=H,
    XDG_CONFIG_HOME=H + "/.config",
    XDG_DATA_HOME=H + "/.data",
    XDG_STATE_HOME=H + "/.state",
    XDG_CACHE_HOME=H + "/.cache",
    PYTHONDONTWRITEBYTECODE="1",
)

def main():
    n = int(sys.argv[1])
    assert sys.argv[2] == "--"
    cmd = sys.argv[3:]
    times = []
    out = b""
    for _ in range(n):
        t0 = time.perf_counter()
        p = subprocess.run(cmd, capture_output=True, env=ENV, cwd=os.environ.get("BENCH_CWD") or None)
        times.append((time.perf_counter() - t0) * 1000)
        out = p.stdout
        if p.returncode != 0:
            print("EXIT", p.returncode, p.stderr.decode()[:800])
    med = statistics.median(times)
    print(json.dumps({
        "cmd": " ".join(cmd),
        "n": n,
        "median_ms": round(med, 1),
        "min_ms": round(min(times), 1),
        "max_ms": round(max(times), 1),
        "spread_ms": round(max(times) - min(times), 1),
        "all": [round(t, 1) for t in times],
    }))
    sys.stdout.flush()
    sys.stderr.buffer.write(out[:2000])

main()
