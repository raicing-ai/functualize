# CLI Execution Modes

The `func` CLI operates in three distinct execution modes, automatically determined by how you invoke it. Each mode uses the same discovery and configuration system but applies it differently.

> **Note:** `func` and `functualize` are aliases for the same CLI. All examples use `func`.

## Mode A: Single-File Execution

Run a specific Python file directly. The named file supplies the target job;
`func` still discovers the surrounding project from the working directory for
configuration and already registered jobs.

```bash
func script.py              # List its public functions (or run a PEP 723 declared job)
func script.py deploy       # Execute the 'deploy' function in script.py
func deploy.py run --dry-run # Pass flags to the named job
```

### When It Triggers

Mode A activates when the first argument is a path to an existing `.py` file.

### Behavior

- The named file is scanned using the same canonical discovery rules as project mode, scoped to definitions in that file: `func script.py deploy`, `func jobs/db.py pg start-up`, or `func copy.py copy.deploy`.
- Legacy non-canonical script selectors (`func jobs/deploy.py ship_by_string`, `func jobs/deploy.py shipByString`, bare `func jobs/db.py start_up`) are retired and fail exit 2 with guidance naming the canonical `func <file> <canonical-path>` command (`tests/surfaces/test_script_class_job_door.py::test_retired_file_selectors_refuse_with_canonical_guidance`, `tests/surfaces/test_script_class_job_door.py::test_canonical_c01_class_method_and_bare_refusal`).
- When a job's identity changes (for example a grouped script job moving from `<job>` to `<group>.<job>`), re-sync stored secrets under the new group/job vault identity via `func builtin vault sync`.
- Without a job path, `func script.py` lists the file's canonical commands, unless PEP 723 metadata declares an entry-point job to run.

### Use Cases

- Quick one-off scripts
- Running a specific job file while retaining project configuration
- Running a file that lives outside the configured jobs directory

