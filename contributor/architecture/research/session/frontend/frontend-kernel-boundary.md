# Front-end / kernel boundary — a Rust `func` beside the Python one

**Baseline:** `raicing-ai/functualize` `origin/master` @ `d58500f76ba65ba169451e3cb4af3820e271e266` (#145), fetched 2026-11-30. Sources: ch08 SD/30376045 (DP-9…DP-16), ch09 SD/30441626, durable-run-layer SD/1245336 (N10), module-state SD/23822340, adapter×store SD/30375988; MCH-311, MCH-312. `[C]` cited, `[I]` INFERRED.

## 0. Grounding — what does not exist

**There is no Rust front-end in the repository.** `git grep -i "rust\|cargo"` over `src/ docs/ .spec/ contributor/` finds no Rust component — only the `rust:1-slim-bookworm` build container for the **PyApp** standalone binary (ADR-015: "pre-baked, not bootstrapping" `[C]`) and ADR-028's rejection of a "separate BUSL-licensed Rust server". The Rust tool is greenfield; nothing constrains it but the contracts below.

Four seams a boundary can rest on, all already shipped:

| Seam | Guarantee |
|---|---|
| `RunRequest` + `request_from_envelope(payload, job_name, surface)`, stdlib-only, public (`_types/run_request.py:291`) | one wire shape: `{"arguments":{…},"group_option_values":{…},"scope_id":…,"force":…}`, nested so a job parameter named `scope_id` cannot choose the run `[C]` |
| `SURFACE_POLICY` is **total** over `RunSurface`, subscripted; an unclassified door raises `KeyError` at its first run `[C]` | adding a front-end is a loud decision, not drift |
| Cache header `version:28`, `functualize_version`, `python_version`, `deps_hash`, `discovery_hash`, `generated_at` (`_discovery/cached_provider.py:446-453`) | a complete invalidation key already exists (v16 `discovery_hash`, ADR-010) `[C]` |
| `builtin shell-init` emits a **static** script; "boot once … zero Python in the TAB path" (`_cli/completions/data.py:1-12`) `[C]` | "Python generates, a fast consumer reads" is already shipped once |

## 1. The layers today

| Layer | Starts / ends | Public? |
|---|---|---|
| **Front-end** — argv, tokenising, mode detection, routing, listing/unknown-command, click tree, help, completion, `--emit-format` | process start → `RunRequest` build. `_cli/main.py::main:1947` (broken-pipe guard) → `_run_cli`; tokenizer `_cli/dispatch.py:62-626`; `detect_mode` → `SINGLE_FILE│BUILTIN│JOB│GROUP│BARE│UNKNOWN` `[C]` | internal (`_cli/`), except `early_setting_flags`, `CliAdapter`, `TuiAdapter` |
| **Pre-boot** — `func`-only: `--version` fast path (distribution metadata, no functualize import), `_extract_global_options`, `auto_discover(cwd)`, cache-first routing names, `_extract_aliases`, `detect_mode`, `_handle_*`/`_dispatch_group` | inside the front-end, before `FunctualizeApp` exists; routing read budgeted at **~3 ms** (`adr/010-discovery-cache-filter-awareness.md:147`) `[C]` | internal |
| **Boot** — `FunctualizeApp(...)`; `boot_static` (no discovery, plugins or ResolutionChain) vs `boot_standard` (`app/core.py:184`, `_app/impl.py::is_fully_explicit`); 12 phases, 500 ms budget, ~119 ms median (`reference/performance.md`) `[C]` | construction → `APP_READY` | **public** |
| **Discovery** — `_discovery/`, providers, transforms, `CachedDirectoryScanProvider`, `_primitives/cache_format.py`; `.functualize/cache.json` or `$XDG_CACHE_HOME/functualize/<project_id>/cache.json` `[C]` | inside boot (standard only) | internal |
| **Engine** — `app.execute(request)` → `prepare_run_request` → `engine.run(request)`; resolution by name inside; 20-step `_execute_lifecycle` (`app/core.py:608-653`) `[C]` | request → `JobResult` | **public** |
| **Delivery adapters** — six terminators: `deliver_job_result`, TUI job-execution, MCP, HTTP, Lambda, `Invoke`; one `RunStatus→ExitCode` table (`_types/exit_codes.py:50-68`) `[C]` | `JobResult` → exit / wire | `AdapterPlugin` protocol public; HTTP/Lambda are plugins |
| **Operator model** (MCH-311) | **does not exist**; proposed ch08 §5 `[C]` | planned public |

The boundary is `FunctualizeApp(...)`; above it is `func`'s own, below it shared (`surface-boundary.md` §1) `[C]`. A Rust front-end sits entirely above that line, exactly where `_cli` sits.

## 2. Boundary contracts — recommendation first

**Take (a)+(b) now as one pair; (c) as MCH-311 lands; (d) only behind an ADR.** The coherent rule: **Python resolves and executes; Rust renders and forwards.** Anything Rust cannot answer from a document Python wrote, it reaches by `exec`ing Python — never by re-deriving.

### (a) A versioned project manifest — proposed

One file, written by Python, read by anyone.

```
header: manifest_version, cache_version(28), functualize_version, python_version,
        deps_hash, discovery_hash, project_id, generated_at
jobs[]: name, group, source_file, summary, help, params[{flag, arity, type, choices,
        required, default, help, secret, is_stdin}], contract(JSON Schema), surfaces,
        requires_tty/optional_tty/uses_live, is_workflow
groups[]: path, group_options{flag,type,choices,default}
builtins[]: from BUILTIN_COMMANDS (name, description, subcommands, needs_terminal)
aliases, effective discovery filters, exit_codes(0-5)
```

**Invalidation key** = `(manifest_version, cache_version, functualize_version, python_version, deps_hash, discovery_hash)`. A mismatch means **do not render: exec Python** — the v16/v17 lesson, where a fingerprint missing one input left a valid-looking cache wrong and only the version check reached it `[C]`. Document class is **derived**: unreadable → regenerate, never refuse (`.spec/ARCHITECTURE.md`) `[C]`. Same directory and lock as the cache, written atomically in the same provider pass.

| Part | Home | Why |
|---|---|---|
| JSON Schema / parameter contracts | **core** — `_primitives/job_schema.py::job_input_schema` (ADR-010: one renderer) `[C]` | answerable without click |
| Flag spellings, `--no-` pairs, choices, help | **`[cli]`** — `build_click_params_from_fields` `[C]` | a flag string is a click decision; a second copy is the "sixth leak" `completions/data.py` names `[C]` |
| Writer: `func builtin manifest` | `_cli` | may import both halves |
| Render/manage shell hooks | **Rust** | no discovery, config or DI |

### (b) Execution handoff — 90% exists

`python -m functualize` already works (`src/functualize/__main__.py` → `_cli.main:main`) `[C]`. Add `--request -` (JSON → **`request_from_envelope`** → execute; the function is public and stdlib-only) and one `RunSurface` member (`func.rust`) with its `SURFACE_POLICY` row — omission raises `KeyError`, which is the failure we want `[C]`.

**Contract:** stdout is job output **only**; stderr is diagnostics (and `--perf-report json`, hence the TTY-gated first-run hint `[C]`); exit code is `ExitCode` verbatim 0/1/2/3/4/5 `[C]`; `--emit-format ndjson` covers one run `[C]` and seeds (c). Delegation forwards `argv` **byte-for-byte** so aliases, `--exclude` and `[discovery]` resolve once, in Python (`surface-boundary.md` §3a: those rows differ by door *by design*) `[C]`.

### (c) Operator model JSON/NDJSON — MCH-311

Read models: jobs+schemas, settings with sources, run history, scopes/gates, **pending prompts**; commands run/answer/cancel; versioned; no UI imports `[C]`. Rust consumes it **read-only**; answers go through Python's `workflow answer|resume|cancel`, which are the writers.

### (d) Serve protocol — JSON-RPC over stdio/unix socket

Deferred. If it executes, it wraps `python -m functualize --request -`, so no execution path exists in Rust. Gate: ADR + an N10 test.

**Skew policy (all four):** additive-minor within a major; unknown major → **refuse and fall back** to Python; Rust declares a supported `(manifest_major, functualize_version)` range; mismatch is a fallback, not a warning; nothing is rendered "best effort".

## 3. Who owns what — Python `func` vs Rust `func`

**Member direction (2026-11-30):** the Python `func` deliberately does **not** manage multiple sessions or environments and exposes no session-management or invoke endpoint. That is the Rust tool's job.

| Persona | Scenario | Tool |
|---|---|---|
| P1 solo dev, one repo/venv | jobs, help, prompts, TUI | Python |
| P2 agent / CI, one project | `info all --json`, ndjson, exit codes | Python |
| P3 library author / internal tool | `FunctualizeApp` + `CliAdapter`, own `main.py` | Python only — **no Rust on any path** `[C]` |
| P4 polyrepo dev, 6 projects × 3 envs | one surface, jump projects/interpreters, warm sessions, shell hook | Rust |
| P5 editor / LSP / herdr | enumerate, run, observe across projects | Rust + operator model |

| Concern | Owner | Rule |
|---|---|---|
| Which project / interpreter / store | **Python** (ADR-043 identity; `substrate_for_project`; store selection at boot) `[C]` | Rust may hold a registry of roots the user added; identity comes from `project_id` in the manifest or by asking Python — never by its own `.functualize/` walk |
| Discovery, filters, aliases, config ladder, DI, guards, freshness | **Python** | never Rust |
| Flag spellings, help, choices | Python generates (`[cli]`), Rust renders | one generator |
| Execution, state writes, leases, outbox, gate answers, prompts | **Python** | Rust never writes `.functualize/**` |
| Multi-project/-env registry, session supervision, warm pools | **Rust** | Python has none and must not grow one |
| Serve endpoint, shell hook install, LSP API | **Rust** | optional, versioned, exec-only |
| Completion materialisation | **Rust** (consumes Python data) | direnv model, already shipped `[C]` |

**What Python must still guarantee alone:** one project, full feature set — every builtin in §4, all three hosts, prompts, workflow resume, exit codes, `info schema` parity — installable as `functualize[cli]` with **zero** Rust present. Testable: the existing suite plus a "no Rust binary on PATH" CI leg.

## 4. Every `func builtin`, classified

From `BUILTIN_COMMANDS` (`_cli/builtins/__init__.py:101-292`) `[C]`: `cache`, `data`, `config`, `domains`, `skills`, `scaffold`, `workflow`, `run`, `parallel`, `history`, `env`, `shell-init`, `why`, `version`, `plugin`, `self`, `vault`, `info`.

| Builtin | Class | Note |
|---|---|---|
| `info`, `info jobs`, `info schema`, `info all` | manifest, read-only | already the same document as MCP `tools/list` (ADR-010) `[C]` |
| `version`, `--version` | manifest, read-only | must print the **backend** version, not the Rust binary's `[C]` |
| `cache show` | manifest, read-only | from the same header |
| `cache clear\|rebuild\|check` | delegate | deletes/validates a fingerprint file at a mode-dependent path (`resolve_cache_path`, ADR-043) `[C]` |
| `data show\|clear` | delegate | five stores, two discard rules; `--scopes/--runs` destructive |
| `config show\|path\|edit` | delegate | ladder + `$EDITOR` owning the terminal `[C]` |
| `domains list`, `plugin list\|available` | manifest, read-only | boot/entry-point metadata |
| `skills path\|list\|materialize` | manifest, read-only | versioned with the wheel |
| `skills install` | delegate | shells to `npx skills add`, owns the terminal `[C]` |
| `scaffold init\|add` (`list` may be manifest) | delegate | writes project files |
| `workflow list\|show\|watch` | operator, read-only | `watch` follows the walk log **by seq**, write-through (`_events/walk_log.py`) `[C]` |
| `workflow answer\|resume\|gate-tool\|cancel\|purge\|reclaim` | **delegate, always** | mutating, generation-fenced, lease-holding |
| `run list\|show`, `history` | operator, read-only | views over run log / shell history `[C]` |
| `parallel` | delegate | in-process concurrency + failure-set rule |
| `env`, `why` | **delegate** | ladder; freshness + guards + config |
| `shell-init` | **split** | Python generates data, Rust materialises `[C]` |
| `plugin install\|uninstall`, `self *` | **delegate, always** | package managers, `$PATH`, install registry, terminal `[C]` |
| `vault *` | delegate | key providers, OS keyring, sealing, share redemption |
| — | **Rust-only** | multi-session/-env registry, warm pool, serve endpoint, shell-hook install, LSP/herdr API, cross-project "run in X" |

**Tempting reimplementations.** *Completion*: flag spellings come from the click builder and group inheritance from the trie; `tests/group_options/test_surface_parity.py` exists because five surfaces already disagreed about what a field *is* `[C]` — Rust would be the sixth. *`cache clear`*: the path differs by project vs standalone and is keyed by `project_id`; the wrong delete is silent and reappears as the X4 defect (a job gone for good) `[C]`. *`why`*: freshness + guards + config. *`--version`*: a Rust binary printing its own makes the answer depend on the front-end. *Aliases*: pre-boot, from merged config; ADR-020 already calls the pre-boot layer "a permanent second CLI" `[C]` — a third table is a third precedence order.

**Why delegation is cheap:** one `exec` of `python -m functualize <argv>` — argv forwarded byte-for-byte, cwd preserved and never `chdir` (ch09 §10 `[C]`), stdio untouched, exit code verbatim, no env rewriting. Each delegated builtin then costs one ~119 ms boot, the price Python pays today.

## 5. Every existing entry keeps working

| Entry | Change |
|---|---|
| Python `func` | none; gains `builtin manifest` and optional `--request` |
| User CLI on `CliAdapter` | none; **must never need Rust** (`app/adapters/cli.py:963,969`) `[C]` |
| `python myfile.py` / `python -m functualize` | none; `__main__.py` exists `[C]` |
| Library `FunctualizeApp(...).execute(request)` | none; still the single surface-facing entry `[C]` |
| TUI inline / full-screen | none; session stays in-process (DP-12) `[C]` |
| MCP / HTTP / Lambda | none; own envelope call and delivery mapping |

The only additive core change is the `RunSurface` member + policy row, and forgetting it fails loudly `[C]`.

## 6. Matrix and conformance

New dimension **front-end** ∈ {python `func`, rust `func`, user CLI, direct python, library} × **invocation mode** ∈ {cold, warm cache, served/watch, shell-hook} × existing {door, store, host, concurrency, job kind}.

| # | Front-end | Mode | Existing dims | Asserts |
|---|---|---|---|---|
| F1 | python | cold | file, plain | baseline: exit 0, stdout only |
| F2 | python | warm | sqlite | warm ≡ cold (`info`, help, flags) |
| F3 | rust | cold, no manifest | file | **falls back** by exec; identical exit/stdout |
| F4 | rust | warm + valid manifest | file | identical *semantic* help; delegate unchanged |
| F5 | rust | stale manifest (`deps_hash` moved) | file | refuses, execs Python, no stale words |
| F6 | rust | shell-hook | — | completion words == Python `shell-init` data |
| F7 | rust | served/watch | gate job | answers via CLI verbs; Rust writes nothing |
| F8 | user CLI | warm | sqlite, gate | no Rust on PATH; unchanged |
| F9 | library | in-process | 2 threads | `app.execute` unchanged |

**One black-box suite, parameterised over a front-end binary:** `argv + stdin + cwd + env` → `(stdout, stderr, exit code, disk side effects)`, run against **both**, with a per-case `frontends("python")` opt-out and a reason (the `surfaces(...)` idiom in `tests/conftest.py` `[C]`). Layers: (1) behaviour parity — sabotage the fallback and F3/F5 go red; (2) **byte-golden help/completion for Python, semantic projection for Rust** — byte-identical help across renderers would mean reimplementing click's formatter, which §2 forbids; (3) manifest contract — schema, every fingerprint moves when its input moves, unknown major refuses, unreadable regenerates; (4) skew — old Rust + new Python, new Rust + old Python, old cache + new manifest.

## 7. Alignment: N10, DP-12, runtime stores

**Does a Rust serve/watch/multi-session mode contradict N10?** Not as written, if the boundary holds. N10 bans a server/scheduler/daemon because it "forfeits the < 5 ms `boot_static` and the in-process `Invoke`" `[C]` — both properties of the **Python product's** execution model. A separate optional tool supervising Python processes leaves every Python process booting statically and invoking in-process.

**DP-12** decides "the session is in-process (A) and cross-process clients read and act through durable state and the CLI (D); B and C are deferred behind ADRs" `[C]`. A Rust supervisor is neither B (a per-project process spawned **by functualize**) nor C (a machine-wide daemon **of functualize's**): an out-of-tree client owning no run state. **MCH-312** gives it its unit: **Rust supervises N Python session processes, one per (project, env); each stays in-process for its own hosts.** Host switching, prompt re-presentation, lease renewal and outbox drains never cross a process — exactly what DP-12 bought `[C]`.

`func watch` is not evidence for a daemon: the specified watch is `watchfiles` + debounce **in the invoking process**; STATUS says deferring it "on a daemon" conflated two features `[C]`.

**Invariants Rust must never break:** leases 300 s / 60 s renew and generation fences `[C]`; the outbox's synchronous at-least-once drain with no dispatcher (ADR-034) and explicit in-doubt recovery (ADR-035) `[C]`; store selection resolved **once at boot** (`_app/store_selection.py:74-114`) `[C]`; history caps. All presume **one writer per project**, hence the hard rule: **a Rust process is never a writer** — it starts/stops Python, reads JSON, forwards argv; even a future serve endpoint executes by spawning `python -m functualize --request -`.

**Staging**

| Stage | Content |
|---|---|
| **0.6.0 (Python only)** | manifest contract + `builtin manifest`; `--request` on `python -m functualize`; reserved `RunSurface`; MCH-311 operator model; MCH-312 in-process session. No Rust, no serve |
| **0.6.x/0.7** | optional Rust `func`: invoker, completion, shell hook, cross-project list — exec-and-render only |
| **Later, ADR-gated** | Rust multi-session/-env supervisor; serve protocol; LSP/herdr API |

**ADRs:** (1) *Project manifest contract* — contents, invalidation key, writer, versioning, fallback. (2) *Front-end boundary and optional Rust tool* — delegation-only, never-write-state, never-reimplement list, `RunSurface` addition, exit/stream contract. (3) *Multi-session supervisor and serve protocol* — scopes N10 to the Python product, process-per-(project,env), no-writer rule. (4) *Operator model* — already ADR 2 in ch08 §8 `[C]`.

## 8. Risks and open questions

1. **Two manifest generators** (core schema + `[cli]` flags) is the real duplication risk: one composing command, and a test that the file equals `info all --json` + `info schema`.
2. **Help-format parity:** is "same words, different whitespace" acceptable? Byte-golden across renderers is unaffordable.
3. **`--version` identity:** backend's, Rust's, or both? Recommendation: backend's, plus `--version --json`.
4. **Shell-hook ownership:** Rust editing `~/.zshrc` creates a second config surface; `builtin shell-init --install` in Python keeps one owner `[I]`.
5. **A cold project with no manifest:** exec Python (slow) or trigger generation — latency budget unspecified.
6. **Secrets:** `secret: true` is cached so the TUI can mask `[C]`; the manifest carries the flag, never a value — needs a test.
7. **Two sessions on one project = two writers.** Refuse, naming the owning session `[I]`.
8. **Concurrency inside one session** is serial in 0.6.0 `[C]`; a Rust pool assuming parallel jobs per session is wrong on day one.
