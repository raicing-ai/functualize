# Synthesis: Python `func` vs an optional Rust `func`

**Status:** research complete; member decisions recorded 2026-11-30 (DP-17 to DP-21, §9).
**Baseline:** `origin/master` `d58500f76ba65ba169451e3cb4af3820e271e266`.
**Inputs:** `frontend-kernel-boundary.md` (boundary design), `prior-art.md` (14 tools), `measurements.md` (CPU-time measurements), `repo-ci-debug.md` (repo, CI, agents, debugging, editors).

## 1. The answer in one paragraph

Python resolves and executes; Rust renders and forwards. The Python `func`, user CLIs built on the CLI adapter, `python main.py <job>` and library use keep their whole feature set. They need no Rust, and they deliberately do not manage several sessions or environments or offer an invoke endpoint.

An optional Rust front-end would add only what a single Python process cannot provide:
- a registry of projects and environments;
- supervision of one warm Python session per project and environment;
- watch and serve;
- shell hooks;
- an API for editors and herdr;
- fast read-only answers (help, list, info, version) from a manifest that Python generates.

Rust never reimplements discovery, config resolution, DI, execution, store writes or prompts. It reaches all of those by `exec`ing Python.

The measurements show that the biggest speed win is in **Python**, not Rust, so the recommended order is to fix Python first and build Rust last, and only if the ergonomic reasons still hold.

## 2. Who owns what

| | Python `func` (default) | Rust `func` (optional) |
|---|---|---|
| Personas | solo developer on one project; agent or CI; library author building their own CLI | multi-repo developer (many projects and environments); editor, LSP and herdr integrations |
| Scope | one project, one interpreter, one in-process session (MCH-312) with interchangeable CLI / inline / full-screen hosts | many projects and environments; one supervised Python session process per (project, env); each session still in-process for its own hosts |
| Owns | discovery, config, DI, execution, store, leases, outbox, prompts, every builtin, the manifest writer | project and env registry, session supervision, warm pool, `serve`, shell-hook install, cross-project "run in X", rendering help, lists and completion from the manifest |
| Must never | grow a multi-session manager or a daemon (N10, DP-12) | write `.functualize/**` or any store, re-derive identity, config, aliases or flags, or own the `func` name in the pip channel |
| Guarantee | feature-complete with **zero** Rust present (a CI leg with no Rust binary on PATH) | if the manifest is missing, stale or from a different major version, `exec` Python and print nothing |

Rust multi-session management is **consistent with N10 and DP-12** if it stays an out-of-tree client that owns no run state. N10 protects the Python product's `boot_static` and in-process `Invoke`, and every Python process keeps both. DP-12's in-process session stays the unit Rust supervises. Host switches, prompt re-presentation, lease renewal and outbox drains never cross a process boundary. Rust's serve and supervisor modes still need their own ADR.

## 3. Builtins

| Class | Builtins | Rule |
|---|---|---|
| Rust may answer read-only from the manifest | `info` (jobs, schema, all), `version`, `cache show`, `domains list`, `plugin list`, `skills list` | `version` must print the **backend** version |
| Rust may read via the operator model (MCH-311) | `workflow list/show/watch`, `run list/show`, `history` | read-only |
| Always delegate to Python | `cache clear/rebuild/check`, `data`, `config`, `scaffold`, `workflow answer/resume/cancel/purge/reclaim/gate-tool`, `parallel`, `env`, `why`, `plugin install/uninstall`, `self *`, `vault *`, `skills install` | mutating, ladder-dependent, or terminal-owning |
| Split | `shell-init` | Python generates the data; Rust may install or materialise it |
| Rust-only | project/env registry, session supervisor, `serve`, shell-hook install, LSP and herdr API | documented as Rust-only and tagged in the parity table |

Reimplementing any of these is the trap. Completion flags already drifted across five surfaces (`tests/group_options/test_surface_parity.py`). A wrong `cache clear` path silently loses jobs. `why` combines freshness, guards and config. Aliases come from the merged config before boot.

## 4. What the measurements say (`measurements-quiet.md`)

Child CPU time on a quiet host:
- Interpreter: 31 ms.
- Package import: about 370 ms.
- `func --version`: 485 ms. The fast path runs after the import (MCH-321).
- Any builtin or `--help`: 0.95 to 1.2 s, which is 0.6 to 0.8 s of boot-class work beyond the import.
- Warm job: 1.49 s, of which the job itself is 1.7 ms. Cold discovery adds 0.34 s.
- User CLIs pay the same: `python main.py --help` costs 1.48 s.
- In-process warm `app.execute`: about 26 ms.

Consequences:
- **Hypotheses, to prove before any change (MCH-321 and MCH-322 are investigations):** A lazy import plus an entry module saves about 0.37 s per invocation (MCH-321). Lazy provider and plugin loading targets the larger 0.6 to 1.1 s per-command share (MCH-322). A cheaper path for read-only builtins, through static boot or the manifest (MCH-324), is next.
- **Rust** helps only read-only `func` answers. Completion is already static.
- **Only a warm Python session** cuts job-run latency to tens of milliseconds.

