# AGENTS.md

Project context for AI coding agents. This file contains architecture, commands, and constraints — NOT workflow instructions.

## Commands

```bash
# Install dependencies
uv sync

# Lint & format (always run first)
uv run ruff check --fix src/ tests/ plugins/ examples/
uv run ruff format src/ tests/ plugins/ examples/

# Type check
uv run mypy src/

# Architecture enforcement
uv run lint-imports

# Step tier — only the test files that import what you changed (cost: .agents/skills/test-tiers/SKILL.md)
uv run pytest -n auto -q --no-header $(.agents/skills/test-tiers/scripts/tests-for-diff)

# Fast tests (unit only)
uv run pytest -x -q --no-header

# Full tests (including property-based / hypothesis) — `ci` profile is what CI runs.
# Far past one tool call, so dispatch or chunk it, see Command discipline
# Cost and the load it was measured at: .agents/skills/test-tiers/SKILL.md
HYPOTHESIS_PROFILE=ci uv run pytest --run-slow -n auto -q --no-header

# Run a single test file
uv run pytest tests/engine/test_execution_engine.py

# Run tests matching a keyword
uv run pytest -k "test_workflow"

# Run the CLI
uv run func --help
uv run functualize --help

# Dead code a change introduces or orphans (base vs head; exit 1 = new findings)
uv run python .github/scripts/dead_code_delta.py <base> <head> [--json]
```

All checks must pass before any change is complete: `ruff check`, `ruff format --check`, `mypy`, `lint-imports`, `pytest`.

### Command discipline

