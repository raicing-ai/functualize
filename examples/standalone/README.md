# Standalone Examples

Jobs run with the `func` CLI, no project scaffolding required. Eleven
directories cover everything — each is self-contained, and ten ship a
step-by-step README checklist you can walk top to bottom (`substrate_failure/`
carries its rationale in the test module's docstring instead).

| Directory | What it covers | Why it's separate |
|-----------|----------------|-------------------|
| [`showcase/`](showcase/) | **The main example.** All three CLI modes, the inline TUI (SmartBar flows, autocomplete, value completions, pre-flight ring, config inspector, settings, ambient displays), every rendering surface (panel, live zone, scrollback, full-screen TTY, adaptive), unix-style args + stdin, environment overlays, and AI in both directions (key-free via `MockAI`) | The one directory to `cd` into for "does the whole thing work?" |
| [`discovery_lab/`](discovery_lab/) | All six discovery filters + `extra_directories` + exclude patterns, flipped per-run via `FUNCTUALIZE_DISCOVERY_*` env vars and CLI flags over a single crafted jobs tree — plus `pre_filter_demo.py` for the one filter that takes a predicate and so has no env var or flag | Filters must start from a *no-filter* project config, which would fight the showcase's job set |
| [`config_lab/`](config_lab/) | The settings precedence chain: CLI > env > `pyproject.toml` > global config > defaults, with a simulated global config activated via `XDG_CONFIG_HOME` | Needs its own `pyproject.toml` filter and global-config pair where *which job gets listed* proves which layer won |
| [`secrets_lab/`](secrets_lab/) | Declaring a credential with `Secret[str]`, discovering what a job needs with `func builtin env`, and the set / unset / empty / required-missing distinction across every surface that renders config | Credentials need a decoy field beside them (`sort_key`, which every name-based heuristic masks and which is not a secret) — that only reads clearly in a project built around the point |
| [`group_options_lab/`](group_options_lab/) | **Flags that belong to a group, not a job.** `class DeployOptions(GroupOptions, group="deploy")` declares `--env` once and every job beneath it inherits it, typed *mid-path*: `deploy --env prod web --region eu-west-1 run v1.2`. Two levels of inheritance, an ungrouped control job, a required positional, and a `Secret[str]` group option | Mid-path flags need a group tree at least two deep with a job under *both* levels — `deploy_tool` is the settings-identity demo and only one deep, so it cannot show inheritance or the deeper group's own flags at all |
| [`composition_lab/`](composition_lab/) | **Capabilities used *together*.** One job per combination — `Fingerprint`×`Sources`, `Deps`×`Guards(status)`, `FromJob` with a config parameter and a pydantic return in one signature, `Invoke.parallel`×`State`, `GroupOptions`, a glob `generates`, a second group, and a `@workflow` with a `Gate` that pauses and resumes. Ships **both** entry points (`func` and `main.py`), and `demo.sh` walks the lot | Every other directory demonstrates one feature. The defects this lab exists for lived *between* features, where no single-feature test looks — and the two command builders (`func`'s live signature, an app's cached descriptors) only disagree when you run both |
| [`freshness_lab/`](freshness_lab/) | **A job that caches its own artifact.** `Fingerprint(decides=True)` means "when I am fresh, run my body anyway and let me decide", and a `Freshness` parameter carries the verdict the pre-flight reached — so the job returns the file it already built instead of being skipped into silence. `lab baseline` is the same job without the opt-in, and the artifact is hand-edited in one test to show the framework checks that a declared output *exists* and never reads it | A job that owns its artifact only becomes expressible once the body is entered on a fresh verdict, and the inverse — the framework skipping it — has to sit beside it for the declaration to mean anything. Every other lab demonstrates one feature; this one is the boundary between the framework's decision and the job's storage |
| [`deploy_tool/`](deploy_tool/) | **An app that is not `func`.** Its own command name, pyproject table, config file and `DEPLOY_TOOL_*` env prefix; a root flag generated from a setting's `cli_flag`; a `phase="early"` flag read pre-boot; and a bare invocation that opens the interactive shell (`inline_tui = false` to opt out) | The other three configure functualize itself — this one is a *different tool built on it*, which is the only way to show the settings identity and generated flags |
| [`tags_lab/`](tags_lab/) | **Finding jobs and runs by their tags.** `JOB_TAGS` for a whole file, `--run-tag` at the start, and one `--where` language for `builtin info jobs` and `builtin run list`, mistakes included | A query only means something over a set of jobs and runs made for it: two teams, a job without tags, and one run that fails |
| [`plugin_host/`](plugin_host/) | **Annotating a plugin against the port.** A plugin is handed the application at boot; this answers what it should call that thing in its own signature — `def __call__(self, app: PluginHost)` — and shows the surface a plugin may reach: `di`, `extensions`, `hooks`, `configuration`, `gates`, plus `execute`, `get_jobs`, `get_job`, `fresh_root`, `substrate`, `install_substrate` and `offer_substrate` | The port's members only mean something against a real boot, and the annotated signature *is* the lesson — it is the difference between a plugin that type-checks and one that names the concrete app |
| [`substrate_failure/`](substrate_failure/) | **A storage backend that cannot open fails boot.** The shape a storage-plugin author writes — offers in `__call__`, opened when boot asks — and what `SubstrateInstallError` buys: boot refuses with a diagnostic instead of the run continuing on a substrate nobody chose, with the control case where the same plugin boots on a usable path | The refusal is a property of boot, not of the plugin: a unit test of the raise could not show that the `except` is *reachable* (the failure this error type exists for was logged one frame up and swallowed), nor that an unrelated `APP_READY` failure is still swallowed |
| [`hermetic_router/`](hermetic_router/) | **A decision gate that routes, with a declared fallback.** Four routes (`deterministic`, `cheap_model`, `frontier_agent`, `human_review`), thresholds `accept_at=0.70`/`min_margin=0.10`, `fallback="human_review"` taken by the ordinary `resolve` rung, and `decision_record` reading each run back — proposal, distribution, rule digest, cost, and who took the gate. Runs with **no provider at all**: the fallback answers, the walk blocks for a person | The decision seam's reference workflow. It is the one place the whole ladder is visible end to end — evidence recorded, fallback taken, a person answering without being able to forge evidence — and it shows the router is hermetic: no model client, no network, no effecting step anywhere in it |

## How `func` works for standalone code

```bash
# Mode A — run a file directly (no discovery)
func my-script.py job_name        # name optional if the file has one job

# Mode B — run a discovered job by name
func deploy --target production

# Mode C — bare func lists jobs; in a terminal it opens the inline TUI
func
```

A "job" is any public top-level function; parameters are injected by type
annotation (a Pydantic config model becomes CLI flags, `RunContext` provides
logging/invoke/state).

## Quick start

```bash
pip install "functualize[cli]"     # inside this repo: uv sync --all-extras && uv run func

cd examples/standalone/showcase
func scripts/hello.py greet --name World   # Mode A
func healthcheck                           # Mode B
func                                       # Mode C / inline TUI
```

Then walk the labs in this order — the table above is the full index:

1. [`showcase/README.md`](showcase/README.md) — CLI, TUI, surfaces, config inspector, AI
2. [`discovery_lab/README.md`](discovery_lab/README.md) — the filter matrix, one env var at a time
3. [`config_lab/README.md`](config_lab/README.md) — the precedence chain, one layer at a time
4. [`secrets_lab/README.md`](secrets_lab/README.md) — declare, discover, verify a credential
5. [`group_options_lab/README.md`](group_options_lab/README.md) — every mid-path invocation, and the two it must refuse
6. [`composition_lab/README.md`](composition_lab/README.md) — the seams between features, on both surfaces (`./demo.sh`)
7. [`freshness_lab/README.md`](freshness_lab/README.md) — a job that caches its own artifact and decides its own freshness

## Tests

Every directory ships a `test_*.py` proving the job bodies work (TUI/discovery
behavior is covered by the manual checklists here and the Pilot/integration
tests under `tests/`):

```bash
uv run pytest examples/standalone/ -v
```