> **See also:** [`examples/standalone/showcase/scripts/`](https://github.com/raicing-ai/functualize/tree/master/examples/standalone/showcase/scripts/) for working examples.

---

## Mode B: Project Discovery

Discover and run jobs from the current project by name.

```bash
func deploy                 # Run the 'deploy' job discovered from project
func data-sync --verbose    # Run with flags passed to the job
```

### When It Triggers

Mode B activates when the first argument is not a `.py` file path and matches a discovered job name.

### Behavior

- The CLI resolves configuration from the full precedence chain (CLI flags → env vars → project config → global config → defaults)
- Constructs a `DiscoveryConfig` and builds the pre-filter stack
- Scans configured `jobs_directories` (from `pyproject.toml` or `.functualize.toml`)
- Applies all enabled discovery filters (file-level AND job-level)
- Registers qualifying functions as available jobs
- Executes the named job

### Use Cases

- Day-to-day project workflow (the most common mode)
- Running named jobs defined in your project's `jobs/` directory
- Working with team-standard job collections

> **See also:** [`examples/standalone/showcase/`](https://github.com/raicing-ai/functualize/tree/master/examples/standalone/showcase/) for a working example.

---

## Mode C: Listing and Help

List available jobs or show help information.

```bash
func                        # List all discovered jobs
func --help                 # Show CLI help
func builtin cache show             # Run a built-in subcommand
func builtin config show            # Show resolved configuration
func builtin parallel a b           # Run jobs concurrently
func builtin history                # Recent runs, newest first
func builtin env deploy             # A job's config as env vars
func builtin shell-init bash        # Emit a shell completion script
```

### When It Triggers

Mode C activates when:
- No arguments are provided (lists available jobs)
- `--help` is passed
- A built-in subcommand is invoked. The first-party commands under `builtin`
  are `cache`, `config`, `domains`, `env`, `history`, `info`, `parallel`, `run`,
  `plugin`, `scaffold`, `self`, `shell-init`, `skills`, `state`, `version`,
  `why`, and `workflow`.

### Behavior

- For listing: performs full discovery using the active filter configuration, displays all qualifying jobs
- For help: shows CLI usage, available commands, and global options
- For builtins: executes the built-in command directly under the `builtin` subtree. These are registered as standard Click commands via the `GroupTrie` namespace authority. Builtins are auto-discovered at boot and include `cache`, `config`, `domains`, `env`, `history`, `info`, `parallel`, `plugin`, `run`, `scaffold`, `self`, `shell-init`, `skills`, `state`, `version`, `why`, and `workflow`

### Use Cases

- Exploring what jobs are available in a project
- Checking configuration and debugging discovery
- Project scaffolding and cache management

> **See also:** [`examples/standalone/showcase/`](https://github.com/raicing-ai/functualize/tree/master/examples/standalone/showcase/) for a working example.

---

## Mode Selection Summary

| Invocation | Mode | Trigger Condition |
|---|---|---|
| `func script.py` | A | First arg is a `.py` file that exists |
| `func deploy` | B | First arg matches a discovered job name via `GroupTrie` resolution |
| `func` (no args) | C | No arguments provided — opens inline TUI or lists jobs |
| `func --help` | C | Help flag |
| `func --version` | C | Version flag (pre-boot fast path) |
| `func builtin config show` | C | Built-in subcommand under the `builtin` namespace |
| `func my-alias` | B* | First arg is a configured alias (resolves to job name) |

*Aliases are resolved via the [FallbackCommand chain](config.md) before job lookup.

---

## Group Options: Flexible Placement and Canonical Spellings

A job group can declare flags that jobs injecting its `GroupOptions` class accept. Once the declaring group segment is reached, its flags may appear at that segment, at any deeper segment, **or after** the selected job token (`tests/cli/test_group_dispatch_trie.py::test_nested_group_runs_its_job`):

```console
func deploy --env prod web run --image custom   # at declaring group
func deploy web --env prod run --image custom   # at deeper segment
func deploy web run --env prod --image custom   # after job token
```

Placement, ownership, and grammar rules enforced across CLI, TUI, and adapters:

- **No flags before owner & no unconsumed group options (B6):** flags typed before their declaring group segment fail with `option_misplaced` (`Error: Option '--env' must appear after 'deploy'`), and supplied group flags that the selected job does not inject refuse with `unused_group_option` (`tests/group_options/test_group_options_dispatch.py::test_a_flag_not_yet_in_scope_is_not_accepted`, `tests/engine/test_binding_door.py`).
- **One owner per input:** same-field collisions across own, path `GroupOptions`, and off-path injected `GroupOptions` refuse admission rather than letting one silently override another (`tests/surfaces/test_parameter_surface_parity.py`).
- **Canonical hyphenated spellings only (G-1):** underscore group flags like `--dry_run` are retired and refuse with a usage hint naming `--dry-run` (`tests/group_options/test_group_options_dispatch.py::test_underscored_group_flag_is_refused_with_canonical_hint`).
- **Repeated scalar overrides (R7-B):** multiple occurrences of one scalar flag are accepted only when their typed values match; conflicting values refuse with `input_repeat_conflict` (`tests/primitives/test_command_scan.py`).
- **Positional boundary (`--`, R7-A):** a token matching a registered child selects that child before positional parsing; `--` stops command/option routing so trailing tokens are literal positional arguments (`tests/primitives/test_command_scan.py::test_approved_refusals_and_dual_node_child_outrank`).
- **Explicit missing-input collection (`PromptIfMissing`):** unmarked missing fields never trigger ambient prompts (`RunStatus.INVALID`); only parameters/fields annotated with `PromptIfMissing` collect when `RunRequest.input_collector` is supplied (`tests/engine/test_effective_input_preparation.py::test_ambient_collector_does_not_authorize_unmarked_missing_config`).
- **Usage errors (G-3):** grammar and parse errors format deterministically by finding code (`unknown_option`, `option_misplaced`, `option_value_missing`, `input_repeat_conflict`, `surplus_argument`, `input_underscore_flag`) and exit `2`.

See the [Group Options guide](../guides/group-options.md) for declaring them.

---

## Plugin-Registered Commands

Capability plugins can contribute their own CLI commands — for example the MCP
plugin registers the `mcp` group (`func mcp serve`, `func mcp tools`, …). These
are registered late, at the `APP_READY` boot phase, so pre-boot mode detection
never sees them and classifies `func mcp …` as an unknown command.

Rather than teaching pre-boot classification about plugin groups (which would
require booting or a richer routing cache), `func` resolves them **after boot**,
at zero extra cost — the unknown-command path already boots the full app before
erroring:

- The group listing/execution path (`func <group> [sub]`) and the
  unknown-command fallback both merge `app.extensions.get_plugin_commands()` with the
  discovered job groups.
- **Precedence:** a real `.py` file, a built-in, a job group, a job name, and an
  alias all still win first. Within a group, a **job wins** over a plugin
  command on an exact sub-command name conflict (your code overrides a plugin's).
- Plugin commands execute through the same ad-hoc Click path the scaffolded
  project `CliAdapter` uses, so typed options and `--emit-format` behave identically.

Disabling a plugin (via `plugins.disabled`) makes its commands fall back to the
normal "unknown command" error.

---

## How Modes Interact with Discovery

All modes share the same configuration resolution and filter construction pipeline:

1. `resolve_cli_config()` merges settings from all sources
2. `build_pre_filter_from_config()` constructs the filter stack
3. The filter stack is passed to the discovery pipeline

The difference is **scope**:

- **Mode A** — the target comes from the named file's public functions; filters govern discovery of configured project directories
- **Mode B/C** — filters apply to all files in configured directories

See [Discovery Filtering](discovery.md) for the full filter system and [Configuration](config.md) for how settings are resolved.
