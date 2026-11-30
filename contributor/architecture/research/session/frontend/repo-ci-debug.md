# Optional Rust `func` front-end: repo, CI, agents, debugging

Repo `raicing-ai/functualize` at origin/master `d58500f7`. Assumed boundary: **Python generates a
versioned project manifest; Rust reads it and never reimplements discovery, config resolution, DI,
execution, store writes or prompts. Rust hands execution to Python by `exec`.**

Tags: **[cite]** = file/URL read during this work; **[INFERRED]** = judgement.

---

## 1. Repo layout, packaging, release, version skew

**Recommendation: `crates/` in this repository, two crates, shipped as a separate wheel
`functualize-rust` built with maturin `bindings = "bin"`.** Not a separate repo, not a second PyApp.

```
crates/
  Cargo.toml        # [workspace] members = ["crates/*"]; version.workspace = true
  func-manifest/    # schema types + serde; no CLI knowledge
  func-cli/         # binary `func-rs`: argv -> plan -> exec python / supervise session / serve
tests/conformance/  # the ONE suite that runs against both front-ends (§2.3)
```

Flat `crates/*` is ruff's layout (`members = ["crates/*"]`, "flat crate structure") **[cite:
github.com/astral-sh/ruff Cargo.toml; docs.astral.sh/ruff/contributing]**. Two crates buy one enforceable
rule: the manifest types cannot depend on the CLI — the Rust analogue of the seven `import-linter`
contracts **[cite: pyproject.toml `[tool.importlinter]`]**.

**Same repo, because:** (1) the conformance suite is a *Python pytest* suite that imports the package and
shells out to the Rust binary; split across repos every conformance change is two PRs that cannot be
atomic, and each PR is evaluated alone by the ruleset — so Rust could merge green against a Python that
already changed shape, which is exactly the drift the manifest prevents. (2) The `test-tiers` mapper,
the `.spec/features/<name>/` gate (`.claude/hooks/spec_gate.py`, taught `plugins/*/*` depth **[cite:
CONTRIBUTING.md:514-518]**), gitleaks, the ADR gate and `contract-diff-carries-task-graph` all key off one
root. (3) Separate repos mean separate cadences, so skew becomes unbounded instead of N-1. Cost: a
Python-only contributor sees `crates/` in the tree; §2.2 and §4 mean they never pay for it.

**Relation to PyApp.** PyApp is a *distribution* — it embeds python-build-standalone and bakes
`functualize[all]` so first launch needs no network (`PYAPP_EXEC_SPEC=functualize._cli.main:main`,
`PYAPP_DISTRIBUTION_EMBED=1`) **[cite: release.yml bake/binaries]**. The Rust front-end is a front-end to
a Python that already exists. They differ only in the binary name:

- PyApp keeps `func`; it is the only `func` in its install and `install.sh` depends on it.
- The Rust wheel installs **`func-rs` only, never `func`**. Opt-in is a PATH decision:
  `func-rs shim install` writes `~/.local/bin/func` as a five-line exec shim, and `FUNC_FRONTEND=python`
  makes that shim `exec python -m functualize "$@"`.

Silent shadowing of a console script is the one failure that would make worry (a) true on day one, so
Rust does not own the name in the pip channel.

| Channel | Artifact | Audience | Status |
|---|---|---|---|
| PyPI `functualize` | sdist+wheel, `func` console script | default | unchanged |
| PyPI `functualize-rust` | maturin `bindings="bin"` platform wheel, `func-rs` | has Python, wants newest front-end | **new** |
| GitHub release tarballs | `cargo-dist` | same, no pip | **new, secondary** |
| PyApp standalone | 7 targets, `func` | no Python at all | unchanged |

maturin's `bin` bindings put the executable in the wheel as a script, on `PATH` in the venv `bin/`
**[cite: maturin.rs/bindings]**. Tags follow the existing bake matrix — `x86_64/aarch64` × `gnu/musl`,
macOS arm64/x86_64, `windows-msvc`, seven **[cite: release.yml bake matrix]**. `cargo-dist` is how ruff
ships tarballs **[cite: ruff dist-workspace.toml]**, but stays secondary: a Rust front-end without Python
does nothing. The wheel declares `Requires-Dist: functualize>=X.Y,<X+1`, so the resolver enforces skew at
install time — the cheap half of the skew policy below.

