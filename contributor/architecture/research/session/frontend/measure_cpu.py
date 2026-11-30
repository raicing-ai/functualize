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
rows.append(run("python main.py --help (user CLI)", [py, "main.py", "--help"]))
rows.append(run("python -m functualize job", [py, "-m", "functualize", "job_0_0"]))

# Per-builtin: cost, and whether it boots / discovers (from --perf-report json phases).
BUILTINS = [
    ["builtin", "version"], ["builtin", "info", "jobs", "--json"], ["builtin", "info", "schema", "--kind", "job"],
    ["builtin", "cache", "show"], ["builtin", "config", "show"], ["builtin", "config", "path"],
    ["builtin", "domains", "list"], ["builtin", "plugin", "list"], ["builtin", "skills", "list"],
    ["builtin", "scaffold", "list"], ["builtin", "workflow", "list"], ["builtin", "run", "list"],
    ["builtin", "history"], ["builtin", "env"], ["builtin", "data", "show"], ["builtin", "shell-init", "zsh"],
    ["builtin", "why", "job_0_0"], ["builtin", "self", "doctor"],
]
brows = []
for b in BUILTINS:
    r = run("func " + " ".join(b), [func] + b, n=max(3, N // 2))
    pr = subprocess.run([func, "--perf-report", "json"] + b, cwd=P, env=ENV, capture_output=True, text=True)
    err = pr.stderr
    r["boots_app"] = "boot.total" in err
    r["discovers_jobs"] = ("cli.discovery" in err) or ("boot.job_registration" in err)
    r["perf_report_available"] = "phases" in err
    brows.append(r)
    print(json.dumps({"builtin": " ".join(b), "boots_app": r["boots_app"], "discovers_jobs": r["discovers_jobs"], "perf": r["perf_report_available"]}), flush=True)
json.dump({"invocations": rows, "builtins": brows, "loadavg": os.getloadavg(), "nproc": os.cpu_count()}, open(B + "/measure-cpu.json", "w"), indent=1)