- Commands already run from the project root — never prefix with `cd <project-root> &&`. Only `cd` into subdirectories when needed (e.g. `cd plugins/adapters/functualize-flow-viz && uv sync`).
- After a change, run the **smallest relevant test scope**. The suite tiers are **Step**, **Wave** and **Tip**; `.agents/skills/test-tiers/SKILL.md` holds each one's measured cost and the rules below are the short form:
  - **Step** — the test files that import what you changed: `uv run pytest -n auto -q --no-header $(.agents/skills/test-tiers/scripts/tests-for-diff)`. The mapper exits `0` with a (possibly empty) selection, `3` when shared infrastructure changed — `tests/conftest.py`, `tests/_support/**`, `pyproject.toml`, `uv.lock` — which prints nothing and means *run the tip tier*, and `2` on a usage or git error. The step tier is sound only on exit `0`; an empty selection means the bare command falls through to the whole fast tier, so run the mapper first and stop when it prints no paths.
  - **Wave** — the test directories this task touches, named explicitly, at `-n auto`.
  - **Tip** — everything, including property tests. Dispatch it (`gh workflow run CI --ref <branch>`, or the open PR's CI) and read the verdict in a later turn — never wait on it. Locally, reach for it only when shared infrastructure changed.
- **Never issue a pytest command whose expected runtime exceeds the 600 s tool-call cap, and never background or poll one.** The tip tier runs far past that cap — `.agents/skills/test-tiers/SKILL.md` holds its measured cost and the load it was taken at — so a local full run is chunked: one foreground call per test directory, each bounded with `timeout 570`. Backgrounding does not make a suite shorter — it makes its failure invisible.
- Maximum 2 pytest invocations per verification: run targeted tests; if a failure appears, fix and re-run only the failing test. If still failing, stop and explain rather than cycling flag variations.
- **Always redirect command output to a temp file** when the output may be long (pytest, linters, type checkers). Never pipe through `tail`/`head`/`sed` — truncation forces a re-run to see the full output. Use `/tmp/functualize-<command>.log` and read from it. Example: `uv run pytest tests/engine/ > /tmp/functualize-test.log 2>&1`.

### Git discipline

- The default branch is **`master`**, not `main`. All workflows trigger on it.
- Never commit directly to `master` for feature work. Branch as
  `<type>/<kebab-slug>` (`feat/group-options-panels`), `<type>` being a commit
  type below. `sdd/<slug>` is reserved for spec-driven working branches.
- `master` carries a GitHub ruleset: changes arrive by PR, squash is the only
  merge method, and eleven checks must pass — `lint`, `lint-imports`,
  `typecheck`, `test-fast`, `gitleaks`, `lint-title`, `test-full` (3.11, 3.12,
  3.13), which GitHub reports by leg and not as a bare `test-full`, plus
  `spec-only-change` and `spec-artifacts-cleared`. Admins can bypass it —
  do not, not even for the release commit: the version bump rides the feature PR
  like any other change. The ruleset is not the whole check list:
  `research-artifacts-cleared` reports the research half of the 2026-09-22
  member rule on every PR and is **not yet a required context** — see
  `CONTRIBUTING.md` § *Spec-driven PR validation and cleanup*. The same is true
  of `message-hygiene`: it reports tracker keys and URLs, internal identifiers
  and machine identities in the PR title, the PR body and every commit message in
  the range on every PR, and it is **not yet a required context** — see
  `CONTRIBUTING.md` § *Commit Message Convention*. So is
  `contract-diff-carries-task-graph`: it refuses a PR whose range changes
  `src/functualize/**` or `plugins/**/src/**` without carrying a task graph with a
  wave list — the pull-request half of the rule `.claude/rules/spec-workflow.md`
  § *What is mechanically enforced* states and, until now, only the write-time
  hook checked — and it is **not yet a required context** — see `CONTRIBUTING.md`
  § *Spec-driven PR validation and cleanup*.
- Commit subjects are [Conventional Commits](https://www.conventionalcommits.org/):
  `<type>(<scope>)!: <subject>` with types `feat fix docs refactor test perf ci
  build chore revert`. Imperative, lowercase, no trailing period, ≤72 chars.
  Scope is a **single** token — `fix(engine):`, never `fix(cli,scaffold):`.
- The commit **body says why**, and what a reader would otherwise re-derive. The
  diff already says what changed.
- PRs are squash-merged and the squash subject is taken verbatim from the **PR
  title**, so a PR title must itself be a valid conventional commit. Issue
  references go in the body (`Fixes #123`), never the title.
- **The title, the body and every commit message are permanent and public**, and
  a squash merge publishes the first two. Keep the tracker key, the tracker URL,
  the internal task/run id and the tooling that produced the change out of all
  three — the tracking context belongs in the tracker conversation, not in the
  record. A `Co-authored-by:` trailer must name a person whose address is on the
  maintainer allow-list; an agent, model or harness is never an author of a
  change. `message-hygiene` reports on every PR and is not yet a required
  context.
- `CHANGELOG.md` is **hand-written prose, never generated** from commit
  messages. Each user-visible PR adds a fragment,
  `changelog.d/<PR number>.<type>.md`, and towncrier collates the fragments at
  release time (ADR-051); never edit `CHANGELOG.md` by hand outside a release.
  How to write one: `changelog.d/README.md`. The `changelog-fragment` check
  reports a code PR without one and is not yet a required context.

Full rules and rationale: `CONTRIBUTING.md` §§ Branching Strategy, Commit
Message Convention, Pull Request Guidelines.

### Agent index lifecycle

`graphify-out/graph.json` is a committed artifact and goes stale between
rebuilds. One entrypoint answers both questions:

- `python3 scripts/index-session.py . --mode report` prints one line per index
  (graph, zvec, serena) and exits 0. It takes no lease and writes no file, so
  it is safe beside a running rebuild. `--json` prints one object instead,
  with `root` and `checks` (each target's `state` and `detail`), for a caller
  that decides "all fresh or not", such as a post-checkout hook.
- `python3 scripts/index-session.py . --mode ensure` reports, then repairs only
  the targets that are not fresh. It takes this checkout's lease, so two
  sessions in one worktree coalesce into one rebuild and the second prints
  `queued` instead of racing over `.zvec-grep/`.

The `SessionStart` hook (`.claude/hooks/index_session.py`) runs `report`
synchronously — 1.7 s measured — and spawns `ensure` detached;
`INDEX_SESSION_ENSURE=0` turns the repair off. Neither calls a model, so the
hook adds no tokens. The hook's report skips the serena probe
(`INDEX_PREFLIGHT_SERENA_PROBE=0`) and reads the cache as `unproven`: proving
it costs a language-server start, measured 10–20 s, which is too long to hold
session start. The detached `ensure` pays it and is the pass that repairs the
cache; a direct `--mode report` probes and gives the real verdict.

Freshness is content-defined, not mtime-defined: zvec carries
`.zvec-grep/freshness.json` (written by finalize, absent ⇒ `stale` with a
legacy signal named), serena is proved by an LSP probe of the symbol declared
in `index-contract.json` (absent ⇒ `unproven`, never `fresh`), and the graph
carries `source_fingerprint`. Build indexes through finalize or the session
entrypoint: a raw `zg index` writes no stamp, and preflight will call that
index stale.

Both scripts stay usable directly. Before relying on retrieval — and before
handing a branch off — run
`python3 scripts/index-preflight.py . --checks graph --mode gate`; it exits
non-zero unless the artifact's recorded `source_fingerprint` matches the live
source. Rebuild and publish the portable artifacts with
`python3 scripts/index-finalize.py . --targets graph --commit`. CI runs the
same gate on every PR (`index-freshness`). Full contract:
`.claude/rules/spec-workflow.md` § *A committed index is verified, not
assumed*.

### Mandatory reading by task

| When you are... | Read first |
|---|---|
| Modifying import rules, layers, or inter-module dependencies | `contributor/reference/layer-rules.md` + `contributor/architecture/dependency-graph.md`; run `uv run lint-imports` before committing |
| Creating a new `src/functualize/` module | `contributor/guides/adding-internal-module.md` (needs `__init__.py` with `__all__` guard; internal modules documented in the dependency graph) |
| Working in `src/functualize/_cli/tui/` | `contributor/guides/steering_textual_tui.md` + `contributor/guides/tui-panels.md`; proofs in `tests/tui_audit/` |
| Debugging or manually verifying live TUI/CLI behavior (seeing the rendered screen, driving the app, trying examples) | `.agents/skills/observe-tui/SKILL.md` (PTY screen probe via pyte + tmux session driving). Manual/agent verification only — never wire it into automated tests or CI |
| Running E2E TUI validation after a milestone or kernel change | `.agents/skills/verify-e2e/SKILL.md` (reads a plan/spec, does blast-radius analysis, discovers scenarios, runs observe-tui probes). Invoked via `[verify-e2e:TIER]` task annotations mid-execute or unconditionally during `agentic-verify`. |
| Developing plugins in `plugins/` | `contributor/guides/plugin-development.md` (plugins are tested via `pytest plugins/<name>/tests/`, not collected by root pytest) |
| Wiring a new component in, or closing any task that added one | `contributor/guides/wiring-discipline.md` — name *every* production path (cold **and** warm-cache) that reaches your code, and break each once to prove a test notices. Three capabilities shipped built, unit-tested and unreachable before this existed; a fourth worked cold and silently did nothing warm |
| Verifying a change by breaking it on purpose (sabotage) | `contributor/guides/wiring-discipline.md` §3 — **commit first**, then sabotage, then `git checkout --`. That restore reverts everything uncommitted in the file, and has silently discarded finished work. Sabotage also catches vacuous *tests*, which running them cannot |
| Adding a CLI flag, a dispatch behaviour, or anything a job author declares — or wondering whether it must work on **both** `func` and a `FunctualizeApp` | `contributor/architecture/surface-boundary.md` — there are two entry points and `func` has a pre-boot layer the other does not. The rule is one question: is the feature about *the program* (must align) or about *how you reach the program* (may be `func`-only). A `@workflow` `Gate` was unresumable on an app for exactly this reason — the resume flag was `func`-only |
| Asking whether X happens before Y in a job run — or adding a step to `_execute_lifecycle` | `contributor/reference/execution-lifecycle.md` — the twenty steps and the constraint that fixes each one's position. Ordering constraints used to live only as comments inside a 323-line method; four of them are load-bearing, and `tests/engine/test_lifecycle_order.py` fails if the sequence moves |
| Choosing which tests to run for a change | `.agents/skills/test-tiers/SKILL.md` — the Step/Wave/Tip tiers with their measured costs, the `tests-for-diff` mapper and its exit codes, and the one hard rule: no pytest command may be expected to outrun the 600 s tool-call cap, and none may be backgrounded |
| Writing tests | `contributor/reference/testing-strategy.md` (domain-mirrored dirs + `tests/_support/` fixtures; no `tests/unit/` or `tests/properties/` dirs). **A test that spawns a `func` subprocess must set `HOME` and all three `XDG_*` roots** — the autouse fake home is a *fixed* path shared by every checkout, and `func` writes an append-only install registry into it that nothing prunes |
| Adding a symbol to a public package's `__all__`, or a public member to a public class | `contributor/guides/adding-public-api.md` step 8 + `contributor/reference/public-api-example-coverage.md` — every public API must have a caller in `examples/`. Examples are pytest-collected, so the example *is* the end-to-end test; and it is what makes a later "zero references" finding mean *dead* rather than *unknown* for public surface. Measured backlog: 108 of 161 public symbols have none |
| Proposing a new layer, public API surface, or dependency-rule change | ADR is mandatory: record the decision in `contributor/adr/` (template: `contributor/adr/000-template.md`) |
| Opening a PR, writing a release commit, or unsure how to name a branch | `CONTRIBUTING.md` §§ Branching Strategy / Commit Message Convention / Pull Request Guidelines — the summary in **Git discipline** above covers the common case; read these for breaking changes, the release commit, and how the changelog is written |
| Adding or changing a job-facing surface (CLI flags, MCP tools, a TUI argument form) | `contributor/adr/010-job-schema-in-core.md` — every such surface must publish the *same* inputs, built by `functualize.app.utils.job_input_schema`. Two renderers is how `Stdout` and `Shell` shipped as required MCP arguments |
| Editing anything under `skills/` or `.agents/skills/` | The two-directory rule below — they have different audiences, different lifecycles, and only one of them ships |
| Cutting a release, or bumping the version | `contributor/guides/docs-example-parity.md` — run the executable docs/examples parity pass. The release audit's doc scan is *static*: it checks that paths, symbols and syntax exist. A behavioural claim like "this field is masked" passes it while being false, which is how a breaking change reached ~50 doc pages and 20 example projects unnoticed |
| Understanding overall architecture | `contributor/architecture/overview.md` + `contributor/architecture/codemaps/` (module catalog, measured fan-in, entry points, data flow) |
| About to add a setting, filter, cache, registry, or TUI panel — or to debug one that "resolves but does nothing" | `contributor/reference/pitfalls.md` — 25 defects that already shipped here, each with the shape of the trap named. Several passed review *and* a test; four were only visible on the warm-cache or lazy-boot path |

### Two skill directories, one rule

| Directory | Audience | Ships? | Synced into |
|---|---|---|---|
| `.agents/skills/` | People working **on** functualize | No | `.claude/skills/` by symlink |
| `skills/` | People **using** functualize | **Yes** — force-included into the wheel as `functualize/_skills` | A user's project, via `func builtin skills install` |

`skills/` is the source of truth for what an installed functualize hands to a
coding agent. It is carried into the distribution by
`[tool.hatch.build.targets.wheel.force-include]`, located at runtime by
`_cli/skills.py`, and surfaced by `func builtin skills` and `func builtin info`.

Editing it has consequences an ordinary doc edit does not:

- **Every API name in that prose is a claim about the code.** `tests/skills/`
  checks them against the running framework — capability table against the
  executor's injection dispatch, `func builtin …` strings against
  `BUILTIN_COMMANDS`, exit codes against `ExitCode`, template names against the
  scaffold registry. Run `uv run pytest tests/skills/ -q` after touching either
  the skills or the surfaces they describe.
- **Frontmatter stays on the portable six** (`name`, `description`, `license`,
  `compatibility`, `metadata`, `allowed-tools`). Claude Code's extra fields are
  rejected by claude.ai upload and the Skills API. `name` must equal the
  directory name or the skill silently never activates.
- **Prefer deferring to introspection over freezing API prose.** A line that
  says "run `func builtin info`" cannot go stale; a transcribed flag list can.

Decisions: `contributor/adr/006-end-user-agent-skills.md` (authoring and
distribution), `contributor/adr/009-shipping-skills-in-the-distribution.md`
(packaging, the `skills` builtin, and the conformance suite), and
`contributor/adr/010-job-schema-in-core.md` (`builtin info` subcommands, the
single schema renderer, and `[cli] output`).

Model-graded skill evals live in `evals/` (promptfoo). Rules that can be settled
without a model belong in `tests/skills/`; `evals/` covers what only a real
agent run can show — which skill a prompt routes to, and whether the guidance
actually changes what the agent does.

## Architecture

**Functualize** is a Python CLI framework. Consumer projects install it and get auto-discovered job commands, layered config, lifecycle hooks, DI-powered execution, and a TUI with minimal boilerplate.

### Package structure (audience-separated)

```
src/functualize/
├── app/        # Public: application construction (FunctualizeApp, config, presets, adapters)
├── job/        # Public: job authoring (RunContext, capabilities: Log, Invoke, Prompt, Perf, State)
├── plugin/     # Public: plugin authoring (EventBus, JobProvider, AdapterPlugin)
├── testing/    # Public: test utilities (TestRunContext, CapturingLog, MockInvoke)
├── types/      # Public: shared vocabulary (JobResult, JobDescriptor, enums)
├── workflow/   # Public: workflow composition and patterns
├── _app/       # Internal: composition root — wires all peer layers via DI
├── _cli/       # Internal: CLI delivery — uses ONLY public API (dogfooding)
├── _config/    # Internal: ResolutionChain, sources, JobConfigView
├── _discovery/ # Internal: job finding, caching, providers, transforms
├── _engine/    # Internal: JobExecutionEngine, capabilities (Invoke, WorkflowTracker)
├── _events/    # Internal: EventBus, HookRegistry, PropagationContext, PerfTimeline
├── _gate/      # Internal: Gate resolution for workflow steps that pause for input collection
├── _plugins/   # Internal: plugin loading, dependency sort, PluginConfigRegistry
├── _primitives/# Internal: foundation utilities (DIRegistry, ResourceLocator, MiddlewareChain)
└── _types/     # Internal: shared protocols and frozen dataclasses (zero logic)
```

- **Public folders** (6): stable API, `__all__`-guarded. Users import from these.
- **Internal folders** (10): underscore-prefixed, off-limits to users. Contributors work here.
- Layer rules enforced by `import-linter` in CI (see `pyproject.toml` contracts).

### Job grouping

Jobs are organized into command hierarchies via the `JOB_GROUP` module-level variable:

```python
# jobs/infra.py
JOB_GROUP = "infra"

def provision(log: Log): ...
def teardown(log: Log): ...
```

This registers `"infra.provision"` and `"infra.teardown"` as qualified names, exposed as `func infra provision` and `func infra teardown` on the CLI. Nested groups (`JOB_GROUP = "infra.aws"`) create multi-level hierarchies. Modules without `JOB_GROUP` register functions by bare name as before.

### Two entry points (aliased)

`func` / `functualize` — unified CLI (both are aliases for `_cli.main:main`). Routes to built-in commands (`scaffold`, `cache`, `version`), single-file mode, group sub-command mode, or CWD-discovery mode.

### Boot sequence (fixed order)

`_app/boot.py` orchestrates boot in this order:

1. **core_infra** — HookRegistry, EventBus, DIRegistry
2. **provider_registry** — built-in TOML and INI format providers
3. **observability** — EventBus subscriptions, PerfTimeline
4. **plugins** — entry-point and file-based plugin loading (topological sort)
5. **config_entry_points** — discovers format/remote providers via entry points
6. **config_resolution** — `ResourceLocator` + `ResolutionChain` built once
7. **job_registration** — scan configured directories, build JobDescriptors
8. **children** — mount child FunctualizeApp projects
9. **REGISTRY_FROZEN** → **APP_READY** events — DI registry sealed, no runtime mutations

### Execution

`_engine/` contains `JobExecutionEngine` — the **single path** for all job execution (CLI, `rc.invoke()`, `func`). Never add a parallel execution path.

### DI model

Jobs declare dependencies via type-annotated parameters (FastAPI/pytest-fixture pattern):

```python
def deploy(log: Log, invoke: Invoke, config: DeployConfig):
    log("Deploying...")
    invoke("migrate")
```

### Config system

Layered resolution: **Override → CLI → Env → Files → Defaults**. Built once at boot via `ResolutionChain` (`boot.py:781-797`) — zero per-invocation file I/O. There is no remote tier: nothing in the shipped package constructs a `RemoteSource`, `remote_first()` notwithstanding. `Override` is a value `config.set()` deposits during a run, and it outranks CLI.

Presets are factory functions: `classic()`, `twelve_factor()`, `env_only()`, `remote_first()`. Any `(**kwargs) -> ConfigSources` function is a valid preset.

### Plugin system

- Active plugins use entry-point auto-discovery. The inactive
  `functualize-inline` compatibility package has no entry point; core
  `functualize.ui` hosts terminal prompts.
- Monorepo workspace: `plugins/` directory with independent pyproject.toml per plugin
- `AdapterPlugin` protocol for delivery surfaces (CLI, HTTP, Lambda, MCP)
- Capability plugins register via DIRegistry

### Event model (non-overlapping)

- **HookRegistry** — interceptors that *control* lifecycle (block, modify). Synchronous, ordered.
- **EventBus** — observers that *observe* without modifying. Fire-and-forget notification.
- These two must NOT overlap. No pub/sub in HookRegistry. No lifecycle control in EventBus.

## Key constraints

- **Pre-release**: no backward compatibility obligation. Breaking changes are free until v1.0.0.
- **No god objects**: RunContext ≤500 LOC facade, FunctualizeApp ≤300 LOC facade.
- **Kernel/delivery split**: FunctualizeApp is delivery-agnostic. No `textual`/`rich`/`jinja2` imports in kernel layers (Typer/Trogon are gone entirely; `click` is permitted in the kernel — e.g. `_config/cli_adapter.py` — but `import functualize.app`/`job` still loads no CLI dependency). Enforced by `tests/test_typer_isolation.py`.
- **CLI deps are optional**: `functualize[cli]` extras group. Bare install has no CLI.
- **Protocols only**: all extension points use `@runtime_checkable Protocol` — no ABC.
- **No circular imports** between subpackages.
- **Peer layers independent**: `_discovery`, `_config`, `_engine`, `_plugins` never import each other. `_app/` is the sole composition root.
- **`_cli/` dogfoods public API**: if `_cli/` can't do something via public API, add it to a public folder first.
- **No unreachable capabilities**: a capability a user can declare must have a test that declares it and observes the effect through the public entry point — not one that calls the component directly. A green suite does not prove anything is wired (`contributor/guides/wiring-discipline.md`).
- **Transitional changes are disclosed, not disguised**: an intentionally non-final state whose completion is a later step must be marked in code (`# TRANSITIONAL(<step>): …`) and described in the spec/tasks as *current behavior + planned end-state* — never as already-final. A task is `[x]` only when its own acceptance gate is green against the code as it stands; otherwise it is partial, and the remainder is carried forward explicitly. See `.spec/CONSTITUTION.md` → *Transitional Changes*.
- Mypy strict; `ignore_missing_imports` only for `textual.*`.
- **TUI work** (`_cli/tui/`): read `contributor/guides/steering_textual_tui.md` (Textual architecture/testing HARD rules + compliance audit) and `contributor/guides/tui-panels.md` before changing panels, key handling, workers, or overlays. Proofs live in `tests/tui_audit/` (`uv run pytest tests/tui_audit/ -v`).

## Workflow

This project uses spec-driven development. The contract is in
`.claude/rules/spec-workflow.md` — phases, what is enforced, and
the version-control lifecycle. This section covers only what is specific to
running it.

- **Claude Code**: invoke via `--agent spec-driven-developer` or `/agentic-*` commands
- **Other agents**: see `.claude/agents/spec-driven-developer.md` for the full workflow reference

### Plan mode in VS Code

`.claude/settings.json` sets `permissions.defaultMode: "plan"`, but **the VS Code
extension ignores it** — conversations it starts do not read project settings for
the starting permission mode. If you drive this repo from VS Code, set

```
claudeCode.initialPermissionMode: "plan"
```

in your **VS Code user settings**. No file in this repository can set it for you.

This is a convenience only. The workflow enforcement does not depend on plan
mode, and plan mode is read-only, so the Specify and Plan phases cannot run
inside it.

### .spec/ directory

Committed reference: `ARCHITECTURE.md`, `CONSTITUTION.md`, `TESTING.md`,
`STATUS.md`.

Committed **on the branch only**, cleared before merge: `features/<name>/` —
`spec.md`, `contracts.md`, `plan.md`, `schema.md`, `research.md`, `tasks.md`.
The required `spec-artifacts-cleared` CI check blocks merging while any remain.

Never tracked at all: `contributor/architecture/research/**` — the research and
handoff half of the 2026-09-22 member rule ("do not include the research and
handoff documents along the documents to merge with master"), which binds every
runtime-persistence branch. `master` tracks no such directory, and the
`research-artifacts-cleared` CI check fails while that tree carries tracked
files; a durable half belongs in `contributor/reference/` (a citable reference)
or `contributor/adr/` (a decision). Because every runtime-persistence branch is cut from
`docs/runtime-persistence-research`, the tree arrives on the branch rather than
in the diff, which is why it needs a gate.

Gitignored: `STATE.md` (per-session; if absent, treat as no work in flight),
`plans/`, `proposals/`, `scrutiny-reports/`, `archive/`.

## Plugin tests

Plugin-specific tests live in each active plugin's own `tests/` directory
(e.g. `plugins/adapters/functualize-flow-viz/tests/`). Core prompt tests live
under `tests/ui/` and `tests/e2e/`.
Run them directly with `pytest plugins/<name>/tests/`; they are not collected
by the root `pytest` invocation.
