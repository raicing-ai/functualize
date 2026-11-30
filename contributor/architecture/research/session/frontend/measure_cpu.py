#!/usr/bin/env python3
"""Per-invocation cost, reported as child CPU time (user+sys) and wall time.

CPU time is far less sensitive to host load than wall time, so it is the
number to compare; wall min is reported alongside. Isolated HOME/XDG per
command; nothing is exported into the caller's shell.
"""
import json, os, resource, shutil, statistics, subprocess, sys, time

B = "/home/ubuntu/.hermes/cache/scratch/session-research/boundary"
V = "/home/ubuntu/.hermes/cache/scratch/sessionprobe/.venv/bin"
H = B + "/home"
P = B + "/proj50"
N = int(os.environ.get("N", "9"))
ENV = dict(os.environ)
ENV.pop("PYTHONPATH", None)
ENV.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_DATA_HOME=H + "/.data",
           XDG_STATE_HOME=H + "/.state", XDG_CACHE_HOME=H + "/.cache")


def cold():
    shutil.rmtree(P + "/.functualize", ignore_errors=True)
    shutil.rmtree(H + "/.cache/functualize", ignore_errors=True)


def run(label, cmd, cwd=P, pre=None, n=N):
    cpu, wall, rc, out = [], [], None, ""
    for _ in range(n):
        if pre:
            pre()
        r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        t0 = time.perf_counter()
        p = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True)
        wall.append((time.perf_counter() - t0) * 1000)
        r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu.append(((r1.ru_utime - r0.ru_utime) + (r1.ru_stime - r0.ru_stime)) * 1000)
        rc, out = p.returncode, (p.stdout.strip() or p.stderr.strip())[:120]
    row = {"step": label, "n": n, "cpu_ms_median": round(statistics.median(cpu)),
           "cpu_ms_min": round(min(cpu)), "wall_ms_min": round(min(wall)),
           "wall_ms_median": round(statistics.median(wall)), "rc": rc, "out": out}
    print(json.dumps(row), flush=True)
    return row


rows = []
py = V + "/python"
func = V + "/func"
rows.append(run("python -c pass", [py, "-c", "pass"]))
rows.append(run("python -c 'import importlib.metadata'", [py, "-c", "import importlib.metadata"]))
rows.append(run("import functualize", [py, "-c", "import functualize"]))
rows.append(run("import functualize._cli.main", [py, "-c", "import functualize._cli.main"]))
rows.append(run("func --version", [func, "--version"]))
rows.append(run("func job (cold: no discovery cache)", [func, "job_0_0"], pre=cold))
run("warmup", [func, "job_0_0"], n=1)
rows.append(run("func job (warm cache)", [func, "job_0_0"]))
rows.append(run("func --help (warm)", [func, "--help"]))
rows.append(run("func builtin info jobs --json", [func, "builtin", "info", "jobs", "--json"]))
rows.append(run("func builtin cache show", [func, "builtin", "cache", "show"]))
rows.append(run("func builtin shell-init zsh", [func, "builtin", "shell-init", "zsh"]))
rows.append(run("python main.py job (user CLI on CliAdapter)", [py, "main.py", "job_0_0"]))
rows.append(run("python -m functualize job", [py, "-m", "functualize", "job_0_0"]))
json.dump(rows, open(B + "/measure-cpu.json", "w"), indent=1)