**The bump stays seventeen.** CONTRIBUTING enumerates root `pyproject.toml`, `src/functualize/__init__.py`,
eleven `plugins/*/*/pyproject.toml`, four `skills/*/SKILL.md`, and `tests/test_packaging.py` *derives* the
expected value "so it catches a missed site without being an eighteenth one" **[cite:
CONTRIBUTING.md:413-439]**. `crates/Cargo.toml` keeps `version.workspace = true`; `release.yml` stamps the
workspace version from `pyproject.toml` at build time; `test_packaging.py` gains one assertion that
`cargo metadata --no-deps` agrees with `__version__`. Derived, not enumerated — a Rust `<version>` literal
would be the drift that comment warns about. Release plumbing grows by a `rust-wheel` job (7 targets,
publish with its own trusted publisher) and reuses `verify-ci` verbatim: a Rust wheel must not be
publishable from a commit CI never saw.

### Version-skew policy

Manifest carries `schema` (major.minor), `producer` version, and a `capabilities` list.

| Case | Rust behaviour |
|---|---|
| same major, same/newer minor | full front-end |
| same major, older minor | warn once, degrade to `capabilities` |
| older major, or `schema` unparsable | **passthrough**: `exec python -m functualize <argv>`; `doctor` explains |
| Rust >1 minor behind Python | passthrough + `doctor` names `pip install -U functualize-rust` |

Passthrough is what makes the layer safe to ship early. The schema is additive-only within a major, and
`docs/reference/manifest.schema.json` is a checked-in contract (§2.4).

---

## 2. CI

### 2.1 Five new required contexts (11 → 16)

| Context | What | Why required |
|---|---|---|
| `rust-lint` | `cargo fmt --check`, `clippy -- -D warnings`, `cargo tree` assertion that `func-manifest` has no edge to `func-cli` | the import-linter analogue |
| `rust-test` | `cargo nextest run`, linux/macos/windows, stable | unit + insta tier |
| `rust-msrv` | build on the pinned MSRV | MSRV rot is invisible otherwise |
| `conformance-python` | shared suite, `--frontend=python` | the oracle must be green |
| `conformance-rust` | same suite, `--frontend=rust` | the check that holds Rust to Python |

Not required: coverage (a PR comment, with a floor inside `conformance-rust`), `cargo-mutants` (weekly),
skew tests (§2.4, tip + nightly).

**Gate trap.** `ci.yml` documents that an `if:` on a gated job displaces the implicit `success()`, and
that `spec-only-change` carries none precisely so a *cancelled* run reports `cancelled`, not `skipped`
**[cite: ci.yml:183-205; CONTRIBUTING.md:720-727]**. So each new job carries the same
`if: (!cancelled()) && needs.spec-only-change.outputs.skip != 'true' && …` shape (→ `skipped`, a pass, on
a docs PR), and `spec-only-change` itself is untouched.

### 2.2 Path filters: in-job conditions, never `paths:`

A workflow-level filter means the job never reports a check run and the required context deadlocks the PR
on "Expected — Waiting for status to be reported" **[cite: ci.yml:44-52]**. The classifier gains two
outputs:

| Output | True when the range touches | Effect |
|---|---|---|
| `rust_needed` | `crates/**`, `Cargo.lock`, `tests/conformance/**`, `docs/reference/manifest*`, the manifest module | full Rust matrix |
| `python_needed` | anything outside the existing `no_code` allowlist | full Python lane |

| PR shape | Python lane | Rust lane | Conformance |
|---|---|---|---|
| Python-only | full | skipped | **`conformance-rust`, linux, 3.11 only** |
| Rust-only | `lint`+`test-fast`+`test-full` on 3.11 | full | both, full matrix |
| both | full | full | full |
| docs-only | existing `no_code` | skipped | skipped |