## 5. Boundary contracts

1. **Project manifest.** Python writes it in the same pass, same directory and same lock as the discovery cache. Its invalidation key is `(manifest_version, cache_version, functualize_version, python_version, deps_hash, discovery_hash)`. Flag spellings are generated by the `[cli]` builder, schemas by core `job_input_schema`. It is useful without Rust, because editors can read it.
2. **Exec handoff.** `python -m functualize <argv>`, with argv forwarded byte for byte, cwd preserved, stdio untouched and the exit code passed through. Optionally `--request -` accepts RunRequest JSON via `request_from_envelope`. Rust gets a new `RunSurface` member, whose missing policy row fails loudly.
3. **Operator model (MCH-311).** Read-only for Rust. All writes go through Python's workflow verbs.
4. **Serve protocol.** JSON-RPC over stdio or a unix socket. Read-only methods (`manifest/get`, `manifest/watch`, `plan/preview`); anything that executes spawns Python. Behind an ADR.

Version-skew policy: minor versions add fields only. On an unknown major version, Rust passes through to Python. The Rust wheel declares `Requires-Dist: functualize>=X.Y,<X+1`.

## 6. Repo, CI, agents (`repo-ci-debug.md`)

- **Layout:** `crates/func-manifest` and `crates/func-cli` in this repository. The manifest crate cannot depend on the CLI crate, which `cargo tree` checks. It ships as the `functualize-rust` wheel (maturin `bindings = "bin"`) installing **`func-rs`**. `func` stays Python, and PyApp is unchanged. Opting in means installing a shim, and `FUNC_FRONTEND=python` is the escape hatch.
- **Versioning:** still 17 places. The Cargo version is derived from `pyproject.toml` and checked in `tests/test_packaging.py`.
- **CI:** five new required checks (`rust-lint`, `rust-test`, `rust-msrv`, `conformance-python`, `conformance-rust`). Lanes are chosen by conditions inside the jobs, never by `paths:` filters, which would deadlock required checks. Conformance is never skipped; a Python-only PR runs only one leg of it. Skew tests install the **released** N-1 artifacts.
- **Quality parity:**
  - One pytest black-box conformance suite runs against both front-ends, with Python as the oracle.
  - Coverage of Rust is measured **from the conformance run only**, so Rust code with no shared case fails the floor.
  - Rust-only behaviour needs a tag and a parity-table row, and a test checks they agree.
  - The CLI reference is generated from the manifest.
  - The sabotage rule and `cargo-mutants` apply to Rust.
- **Agents:**
  - AGENTS.md gets a routing table for which language a change goes in.
  - `spec_gate.py` learns about `crates/`.
  - The test-tiers mapper gets M7 (`crates/**` selects cargo tests plus Rust conformance) and M8 (Cargo files and the manifest schema count as shared infrastructure, so the tip tier runs).
  - Rust gets baked into the agent image.
  - Changes to expected outputs need a matching Python test.

## 7. Debugging and tracing

| Front-end | `breakpoint()`/pdb | debugpy attach | VS Code / nvim-dap / PyCharm |
|---|---|---|---|
| Python `func` | works | works | works (existing `.vscode/launch.json`) |
| Rust, exec handoff | **works unchanged**: same PID, TTY, fds and signals | works: `--debug[=port]` rewrites the exec to `python -m debugpy --listen … [--wait-for-client] -m functualize …` | attach works. Debug configurations name Python, not `func-rs` |
| Rust, warm session | **breaks by design** | only for a session started with `--debug` | n/a |

Rules:
1. On Unix, Rust uses `execv`, never spawn-and-wait.
2. Rust must not read stdin or pipe stderr before the exec.
3. `--debug` implies a fresh, non-warm process, and Rust refuses `--debug` against a session.
4. `FUNC_FRONTEND=python` bypasses Rust entirely.

Tracing gets **better**. Python core learns to read `TRACEPARENT` at boot, following the OTel environment-carrier spec; today tracing is in-process only. Rust adds its stages to the same `--perf-report` document, never a second document on stderr.

Editors: outline, completion and code lenses work from the manifest **file** alone, so they need no Rust. Run and debug go to Python under debugpy. `serve` is a latency optimisation for VS Code, Neovim and herdr, not a dependency. Job-argument completion stays with the existing Python LSP plus a small manifest-reading plugin.

## 8. Recommended order and when not to build Rust

1. **Python start-up fixes:** lazy `__init__`, a minimal entry module, an entry-point cache. Re-measure afterwards.
2. **Manifest contract and `func builtin manifest`** (Python only; editors benefit).
3. **`TRACEPARENT` intake** in core (independent value).
4. **In-process session** (MCH-312). Rust would supervise this unit, not replace it.
5. **Optional Rust front-end, behind an ADR.** Pursue it only if multiple projects or environments, serve and watch, shell hooks or editor integrations are still wanted after steps 1–4, **and** someone can review Rust.

