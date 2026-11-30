# Per-invocation cost: second pass (child CPU time), loaded host

> **Superseded by `measurements-quiet.md`** (2026-11-30, quiet host). This pass overstated the import share: `import functualize._cli.main` is 369 ms on a quiet host, not 1018 ms. Keep this file for the loaded-host comparison only.

**Run:** 2026-11-30 08:52–08:58 UTC. Script `measure_cpu.py`, raw output `measure-cpu.out`. Baseline `origin/master` `d58500f7`, uv venv with `--all-packages --all-extras` (every first-party plugin installed). The project has 50 jobs in 10 modules, and one module has heavy stdlib imports. HOME/XDG is isolated per command.

**Host caveat:** 6 vCPU. Load average was falling from about 26 to 6 during the run, because of unrelated browser automation. Child **CPU time** (user+sys) is reported because it is much less sensitive to load than wall time. The minimum of N is the best estimate of the work done. The absolute numbers are inflated compared with `contributor/reference/performance.md` (boot median about 119 ms on its reference host). The **ratios** are what this pass establishes.

## Invocations (N=7)

| Step | CPU min (ms) | CPU median (ms) | Wall min (ms) |
|---|---:|---:|---:|
| `python -c pass` | 36 | 49 | 36 |
| `python -c 'import importlib.metadata'` | 95 | 102 | 97 |
| `import functualize` | 457 | 923 | 483 |
| `import functualize._cli.main` | 1018 | 1204 | 2035 |
| `func --version` | 577 | 934 | 681 |
| `func job_0_0`, cold (discovery cache deleted) | 2976 | 3999 | 4391 |
| `func job_0_0`, warm cache | 2075 | 2695 | 2322 |
| `func --help`, warm | 1250 | 1349 | 1331 |
| `func builtin info jobs --json` | 1259 | 1363 | 1272 |
| `func builtin cache show` | 1064 | 1263 | 1066 |
| `func builtin shell-init zsh` | 1124 | 1244 | 1131 |
| `python main.py job_0_0` (user CLI on the CLI adapter) | 1734 | 2053 | 1799 |
| `python main.py --help` (user CLI) | 1653 | 1838 | 1662 |
| `python -m functualize job_0_0` | 1750 | 1934 | 1804 |

## Builtins (N=3)

| Builtin | CPU min (ms) | Note |
|---|---:|---|
| `version` | 1100 | |
| `info jobs --json` | 1061 | |
| `info schema --kind job` | 1845 | builds the JSON Schemas |
| `cache show` | 1063 | |
| `config show` | 1081 | |
| `config path` | 1136 | |
| `domains list` | 1038 | |
| `plugin list` | 1202 | |
| `skills list` | 1172 | |
| `workflow list` | 1221 | |
| `run list` | 1058 | |
| `history` | 1226 | |
| `data show` | 1055 | |
| `shell-init zsh` | 1062 | |
| `why job_0_0` | 1119 | |
| `self doctor` | 2758 | probes the environment |

`scaffold list` and `env` exited with usage errors (2): the argv was wrong, so they were not measured. The `--perf-report json` probe for boots/discovers printed nothing for builtins, so this pass **does not establish** which builtins boot the app. Those columns were dropped, and the question stays open for a code read.

## What the numbers say

1. **Every Python invocation pays an import floor of about 1.0 s CPU here, about 28× a bare interpreter (36 ms).** `import functualize._cli.main` alone is 1018 ms. Almost every builtin lands within about 0–200 ms of that floor (1038–1226 ms), so their actual work is negligible next to the import. The exceptions are `info schema` and `self doctor`.
2. **The `--version` fast path saves little.** At 577 ms it is about half the full CLI import but still 16× the interpreter, because the console script imports the `functualize` package (`__init__.py` eagerly imports `app.core`, `_config.job_config`, and others) before `main()` reaches the fast path.
3. **Running a job adds about 1 s on top of the floor** (warm 2075 ms against `--help` 1250 ms). That is boot: the first pass's perf report put `boot.total` at 635 ms, with 385 ms in `boot.config_entry_points` and plugin loading, against 1.7 ms for the job itself. A cold discovery cache adds about another 0.9 s.
4. **User CLIs pay the same.** `python main.py --help` costs 1653 ms. Whatever lowers the floor in Python helps every user CLI, not just `func`. A Rust front-end helps only `func`.
5. **Where each fix applies** (inferred):
   - *Python-side, all front-ends:* make the package `__init__` lazy (PEP 562 `__getattr__`), add a minimal entry module so `--version` and help routing import nothing heavy, and memoise or cache `importlib.metadata.entry_points()`. `performance.md` already records seven scans per boot as an open item. These target the about 1 s floor and the about 0.4–0.6 s plugin/entry-point share.
   - *Rust front-end:* read-only answers from a manifest Python wrote (help, `info jobs`, `cache show`, `run list`, `version`) would drop from about 1.0–1.3 s to milliseconds. Completion is already static (`builtin shell-init`), so a TAB press runs no Python today. For running a job, an exec handoff saves nothing.
   - *Warm Python session or fork server (chg model):* the only way to cut job-run latency below the import plus boot floor. The in-process warm `app.execute` measured about 26 ms in the first pass.

## Still open

- Rerun on a quiet host for absolute numbers, and with a minimal install (no plugins) to separate the framework floor from the plugins' share.
- Which builtins boot the app or discover jobs, from a code read of `_cli/builtins/`.