The rule: **conformance is never skipped by either lane; only its breadth shrinks.** A Python change can
break Rust (it emits the manifest) and a Rust change can break Python (tempted to "fix" a shared
fixture). Trimming a Rust-only PR's Python lane to 3.11 is safe — the producer is pure Python and
version-independent. Trimming `conformance-rust` is not.

### 2.3 One black-box conformance suite

`tests/conformance/` — one pytest driver, TOML cases, parametrized on a `frontend` fixture: `python` →
`[sys.executable, "-m", "functualize"]`, `rust` → `[FUNC_RS_BIN]`. A case declares `argv`, `stdin`, `cwd`
(fixture project), `env`, and expects stdout/stderr/exit plus filesystem and store side effects (record
count, artifact exists, file mode). Matching is snapshot-with-normalization (paths, durations, PIDs), not
byte-exact — byte-exact across two languages invites the wrong fix.

Why pytest and not `trycmd`/`snapbox` **[cite: github.com/assert-rs/snapbox]**: the oracle must be the
Python implementation, and the Python leg needs `tests/_support` and the plugin trees. A Rust harness
would be a second oracle — the drift this design exists to prevent. `trycmd` is still used, for
`func-rs --help` goldens no Python invocation can produce.

Two details decide whether the suite is honest: run with `start_new_session=False` and assert on the
**process group** in signal cases, so a front-end that steals SIGINT fails (this is what makes §5.1
enforceable); and every case also runs once under a PTY via the `observe-tui` probe **[cite: AGENTS.md]**,
marked `pty`, because the TUI and `breakpoint()` paths only exist there.
`test_case_index.py` asserts every case file is listed in `CASES.md` and vice versa, so a deleted case
cannot silently drop a parity row.

### 2.4 Manifest-contract and skew tests

| Test | Location | Tier |
|---|---|---|
| emitted manifest validates against the checked-in JSON Schema | `tests/test_manifest_schema.py` | fast |
| schema regenerates clean (`--check`) | same | fast |
| manifests pinned from N-1 and N-2 parse in serde | `crates/func-manifest/tests/pinned/` | fast |
| Rust's plan for a manifest equals Python's dry-run plan | conformance `plan/*` | fast |
| old Rust wheel × current Python; current Rust × 3.11 | `tests/conformance/test_skew.py` | tip + nightly |
| major-skew really passthroughs (`argv`/exit/`--help` identity) | same | tip |

Skew tests install **released** artifacts (`uv pip install functualize-rust==N-1` into a scratch venv), so
they fail the moment a manifest change stops being additive.

### 2.5 Rust tooling