Do not build it if the motivation is start-up latency (step 1 addresses that), if nobody can review Rust, or if the warm session is not wanted. In each of those cases Rust would be a launcher for a program whose cost it does not change.

## 9. Decisions (member, 2026-11-30)

1. **DP-17**: fix Python start-up first, re-measure, then decide on Rust.
2. **DP-18**: the Rust front-end is deferred until after the Python fixes, the manifest and the in-process session.
3. **DP-19**: the project manifest is a Python-only 0.6.0 deliverable, with an ADR.
4. **DP-20**: `TRACEPARENT` intake goes into core now.
5. **DP-21**: the start-up defects are filed under the plugin-readiness parent.

**Correction found while filing:** the "seven entry-point scans per boot" item is already fixed. `_primitives/entry_points.py` memoises one scan per process (#80), so the open item in `contributor/reference/performance.md` is stale. The real cost in `boot.config_entry_points` is what the scan *loads*. `ConfigRegistry._discover_remote_entry_points` calls `ep.load()` on every remote provider, so with `functualize-secrets-aws` installed, boto3 is imported on every boot: 175 ms and 233 modules on a quiet host. Three call sites still bypass the shared scan.

## 10. Does a warm process survive into the Rust design?

The inline TUI already provides warmth without Rust. `launch_inline_tui` boots one `FunctualizeApp` and reuses it for every job run and every TTY handoff, calling `app.refresh()` after a handoff (`src/functualize/_cli/inline_tui.py:30-77`). A warm `app.execute` costs about 26 ms, against about 2 s for a cold `func <job>`.

Warmth is a property of a long-lived Python process; a Rust process cannot hold Python state itself. A Rust front-end keeps the warmth by supervising that Python process (the in-process session, one per project and environment) and sending it requests, as Mercurial's `chg` does.

Rust adds:
- a client that starts in milliseconds instead of paying the ~1 s Python import just to forward a request;
- many sessions at once;
- restarting a session when the manifest key moves.

Rust must handle:
- **The terminal.** Prompts, Live and `tty: TTY` jobs need the user's TTY, so Rust passes its file descriptors to the session as chg does, or attaches as a host.
- **Stale code.** A lazily imported job stays pinned until `refresh()`. `refresh()` never reloads plugins, DI, config or the store; a change to any of those means restarting the session.
- **cwd and env fidelity for each request.** A change to a sensitive environment variable restarts the session, as chg does.
- **One job at a time per session**, until run-scoped routing lands.
- **Debugging**, which always runs in a fresh process.

## 11. Which plugins a run needs cannot be detected, and the follow-ups start as investigations (2026-11-30)

**It cannot be detected soundly, and the design deliberately does not try.**
- Jobs reach other jobs by string name: `rc.invoke("name")`, workflows, MCP and HTTP names. The set of jobs a run touches is unknown until it runs.
- Plugins contribute to every run, not only to the jobs that declare them: DI providers, hooks, event subscribers, collectors, surfaces, domains, adapters, CLI flags, and the runtime store.
- Several guarantees depend on every plugin being registered at boot:
  - **ADR-018 (amended 2026-11-25).** `admit_contracts` admits each provider-backed parameter on every boot, cold and warm alike, so a missing provider is refused before the run on every surface.
  - **ADR-016.** `remote_first()` refuses rather than degrades.
  - **ADR-007.** Format providers load before the config chain is built.
  - **ADR-027 and DP-3.** The runtime store is selected at boot.
  - **The DI freeze**, and failures that are loud and early.
  - **Complete listings:** help, `builtin info` and MCP `tools/list`.
- Jobs are already lazy where that is safe. ADR-002 imports zero job modules on a warm boot, and by-name invocation materialises the job on first use.

**What remains is a narrower hypothesis.** Some plugins may do expensive imports at registration that registration does not need; the suspected example is `boto3` in `functualize-secrets-aws`. The project's own plugin import budget (`performance.md`, under 50 ms) already asks for those imports to be deferred. Even this would move some failures, such as a missing SDK, from boot to first use, so it is not assumed safe.

**Investigation first.** MCH-321 to MCH-324 are retitled as investigations. Each one must:
1. prove or disprove the ask, with reproducible numbers on a reference host and in a CI-like environment;
2. establish why the current design is the way it is, listing invariants, ADRs and the tests that pin each;
3. land characterization tests that pass on unchanged `master`. They cover entry point × plugin set (none / core / all / broken / missing SDK) × cold, warm and static boot × direct, by-name, parallel and resumed runs × where each failure surfaces.

They report options mapped to those invariants, and "no change" is an acceptable outcome. A code change is a separate follow-up that needs member approval.

One coverage gap is already suspected. `tests/perf/test_startup_budget.py` gates `config_entry_points` at 50 ms on every PR, yet the research measured 385 ms with every first-party plugin installed. The budget test probably boots without the credentials plugins, so it would not see the cost. MCH-322 checks this first.


