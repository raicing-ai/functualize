# Per-invocation cost: quiet-host pass (supersedes the loaded-host numbers)

**Run:** 2026-11-30 10:34–10:39 UTC; load average 2.6 on 6 vCPU (the earlier passes ran at 6 to 46). N=9 per step, N=4 per builtin; minimum of N is the work estimate. Script `measure_cpu.py`; raw output `measure-cpu.quiet.out` / `.quiet.json`. The loaded pass is kept in `measure-cpu.loaded.out` for comparison. Baseline `origin/master` `d58500f7`, all first-party plugins installed, 50-job project.

| Step | quiet CPU min | quiet CPU median | quiet wall min | loaded CPU min |
|---|---:|---:|---:|---:|
| `python -c pass` | 31 | 34 | 32 | 36 |
| `python -c 'import importlib.metadata'` | 84 | 94 | 85 | 95 |
| `import functualize` | 366 | 406 | 368 | 457 |
| `import functualize._cli.main` | 369 | 500 | 370 | 1018 |
| `func --version` | 485 | 554 | 486 | 577 |
| `func job (cold: no discovery cache)` | 1833 | 2140 | 1856 | 2976 |
| `func job (warm cache)` | 1489 | 1640 | 1511 | 2075 |
| `func --help (warm)` | 955 | 1057 | 959 | 1250 |
| `func builtin info jobs --json` | 944 | 1057 | 946 | 1061 |
| `func builtin cache show` | 1073 | 1188 | 1082 | 1063 |
| `func builtin shell-init zsh` | 1154 | 1178 | 1182 | 1062 |
| `python main.py job (user CLI on CliAdapter)` | 1667 | 1768 | 1684 | 1734 |
| `python main.py --help (user CLI)` | 1478 | 1683 | 1480 | 1653 |
| `python -m functualize job` | 1582 | 1751 | 1597 | 1750 |
| `func builtin version` | 1155 | 1196 | 1161 | 1100 |
| `func builtin info jobs --json` | 1182 | 1221 | 1220 | 1061 |
| `func builtin info schema --kind job` | 1797 | 1872 | 1809 | 1845 |
| `func builtin cache show` | 1072 | 1263 | 1140 | 1063 |
| `func builtin config show` | 1049 | 1095 | 1063 | 1081 |
| `func builtin config path` | 1124 | 1136 | 1140 | 1136 |
| `func builtin domains list` | 1093 | 1115 | 1094 | 1038 |
| `func builtin plugin list` | 1177 | 1426 | 1200 | 1202 |
| `func builtin skills list` | 1087 | 1162 | 1089 | 1172 |
| `func builtin scaffold list` (usage error, rc 2) | 1072 | 1161 | 1074 | 1137 |
| `func builtin workflow list` | 1054 | 1168 | 1062 | 1221 |
| `func builtin run list` | 1216 | 1322 | 1297 | 1058 |
| `func builtin history` | 1123 | 1270 | 1151 | 1226 |
| `func builtin env` (usage error, rc 2) | 1084 | 1133 | 1105 | 1112 |
| `func builtin data show` | 1125 | 1183 | 1129 | 1055 |
| `func builtin shell-init zsh` | 1025 | 1176 | 1027 | 1062 |
| `func builtin why job_0_0` | 1119 | 1249 | 1122 | 1119 |
| `func builtin self doctor` | 2702 | 2776 | 2714 | 2758 |

## Corrected reading

The loaded pass overstated the **import** share. CPU time was not as load-insensitive as assumed: `import functualize._cli.main` dropped from 1018 to 369 ms. The per-command totals barely moved (builtins 1.0–1.2 s on both hosts), so the remainder is real work, not noise.

| Layer | Cost (quiet, CPU min) | Evidence |
|---|---:|---|
| Interpreter | 31 ms | `python -c pass` |
| Package import | ~370 ms | `import functualize` 366, `import functualize._cli.main` 369 |
| `--version` | 485 ms | 16× the interpreter; the fast path runs only after the package import (MCH-321) |
| Any builtin or `--help` | ~0.95–1.2 s | about 0.6–0.8 s on top of the import. That work happens per command, not in the import, so read-only builtins and help are **not** on an import floor: they do boot-class work (app construction or plugin loading; which one, per builtin, is still open) |
| Warm `func job` | 1489 ms | about 0.5 s more than help; the earlier perf report put most of boot in provider/plugin loading (boto3 alone is 175 ms, MCH-322) |
| Cold discovery | +344 ms | 1833 vs 1489 |
| User CLI | 1478 ms `--help`, 1667 ms job | the same costs as `func`, even slightly more |
| `self doctor` | 2702 ms | environment probes |

Consequences, revised:
- **MCH-321** (lazy package import plus a minimal entry module) can take `--version` from 485 ms towards the interpreter and roughly 370 ms off every invocation.
- **MCH-322** (lazy provider and plugin loading) targets the larger 0.6–1.1 s per-command share. It is the bigger win.
- The next code read should establish why read-only builtins (`info jobs`, `cache show`, `run list`) pay boot-class cost at all. If they construct the full app, routing them through the static boot path, or a manifest (MCH-324), would answer them in about 0.4 s in Python, before any Rust front-end.