`cargo nextest` + `insta` — the uv precedent ("Rust integration tests first, driven by cargo-nextest and
insta snapshots") **[cite: uv contributing/testing]**. `cargo-llvm-cov` for lcov beside Python's
**[cite: docs.rs/crate/cargo-llvm-cov]**; `conformance-rust` enforces a line floor on
`func-cli/src/plan/**` **measured from the conformance run only** — the mechanical form of §3.1.
`cargo-mutants` weekly on `plan/` **[cite: mutants.rs]**.

### 2.6 Which existing checks extend

| Check | Extends? |
|---|---|
| `gitleaks` | free — path-agnostic; `Cargo.lock` already covered; `.gitleaks.toml` unchanged |
| `lint-title`, `message-hygiene` | free — and now load-bearing: a Rust PR body must not name trackers |
| `spec-`/`research-artifacts-cleared` | free |
| `contract-diff-carries-task-graph` | **one line**: add `docs/reference/manifest.schema.json` and `crates/*/Cargo.toml` metadata to its surface list |
| `lint-imports`, `typecheck` | N/A by construction; replaced by `cargo tree` + `clippy` in `rust-lint` |
| `doc-verify` / `docs-build` | already `--strict`; gains the generated reference (§3.3) |
| `test-tiers` mapper | **new rule required** (§4.3) — otherwise `crates/**` selects nothing and an agent runs no tests at all |

---

## 3. Quality parity: Rust cannot lag tests or docs

Seven rules, each with a mechanism. A rule without a mechanism is a wish.

**Q1 — No Rust behaviour without a conformance case that also passes on Python `func`.** Enforced by
coverage-of-conformance (§2.5): Rust code reached only by `cargo test` is uncovered in the conformance-only
run and the floor fails. This does the heavy lifting; the rest is bookkeeping.

**Q2 — Divergence needs a tag and a row.** A case may be `rust-only:`/`python-only:` only if it also
appears in `contributor/architecture/frontend-parity.md` with a one-line justification; a test parses both
and fails on disagreement. Legitimate `rust-only:`: session lifecycle, `serve`, `--perf-report` frontend
stages. Not legitimate: anything under discovery, config, execution, store, prompts.

**Q3 — The CLI reference is generated.** `func-rs docs --format=md` renders `docs/reference/frontend.md`
from the manifest; `doc-verify` fails on a diff, as it already does for other generated artifacts
**[cite: ci.yml `doc-verify`]**. Python `--help` stays authored but gains a cross-check: every job and flag
in the generated reference must appear in `func --help`, so the two documents cannot describe different
programs.

**Q4 — One parity table,** rows = capabilities, columns = {python `func`, rust exec, rust warm, rust
`serve`}, edited by the PR that adds the feature. `test_case_index.py` keeps the conformance side honest;
the table keeps the prose side honest.

**Q5 — Sabotage rule for Rust.** The repo already refuses tests that cannot fail (wiring-discipline
sabotage rule) **[cite: AGENTS.md]**. `crates/func-cli/tests/sabotage.rs` empties `capabilities` and
asserts passthrough; removes `--perf-report-out` and asserts a named nonzero exit. `cargo-mutants` is the
automated cousin.

**Q6 — MSRV is recorded.** `rust-toolchain.toml` pins it, `rust-msrv` tests it, raising it is `build!:` in
a conventional commit — never silent inside a feature PR.

**Q7 — Docs per front-end, same nav.** `docs/cli/install.md` becomes a matrix (pip / pip+rust / PyApp /
source); `docs/cli/frontend-rust.md` covers the shim, `FUNC_FRONTEND`, skew and the §5 escapes.
`mkdocs build --strict` already refuses an unknown nav target.

## 4. Agentic AI flow

**AGENTS.md** gains one section, "Two front-ends, one behaviour", carrying the boundary sentence verbatim
plus a routing table an agent can follow without judgment:

| The change is about… | Edit | Prove it with |
|---|---|---|
| discovery, config, DI, execution, store, prompts | Python only | existing tests |
| argv presentation, help layout, completion wiring, session/serve | Rust only | `rust-only:` case + parity row |
| a behaviour both expose | conformance case **first**, then Python, then Rust | both conformance contexts |
| the manifest's shape | `func-manifest` + Python emitter + schema regen | schema + pinned-manifest + skew |

`CLAUDE.md` stays a pointer to `AGENTS.md` (it is one today), so the content exists once.

**Spec workflow.** `.claude/rules/spec-workflow.md` and the spec-driven agent need: `crates/**` added to
touchable paths; `.spec/features/<name>/frontend.md` required when a feature changes the manifest; and
`.claude/hooks/spec_gate.py` taught `crates/` the way it was taught `plugins/*/*` **[cite:
CONTRIBUTING.md:514-518]**. Without the last, the gate rejects every Rust PR — which an agent reads as
"try again differently" and burns the 600 s tool-call cap on.

**test-tiers mapper**, inserted before M6 so it wins:

```
M7  crates/**                                  cargo test -p <crate> + conformance --frontend=rust
M8  Cargo.toml|Cargo.lock|docs/reference/manifest*   -> exit 3 (shared infra, tip tier)
```

M8 matters: the mapper's docstring says selection is unsound when shared infrastructure moves, and already
puts `pyproject.toml`/`uv.lock` in that set (M4) **[cite: tests-for-diff]**. The manifest schema is the
interface both languages read; nothing it touches is locally testable.

**Toolchains.** `mise.toml` pins `python = "3.11"`, `uv = "latest"` **[cite: mise.toml]**; add
`rust = "1.8x"`, `cargo:cargo-nextest`, `cargo:cargo-insta`. **[INFERRED]** Bake Rust into the agent image
rather than a lazy mise toolchain: a rustup + nextest download is a few hundred MB on a cold sandbox, paid
per session.

| Risk | Mitigation |
|---|---|
| agent misreads Python and "matches" Rust to the misreading | conformance case first; the repo's TDD skill enforces RED before GREEN |
| agent greens a red case by editing expected output | expected files are contracts: changing one requires touching a Python test in the same PR; CODEOWNERS on `cases/**` |
| two-language PR blows the 600 s cap | spec template lists both commands; run `--frontend` legs separately |
| agent widens the manifest to smuggle discovery back in | schema change is M8 → tip tier; the ADR names the schema as the only coupling |
| bus factor of one Rust reviewer | CODEOWNERS on `crates/**`; if that is one name, §7.3 says do not build |

---

## 5. Debuggability

### 5.1 The rule that decides everything: `exec`, not spawn-and-wait

On Unix the handoff is `execv(venv/bin/python, ["python","-m","functualize", *argv])`. Same PID, fds,
controlling terminal, process group, exit code. Python is not a child of the front-end; it *is* the
front-end with a new image. Nothing sits between `Ctrl-C` and the Python handler, so `breakpoint()`, pdb,
TTY games and job control behave exactly as today.

The alternative is visible in uv, which does not cede control: "uv is responsible for forwarding some
signals", and it forwards SIGINT only when sent twice or when the child's process group differs **[cite:
docs.astral.sh/uv/concepts/projects/run/#signal-handling]**. That is a careful implementation of a problem
`exec` does not have. Adopt the problem-free version; §2.3's process-group assertion keeps it that way.

Windows has no `execv`: `Command` with inherited std handles and no job object. Ctrl-C semantics differ and
Python handles them, matching uv's Windows note that it ignores Ctrl-C and defers to the child **[cite:
same page]**. Signal cases run on all three OSes and skip POSIX-only assertions explicitly.

