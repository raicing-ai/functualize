# Front-end / kernel boundary: an optional Rust `func` beside the Python one

**Status:** in progress (2026-11-30). Research only. No decision has been recorded and nothing here is a plan.
**Baseline:** `origin/master` `d58500f76ba65ba169451e3cb4af3820e271e266`.

## Question

Can an optional Rust `func` front-end coexist with the Python `func`, with user CLIs built on the Python CLI adapter, with `python main.py <job>`, and with library use, without breaking the session/adapter combination matrix? The Rust front-end would cover invoking, managing sessions across many projects or environments, warm caches, watch/serve, shell hooks, completion, and an API for LSP and herdr. Under the member's direction (2026-11-30), the Python `func` stays single-project. It may deliberately have no multi-session manager and no invoke endpoint.

## Files

| File | What | State |
|---|---|---|
| `frontend-kernel-boundary.md` | Layers today; the four boundary contracts (manifest, exec handoff, operator model, serve protocol); Python vs Rust ownership and personas; every `func builtin` classified; how each existing entry keeps working; front-end matrix and conformance strategy; N10/DP-12 alignment and staging; risks | complete |
| `prior-art.md` | Comparison of Pants, Gradle, Bazel, Buck2, Turborepo, watchman, sccache, uv, ruff/ty, mise, direnv, Mercurial `chg`, emacsclient and PyApp: handoff, warm state, invalidation, skew, fallback, failure modes; 11 lessons | complete |
| `measure.out` | First measurement pass (wall time) | **partial; host heavily loaded** (load average 26 to 46 on 6 CPUs from unrelated browser automation). Use the ratios, not the absolute numbers |
| `measurements.md` | **Second pass, child CPU time** — invocation and per-builtin tables, findings | complete (host load caveat; ratios hold) |
| `measure_cpu.py`, `measure-cpu.out`, `measure-cpu.json` | second-pass script and raw output | complete |
| `measure.sh`, `bench.py`, `func.sh`, `inproc.py`, `myapp.py`, `single.py` | Probe harness: a 50-job/10-module project with one heavy-import module, isolated HOME/XDG per command | reusable |

## Findings so far

1. **functualize already ships native code.** The release workflow builds the standalone `func` with PyApp, a Rust launcher that embeds a Python distribution (`PYAPP_EXEC_SPEC=functualize._cli.main:main`, `.github/workflows/release.yml`). A Rust front-end would therefore be a second native layer above PyApp, or would extend PyApp's management surface. It would not be the first Rust in the product.
2. **Most per-invocation cost is the Python import graph and plugin entry-point scanning, not the job** (measured, loaded host):
   - `python -c pass`: about 45 ms.
   - `import functualize._cli.main`: at least about 600 ms.
   - Warm `func job` perf report: `boot.total` 635 ms, of which `boot.config_entry_points` is 385 ms. `execution.job-0-0` is 1.7 ms.
   - In-process warm `app.execute`: about 26 ms median.
   - `contributor/reference/performance.md` already records an open item: seven `importlib.metadata.entry_points()` scans per boot.
3. **The `--version` fast path does not work.** The console script `func = functualize._cli.main:main` imports `functualize._cli`, and through it `functualize/__init__.py`, which eagerly imports `app.core`, `_config.job_config` and others. By the time the "no functualize import" fast path at `_cli/main.py:2076-2100` runs, the whole package is already imported. `func --version` measured about 530 ms minimum, against about 45 ms for an empty interpreter. A Python-only fix is possible: a lazy package `__init__` (PEP 562 `__getattr__`) or a tiny entry module.
4. **Implication for a Rust front-end** (inferred from 2 and 3): Rust removes Python only from paths that need no job execution, such as help, completion, listing and version. Completion is already static: `builtin shell-init` bakes the data in, so a TAB press runs no Python. For running a job, an exec handoff saves nothing; only a warm Python process (a chg-style fork server or a supervised session) cuts below Python's import floor. Python-side lazy imports and cached entry points would shrink that floor for every front-end, including user CLIs, and need no Rust.

## Still to do

- Absolute numbers on a quiet host and on a minimal install; which builtins boot or discover (code read) — see `measurements.md` § Still open.
- Repo, CI, agentic-flow and debuggability study: Rust crate layout next to the uv workspace and PyApp; required checks; a black-box conformance suite run against both front-ends; parity rules so Rust cannot lag in tests or docs; `breakpoint()`, debugpy, VS Code, nvim-dap and PyCharm under each front-end; trace propagation; editor extension shape. Two attempts were interrupted before producing output.
- Synthesis into a chapter 09 addendum, and member decisions.