### 5.2 `breakpoint()` and `PYTHONBREAKPOINT`

`breakpoint()` calls `sys.breakpointhook`, which reads `PYTHONBREAKPOINT` **[cite:
docs.python.org/3/library/sys.html#sys.breakpointhook]** — unchanged under exec, because stdin/stdout are
the terminal. Two things Rust must not do, each with a `pty` conformance case: read stdin before exec (a
confirmation prompt would eat the first pdb keystroke) and pipe stderr (pdb's prompt and the TUI both need
a TTY).

### 5.3 The matrix

| | `breakpoint()`/pdb | debugpy attach | VS Code launch | nvim-dap | PyCharm |
|---|---|---|---|---|---|
| **python `func`** | works | works | works — existing `.vscode/launch.json` `module: functualize`, `console: integratedTerminal` **[cite: .vscode/launch.json]** | works (reads `.vscode/launch.json`) | works (interpreter launch) |
| **rust, exec** | **works unchanged** — exec keeps TTY, fds, signals | **works**, because the exec'd Python opens the port: `--debug=5678` rewrites the line to `python -m debugpy --listen 127.0.0.1:5678 [--wait-for-client] -m functualize …`; client uses `request: attach`/"connect" **[cite: debugpy CLI reference]** | **no launch** — VS Code cannot launch Rust and then debug the image it exec'd; **fix**: debug configs name Python, the extension's "run via rust" is a plain terminal run | works via attach: `dap-python`'s debugpy adapter must be `type = server`, since debugpy *hosts* DAP **[cite: nvim-dap discussion #846]** | attach only (Python Debug Server); launching `func-rs` unsupported, documented |
| **rust, warm session** | **breaks by design** — a pdb prompt blocks the shared, serialized supervisor and its fds are not the user's TTY | only if the session was *started* with debugpy (`session start --debug`); attach to the session PID, never an invocation | n/a (rule below) | same | same |

Rules:

1. **`--debug` implies `--no-warm`.** Rust refuses `--debug` with a session target and exits nonzero with
   a named error — no silent degradation. A fresh process per debug run is a cost you already pay for a
   breakpoint.
2. **`--debug[=port]`, `FUNC_DEBUGPY=5678`, `FUNC_DEBUGPY_WAIT=1`** are implemented purely as an exec
   rewrite. Rust never imports debugpy, never proxies DAP. `--wait-for-client` is what makes "attach, set
   the breakpoint, then run" work from line one **[cite: debugpy `--wait-for-client`]**.
3. **Debug configs name Python; run configs may name either.** That is the whole VS Code answer, and one
   `.vscode/launch.json` serves both VS Code and nvim-dap-python, which reads per-project
   `.vscode/launch.json` **[cite: nvim-dap-python README]** — one file, no per-editor drift. New entries:
   `Attach: func job (rust front-end)` and `Run: func job (rust front-end)` (terminal, no debugger).
4. **`FUNC_FRONTEND=python`** in the shim execs the Python CLI, so `func --debug` there is literally
   today's program. That is the escape hatch that bounds worry (b).

### 5.4 Tracing across the boundary

`_events/tracing.py` is **in-process only**: `PropagationContext` in a `contextvars.ContextVar`, ids from
`start_trace()`, and a grep of `src/` finds no `TRACEPARENT`, `traceparent` or `FUNCTUALIZE_TRACE`
handling **[cite: src/functualize/_events/tracing.py; `git grep` origin/master]**. The boundary forces a
Python change worth making regardless:

- Rust starts or adopts a trace and sets **`TRACEPARENT`** (`00-<32hex>-<16hex>-<flags>`) in the child
  env. OTel now specifies environment variables as context carriers with uppercase normalization, so the
  key is `TRACEPARENT` on POSIX and case-insensitive on Windows **[cite:
  opentelemetry.io/docs/specs/otel/context/env-carriers/]**, and its guidance — copy env, inject, spawn —
  is exactly the exec case.
- Python gains `start_trace(parent_span_id=…, trace_id=…)` seeded from `TRACEPARENT` at boot. That makes
  `func job` from CI or a shell pipeline join the caller's trace *with no Rust present*, which is why it
  belongs in the Python core, not the front-end adapter.
- One `--perf-report` document: Rust writes `manifest.load`, `plan`, `exec`, `supervise` to
  `--perf-report-out` (or fd 3), Python merges them as `"frontend": {"stages": [...]}`. Never a second
  document on stderr — `main.py` already warns "stderr is not a free channel" because
  `--perf-report json` owns it **[cite: src/functualize/_cli/main.py:1967]**.
- Log routing: one `FUNC_LOG_TARGET=file:<path>` makes both append JSONL with a `frontend` field; Rust's
  own logs are `-v`-gated so they cannot pollute a job's stderr.

## 6. Editor tooling

The manifest is the only IPC. `func-rs serve --stdio` speaks JSON-RPC with three read-only methods:
`manifest/get`, `manifest/watch`, `plan/preview`. No method executes anything.

| Surface | Reads | Talks to | Why |
|---|---|---|---|
| VS Code / Cursor | `serve`, else the cached manifest file | Rust for outline/completion; **Python for run/debug** | execution and debugging are Python contracts (§5.3) |
| Neovim plugin | cached manifest file; `serve` only for watch | Rust (read), Python (run/debug) | no editor should need a daemon for an outline |
| LSP | nothing new | existing Python LSP (basedpyright/pyright) + a small plugin reading the manifest | job-arg completion is a Python-type question; a Rust LSP would be a weaker second oracle |
| herdr terminal mod | `serve` | Rust | session/attach is Rust's job |
| shell completion | static | `func builtin shell-init` | already static; do not regress it into a round-trip |

The property that keeps Rust optional: **outline, completion and code lenses work from the manifest file
alone** — a no-Rust user gets them from `func manifest --write`. `serve` is a latency optimisation, not a
dependency.

## 7. Risks, costs, when not to build

### 7.1 What the measurements say

| Measurement (loaded host, ratios) | Value |
|---|---|
| `python -c pass` | ~45 ms |
| `import functualize._cli.main` | ≥ ~600 ms |
| `func --version` (console script imports the package; `__init__.py` eagerly imports `app.core` before the version fast path) | ~530 ms |
| warm `func job` boot | 635 ms, of which `boot.config_entry_points` 385 ms |
| job execution itself | 1.7 ms |
| in-process warm `app.execute` | ~26 ms |
| completion | already static (`builtin shell-init`) |

**The job is 1.7 ms inside a 635 ms boot.** Rust removes Python only for help/listing/version; it removes
nothing from a job run unless a warm Python session is alive, and then the win is 635 → ~26 ms — a Python
property. The 600 ms import and 385 ms entry-point scan are paid by every front-end, including the Rust one
(it execs into them). The cheapest large win in this table is **lazy imports in `functualize/__init__.py`
plus entry-point caching**, which needs no Rust, no manifest, no new CI lane.

So the order of work is: (1) lazy `__init__` + entry-point cache; (2) manifest emission (useful alone, for
editors and `func manifest`); (3) warm session supervisor (still mostly Python; the only thing that touches
job latency); (4) the Rust front-end last, where the remaining win is help/version/listing and the
ergonomics — multi-project sessions, watch/serve, hooks — that motivated the idea. If the goal is
`func --version` in single-digit milliseconds, Rust is the most expensive possible way to buy it.

### 7.2 Costs

| Cost | Size |
|---|---|
| Platform matrix | 7 wheel targets on top of the existing 7 PyApp targets; musllinux needs a container, the same trick as `bake.sh` **[cite: release.yml]** |
| CI wall time | worst case roughly doubles the full lane; contained for Python-only PRs by §2.2 |
| MSRV | one pinned toolchain, one job, a `build!:` convention |
| Review | two-language review on `crates/**`; if that is one person, the bus factor *is* the cost |
| Docs | one generated reference (cheap) + one hand-written page (not cheap, and rots unless §3.3 holds) |
| Governance | new layer + new public surface ⇒ **ADR mandatory** (`contributor/adr/000-template.md`) **[cite: AGENTS.md]**; the manifest contract is its core decision and the JSON Schema is its enforcement |

### 7.3 When not to build it

- **If the driver is startup latency** — §7.1. Fix the import graph, re-measure, and the Rust case may
  have evaporated.
- **If there is no second editor and no concurrent project/env need** — manifest + `func manifest` + a
  200-line plugin delivers most of the perceived value at ~5% of the cost.
- **If shell hooks (direnv/mise-like) are the actual want** — that is `func shell-init` plus a Python shim
  over a `func.toml` walk: days, no second toolchain, no manifest.
- **If nobody can review Rust** — §3's bar is only credible with a reviewer who can refuse a `clippy`
  allow and a hand-rolled manifest parser.
- **If the warm session is not wanted** — then the Rust front-end is a launcher for a program whose cost
  it does not change, and the honest scope is "fast `--help`/`--version`/completion", largely already
  delivered by the Python work.

### 7.4 The two worries, answered

**(a) "Rust ends up less tested and less documented."** Not if the only accepted evidence of a Rust
behaviour is a shared-suite case that also runs on Python `func` (§3.1), the reference is generated from
the manifest the CLI reads (§3.3), and a test checks the parity table (§3.2). The failure mode this design
accepts is *slower Rust features*, not under-tested ones — the right trade for an optional layer.

**(b) "Tracing and debugging get worse."** Debugging does not, given two rules: exec handoff (§5.1) and no
debugging inside a warm session (§5.3). Tracing gets **better**, because the boundary forces `TRACEPARENT`
propagation into Python — something the current in-process-only tracing cannot do at all, with or without
Rust.

---
*Sources: repo at origin/master `d58500f7` (ci.yml, release.yml, pyproject.toml, .pre-commit-config.yaml,
mkdocs.yml, CONTRIBUTING.md, mise.toml, .vscode/launch.json, tests-for-diff, tracing.py, main.py);
maturin.rs/bindings; docs.astral.sh/uv/concepts/projects/run/; github.com/microsoft/debugpy/wiki/
Command-Line-Reference; github.com/mfussenegger/nvim-dap-python; nvim-dap discussion #846;
opentelemetry.io/docs/specs/otel/context/env-carriers/; github.com/astral-sh/ruff (Cargo.toml,
dist-workspace.toml, contributing); uv contributing/testing; mutants.rs; docs.rs/crate/cargo-llvm-cov;
github.com/assert-rs/snapbox; docs.python.org/3/library/sys.html#sys.breakpointhook.*
