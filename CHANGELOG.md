# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Changes since the last release are written as fragments in
[`changelog.d/`](changelog.d/README.md), one file per pull request, and collated
here when a release is prepared. The docs site's Changelog page shows them as
*Coming next*.

<!-- towncrier release notes start -->

## [0.6.0] - 2026-12-30

Jobs and runs now share one kind of tag that `--where` can search, terminal
prompts are built into `functualize[cli]`, and `functualize-inline` is retired.
A few tag inputs that 0.5.1 accepted are now refused, so read *Breaking
changes* first.

### Breaking changes

- **Three small things about tags no longer work as they did in 0.5.1.**

  - A tag whose name starts with `func.` is refused, because Functualize now
    provides tags with such names. `--run-tag func.job:x` worked before.
  - A typed value that begins with a double quote loses its quotes, and is refused
    if the quote is not closed. `--run-tag 'note:"a"'` kept them before. This also
    applies to `FUNCTUALIZE_RUN_TAGS`, and not to `[run] tags` in a settings file.
  - Tags that a plugin's job transform adds now appear in listings, and the MCP
    settings `include_tags`, `exclude_tags` and `job_tools_tag` see them. The same
    is true of the new `JOB_TAGS`. Check those settings if a plugin adds tags.

  If a settings file or the environment uses the new tag forms below, 0.5.1
  refuses to start with it.

### Added

- **A running job can add tags to its own run.** `rc.tag("quality=suspect")` saves the
  tag at once, so the run is found while it still works, and also if it dies:

  ```bash
  func builtin run list --where 'live/quality=suspect'
  ```

  `rc.tag("harness=codex", children=True)` also gives the tag to the jobs that the run
  starts later. A value never changes once it is added, and a wrong tag raises
  `RunTagError` from `functualize.types`. In a query, `live/` looks only at these tags.
  `TestRunContext.tags(rc)` returns them in a test. See
  [Tags](https://raicing-ai.github.io/functualize/guides/tags/#tag-a-run-from-its-job).
- **Find jobs and runs by their tags, with one query.** Jobs and runs now have the
  same kind of tag, a name with an optional value, and `--where` searches both:

  ```bash
  func builtin info jobs --where 'team=data and not slow'
  func --run-tag env=prod,nightly load
  func builtin run list --where 'team=data and env=prod and func.status=failure'
  ```

  A run now saves the tags of its job next to those of its start, so the last
  query finds it by both. `JOB_TAGS = ["team=data"]` at the top of a file tags
  every job in it. A start tag may be a name alone, `--run-tag` takes several tags
  with commas between them, and double quotes keep a comma or a space in a value.
  `app.get_jobs(where=...)`, `list_runs(where=...)` and the MCP tools
  `discover_jobs` and `list_runs` take the same query. `--tag` works as before.
  Runs from older versions have no job tags. See
  [Tags](https://raicing-ai.github.io/functualize/guides/tags/).
- **`scripts/index-session.py` takes `--json`.** It prints one JSON object, with
  `root` and each target's `state` and `detail` under `checks`, instead of one
  line per target, and with `--mode ensure` adds what each rebuilt target ended
  as under `ensured`. Before, the flag was refused with exit status 2, so a
  post-checkout hook that asked for it could never tell a fresh checkout from a
  stale one and always fell through to a full `ensure`.

### Changed

- **A job's questions are asked by whatever owns the terminal.** A direct
  `func <job>` run now asks in a prompt that is built into `functualize[cli]`,
  instead of one from an installed plugin. A job that declares live output or
  prefers standard output keeps the prompt of that output. In the `func` terminal
  UI, a job that runs in a panel asks inside the panel, and a job that needs the
  real terminal gets it. Each of them answers only the run that it started. A value that the
  run's configuration marks as secret shows as `•••` in the question and in the
  details shown with it. ([#159](https://github.com/raicing-ai/functualize/pull/159))
- **The GitHub Release shows the changelog.** A release's notes on GitHub are
  now its section of `CHANGELOG.md`, with a link to every change since the
  previous release, instead of a list of pull request titles. A release
  candidate shows the notes of the release it is a candidate for. The docs site
  gains a [Changelog](https://raicing-ai.github.io/functualize/changelog/) page, with the changes merged since the
  last release under *Coming next*. Contributors write each entry as a file in
  `changelog.d/`, which towncrier collates at release time; `CHANGELOG.md` keeps
  its form.

### Deprecated

- **`functualize-inline` is retired: uninstall it.** Its prompts are now part of
  `functualize[cli]`. The next release publishes one last, empty version that
  depends on `functualize[cli]`, and an old copy that is still installed is
  skipped:

  ```bash
  pip uninstall functualize-inline
  ```

  ([#159](https://github.com/raicing-ai/functualize/pull/159))

### Fixed

- **HTTP (and Lambda) return a model's fields, not its text.** A job that
  returned a Pydantic model or a dataclass answered an HTTP caller with the
  value's `str` form (`"host='db1' free_gb=42"`) — at the top level and at
  every nesting level — where MCP returned the same value as its fields,
  and a Lambda response raised `TypeError: Object of type M is not JSON
  serializable`. Both adapters now apply one shared JSON-safe conversion
  (`functualize.types.json_safe`): a model or a dataclass arrives as an
  object of its fields, a `date`/`time`/`datetime` as its ISO string, an
  enum as its value, a tuple as a list, recursing through lists and dicts.
  Plain values and dicts are unchanged, and a value the rule cannot
  convert still arrives as its `str` form rather than failing the
  response. ([#175](https://github.com/raicing-ai/functualize/pull/175))
- **MCP `run_job` and the async tools say why a run failed.** A run that
  ended `failure`, `invalid` or `timeout` used to come back from `run_job`
  with `isError: false`, its status and no reason anywhere, while the
  job's own MCP tool answered `isError: true` with the reason. `run_job`
  and `get_execution_status` now share the per-job tools' rule: a failed,
  refused or timed-out run is `isError: true`, the reason (`str(exception)`,
  never a traceback) is the text content and the structured reply's
  `error` field, and a failed async run records its reason. A successful
  run is unchanged, as are the door refusals (`job_not_found`,
  `job_not_accessible`, `job_not_runnable`), a waiting gate's
  `tool_not_permitted`, a cancelled scope and a blocked workflow. ([#175](https://github.com/raicing-ai/functualize/pull/175))
- **A published release file no longer changes.** Repeating a release run, which
  a missing build machine can make necessary, now only adds the files that are
  missing. In 0.5.1 it also replaced four binaries with rebuilt ones, so their
  checksums changed after publication, and it repeated the list of changes in
  the release notes. ([#182](https://github.com/raicing-ai/functualize/pull/182))
- **An `async def` job now fails instead of reporting success without running.**
  Functualize runs jobs synchronously, so the body of an async job, workflow or
  step never ran, yet the command exited with 0 and the terminal UI showed "Done".
  It is now refused with a message that says what to write:

  ```python
  def fetch() -> str:
      return asyncio.run(fetch_all())
  ```

  Registering an async hook, event subscriber or middleware raises `TypeError`,
  because it never ran either.
- **Tags that a plugin adds to a job are no longer lost.** A job transform could
  add a tag, but for a job in a jobs folder the tag was missing from listings and
  from `app.get_jobs()`.
- **functualize-mcp: a running job no longer blocks the server.** Jobs ran on the
  server's event loop, so every other request waited for them, and a job that
  calls `asyncio.run()` failed. They now run on a worker thread, as they do over
  HTTP. Calls can therefore overlap, as with `run_job_async`.

## [0.5.1] - 2026-12-25

### Security — the vault fills only fields marked secret

- **A plain field no longer receives a stored secret.** A `str` field could be
  filled from the vault and then printed: when a parent group stored a secret
  under the same field name, or when a field stopped being `Secret[str]` after
  its value was stored. The vault is now asked only for a field that is itself
  marked secret, in job config, class jobs, group options, plugin config,
  `builtin env`, `builtin info` and the terminal UI. For any other field the
  next source answers, and a warning names the address once.
- **`rc.config.get()` no longer returns vault values (breaking).** It returned
  the bare string even when the job declared the field `Secret[str]`. If a job
  relied on it, do this instead:

  ```python
  class DeployConfig(BaseModel):
      token: Secret[str]

  @job
  def deploy(config: DeployConfig) -> None:
      token = config.token.get_secret_value()   # was: rc.config.get("token")
  ```

  `rc.config.get_model(DeployConfig)` works too, and the `Vault` capability
  reads a group address chosen while the job runs. A plain field that relied on
  the vault needs `Secret[str]`.
- **`ResolutionChain.resolve()` takes `secret=` (breaking).** Code that resolves
  a vault value through `app.resolution_chain()` passes `secret=True`, and
  `resolve_section()` takes `fields={name: is_secret}`. Without them the vault
  is not consulted.
- **A secret is recognised the same way everywhere.** `Secret[str] | None`, also
  with a `validation_alias`, and a `json_schema_extra` function that sets
  `secret` were secret in some places and plain in others: `vault put` could
  refuse a field the job masked, or the terminal UI could show it.
- **`vault inspect` says when a stored entry matches no secret field.** It no
  longer reports that the vault would win for a field that is not marked secret,
  an address no field is declared at, or an entry of another environment. Code
  may still read such an entry, so it does not call it unused. `--json` gains
  `mismatch`, and `winning_source` is then `unknown`.

### Added — a vault secret at an address nothing declares

- **`func builtin vault put --group ADDRESS --field NAME --undeclared`** stores
  a secret for a job that decides the address while it runs and reads it with
  `Vault.read`. Two databases in one environment can now each have their own
  token. Without the flag an unknown group is refused as before, and the message
  names the flag. `[[vault_secret]]` takes `undeclared = true` for `vault sync`,
  and `resolve_vault_identity` and `vault_put` take `undeclared=True`. A field
  declared without a secret marker is refused either way. `vault share` does not
  send undeclared entries yet.

### Fixed — group paths with an underscore

- **`GroupOptions` with an underscore in its group works.** For
  `group="cloud_dev"` the group's flags were missing from `func cloud-dev` and
  `vault put` called the group unknown. The path is now canonical
  (`cloud-dev`), like a job's group. The discovery cache rebuilds once.
- **`Vault.read`, `vault inspect` and `vault remove` accept either spelling** of
  a group address. A read of `cloud_dev.d1` used to miss the entry stored for it.

### Fixed — `vault remove` with the name of a job that moved into a group

- **`vault remove --job d` removes the entry stored for `d`.** After job `d`
  moved into group `deploy`, the command deleted the live secret of `deploy.d`
  and kept the old one. A short job name is no longer completed to another job:
  when nothing is stored for `d` but `deploy.d` has an entry, the command
  refuses and names `--group deploy --job d`. In Python, `vault_remove` raises
  `VaultPathError` with reason `short_job_name`.
- **`vault inspect --job d` describes the entry of `d`** when there is one. It
  showed the entry of `deploy.d`. Without one, the short name still finds that
  job, and the answer names it.
- The configuration guide explains what to change when a job is renamed or moved.

### Fixed — `vault_remove` and the entry shared by all environments

- **In Python, `vault_remove` removes the shared entry only when asked for it**,
  with environment `base`. Asking for it used to remove the active environment's
  entry instead, and a target no code declares, given without an environment,
  could remove the shared one. `vault_inspect` asked for `base` now reports the
  shared entry too.
- **`VaultIdentity.environment` is `"base"` for the shared entry.** It was `None`,
  the same as when no environment was named, and the two compared equal. Stored
  keys do not change.
- `func builtin vault remove` behaves as before: it removes the entry of the
  active environment. To remove the shared entry of a job that no longer exists:

  ```console
  $ FUNCTUALIZE_ENV=base func builtin vault remove --job gone --field token --yes
  ```

### Added — release candidates

- **`vX.Y.ZrcN` tags publish a release candidate.** The tag sits on the same
  tree as the final, and the release workflow writes the candidate's version
  into the build, so the wheels, the binaries and `func builtin version` all
  say `X.Y.ZrcN`. The GitHub Release is marked as a prerelease, so
  `self update` never offers a candidate. Install one with
  `pip install --pre 'functualize[all]==X.Y.ZrcN'`.
- **A tag that does not match the tree is refused before anything is built.**
  That covers a tag for another version, version declarations out of
  lockstep, and a plugin floor that would not admit the release.
- **Every binary carries its own release's plugins.** The binary build pins
  every first-party package to the wheel built in the same run, and fails if
  the installed core is not the version being released.
- **The GitHub Release carries the wheels and sdists.** `SHA256SUMS` covers
  them as well as the binaries, and every file in it has a signed build
  provenance attestation (`gh attestation verify`).

### Fixed — inline TUI panel output

- **Plain `print()` output from `PANEL` jobs now appears in the inline TUI.**
  `FunctualizeInlineTUI` registers a single `PanelPrintCapture` print target
  for its lifetime (`stdout` and `stderr`) and opens a capture session around
  each `PANEL` job run inside `execute_job_sync`. Complete lines render live
  and residual partial lines flush before the run's status footer (`✓ Done`,
  `✗ Failed`, or `✗ Error`), rendered literally without Rich markup parsing
  and with `stderr` styled red in the same output pane.
- **Transient failures never switch capture off.** Opening or closing a
  capture session before the app starts, or encountering a single exception
  while writing to `#output-log`, no longer disables capture for later output
  or later runs. All output moves through a single FIFO outbox on the app
  thread with a bounded wait so a slow UI never discards queued output or
  allows newer writes to overtake earlier ones, and shutdown discards
  undeliverable output without hanging or raising.

### Fixed — release binaries

- **Apple Silicon builds on `macos-15`.** GitHub retired the `macos-14`
  runner, so the `aarch64-apple-darwin` build was cancelled at the start of
  the v0.5.0 release run.
- **One platform no longer blocks the others.** A cancelled build on one
  platform made the whole build stage read as cancelled, which skipped all
  seven binaries and the checksum file, so the v0.5.0 GitHub Release has no
  binaries. Each platform's binary now ships on its own, and `SHA256SUMS`
  covers the binaries that were built. Standalone binaries on 0.4.0 stay on
  0.4.0 until 0.5.1.
- **The release can be rehearsed.** A manual run of the release workflow
  builds every binary and `SHA256SUMS` and uploads nothing to PyPI unless
  asked to.
- **Changelog history restored.** A merge conflict on 2026-12-13 dropped the
  header and every version before 0.5.0 from this file. They are back, and the
  0.5.0 Bitwarden entry now gives the core range it actually ships with.

## [0.5.0] - 2026-12-15

### Changed — `functualize-secrets-bitwarden` is Tier 1

The Bitwarden plugin is now held to the plugin test standard's first tier.

- **Every refusal is named, and has a fix.** `bitwarden-sdk` 2.x raises a
  bare `Exception` for a malformed token, an unreachable server and a refused
  request, and `vault sync` used to report those as `bws: Exception during
  fetch`. They are now `BitwardenAuthError` or `BitwardenRequestError`, with
  the access token scrubbed from the message. The README maps every exception
  class the report can name to its fix.
- **A changed token is a different account.** `SecretsManagerProvider` keeps
  the client it built per access token and endpoints, so a token changed
  within one process authenticates again rather than answering from the
  previous account. **Removed:** `clear_client_cache`, which existed only to
  reset the module-level client this replaces.
- **Core range.** The plugin requires the functualize minor it is released
  with: `functualize>=0.5.0,<0.6.0` for this release line, where it accepted
  `>=0.1.0,<1.0.0`.
- **Examples.** `examples/vault_sync_journey` (sync through your `bw`, run
  offline) and `examples/refusal_guide` (every refusal and its fix; check a
  reference before syncing).
- The bwpm field-list message reads `notes, password, totp` rather than
  `notes , password , totp`.

### Added — `functualize.testing.FakeKeyring`

A Secret Service stand-in for tests: an OS keyring that is unlocked, locked,
empty, absent or failing, in this process or in a `func` child, without
touching the real one. Linux only. See `docs/api/testing.md` and ADR-047.

### Changed — single preparation gate, canonical script/class routing, and flag grammar (0.5.0)

- **Class jobs on the script door & retired legacy selectors:** Class-job methods
  now resolve through `func <file>.py <group> <method>` (`func jobs/db.py pg
  start-up`) with the same identity and config/vault scope as project mode
  (`tests/surfaces/test_script_class_job_door.py::test_canonical_c01_class_method_and_bare_refusal`).
  Retired non-canonical script selectors (`snake_case` Python names,
  `camelCase`, bare method names on class-job files) refuse exit `2` with
  canonical command guidance
  (`tests/surfaces/test_script_class_job_door.py::test_retired_file_selectors_refuse_with_canonical_guidance`).
  Re-sync secrets whose identity changed with `func builtin vault sync`.
- **Bare dual nodes execute when ready (`--help` to list):** Invoking a ready
  group/job dual node (`func deploy`) runs its own job; use `--help` for
  combined job + child listing
  (`tests/cli/test_group_dispatch_trie.py::test_a_duality_node_runs_its_job_when_ready_and_lists_on_help`).
- **Explicit missing-input opt-in (`PromptIfMissing` + `RunRequest.input_collector`):**
  Automatic ambient config/group prompting (`T45`) is retired. Unmarked missing
  inputs refuse upfront (`RunStatus.INVALID`, `BindRefusal`, zero body/factory
  side effects). Interactive collection requires `functualize.job.PromptIfMissing`
  on every missing target plus an explicit `RunRequest.input_collector`
  (`tests/engine/test_effective_input_preparation.py::test_ambient_collector_does_not_authorize_unmarked_missing_config`,
  `tests/surfaces/test_input_collection_adapters.py`).
- **Unique input ownership, flexible group-flag placement, and strict repeats:**
  One owner per effective wire/flag key (silent field-clash winners removed;
  unconsumed `group_option_values` refuse with `unused_group_option`). Group
  options are accepted at their declaring group, any deeper node, or after the
  job token (`tests/cli/test_group_dispatch_trie.py::test_nested_group_runs_its_job`);
  underscore group flags (`--dry_run`) refuse with a G-1 hint naming `--dry-run`
  (`tests/group_options/test_group_options_dispatch.py::test_underscored_group_flag_is_refused_with_canonical_hint`);
  conflicting scalar repeats refuse with `input_repeat_conflict`
  (`tests/cli/test_group_dispatch_trie.py::test_pd1_pd3_and_grammar_refusals_across_project_and_file_doors`);
  and G-3 usage-error wording is standardized by finding code (`unknown_option`,
  `option_misplaced`, `option_value_missing`, `input_repeat_conflict`,
  `surplus_argument`, `input_underscore_flag`).

### Deprecated — legacy grammar spelling helpers (PD-2)

- ``functualize.types.flag_aliases``, ``functualize.types.negative_aliases``, and
  ``functualize.types.match_group_flag`` are deprecated compatibility wrappers
  delegating to the single canonical spelling rule; internal callers and
  ``functualize.app.utils`` no longer re-export them. Use canonical hyphenated
  group flags on the command line (``--dry-run`` rather than ``--dry_run``).

### Fixed — one job identity through the script and project doors

Running a job by file now uses its registered canonical name when the file is
already discovered: for example, `deploy.ship_by_string` becomes
`ship-by-string`, and `rotate_keys` becomes `ops.rotate-keys`. Only a different
file claiming the same name is qualified; its name is canonicalized, so
`copy_of_deploy.ship_by_string` becomes `copy-of-deploy.ship-by-string`. Outside
a project, grouped jobs also take their canonical name: `provision_db` becomes
`infra.provision-db`, changing the environment prefix from `PROVISION_DB_` to
`INFRA_PROVISION_DB_`. Config sections and vault entries follow the new
identity. Values under old vault names are not migrated; re-sync the affected
secrets with `func builtin vault sync`.

### Fixed — terminal prompts answer by intent, once, for the run that asked

A `live: Live` job run as `func <job>` asked every prompt through one generic
line and handed the job the raw text: a select answered `2` returned `"2"`, a
multi-select one string, a secret was echoed, and Ctrl-D returned the default
labelled `cancelled`. The stdout surface and the kernel's stdin fallback now
answer from one shared table — a select returns the chosen choice's value,
unknown and disabled numbers are asked again, `rc.prompts.ask` returns the
table's response unchanged, and a secret is hidden before the question is
written and on every exit. See `docs/guides/interactivity.md` → *What an answer
means*.

Deliberate behaviour changes:

- On a multi-select, Enter accepts a declared default (`"default"`); `-` selects
  none.
- A select default that is not an enabled choice, or a multi-select default with
  any such item, raises `ValueError` before anything is shown.
- The stdin fallback no longer labels an empty confirm `user`, no longer returns
  the default for an invalid or disabled number, and a destructive confirm accepts
  `y e s`.
- The refusal when nothing may answer names the job, the question and the reason
  (`no terminal owner`, `terminal busy with another prompt`, or that the terminal
  cannot hide secret input), and never the default.
- Under `--emit-format json|ndjson` prompts and the live zone are on stderr and
  stdout carries only the document — including the live zone, which no longer
  captures the job's emitted document.
- Prompt authority belongs to the run: HTTP, MCP, Lambda and event-submitted runs
  never ask, even with a terminal in the process, and nothing nested under them
  gains it. A surface a run opens serves that run only.
- A second simultaneous terminal prompt resolves as busy instead of reading. On
  POSIX this also serializes prompts of separate processes on one terminal; on
  Windows the supported boundary is one application per process prompting at a
  time.
- `stdout_live_session` takes the run's request (`request=`) instead of choosing
  a stream itself.

### Added — `FakeKeyring.stored_key`

`functualize.testing.FakeKeyring` publishes the key it holds as a read-only
`stored_key` property — the hex key, or `None` when the keyring holds nothing.
It reads the state every process of a test shares, so a test can assert what a
run left behind after a `func` child or an in-process `activate()`, instead of
reading the fake's own files. It adds no writer: the fake still serves the key
it was built with and never accepts a new one. See `docs/api/testing.md` and
ADR-047.

### Changed — Jev decision provider becomes Tier 1

`functualize-decision-jev` now ships package-local tests, licence files, and a
runnable routing example. It proposes a declared choice; the gate still applies
its own thresholds and fallback. The provider reads the secret `[jev] api_key`
setting through the configuration chain (`JEV_API_KEY` in the environment),
instead of reading `OPENCODE_API_KEY` directly. Its default endpoint now targets
the System One service itself. Upgrading from `0.1.0` with an opencode key
requires setting `JEV_API_KEY` to that key and setting `JEV_ENDPOINT` to the
opencode endpoint. The package remains in the `all` extra and standalone binary.

### Fixed — redirected streams cannot answer terminal prompts

Terminal-dependent prompt collectors now refuse a required answer when either
standard input or standard output is redirected, including a terminal command
whose output is piped. Declared defaults still apply without reading input, and
collectors explicitly marked headless may still answer.

### Fixed — AI configuration examples name the files their readers use

The AI and domain SDK guides and the Pydantic AI plugin README now place
provider selection in the framework settings file — `[tool.functualize]` in
`pyproject.toml` first, `.functualize.toml` second, and the `pyproject.toml`
table winning where both declare settings in one directory — and model
settings in `config.base.toml`. They name the four `AI_*` spellings read by
the application configuration chain (`AI_MODEL`, `AI_MAX_TOKENS`,
`AI_BUDGET_USD`, `AI_TIMEOUT_SECONDS`) and state the two readers of provider
selection: boot-time selection has no environment spelling, while the AI
plugin's `AIConfig` accepts `AI_PROVIDER` through the same application
configuration chain the other four spellings come from. A booted-project test
checks the documented examples.

### Fixed — runtime store documentation names the file read at boot

The workflow, hosting and SQLite plugin guides now place `[runtime_store]` in
`config.base.toml`. Putting that table in `.functualize.toml` left the document
store selected even when the guide appeared to choose SQLite. The workflow
guide also names the environment overlay and `RUNTIME_STORE_URL` spelling.

### Fixed — `ai: AI` and `tasks: Tasks` are injected

With `functualize-ai-pydantic` or `functualize-tasks-local` installed, a job
that declares `ai: AI` or `tasks: Tasks` now receives one. Before this release
both parameters were always refused: boot chose a provider for each domain, and
`func domains list` reported the choice, but nothing loaded the provider. The
published `travel_plan` example was refused before any model call. Injection
now works the same through `func file.py job`, through `func job` from a
project, and through a `FunctualizeApp`, on cold and warm boots.

- **Selection.** A single installed provider is selected automatically. With
  several installed, `[ai] provider` / `[tasks] provider` chooses one. With
  several and none chosen, or with a configured name that is not installed,
  nothing is selected and a warning names the key. Nothing falls back to a
  provider the project did not choose.
- **Refusals say what to do.** A refused parameter names the package to install
  (`functualize-ai-pydantic`, `functualize-tasks-local`), the
  `[<section>] provider` key to set, or the configured name that is not
  installed. Every call exits nonzero with that reason.
- **`Tasks` is bound.** `functualize-tasks-local` now provides `Tasks` itself,
  not only the `TaskProvider` behind it.
- **Every boot loads an installed provider, and pays nothing for AI until a job
  asks.** That includes installs made through the `all` extra.
  `functualize-ai-pydantic` binds `AI` as a singleton factory. The provider, its
  `[ai]` config, `pydantic_ai`, and the in-memory-budget advisory on stderr all
  arrive with the first job that declares `ai: AI`. Importing the plugin no
  longer builds a pydantic model, which used to make pydantic load `logfire`. A
  provider that fails to build now fails that call, rather than leaving `AI`
  unbound.
- **`PydanticAI` is no longer a DI binding of its own.** Declare `ai: AI`.
  Binding the concrete type would need its class at boot, which is the import
  cost above; nothing in the repository declared it.
- **Examples.** `functualize-tasks/examples/todo` takes an injected `Tasks`
  instead of constructing `MockTasks()` inside the job, and
  `functualize-ai-pydantic/examples/travel_plan` has a test that runs the
  documented command offline (`AI_MODEL=test` selects PydanticAI's `TestModel`).

### Changed — `functualize-secrets-aws` is Tier 1

The AWS plugin is now held to the plugin test standard's first tier. Its
tests and examples run in CI on Python 3.11, 3.12 and 3.13 against a local AWS
emulator pinned by digest, with no real account and no skipped test.

- **Examples.** `examples/vault_sync_journey` (sync a Secrets Manager secret
  and a `SecureString` parameter, then run offline) and
  `examples/check_references` (check a reference and its overrides before
  syncing).
- **A mistyped override is refused.** An unknown query key such as
  `?porfile=` raises `UnknownOverrideError` naming the closest known key,
  instead of being ignored.

### Fixed — `functualize-secrets-aws` ships its type information

The `functualize-secrets-aws` wheel now carries the PEP 561 `py.typed`
marker that its `Typing :: Typed` classifier already promised. Type checkers
used to skip the installed package (mypy: `import-untyped`) and treat
`SecretsManagerProvider`, `ParameterStoreProvider` and the rest of its API as
`Any`; they now check code against its annotations, so a project that imports
it may see type errors that were hidden before.

### Changed — `functualize-secrets-aws` costs nothing until it syncs, and names every failure

- **No boot cost.** Installed but unused, the plugin used to import boto3 on
  every `func` command, `func --help` included, because core loads remote
  providers at boot: about 170-250 ms. boto3 is now imported only when
  `func builtin vault sync` fetches a value, and loading the plugin takes about
  10 ms.
- **A failed sync says what failed.** `vault sync` shows only the exception
  class of a failed entry, so each failure now has its own:
  `CredentialsNotFoundError`, `SsoSessionExpiredError`, `RegionNotSetError`,
  `EndpointUnreachableError`, `AccessDeniedError`, `UnknownOverrideError` and
  `BinarySecretError`, beside `InvalidReferenceError`, `AccountMismatchError`
  and `SecretNotFoundError`. The README's failure table gives each one's cause
  and fix. **Breaking:** a binary secret now raises `BinarySecretError`, which
  is not an `InvalidReferenceError`.
- **A value's own `?profile=` is honoured with no default credentials.** Such a
  value used to be skipped as "not ready — its credentials are not present in
  the environment", and an expired SSO login was reported the same way.
  `is_ready()` now only asks whether boto3 is installed; credential problems
  are reported per value. The `RemoteProvider` protocol's docstring now allows
  this: where a provider's credentials come from is the provider's business.
- **Assumed-role credentials are cached per provider, not per process.**
  **Breaking:** the module function `clear_credential_cache()` is now a method,
  `SecretsManagerProvider().clear_credential_cache()` and the same on
  `ParameterStoreProvider`; two apps in one process no longer share a cache.
- **Debugging.** `func --log-level DEBUG builtin vault sync` prints botocore's
  wire log, which includes secret values and the access key id. This is
  unchanged and now documented in the plugin's README.
- **Published-plugin bar.** A new README, two runnable examples
  (`vault_sync_journey`, `check_references`), and tests that run against a
  pinned local AWS emulator and fail rather than skip in CI.

### Fixed — Bitwarden package typing marker

The `functualize-secrets-bitwarden` wheel now includes `py.typed`, so type
checkers can use its annotations after installation as its `Typing :: Typed`
classifier promises.

### Fixed — `functualize-tasks-local`'s example and Quick Start run again

The plugin's `examples/todo_local` example and its README Quick Start imported
`functualize_state`, the package ADR-022 retired, so the example failed at
collection and the Quick Start raised `ModuleNotFoundError`. Both now use the
app's own substrate: a small to-do script builds `LocalTaskProvider` over
`FunctualizeApp(...).substrate`, runs one process per command, and the list
persists between them in the `tasks` document (`.functualize/tasks.json` on
the default filesystem substrate). The README prints that script unchanged, and
the example's test fails if the two drift. The README no longer claims a
dependency on `functualize-state` or a `tasks:` key prefix; the provider stores
every task in one document.

### Fixed — the Usage Modes guide documents the HTTP route the server serves

`docs/guides/modes.md` told readers to `POST /jobs/deploy/run` with the job's
parameters as the whole body; the HTTP adapter answers that with `404`. The
guide now shows the route it serves, `POST /jobs/<name>/execute`, where
`<name>` is the job's name as `GET /jobs` lists it (`deploy.run` for a grouped
job), and the request envelope: the job's parameters under `arguments`, beside
`group_option_values`, `scope_id` and `force`. It also says that the HTTP
adapter is started from Python: installing `functualize-http` adds no
`func serve` command. No code changed.

### Fixed — a Lambda event with a key the adapter does not read is refused

`functualize-lambda` used to pass the legacy event
`{"job": "greet", "kwargs": {"name": "Old"}}` **silently**. It answered
`200 Success` and ran `greet` with its *default* arguments, so the caller's
values were dropped and nothing in the response said so. A typo such as
`argumnets`, or a field the adapter never reads, such as `run_tags`, was dropped
the same way.

Both handler shapes, `LambdaAdapter.run` and `make_handler(job)`, now accept
only `job`, `arguments`, `group_option_values`, `scope_id` and `force`. An event
carrying any other top-level key is refused, and the job does not run:

```json
{"statusCode": 400, "status": "Invalid", "body": null,
 "error": "Unknown event key 'kwargs'. Job arguments go under 'arguments', for example {\"job\": \"greet\", \"arguments\": {...}}. Accepted keys: arguments, force, group_option_values, job, scope_id."}
```

This is the response the engine already gives an unknown *argument*.

**Behaviour changes:**

- A wrong-typed envelope field is the caller's fault, so it moves from `500` to
  the same `400 Invalid`. Examples are `arguments` that is not an object and
  `scope_id` that is not a string. A falsey wrong type such as `"arguments": []`
  or `"group_option_values": 0` used to be read as "not given" and ran the job
  with its defaults. It is now refused the same way. `null` still means "not
  given".
- A thin handler wired directly to an AWS trigger, such as an EventBridge
  schedule, now refuses that trigger's own event. Before, it ran the job with its
  defaults. Give the target a constant input of `{}` or `{"arguments": {...}}`.

An exception raised by the run itself is still `500`. The HTTP adapter is
unchanged. The Lambda docs and examples now show only the `arguments` envelope.

### Fixed — app-injected AI offers scoped jobs with inherited group options

An app-injected `ai.run(prompt, tools=scope)` now offers matching app jobs
without requiring `job_registry=`. When the app's discovery cache contains
group declarations, each job tool includes inherited group options as optional
inputs, matching `func builtin info schema` and MCP. Explicit
`job_registry=[]` still selects no job tools. Directly constructed AI and
contextless `ToolScope.to_tool_defs(registry)` retain descriptor-only schemas.

### Changed — the skill router evaluation follows the release's plugin version

The release renumbers `functualize-decision-jev` to 0.5.0, and that version is
part of the hermetic comparator's identity. The v1 and v3 corpus locks re-pin
that one digest; nothing the comparator measures changed. The four shipped skills
keep `metadata.version: "0.4.0"`, the version corpus v3 was frozen under, because
the lock digests every `SKILL.md` whole.

### Removed — `FieldDescriptor.type_annotation` and its `type` alias

**Public API removal.** `functualize.types.FieldDescriptor` no longer has a
`type_annotation` field or the `type` property that aliased it. Read
`FieldDescriptor.contract` instead: the `ParameterContract` discovery decided
for the parameter, whose `display` is the type as declared, `shape` the value
shape, `verdict` what kind of input it is, and `json_schema` the published
schema. Construct a `FieldDescriptor` without `type_annotation=`. The discovery
cache stores each field's type only in its contract and is rebuilt once.
Pre-release: no deprecation path.

### Changed — every parameter is one kind of input on every surface

Discovery decides once whether a job parameter is a caller input, a
wire-only input, a config field, something the framework supplies, or refused,
and the command line, completion, the TUI, `info schema`, MCP, HTTP and Lambda
all read that one decision, on cold and warm boots and under
`from __future__ import annotations` alike. See *Which parameters are inputs*
in `docs/guides/jobs-discovery.md`. Visible consequences:

- an absent optional list arrives as its declared default, `None` for
  `= None`, where it used to arrive as `()`;
- a list marked `Option()` or `Arg()` arrives as a `list`, where it used to
  arrive as a `tuple`; a `tuple[T, ...]` arrives as a `tuple`;
- a value sent over MCP, HTTP or Lambda is converted to the declared type
  (`"7"` for an `int` arrives as `7`, a UUID string as a `UUID`), and one that
  does not convert is refused with the argument's name, where it used to
  reach the job as sent;
- a `dict[str, T]`, a `set[T]` or a fixed `tuple[A, B]` parameter is a
  wire-only input: MCP, HTTP and Lambda accept it, and on a command line a
  required one is a usage error naming those surfaces;
- a parameter of a shape nothing can supply — a union, `object`, an unmarked
  class with no provider, `Secret[str]` as a plain parameter, a
  positional-only parameter, conflicting CLI markers — refuses its job at
  discovery instead of misbehaving at call time; the job stays listed and
  every call is refused with the reason.

### Changed — MCP tools register from the published schema and report failures

Each job's MCP tool now carries the job's published input schema directly; no
function is generated and compiled for it, so no job or parameter name can
stop `func mcp serve` from starting. A call that is refused (missing, unknown,
injected or non-converting argument) or a run that fails returns
`isError: true` with the reason, where it used to return `isError: false`
with no reason. `func mcp schema --format typescript` renders a choice by its
JSON type, so an integer choice set reads `1 | 2`, not `"1" | "2"`.

### Changed — the AI tool scope offers the same inputs as every other surface

`functualize-ai`'s `ToolScope` publishes each job tool's parameters from the
job's published input schema, and a plain function's from the same signature
classification a job uses, instead of its own type map. A job without inputs
publishes an empty object schema rather than `{}`, and a plain function's
injected parameter is no longer offered to the model.

### Fixed — type labels and gate schemas no longer depend on a cached string

`func builtin info`'s per-parameter `type` is the declared type, so an optional
or secret config field reads `str | None` or `Secret[str]` rather than `str`.
A workflow gate tool's argument schema publishes each argument's real JSON
type after a warm boot, where every argument read as a string. An optional
boolean group option accepts its `--no-` spelling mid-path, as the command
line renders it.

### Fixed — a refused call is one usage line, never a traceback

A call the job's declaration does not admit (a missing, unknown, injected or
non-converting argument) now ends with one `Error:` line and exit code 2 on
the command line, on cold and warm boots alike. Calling a job whose parameter
was refused at discovery prints that refusal, naming the job, the parameter
and the remedy, whatever arguments were given.

### Fixed — the published input schema is the parameter's contract

`func builtin info schema` and the MCP tool schema now publish each job
parameter exactly as discovery classified it. Lists are arrays, integers and
dates carry their real types, and an `Enum` default appears on a cold boot as
on a warm one. A parameter the framework injects, or one refused at discovery,
is no longer published as a required string. A job's inherited group options
appear in `info` as they do over MCP.

### Changed — every call binds at one door before the job runs

Every surface's values now pass one binding step in the engine, before
dependency injection and before `PRE_EXECUTE` hooks:

- a job declaring `**kwargs` no longer receives unknown keys: they are refused (B-26);
- middleware: a registered `str` provider no longer turns a middleware `str` parameter into
  DI (F-21);
- a `FromStep` parameter is not a caller input: it is published on no surface, and a caller
  key naming it is refused (B-1);
- a refused call (unknown, missing, non-converting, or injected key) ends `Invalid`, not
  `Failure` with a `TypeError`, including at a workflow launch (B-26);
- a job whose config model nests a model or a `dict` is refused at discovery and ends
  `Invalid` on every call (B-8, F-29);
- an explicit value for an injected parameter is refused (B-30).
- an unannotated parameter binds as text on every surface, including in-process calls;
  a non-text value is refused unless the job declares its intended type (B-24).

### Fixed — secret config defaults stay out of command help

The live job command now uses the same sanitized config contracts as cached
commands. A default marked secret by its type or by JSON schema metadata no
longer appears in `--help`; non-secret defaults remain visible.

### Fixed — repeated group flags and SmartBar readiness follow declared arity

Group options declared as repeatable now keep every supplied value before a
job path is reached. The SmartBar reads the rendered command's flag spellings
and the parameter contract's arity, so a boolean flag no longer consumes the
following positional argument while checking whether a command is ready.

### Fixed — TUI commands parse the same arguments as the CLI

The inline TUI now parses a job's arguments with its rendered Click parameters.
Repeated list flags retain every value, invalid arguments receive the CLI's
usage error, and the SmartBar writes repeated and typed values back to the same
command text. Injected parameters are filtered by their contract verdict.

### Fixed — completion and the SmartBar offer exactly the flags `--help` shows

Shell completion and the TUI SmartBar now read a job's flags from the same
rendered command that parses them. A hidden option is no longer offered, a
short flag and a `--no-` spelling appear as they parse, and a repeatable flag
stays on offer after its first use. The SmartBar's positional hints follow the
command's own argument order.

### Fixed — integer choices are published and accepted as integers

A job parameter declared as `Literal[1, 2]`, or as an `Enum` whose values are
integers, now publishes `{"type": "integer", "enum": [1, 2]}` in its input
schema. Before, it advertised the strings `["1", "2"]`, which are not the
declared values. On a
command line the choices are still spelled `1` and `2`, and the job receives
the value or member it declared. A choice set mixing types, or holding a
`bool`, a `float` or `None`, is refused at discovery with the remedy: use an
`Enum` whose values are all `str` or all `int`. The discovery cache is rebuilt
once, because its format version moves to 28.

### Fixed — a refused injected parameter is reported once, on every boot

A parameter the framework fills — a capability such as `Log`, a `FromJob`
input, or a `GroupOptions` injection point — now keeps its declared contract
on the job's cached record. A declaration the framework refuses there, such as
`Annotated[Log, Option()]`, is reported once at boot as
`UnsupportedParameter`, on cold and warm boots alike. Before, the contract was
dropped together with the parameter, so boot had nothing to report it from.
No command line, completion or published schema changes. The discovery cache
is rebuilt once, because its format version moves to 27.

### Changed — one Click renderer for declared job inputs

Job commands, plugin callbacks and cached group options now render their CLI
parameters from the contracts recorded at discovery. Required options stay
required, list and variable-length tuple options accept repeated flags, and
durations accept ISO 8601 spellings with a usage error for other text. A live
Enum job still receives its member; conversion moves to the binding door in a
later change.

### Fixed — optional job parameters receive CLI flags

Parameters declared as `X | None` or `Optional[X]` now accept the same CLI
input as `X`, including distinct absent, positive, and negative states for
optional booleans.

### Changed — project settings files tag runs, through every door

A project can now tag every run started inside it: `[run] tags` in each
selected project settings file (`[tool.functualize.run] tags` in
`pyproject.toml`) joins the run-tag sources between the global config and
`FUNCTUALIZE_RUN_TAGS`, farthest file first and nearest last, so a nested
project overrides its parent key by key and `root = true` ends the walk, as it
does for every other setting. Before, a project `[run] tags` list was accepted
and ignored. A malformed item, or a key repeated inside one file, is refused
with exit 2, naming the file and the item, before any job module is imported —
for every `func` command, `builtin` ones included.

Runs that enter through an application now carry the same defaults: the HTTP
and Lambda adapters, the MCP run tools, the TUI and inline TUI, event
submission and workflow control. They still take no tag input; a `RunRequest`
built in Python can pass `run_tags`, which override the defaults per key. A
normally booted application resolves its defaults once, right after loading
`.env` and before importing any plugin or job, so a bad tag stops the boot; one
built with explicit static wiring stays free of file reads while it is
constructed and resolves them on its first run, which fails before it opens.
`run.tags` is no longer offered as an ordinary resolved setting. Recorded as an
amendment to
[ADR-040](contributor/adr/040-run-tags-are-an-observation-fixed-when-the-run-opens.md).

### Added — a job can read a group's secret from the local vault with `Vault.read`

A job that only learns at run time which target it is working on can now ask
for that target's credential: declare `vault: Vault` (from `functualize.job`)
and call `vault.read("cloudflare_dev.d1.main", "api_token")`. It returns
`Secret[str]`, masked in every rendering. The entry is chosen by the same group
lookup config uses — the active environment's exact group, then its nearest
ancestors, then the shared slot in that order — and the first stored entry
wins. When nothing is stored the call raises the new `VaultEntryMissingError`;
when the chosen entry exists but cannot be opened it raises
`VaultEntryUnreadableError` or `VaultDecryptionError` and does not try a
weaker candidate. All three are exported from `functualize.app.vault`. The
read never substitutes an environment variable, config file or default, never
contacts a provider (`vault sync` still does that), and adds no CLI, MCP or TUI
input. Ordinary config resolution is unchanged: a config field whose vault
entry is absent still resolves from the next source. See *Reading a group's
secret from a job* in `docs/guides/configuration.md`.

### Added — share vault entries with a teammate through a one-time link

`func builtin vault share` seals entries of this project's vault into one link
that anyone holding it can redeem, without an account; `func builtin vault
redeem <link>` stores them into the same project's vault on the receiver's
machine, and `func builtin vault show <link>` previews a share without using
it. Entries are chosen with `--entry group=…[,job=…][,field=…]` (a group alone
takes its whole subtree), `--all`, or an interactive checklist. A share belongs
to the sender's active environment (`FUNCTUALIZE_ENV`) and is redeemed into the
same one. Before using the link, `redeem` checks everything it can — a project
to store into, a way to confirm, the share still live, the matching
environment, a vault key — and refuses with the link still usable. Entries the
receiver already has, or that `vault sync` wrote, are replaced only when chosen.
`--print-only` and `--dotenv PATH` write the entries under the environment
variable names a run reads, without storing them. See
`docs/cli/vault-share.md`. A value `--dotenv` cannot write intact — one
containing `${`, which the dotenv reader substitutes at load time — is refused:
that entry is left out of the file, the rest are written, and the run exits 3
with `dotenv_interpolated` after the one-time link is spent, so the remedy is a
fresh share.

### Fixed — `FUNCTUALIZE_ENV=base` addresses shared vault entries

A direct `func builtin vault put` under `FUNCTUALIZE_ENV=base` stored the entry
for an environment named `base`, which no other environment consulted, while a
`config.base.*` declaration of the same entry was shared. `base` is the shared
slot: such an entry is now stored shared and serves every environment, and
`put`/`remove` report it as `base`.

### Fixed — the message-hygiene identity arm reads prose, not code

**Contributor-facing; no runtime behaviour changes.** The identity arm
substring-matched the deny-list against every line of the PR title, the PR body
and the commit log exactly as written, with no exemption for code. A change that
integrates a provider therefore could not describe itself: naming its own
modules, paths and model ids in a commit message failed the check, and on one PR
that was seven findings of which every one was the provider's own file name — not
an author, which is the only thing this arm exists to refuse.

The arm now matches each line against a view with fenced code blocks, inline code
spans, path tokens and code-file tokens removed, while the violation it reports
still prints the original line. A block opened and never closed is not treated as
code: the text is a whole commit range, so an unterminated fence would otherwise
exempt every later commit, and the check fails closed instead. The read is
deliberately narrow: a prose `Generated by X` is still refused, and the trailer,
tracker-key, tracker-URL and identifier arms are untouched — they still read
every line as written, so a key or a run id inside a fenced block is refused
exactly as before. No deny-list value, workflow, job name or `::error::` shape
changes.

### Fixed — `root = true` ends the project for every source, setting, job config and state lookup

A nested project that declared `root = true` stopped only its settings merge.
Its ancestor's jobs, libraries, plugins and declared directories still loaded
and ran, the TUI settings resolved the ancestor's `[cli]`/`[tui]` values, an
ancestor's `config.base.toml` filled keys the nested file omitted, and a root
without its own `.functualize/` adopted its ancestor's: the ancestor's
convention plugin ran, and its runs, scopes, cache and vault were the nested
project's. Every upward search now stops at the nearest `root = true`,
inclusive — job and library sources, the settings list, job-config discovery
and layering (including from an explicit `--config-directory` inside a root),
and the `.functualize/` lookup. A root without a `.functualize/` is standalone,
keyed by its own directory from every subfolder. `func builtin config path`
lists every layer resolution uses, including `.functualize/.functualize.toml`
and the layers found above a subfolder, and lists no file above a
`root = true`. Projects with no `root = true` are unchanged;
the user-wide config, environment and CLI keep their precedence.
**Migration.** If you relied on an ancestor's sources under `root = true`,
delete `root = true`, or keep it and declare the shared path in the root's own
file (`jobs_directories = ["jobs", "../.functualize/jobs"]`). If the root used
its ancestor's `.functualize/`, its state and vault now start empty and the
ancestor's are untouched: create `.functualize/` in the root, copy the
`runs.json`/`scopes.json` you want, run `func builtin data clear`, and
`func builtin vault put` (or `vault sync`) each secret again. See
*Project boundaries and `root = true`* in `docs/guides/configuration.md`.

### Fixed — stale workflow events cannot enter a new holder's log

The walk log subscriber now appends directly to the selected store's scope log
with the walker's held generation. A late event from a superseded walk is
fenced out, including when the scope changes hands before the append commits.
Scope identity and generation are routing fields and no longer appear in the
stored event payload; the subscriber no longer issues an empty state write to
route the event.

### Fixed — unknown settings keys are visible in configuration reports

`func builtin config path` annotates unknown keys with their file and a
suggestion when one is close; `func builtin info --json` and `info all --json`
include `config.unknown_keys` with the same findings. A typo no longer makes
a file appear to have contributed a setting it did not supply. Diagnostics
leave resolution and exit codes unchanged. `[run]` is a declared settings
section: `[run] tags` is accepted, and any other `[run]` key is reported the
same way.

### Fixed — a settings table in a job config file is reported, not silently ignored

A top-level table in a `config.*.toml` job config file that names a settings
section, such as `[shell] program = …` in `config.base.toml`, is now reported
as a `ReservedSectionName` discovery failure. The report names the file and
the document the table belongs in (`.functualize.toml [shell]`, or
`[tool.functualize]` in `pyproject.toml`). It appears in
`func builtin info --json` `discovery_failures` and under
`func builtin config path`. The table still merges into the job chain as
before; nothing fails. A job or group named after a settings section is
reported the same way and still registers.

### Changed — framework settings share one resolution chain

`root = true` now stops the project-file walk for the CLI, settings panel,
inline TUI, and surface gate. `config path` lists the global location first,
then project locations from farthest to nearest; `✓ used` means a file
contributed an effective setting, while `○ found` includes a root-only file.
Global unknown-key warnings moved from startup stderr to `config path` and
structured `info` output.

`[shell] program`, `[shell] sudo_password`, and `[plugins] strict` are read
from framework settings documents (`.functualize.toml`,
`[tool.functualize]` in `pyproject.toml`, or global `config.toml`), not from
`config.*.toml` job files. Their environment variables are now
`FUNCTUALIZE_SHELL_PROGRAM`, `FUNCTUALIZE_SHELL_SUDO_PASSWORD`, and
`FUNCTUALIZE_PLUGINS_STRICT`, replacing `SHELL_PROGRAM`,
`SHELL_SUDO_PASSWORD`, and `PLUGINS_STRICT`. The previously documented
`FUNCTUALIZE_SUDO_PASSWORD` was never read and is removed from the docs.

`extra_directories` keeps its top-level and `[discovery]` file spellings, but
its environment variable is now `FUNCTUALIZE_DISCOVERY_EXTRA_DIRECTORIES`;
`FUNCTUALIZE_EXTRA_DIRECTORIES` is no longer read. The PEP 723
`[tool.functualize] skill` field is rejected as unknown; no consumer ever
used it. Applications declare settings at construction instead of registering
them through the CLI module.

### Added — run tags label every run and filter the run log

A run can carry `key:value` tags from three sources, merged per key with the
later winning: `[run] tags` in the global config, the
`FUNCTUALIZE_RUN_TAGS` environment variable, and the repeatable global
`--run-tag` flag. The merge happens before boot; a malformed or duplicated tag
is refused with exit 2 before any job runs. A child run (a workflow step, a
dependency, an `rc.invoke` child) carries an exact copy of its parent's tags,
and tags never reach the job's arguments, its `RunContext` or its cache key.
Every run record and every `run list` / `run show` / MCP row now carries a
`run_tags` map (`{}` for older records), `func builtin run list --tag KEY:VALUE`
filters on every given tag exactly, and the SQLite store gains schema
revision 5, a `run_tags` table whose rows are fixed once the run opens. Tags are
stored in plain text: never put a secret in one. Recorded in
[ADR-040](contributor/adr/040-run-tags-are-an-observation-fixed-when-the-run-opens.md).

### Added — jobs declared as methods of a class

A **job class** is a `pydantic.BaseModel` decorated with `@job`. Each public
method is one job, named `<group>.<method>`, so a subject's verbs can be
declared instead of bound by a hand-written plugin:

```python
@job(group="pg")
class Postgres(BaseModel):
    host: str = "localhost"

    def start(self, sh: Shell) -> None: ...
    def stop(self, sh: Shell) -> None: ...
```

The class's typed fields are the configuration of every one of its method jobs,
and all of them read one section — the class's group — through the resolution
order a config-model parameter already uses. A `Secret[str]` field resolves
through the vault under that same group. The instance is built once per run
from the resolved configuration, and never during discovery, `--help`,
`builtin info` or completion. Tags merge outward — the method's own
`@job(tags=…)`, then the class's, then `JOB_TAGS` along the MRO — and `JOB_TAGS`
must be annotated `ClassVar`, because a plain annotation makes it a
configuration field instead.

Two rules bound the form. An abstract class is never a job class: it produces
no job and no group, and if it carries its own `@job` discovery records a
finding naming it and its unimplemented methods rather than dropping the opt-in
silently. And `@job` is not inherited — each concrete class opts in with its own
`@job(...)` and so names its own group; a subclass without one is not a job
class, even when its base is.

A name a job class shares with another definition is refused rather than
silently won. When either claimant is class-derived, neither definition
registers: invoking the name exits `2` with a message naming both definitions
and their files, `builtin info` reports it under discovery failures,
`builtin info jobs` lists it as a row, and the rest of the project boots and
runs. Collisions between two plain functions keep the rule they have today.

The guide is `docs/guides/job-classes.md`; `docs/guides/subjects.md` now
declares its subject class in this form. `examples/standalone/job_classes_lab`
is the runnable version, including a class job whose name collides with a
function.

### Added — checked child results and opt-in captured output

`JobResult.raise_for_status()` returns the same result when the job did its
work and otherwise raises `JobFailedError` carrying the child's result, name,
status and underlying exception. The error is exported from
`functualize.types`. An invoked child can now use `capture=True` to return its
`Stdout.emit()` values and `Stdout.write()` payloads in the result's `emitted`
and `writes` metadata tuples instead of writing them to stdout. Capture does
not pass to grandchildren; an invocation without capture keeps its existing
output and result behavior. Recorded in
[ADR-036](contributor/adr/036-checked-invocation-and-capture.md).

### Changed — invocation failure hooks follow the shared failure set

`INVOKE_FAILURE` now fires for a child ending in `TIMEOUT`, `CANCELLED` or
`UNKNOWN`, as well as `FAILURE` and `REFUSED`. Hook subscribers may receive
these additional statuses. The checked result and `Invoke.parallel` use the
same failure set.

### Added — gate answers are durable, evidenced, and delivered at least once

A gate's question and every answer it collects are now first-class records on
the selected store: the request carries the causal identity of the walk that
opened it (run, workflow, step, generation), and each candidate carries its
resolver class and channel, schema identity and version, payload hash,
supersession, and evidence stored by reference plus digest — never as bytes.
Every acceptance records the decision that made it: the policy identity and
version, and the exact candidate ids it observed. The `answer`/`resume`
commands, `--wf-input`, and the MCP gate tools all address the store selected
by `runtime_store.url`; with SQLite selected, nothing reads `scopes.json`.
On a store with a durable outbox (SQLite), the accepted answer, its decision
and its effect intent commit in **one** transaction, and the intent is
delivered to the registered receiver **at least once** — redelivered after a
crash between delivery and acknowledgement, recovered by the next boot, and
applied exactly once by a receiver that deduplicates on the intent's
`idempotency_key`. A plugin registers a receiver for the `gate.accepted`
topic with `app.extensions.register_effect_receiver(...)`; registering one
declares that the project's store must have a durable outbox, and boot
refuses the document store with the setting to change. `Notify` keeps its
record-first, at-most-once rule and is documented as deliberately not the
outbox. The decision is ADR-034; a runnable receiver ships in
`examples/plugins/effect_receiver/`.

### Added — `FromStep` reads a step's result or a gate's answer wherever it is written

`FromStep("x")` used to work only in a gate tool's bound arguments; on a step
job's parameter or the workflow epilogue it was silently ignored, so a step
after a gate could not read the gate's answer. It is now one declared read of
the walk's own record — a step's result or a gate's answer — in all three
places: a step parameter, the epilogue body and a gate tool binding. A read
never runs anything and never consults a fingerprint; `FromJob` is unchanged.

Boot refuses an unknown node, a node the graph does not order before its
reader, a gate binding that names its own gate, and a parameter declaring both
`FromJob` and `FromStep`, each with a message naming `FromStep('<node>')`, the
parameter and the reader. At run time a node a conditional branch skipped
yields the declared default, and with none the run fails with
`FromStepUnavailableError`; so does a read from a job running outside a walk.
Two deliberate changes: a gate-tool binding whose node has no record used to
resolve to `None` and now fails with that error, and
`func builtin workflow resume` prints the epilogue's return value when the walk
completes. Recorded in
[ADR-034](contributor/adr/034-fromstep-reads-the-walk-everywhere.md).

### Changed — an interrupted effecting step stops in doubt instead of re-running

`Step(job, effecting=True)` now writes an `attempting` record before its job
runs. A resume that finds one — the runner died between the effect and the
record's completion — stops the scope `blocked` at the derived gate
`<step>-in-doubt` and never re-runs the job without a decision; the step is
exactly-once once that decision is made. The gate's answer schema is
`{"outcome": "ran" | "did_not_run"}`, with an optional `value`, answered
through the existing gate surfaces. `ran` completes the step without calling
the job; `did_not_run` permits the next attempt, and a later interruption
opens the question again. Steps that declare nothing replay exactly as
before. A workflow that declares an effecting step digests differently: a
scope parked under the old digest is refused on resume with the existing
graph-changed error, once, when the declaration first changes.
Recorded in [ADR-035](contributor/adr/035-an-interrupted-effecting-step-stops-in-doubt.md).

### Fixed — a fused resume input records on the runtime store and advances

An expiry guard left over from the runtime-store cutover refused a fused
`func builtin workflow resume <scope> --input '{...}'` on a project that
selected the SQLite runtime store, answering `workflow_not_found` for a scope
that exists. The documented contract — `answer` records; `resume` advances,
the fused call doing both — now holds on every store: the fused input is
recorded through the runtime input port (`OPEN -> ACCEPTED -> CONSUMED`) and
the walk runs the remaining steps. The same fusion holds on the MCP
`resume_workflow` tool. The `workflow_not_found` outcome for a present
relational scope is gone by design; an unknown scope still returns it.

### Fixed — every shell surface prints the command you can type, and warns about a job-name collision

A grouped job has a dotted identity (`suite.inventory`) and a command path
(`suite inventory`). Several surfaces printed the identity where a person
needed the path, so a copied line failed: the "Did you mean" hint
(`func suite.inventory`), a leaf's usage line (`Usage: inventory [OPTIONS]`),
the non-TTY `func` listing, and in the TUI the SmartBar's completions, a job
picked from the browser and recent presets. They now print the path (usage
lines with the program name), and a printed line runs as shown. Surfaces that
already spaced a name by replacing its dots (the blocked-run resume line, the
TUI's browser rows, pre-flight header and refusal hints) take the path from
the job instead, so a dot inside one job's own name (`tools.lint`) is no
longer split into two words.
**Breaking:** the shell walks groups one word at a time on both `func` and an
app's own entry point. `func suite.inventory` is refused with a hint naming
`func suite inventory`. Programmatic references keep the dotted identity:
`rc.invoke`, `deps=`, `FromJob`, `[aliases]` targets, state keys, MCP tool
names and `--json` output.
`func --help` now lists the project's top-level jobs and groups beside
`builtin`, and still prints for a project that fails to load. The TUI
navigates groups from the discovered jobs even when no `GroupOptions` are
declared. `functualize.types.CommandPath` and `JobDescriptor.command_path`
expose the path to application code.
When two functions normalize to one job name, one of them still runs, and
the collision is still a warning. It is now shown wherever the command is:
one stderr line before the job runs, under the command in group help and
`builtin info jobs`, and on the TUI's browser row and pre-flight panel. The
line names both functions, both files, and the one that runs. In
`builtin info jobs --json` the affected row gains a `collisions` array; its
`name` and the existing `discovery_failures` objects are unchanged.

### Changed — a workflow scope shows its recorded route on every store

`func builtin workflow show` and the MCP `get_workflow_state` /
`list_workflows` tools now report what a walk decided, not only what it ran. The
projection carries two objects: `branches` holds the conditional choices and
`failure_routes` holds `OnFailure` routes, a route to `END` reading `"END"`. The
text form prints `Branches:` and `Failure routes:` on every `show`, `-` when
empty, so an empty map is no longer indistinguishable from a route that was
never read. Entries appear in the order they were recorded.

Relational projects now show their recorded branches; they previously reported
`{}` for every scope. Documents projects keep the same records but read them
differently: failure routes move out of `branches` into `failure_routes`, and the
internal notification markers are no longer listed. A script that read
`branches["publish\u0000onfailure"]` should read
`failure_routes["publish"]`; the NUL-delimited key was never documented. What is
recorded, `workflow_branches` and `scopes.json` are unchanged, with no migration:
records written after this change are stored in recording order, and existing
records keep the order they were stored in.

Store authors implement `WorkflowReader.branches`, one bulk read of a scope's
decision records, checked by `run_baseline` as `record branch and branches`. A
store that implements the port and omits it is non-conformant. On a store that
cannot list a scope's records, every operator surface now refuses instead of
reporting `{}`: CLI exit `2` with an `Error:` line naming the store and the
missing member, MCP error code `scope_store_unreadable`. That reaches the
`--wf-show` flag surface and MCP `resume_workflow`, which previously answered
with a traceback or `workflow_not_found` for a scope that existed.

Node names may no longer contain NUL: `Step`, `Gate` and `AgentStep` refuse it
with `ValueError`, beside the existing empty-name refusal, because the decision
key already uses NUL as its separator.

Recorded in
[ADR-038](contributor/adr/038-operator-surfaces-read-decision-records-in-bulk.md),
which links ADR-033 (a walk's scope I/O goes through the selected store) and
ADR-025 (the engine owns what a transition means).

### Changed — scoped vault entries resolve by address and environment

`vault put`, `inspect`, and `remove` accept a group address, a leaf job, or a
group with a leaf job: `--group deploy --job web --field token`. A dotted
`--job deploy.web` is refused with the split spelling. `[[vault_secret]]`
declarations use the same `group` and `job` fields. Stored keys include the
environment selected by the app; base declarations use a shared key. For a
group field, reads try the active environment at the exact address and each
ancestor, then the shared entries in that same order. A job field stays exact.
Existing three-part v2 keys remain readable as shared entries.

`vault list` and `inspect` show stored or resolved identity and environment
without decrypting secret bytes; `put` and `inspect` identify whether the
active environment was selected or defaulted. `remove` deletes the exact
active-environment key. Sync fetches only base and selected-overlay
declarations; job runs still read the local vault offline. This extends the
earlier scoped-identity change described below.

### Fixed — a step longer than one lease period no longer loses its walk's lease

A walk renewed its lease only between nodes, so a step running past the
300-second lease let the lease expire under it and a second runner could
claim the walk mid-step. A per-walk heartbeat now renews the lease when the
walk starts and every 60 seconds after, during a step and while the end is
reported, and is stopped and joined before the claim is released. A stale
generation supersedes the old walk; a transient storage failure is retried at
the next interval. An in-process step is still never forcibly interrupted.
One limit is accepted, not closed: a renewal whose own durable write stalls
past the lease (more than 240 seconds at the default settings) lands already
expired, so a second claim is possible while the first step still runs.
Generation fencing rejects the old runner's stored writes, but effects
outside the store can repeat.

### Fixed — a second SQLite walk in one process cannot take a live lease

Two walks in one process use the same runner identity. SQLite previously let
the second claim replace the first walk's still-live lease, advancing the
generation and fencing the first walk during its step. An ordinary second
walk is now held until the lease expires, as on the document store. A forced
takeover and a claim after expiry still advance the generation.

### Fixed — a changed group option re-runs a cached job instead of replaying the previous result

A job's freshness key was computed from its resolved config plus the caller's
explicit arguments. A `GroupOptions` parameter is neither: it is injected, and
it resolves against the group's config scope rather than the job's config
model. So `func demo --target a scan` followed by `--target b scan` skipped
the second run and handed back the record written under `a`, and a `FromJob`
consumer under `--target b` received the value `scan` recorded under `a` —
exit 0, nothing reported. The reader side (`FromJob` lookups, the dependency
pass, `func builtin why`) reconstructed the same option-blind key, so reader
and writer agreed on a key that was wrong for both.

The resolved group options now hash into the key as their own payload field,
whichever layer supplied them — flag, vault, environment, config file or
default. A changed option misses the record and re-runs; the same resolved
value hits it and skips, as before. Every reader derives the key through the
same resolver, using the option layer its own run carries, so a `FromJob`
consumer never receives a value recorded under a different option value. Jobs
that declare no `GroupOptions` parameter keep byte-identical keys, so their
existing records still match; jobs that do declare one miss once, deliberately,
because their previous records could not tell option values apart.

### Fixed — a group option reaches the job's dependencies

A command group's option given on the command line reached the invoked job
but not the jobs it declares as dependencies, so in `func demo --target b
deploy` the dependency of `deploy` resolved its `GroupOptions` as if the flag
had never been passed. The group's option map is now passed into
every declared dependency request, so a dependency resolves the same group
option as the invoked job at every depth, with command-line values still
taking precedence over the environment. Workflow steps and explicit
invocation children keep their existing boundary. The group-options guide
documents the dependency behaviour.

### Changed — `ToolScope.approval_required()` gates tool calls

`approval_required()` was documented as a safety control, but nothing consumed
it: a tool the user marked as needing approval ran ungated. Approval is now
enforced at the one point every in-tree agent path crosses, the
`functualize-ai-pydantic` tool translator. The gate is called as
`gate(tool_name, args, ToolCallContext)` and only a return of exactly `True`
admits the call; with no gate, every call to a gated tool is refused. A refusal
is a tool result, `Tool call refused: approval required for '<name>'.`, the
agent loop continues, and `AI_TOOL_CALLED` reports `status="denied"`. A gate
that raises ends the run with its own exception on `AI.run`,
`run_agent_loop` and `run_with_history`.

Approval follows each tool, not the combined scope: `a.approval_required(g) + b`
gates only `a`'s tools, applying approval twice requires both gates, and a tool
reached through both a gated and an ungated filter is gated. **Plugin API:**
`ToolDef` gains `requires_approval: bool = False` and `approval_gate`
(appended after `config_class`), and `ToolCallContext` is a new public type in
`functualize_ai`.

### Fixed — the shell skill reference teaches a form the capability accepts

The shipped skill's shell reference showed `sh("ls -la")` as the common case —
the one form the capability refuses, a bare raw string with neither
`shell=True` nor template parameters. It now teaches the list form
(`sh(["ls", "-la"])`), and the raw string only with `shell=True` or template
parameters, and says why a bare string is refused. No runtime behaviour
changes; the skills test suite now resolves every `sh(...)` example the
shipped skills show against the capability's own command-form rules.

### Fixed — decorated run middleware executes around jobs

Run middleware registered with `@app.hooks.run_middleware`, with or without a
priority, now uses the same execution chain as
`app.hooks.register_run_middleware`. Both forms wrap job runs in priority order,
and middleware inspection reflects the chain the engine actually runs.

### Fixed — a warm-cache parallel batch no longer fails to materialise a module

Two jobs living in the same module, run concurrently through
`invoke.parallel` on a warm cache, could race on first use: the lazy
import wrapper inserted the module's directory into `sys.path`, imported,
and removed it with no process-wide guard, so one job could read the
module while the other's import was still in flight and fail with
`JobMaterializationError` — either because the directory had been removed
underneath it, or because it saw the module before the import had bound
the job it wanted. First materialisation of the wrapper's import region is
now serialised across the process with a re-entrant lock, so both jobs of
a shared module always materialise. Cold boots, single-job batches and
batches spanning different modules keep their results, and
`sys.path` is left exactly as found on success and failure alike.

The first guard still held a separate proxy mutex while importing arbitrary
module code. If that import materialized another proxy while a second thread
held the other proxy mutex, both threads could wait forever. First
materialization now uses the process-wide re-entrant import mutex as its sole
guard, including publication of the callable, so nested materialization has
one lock order. Already-materialized calls retain their fast path.

### Fixed — written Unicode job names resolve to their registered jobs

Python applies NFKC normalization to identifiers before a job is registered.
A name written with a character Python rewrites now resolves through `invoke`,
`invoke_parallel`, the CLI, dependencies and config-file sections. For example, a function
written `job_aaǆ` registers as `job-aadž`; both spellings reach it.

String-set job or group names containing such characters may change identity.
The warm discovery cache rebuilds at version 22. Persisted job state is not
migrated, so an affected job re-runs once under its new name.

### Fixed — a workflow parked on the SQLite store resumes in another process

With `runtime_store.url = "sqlite:"`, only a walk's claim used to reach the
relational store; its steps, branches, position, state and event log still went
to the legacy document records. A walk could therefore not finish on the store
it had selected: its lease release looked in the wrong place, it stopped as
superseded, and a second process could not pick up a workflow parked at a gate.

Every write and read a walk makes now goes through the selected runtime store —
claim, entry, renewal and release, each completed or failed step, branch and
failure-route decisions, the body's return value, the gate request and its
answer, `State` inside a step, and the walk's event log. A workflow parked at a
gate on SQLite resumes in another process, from another directory, and runs to
its end; the cross-process durability test that recorded the gap as an expected
failure is now an ordinary passing test. Document-store projects write the same
files they wrote before.

The SQLite schema gains revision `0002` (`0002_step_record_metadata.sql`): three
columns on `workflow_steps` (`result_kind`, `result_type`, `effecting`), so a
step record keeps what the document records always kept. It is forward-only and
additive, and boot applies it to a version-1 database automatically.

### Changed — workflow operators follow the selected runtime store

With `sqlite:` selected, `func builtin workflow list`, `show`, `cancel`
and `reclaim`, and their MCP counterparts, now use the relational workflow
records. The job's `--wf-resume` flag reads that same scope and records gate
input in the relational input tables, so a second process can continue a
parked walk. Document projects keep their existing operator behavior.

### Added — the SQLite runtime store is selected by configuration, not by installation

Installing `functualize-substrate-sqlite` used to choose storage: the plugin
offered a substrate at boot, and every document of every project quietly moved
into `state.db`. The plugin now registers one URL scheme, and configuration is
what selects it:

```toml
[runtime_store]
url = "sqlite:"
```

`sqlite:` is the project's own `state.db` (`.functualize/state.db`, or the XDG
cache keyed by project id); `sqlite:///abs/path.db` is absolute, and
`sqlite:rel/path.db` is relative to the project root. A `sqlite://host/…` form
is refused — SQLite is a local file, and the store's profile now says plainly
that one machine is what it reaches (`multi_machine=False`). With nothing
configured, every store stays where it is today.

The store writes the runtime ports as relational tables in revision `0001` —
runs and attempts, workflow scopes, steps and branches, scope state, input
requests and candidates, the outbox, artifact references — and hands boot a
`SQLiteSubstrate` on the same file, so the freshness ledger and shell history
live beside runtime truth instead of falling back to the filesystem.
`functualize-sqlite-import` moves a project's existing runtime documents into
that schema offline: it backs the file up first, verifies what it wrote, and
refuses the whole import if any record is illegal.

Three behaviours change with it:

- **A selected store that cannot start aborts boot.** An unopenable file, a
  revision that does not apply, a file whose legacy runtime documents were
  never imported, and a `runtime_cutover` marker that cannot say which store
  owns the file each stop boot with a named error and the remedy. Nothing falls
  back to the document store and no weaker store is substituted, because a
  silent downgrade is the failure mode the store profile exists to make
  impossible. The `runtime_cutover` marker also settles the question the old
  guard got wrong: a database created by the store is not mistaken for one
  whose documents still need importing.
- **With nothing configured, a store file can still refuse.** If a `state.db`
  already holds this project's runtime data, boot stops and says so rather than
  coming up on the document store with that data unread.
- **`[plugin.substrate-sqlite] db_path` is gone.** The location is part of the
  URL (`sqlite:///abs/path.db`, `sqlite:rel/path.db`), and the plugin no longer
  reads the setting, so a config file that still carries it moves nothing.

### Added — the `bwpm://` provider, for the Bitwarden Password Manager vault

`functualize-secrets-bitwarden` now registers a second provider beside
`bws`: `bwpm`, which reads the normal Bitwarden **Password Manager** vault —
the product Vaultwarden reimplements — through the user's own `bw` CLI,
driven as a subprocess. Where the Secrets Manager provider speaks to machine
accounts through the vendor SDK, `bwpm` consumes what the user has already
set up: a signed-in, unlocked `bw` session (`$BW_SESSION`). It never logs
in, never prompts for a master password, never handles 2FA, and never
persists a session — the key reaches the child only through the inherited
environment, never a `--session` argument, a log, an error message or the
vault. The `bw` binary is a runtime dependency of this provider alone, and a
missing binary, a signed-out vault and a locked session are three distinct
refusals, each naming the state it found. The provider adds no Python
dependency.

References take the form `bwpm://<item>/<field>`: the item by uuid or exact
name, the field never defaulted — one of `password`, `username`, `totp`,
`notes`, `uri`, or a custom field as `field:<name>`. An unknown field, a
query string, an ambiguous item name and a valueless field all refuse rather
than resolve quietly. `totp` stores the seed, never a generated code — a
code in the vault would silently expire. Because server selection stays
with the `bw` CLI's own configuration, `bwpm` works against a self-hosted
Vaultwarden as-is, which makes it the project's first self-hosted-friendly
secret source; the plugin README documents the grammar, the refusal table,
the session-expiry operational reality, and which product each scheme
speaks.

### Fixed — a job's own exception is one line, not a framework traceback

A job that raised printed the whole call stack: the console script, the CLI
dispatcher, click, the adapter and the executor, with the author's message as
the last of about forty lines. It now prints one line on stderr and exits 1,
the code the table already gave it:

```
$ func boom
Error: RuntimeError: boom
```

The class is named without its module, so a job module imported from the
discovery cache no longer shows up as `_functualize_sync_.<stem>_<id>.DemoError`.
`--log-level DEBUG` brings the full traceback back, on `func` and on a
project's own entry point alike.

Only the job's *own* exception is shortened, and the engine decides which
one that is at the single call that runs the job function. It compares the
exception object itself, never its type or message. Anything else still
prints its traceback: an exception raised by execution middleware, by a hook
or by the framework. That keeps the traceback for a functualize bug, which is
what whoever reports it needs. One limit: an exception raised inside a
capability the job calls (`invoke`, `sh`) and not caught by the job leaves
through the job's own call, so it counts as the job's.

Unchanged: `click.ClickException`, `Abort` and `Exit` raised by a job are still
rendered by click; a closed pipe is still a quiet exit 0; a config validation
failure is still a panel and a missing value still a one-line usage error, both
exit 2. `--emit-format` still governs stdout only, so a failed job writes
nothing there whatever the format.

### Fixed — an optional Stdin parameter no longer hangs or overruns its default on a silent pipe

An optional `Stdin` parameter used to block forever when stdin was a pipe
carrying nothing yet — `sleep 30 | func s` hung until the writer died — and
an empty stream (`func s < /dev/null`) wrote `""` over the parameter's
default. Resolution now reads stdin only when it is a pipe that already
carries data or has reached end-of-stream: a silent pipe resolves nothing
here and now, an empty stream is read and found empty, and in both cases the
parameter's default is what the job receives. The two "nothing there" shapes
stay distinguishable in the reader's own accounting (the first is never read,
the second is read and found empty), and a deliberately empty flag —
`--data ""` — is still an explicit value that wins over the default. Real
piped data passes through unchanged, multiline and UTF-8 included, and the
rule is the same on the agent-run path's `StdinCollector`. Streaming a
`list[...]`- or `Iterator[...]`-typed parameter stays the documented opt-in
to waiting: those parameters read the stream to end by design.

### Changed — failed parallel children now fail an ignoring parent

`Invoke.parallel` collects every child result, then raises by default if a
child failed. The error names each failed input position, job and status, and
chains the first available cause. A parent that ignored the returned list used
to finish green even when a child failed; it now fails instead.

Callers that handle failures themselves can pass `raise_on_failure=False` to
receive the complete result list in input order. `rc.invoke_parallel(jobs)`
keeps the raising default. The top-level `func builtin parallel` command still
reports every child because it uses the opt-out internally.

Unchanged: the batch deadline returns promptly without waiting for running
worker threads to finish.

### Fixed — `self update` on a standalone binary can verify a release again

Every standalone update since 0.2.2 was refused with
`functualize-<target>.tar.gz is not listed in SHA256SUMS`. The release
workflow wrote the checksum file with `sha256sum ./*`, so each line named its
asset `./functualize-<target>.tar.gz`, and the updater compared against the
bare name. Nothing was ever installed unverified — the refusal is the
fail-closed path — but nothing could be installed at all.

Both sides changed. The release workflow now writes bare names
(`sha256sum *`), which is what the updater in the 0.2.2–0.4.0 binaries can
match: those binaries update by reading the *next* release's file, so this
release is the first they can update to. And the updater now accepts every
name `sha256sum` writes for an asset — `<asset>`, `./<asset>`, `*<asset>` and
`*./<asset>`, as `sha256sum -c` and both install scripts already did — and
nothing wider: `dir/<asset>` or `other-<asset>` is still "not listed", and a
differing digest is still refused with both digests named.

### Changed — one arity per pre-boot flag, and one exit code for a wrong value

Every flag `func` reads before boot is boolean or value-required — never
value-optional. `--emit-format` and `--perf-report` used to take their value
optionally: a token after them outside the valid set was left standing as the
*command*, so `func --emit-format shortcut` with a broken `[aliases]` entry
reported the flag's valid set while the alias error — the setting actually at
fault — stayed hidden outside command position. Both flags now require their
value; the token after the flag is its value, whatever it spells, and no
command or alias lookup happens in value position. The alias error is
reachable exactly where the alias is a command (`func shortcut`,
`func --emit-format json shortcut`).

A missing value is a usage error for **every** value-required flag, not only
the two: `func --emit-format` and `func --config-directory` exit 2 with
`Error: --emit-format requires a value: one of {auto, json, ndjson, none, raw}.`
and `Error: --config-directory requires a value.` respectively — the
accepted-values clause names its table when the flag has one. A known global
flag in the value slot (`--force`, `--help`, `--version`) means the value is
missing rather than swallowed: `func --emit-format --force greet` and
`func --emit-format --version` exit 2, and the version fast path stays silent
for the latter. An unrecognized dash token and a negative number remain value
candidates.

**Breaking, named rather than glossed:** an invalid value is exit 2 for the
whole value-required table. `--emit-format` and `--perf-report` keep exit 2,
and `--log-level BOGUS` / `--discovery-depth abc` move from 1 to 2 — any
script that tested for `1` there sees the change. Command-position errors are
untouched (`func bogus` is still exit 1). Spellings that relied on the
lookahead — `func --emit-format greet`, `func --perf-report hello` — are now
invalid-value usage errors rather than runs.

The app's own `--emit-format` is value-required too: `main.py --emit-format
emit` gets Click's `Error: Option '--emit-format' requires an argument.`
(exit 2), and `func --help` renders `--emit-format TEXT` with the accepted
values in the description instead of the `[auto|json|ndjson|none|raw]`
bracket that advertised an optional value. `OPTIONAL_VALUE_VALID_SET` keeps
its transitional name; the rename is a separate follow-up.

### Changed — vault secrets have explicit group and job identities

Vault entries now use `(scope, target, field)`: a group option and job config
field with the same names are separate secrets. `put`, `inspect`, and `remove`
require `--field` and exactly one of `--group` or `--job`. Their old positional
form is removed. Only secret-marked group options and job config fields are
eligible; ordinary function parameters remain invocation inputs.

Provider sources are declared in `[[vault_secret]]` blocks with `group` or
`job`, `field`, and `source`. Inline `provider://reference` values in secret
config fields are rejected. `vault sync` checks declarations across files
before fetching, reports each failed entry, and does not replace a direct
entry with a provider value. Group and job secrets share the order runtime
override → explicit CLI value → vault → environment → config file → default.
Runs read the local vault without contacting providers.

Custom configuration sources must accept the scoped `Source.get` contract;
third-party implementations using the former two-argument method need an
update.

The public lifecycle functions in `functualize.app.vault` change the same way.
`vault_put`, `vault_inspect` and `vault_remove` take a
`VaultIdentity(scope, target, field)` where they took a dotted
`"<job>.<field>"` string, so `vault_put(app, "report.token", value)` becomes
`vault_put(app, VaultIdentity("job", "report", "token"), value)`. Import
`VaultIdentity` from `functualize.app.vault`, or build a checked identity with
`resolve_vault_identity(app, job=..., field=...)` (or `group=...`). Their
reports carry the identity rather than a dotted path. A string argument is not
accepted.

This changes the vault format without migration. An old store is refused with
the instruction to run `func builtin vault clear`; clear works without a key.
Reprovision direct values and run `vault sync` for provider entries afterward.
JSON refusal reasons include `scope_required`, `unknown_group`, and
`vault_format_unsupported`.

### Changed — credential plugins join the release upload; AWS becomes opt-in

The release workflow now includes `functualize-secrets-aws` and
`functualize-secrets-bitwarden` in the PyPI upload. AWS is no longer in
`functualize[all]`: install `functualize-secrets-aws` separately for the
`aws-sm://` and `aws-ssm://` providers. The standalone binary bakes `[all]`
and therefore no longer includes those providers by default; add them with
`func builtin plugin install functualize-secrets-aws`. Bitwarden remains
outside `[all]`.

### Changed — the deferred credentials plugins are renamed with a secrets prefix

The two credentials plugins were renamed before their first release:
distribution and directory `functualize-aws` became
`functualize-secrets-aws`; `functualize-bitwarden` became
`functualize-secrets-bitwarden`. Their import packages changed from
`functualize_aws` and `functualize_bitwarden` to `functualize_secrets_aws`
and `functualize_secrets_bitwarden`.

**Neither package had been published to PyPI at the time of the rename**, so
no released artifact, index name or install instruction changed. The URL
schemes `aws-sm://`, `aws-ssm://` and `bws://`, the `functualize.remote_providers`
entry-point group and its keys, and the provider class names stayed the same.
The release workflow still excluded both distributions from its PyPI upload at
that point.

### Fixed — the secret scan no longer fails a pull request for another branch's finding

The `gitleaks` job checked out every branch at full depth and then ran
`gitleaks detect --source /repo` with no commit range, so it walked all of
them. One fixture on one feature branch therefore failed every open pull
request: the reported commit was not in that pull request's diff, and nothing
the pull request could do would make the check pass.

A pull request is now scanned as the range it adds — `merge-base(base,
head)..head`, the two-dot form of the three-dot range `git diff` uses — so a
finding the pull request itself introduces still fails it. A push to `master`
and the weekly schedule keep the full-history scan they always had. The range
is resolved in its own step and the job fails if it cannot be, because
`gitleaks` reports a range `git` cannot resolve as a **clean scan of zero
commits** and exits `0`; silently covering nothing is worse than either
scanned outcome.

### Added — hermetic evaluation of the decision router

A frozen corpus of 40 routing scenarios can now be replayed through the
hermetic router, a frontier comparator and a deterministic baseline under the
same gate, rule and fallback. The evaluation harness records failures as data,
checks the corpus lock before a run, and produces reproducible metrics,
provenance and a boundary recommendation from the recorded ledgers. The corpus,
method and report commands are documented in
`contributor/reference/hermetic-evaluation.md`; measured runs remain outside
the repository. The recommendation still requires a maintainer decision.

### Changed — the vault key is read from an unlocked keyring with or without a terminal

A run that needed a stored vault secret used to get it in a terminal and be
refused the moment stdout was piped, captured by an agent's shell tool, or
served over stdio MCP — with a message that said no key existed and offered to
delete the entry. The OS keyring was consulted only when stdin and stdout were
both terminals, which also blocked a silent read of a keyring the developer
had already unlocked.

Now `$FUNCTUALIZE_VAULT_KEY` still wins when set and nothing else is touched;
otherwise the keyring is read **regardless of terminal**, and always
**silently**: an unlocked keyring answers, a locked one is refused at once —
**a run never raises an unlock prompt and never waits on one**. (A run that
raised a prompt and then went away — a timeout, Ctrl-C, an agent stopping its
child — can crash the keyring service on some desktops and lock every keyring
the user has.) Unlock first, with the desktop's keyring manager or
`func builtin vault unlock`. The key is resolved **lazily**: only a run that
opens a stored vault entry asks for it, so an unrelated job, `--help` and
completions never touch the keyring, even in a project with a vault; and a run
asks the keyring at most once. A refusal (exit `3`) now says which of
*locked*, *did not answer*, *no keyring*, *cannot be read without a possible
prompt*, *nothing stored* or *wrong key* happened and gives the next step, in
words that name no keyring product; where the key may still exist it never
suggests `vault remove`, `vault clear` or — for a typed-in entry —
`vault sync`. `vault put` and `vault sync` read the same way. The keyring is
read through a small adapter per platform (Linux Secret Service, macOS
Keychain, Windows Credential Manager); any other `keyring` backend is not read
by a run, because it cannot be proven silent. Linux is verified on a real
desktop; macOS and Windows are checked in CI on real runners but not yet
confirmed on a user's own machine. `VaultKeyProvider.get_key` must now never prompt, and
`interactive()` means "needs a person at a terminal"; the keychain provider
returns `False`. Recorded as an amendment to ADR-016 §5.

Three behaviours move with it:

- A config section holding a stored entry that cannot be opened now
  **refuses** at that entry. Listing a section needs no key any more, so the
  entry is no longer silently left out of the section.
- The `remote_first()` warning that no vault key is available is no longer
  printed at start-up. It is printed once, at the first declared-remote value
  that falls through — the first moment the key is needed — and an app whose
  values all come from env or files no longer prints it at all.
- `func builtin vault init` no longer unlocks a locked keyring. It reads and
  stores silently like everything else, and on a locked keyring it refuses
  (exit `3`, `key_locked`) and points at `func builtin vault unlock`. A
  `keyring` backend that cannot be used silently is refused too
  (`key_unverified`) — a key stored where no run can read it would only look
  like a working setup.

### Added — `func builtin vault unlock`, the vault key state, `[vault] keyring_timeout`

- `func builtin vault unlock [--json]` is the one command that asks the
  keyring to unlock. It waits, with no deadline, for the keyring's own dialog
  to be answered or cancelled, and says whether the keyring was already
  unlocked, has just been unlocked, or has nothing to unlock on this platform
  (exit `0`); or why it ended without a key — `cancelled`, `no_prompt`,
  `key_locked`, `no_keyring`, `key_not_stored` (exit `3`). The first interrupt
  while the dialog is open only warns; a second stops waiting. It never prints
  the key. The reasons are carried by `VaultKeySourceError.reason` (whose old
  `key_unavailable` spelling now means `no_keyring`) and the new
  `VaultKeyUnavailableError.reason`; a second interrupt raises
  `UnlockAbandonedError`.
- `functualize.app.vault.vault_key_state()` says whether a run would get the
  key now — unlocked, locked, unknown, no keyring, or not applicable — without
  prompting, unlocking or reading the secret, within about 250 ms.
  `func builtin vault status` prints it as `Key state:` and adds `key_state` to
  `--json`, and the inline TUI shows it on the status bar.
- `[vault] keyring_timeout` in `.functualize.toml` or the global config, or
  `$FUNCTUALIZE_VAULT_KEYRING_TIMEOUT`, bounds a keyring that does not answer at
  all (default `30s`); it never applies to a locked one. An invalid value warns
  once and the default is used. A `FunctualizeApp` built outside `func` can
  pass `ConfigSources(vault_keyring_timeout=...)`.
- `functualize.plugin` exports `VaultKeyProbe`, `KeyAvailability` and
  `VaultKeyUnlocker`, for a key provider that can say whether a read would
  prompt, or be asked to unlock.

### Added — hermetic router: a declared fallback and the decision as evidence

A decision can now name the option its gate takes when no proposal is
accepted: `ChoiceDecision(..., fallback="human_review")`. A gate with a
fallback is walked `decision` → `resolve` and never blocks at the router — a
weak proposal, a rate limit or a missing provider is answered by the existing
`resolve` rung with the fallback, and the walk follows that branch. The
fallback must be one of the options and must complete the answer alone; a
default on the decided field is now refused at import, because it would
bypass the decision. The fallback joins the graph digest. Gates without one
behave as before.

The decision rung now records its evidence beside its verdict: one
`decision-evidence/1` mapping with the state's digest (never its text), the
rule's digest and thresholds, the provider and model, the proposal and
distribution, the provider's own confidence (still never read by the rule),
the verdict, any failure, the latency and the token counts. Only the gate
writes it; `gate_draft(...)` shows it as a candidate's `evidence`. The new,
**provisional** `decision_record(store, scope_id, gate)` in
`functualize.app.utils` reads one routed gate back as a single record —
route, who took it (`decision`, `fallback` or `person`) and, when the
fallback answered, why the decision did not. Two runs on the same input can
still route differently; the record makes that visible rather than
preventing it. Monetary cost is not recorded — only token usage.

A reference workflow, `examples/standalone/hermetic_router/`, routes requests
to four branches with a `human_review` fallback, and its tests run it with a
fake provider and with none.

### Added — decision gates: a provider proposes, the workflow decides

A workflow can declare `Gate(decide=ChoiceDecision(...))`: a decision provider
proposes one of the options the workflow lists for one field, reading the
recorded result of a step the workflow names, and the workflow's own
`accept_at` and `min_margin` decide whether the proposal is taken. The
provider's confidence score is recorded and never consulted. Anything short of
acceptance — a weak proposal, a rate limit, a provider error — blocks the gate
for a person with the proposal and the thresholds in `blocked_reason`, and never
retries or waits. Which options need a person is the workflow's choice, made by
routing those branches through a second gate; an option routed straight to an
effecting step runs on the provider's answer alone. The declaration is checked
at import (the field must be a `Literal` or `StrEnum` whose values equal the
options), and the rule is part of the graph digest, so a parked walk refuses to
resume under a changed rule.

The strategy is `decision`, the fifth name `Gate(strategy=...)` accepts, and a
decision gate is walked as `decision` → `prompt` → `resolve`. Walked gates now
receive the walk's step results in `GateContext.workflow_context`. The
provider vocabulary (`DecisionProvider`, `ChoiceRequest`, `DecisionResult`,
`DecisionProvenance`, `DecisionFailure`, `DecisionUnavailableError`) and
`DecisionGateResolver` are exported from `functualize.plugin`, and
`ChoiceDecision` from `functualize.workflow`, all **provisional**. The first
provider is a new, experimental plugin, `functualize-decision-jev`, which needs
`OPENCODE_API_KEY` and reads `[jev]` (`model`, `endpoint`, `timeout_seconds`).
Core never imports it.

### Added — gate answers retain their recorded resolution

Workflow gate drafts and answers now include a payload-free `resolution` view
with the request identity and each candidate's source, order, outcome and
evaluation detail. Strategy attempts and submitted answers remain readable as
recorded candidates across resume and reopen, without revalidating an earlier
answer. `deposit_gate_input` now returns `gate_already_answered` for a request
that has already accepted an answer instead of replacing that answer.

### Fixed — a gate answers to the name it was declared with

A gate declared `Gate(name="approve_refund", ...)` parks the walk under its
canonical node name `approve-refund`, and the public answer path now resolves
the reference the same way before it touches anything: `approve_refund`,
`approveRefund` and `Approve_Refund` all reach the one gate, on every surface.
Naming a gate the scope does not have now **raises** the new
`GateNotFoundError` (carrying the scope, the reference and the gates that do
exist) from `answer_gate`, `gate_draft`, `deposit_gate_input`,
`resume_scope(gate=...)` and the scope-and-gate form of `resolve_gate` —
previously a returned error dict, and from `gate_draft`/`deposit_gate_input`
a misleading `gate_unresolvable` whose message was an `AttributeError` text.
The survey paths keep their envelopes: the gate-only form of `resolve_gate`
and `list_scopes(blocked_on=...)` return their existing "no workflow is
waiting" and empty-row answers rather than raising. The CLI and MCP results
are unchanged in code — the verbs still print an `Error:` line and exit 1,
and the tools still return `gate_not_found`, now with the gate list — and
result `gate` fields carry the canonical spelling (`approve-refund`), not
what the caller typed.

### Fixed — a `perf_budget` red now says what load it ran at

**Contributor-facing; no runtime behaviour changes.** `tests/conftest.py` skips the wall-clock
budgets only above 2.0 runnable processes per core, and below that a shared host still turned
them red with no code cause: a serial `-m perf_budget` run at 0.55–0.7× of 6 cores read
`boot.total` 614 ms against its 500 ms budget in one run of three, and passed on the idle host.
Nothing in the red said so, so every reader had to guess, and a red people have learned to
guess about is one they learn to discount.

The skip did not move. A serial pytest alone puts a 2-core CI runner near 0.5×, so skipping
there would stop the budgets in the one place they are enforced. Instead every `perf_budget`
failure carries the host's 1/5/15-minute load, core count and per-core ratio, read when the
assertion fails, as a `perf_budget host load` section and again in a summary section that
`--tb=line` and `--tb=no` still print. Above 0.5× the note says the load may explain the red and
to re-run it serially on an idle host; at or below it, that load does not explain it. The red
stays a red either way, and an idle run still asserts every budget: `11 passed`.

### Fixed — the task-graph check read the checkout, not the range

**Contributor-facing; no runtime behaviour changes.** `contract-diff-carries-task-graph`
(`.github/scripts/verify_spec_task_graph.py`) is meant to answer one question about a pull
request's range: did any of its commits carry a `.spec/features/<name>/tasks.md` with a parseable
`## Task Dependency Graph`? Before looking at the range it surveyed the *working tree*, so a
committed `src/functualize/**` change with no graph was refused, and the same base/head invocation
passed — `OK: the branch tip carries …` — once an **untracked** `.spec/features/*/tasks.md` sat in
the checkout. CI's checkout is normally clean, which kept this from biting there, but a check whose
answer depends on files outside the range it names is not checking the range.

Every answer now comes from commit objects. The graph is looked for in the tree of each commit of
`merge-base(base, head)..head`, the head commit included, so an untracked, staged or locally edited
`tasks.md` counts for nothing and a checkout that no longer holds the head's graph refuses nothing.
Three neighbouring holes closed with it: a `tasks.md` whose graph arrived in a later edit (rather
than in the commit that added the file) now counts, matching the write-time gate; only
`.spec/features/<name>/tasks.md` is the artifact — `subtasks.md` or a `tasks.md` one directory
deeper, which the hook never accepted, no longer satisfy the check; and the gated-path test is asked
of the committed path against an empty directory, so a local symlink can no longer resolve a changed
`src/functualize/**` path out of the gate. A `git` that cannot be started now refuses with *could
not run git …; nothing was checked* instead of a traceback. The changed paths are read NUL-delimited
and without rename detection (`git diff --name-only -z --no-renames`): git's default output quotes a
name holding a non-ASCII byte, a quote, a tab or a newline, so a committed `src/functualize/café.py`
with no graph arrived as `"src/functualize/caf\303\251.py"` and passed as *no contract-bearing path
changed*, and a `git mv` out of `src/functualize/` was listed by its destination only. Both now
refuse, and a name that is not valid UTF-8 is gated and printed escaped rather than dropped.
`.claude/rules/spec-workflow.md` no longer says such a diff "is refused at the merge": the check
reports the failure on the pull request, and it blocks the merge only once the context is registered
as required in the `master` ruleset.

### Fixed — the Jev probe's sentences claimed more than its assertions

**Contributor-facing; no runtime behaviour changes.** Six places in the capability probe
(`tests/jev_probe/`) printed a claim its own assertion did not carry. That is the failure this
instrument exists to catch in someone else's numbers, so it is worth naming exactly which
cells were doing it:

`B2`'s cell read *"confidence never exceeded max(probabilities) in this run"* over an assertion
that the two ever *differed* — a run whose `confidence` was the larger number would have
printed that sentence beside a negative gap, with the row green. `B3` is named for two
properties, *the key order is neither the request's nor stable*, and asserted one: a service
answering every identical call in the same non-request order satisfied the row while being
exactly the stability the name rules out. `E16` counted *"5 non-422 refusals"* over a sample
that includes `E1`, the request-shape `422` the row's own table opens with; the count of shapes
was right, the adjective was never read from the run. All three now derive their sentences from
the numbers they assert — `tests/jev_probe/claims.py` — and assert the same quantity the
sentence names, so a row cannot print a claim its assertion does not carry.

`F4` is the same defect in a different dress. It reports *what the run met for load*, and it
ran inside `contract.py`, which sorts before the model-backed modules: it read
`3 × HTTP 429 over 4 round trips`, a snapshot taken four requests in, while the run went on to
make about a hundred. `conftest.py` now moves that one item to the end of the session, so the
number is the run's — `none over 95 round trips` on the 2026-09-27 run — and the earlier
reading stays in the reference where it belongs, as what a run that starts inside a spent
window meets.

The row's *scope* needed stating as well, because moving it is only enough in a session that
is one process. `client.py` counts round trips and refusals in process-local lists, and the
`test-full` leg runs the suite as `pytest --run-slow --cov=functualize -n auto`, where every
xdist worker collects this directory and plays its own share of the items with its own pair of
counters — a worker's number counts the scheduler, and no ordering can aggregate it. The cell
is therefore a claim about **a serial run**, its label says so
(`load refusals met by a serial run`), and a session spread over several workers reports
`NOT MEASURED (distributed session)` with the reason naming the command that can measure it,
rather than filling the cell from one worker. The test is the process count, not the flag:
`-n 1` plays every item in one worker, so its counters are the run's and the item still runs.
(A distributed session prints `No facts recorded` whatever its workers measured — the record is
process-local and the summary is the controller's — which is why the matrix is measured
serially.) No keyed run followed — the window was spent — so the `95`-round-trip reading
stands, and the only thing this repair changed in the artifact is the mode word in that label.

`F1`'s reference cell quoted `0.35 – 0.48 s`: three runs from one afternoon presented as a
property of the endpoint, which no re-run could confirm or refute. It now quotes one run's
`0.327 s` beside the `82 models` the catalog answers with (81 when the matrix was first
written — its own small reminder about a hard-coded list length).

The `_skip_reasons` docstring in `tests/jev_probe/conftest.py` described a function that does
not exist: it said the summary prints the gate's own reason string, where the function prints
the first line of each recorded skip's `longrepr` — path-qualified, naming the line of the
conftest that raised the skip rather than the module that asked for one, and listing every skip
in the session rather than only this directory's.

**Nothing in `src/` or `plugins/` changed.** The probe's gating tests grew by fourteen offline
falsifiers — one separating input for each of the three repaired rows, the load-counter
ordering, the skip rendering, and seven that pin the mode that counter can report in (the
reason a distributed session is given, `-n 1` not refused, a serial session not refused, an
unreadable worker count refused, the label naming that mode, the item skipped where it stands
under `-n auto` rather than moved, and the single worker still moving it) — so the
credential-less run reports `38 passed, 7 skipped` where it reported `24 passed, 7 skipped`,
and every one of them runs on a host with no key. The reference matrix carries the re-measured
B2, B3, F1, F3 and F4 cells, a note recording what each previously read, the mode F4's cell is
a claim about, and a Provenance subsection for the run that measured them; row C's
tables are left on the run of record, with this run's readings recorded beside them rather than
silently re-pinned.

### Changed — a scope status outside its state machine is refused, and a walk in flight says `running`

Two behaviour changes an operator can see, and one rule behind them.

**A walk in flight says `running`.** Every entry into a walk stamps its scope — first entry and
resume alike — so a scope resumed from `blocked`, `failed` or `completed` reads `running` for as long
as it walks, instead of carrying the parked status for the walk's whole duration. `list_scopes`
therefore reports a resumed walk as `running` (or `abandoned`, once its claim's lease lapses) rather
than `waiting` / `ready`, and `advanceable_scopes` lists a scope resumed from `failed` or `completed`
while it walks. `blocked` now means exactly one thing: the walk stopped at a gate it could not
resolve. A gate the walk resolves inline no longer stamps `BLOCKED` on its way through, which fixes
the case where a live walk parked its own scope and then walked on.

**The four runtime state machines are data, and both writers enforce them.** `_types/lifecycle.py`
holds the scope, run, attempt and input-request machines — a closed state set, the legal
`(current, target)` pairs, and the absorbing/evictable subsets — and `_primitives/transitions.py`
refuses a pair no table carries, raising `IllegalTransition` and naming the machine, the current state
and the target. `ScopeStore.set_scope_status` and `RunStore.close_run` each read the current value
inside the batch they are already writing, so the check audits the write rather than a stale
pre-read; `RunStore.open_run` is the third call site, on the creation edge, where an absent status
still stores `running` and any other supplied value — `success` included, because opening a run is
not closing one — is refused before the file is touched. Four pairs the table briefly needed are gone
with the resumed-walk defect; a status the machine calls absorbing (`cancelled`) can no longer be
moved anywhere; and the two retry edges a
`resume` really takes (`failed → running`, `completed → running`) stay legal, marked transitional
until the workflow-persistence work decides whether a retry mints a fresh attempt instead.

`_types/retention.py`'s `RetentionPolicy` replaces the three separate `500` constants the scope record
ring, the per-scope event ring and the run log each spelled for themselves. One consequence is worth
stating because it is a loss rather than a gain: a `completed` scope is evictable and `resume` accepts
a completed scope, so a project that evicts one loses the retry with it — `resume` answers
`workflow_not_found`, the same answer a scope that never existed gets.

No public API changes. The durable reading is
`contributor/reference/runtime-persistence-data-model.md` and
`contributor/architecture/dependency-graph.md`.

### Fixed — the Jev probe asserted an exact `score` the wire does not report

**Contributor-facing; no runtime behaviour changes.** `contributor/reference/jev-system-one-capability-matrix.md`
row B1 claimed `score` is the expected value of `probabilities` over the `legend` indices and
that, with two-decimal probabilities and integer indices, the sum is exact; the probe pinned
the claim with a flat `0.005` tolerance meant to absorb rounding. The wire does not hold it.
`score` comes back as `1.99` where the printed probabilities are `{"0": 0, "1": 0, "2": 1}`,
leaving a residual of a whole unit of the wire's last reported place; re-measuring the row
over six twelve-sample sets met it once — one non-zero residual, `-0.01`, over 72 answers,
where the sum of the other seventy-one was exact. Twice the tolerance the row asserted, and a
red row here reads as a broken identity, which is exactly the wrong lesson from a wire
answering to contract.

The tolerance is now derived from the precision the wire reports instead of assumed. It is
half of the last reported place of `score`, plus half of the last reported place of each
probability weighted by that probability's `legend` index — `0.005 + 0.005 × (0 + 1 + 2) =
0.02` for the probe's three-point legend. Two details make it hold: a value reported as an
integer (`0`, `1`) is read at the two places the provider prints rather than at none, and
the derivation follows the values a run actually saw, so a wire that starts reporting a
third decimal is measured against the tighter precision it printed rather than against a
constant that outlived it. The row's fact now carries the budget beside the residual, and
a residual above its own answer's budget still fails — a definitional break, such as
ranking the legend instead of averaging it, is a whole index unit and cannot pass.

The comparison runs on the **unrounded** residual; only the residual printed in the row is
rounded, to six places, for reading. Rounding first would have handed the budget's job back
to the step it was meant to replace: `score` `1.0000003` against probabilities `0.3333333`
at each legend index `0`, `1`, `2` leaves `4.0000000001150227e-7` against a `2e-7` budget —
two places outside what the wire's own numbers allow — and rounds to `0.0`. No wire observed
here reports past two decimals, so that case is a check at the arithmetic rather than a
measurement, and the reference records it as one.

Two reference lines that repeated the same over-claim are corrected with it: the `score`
row of the answer-type table called the field "an integer index into `legend`" (it is the
expected value over those indices; the winning index is what a `choice` answer carries),
and row E's summary line counted "15 refusals" against the 14 of 16 its own table computes,
where the control `E0` and the empty-`User-Agent` case `E14` are both `200`.

### Fixed — `func builtin why` no longer exits 2 on a healthy job

Found by a first-user rehearsal against the published 0.4.0 artifact. Asking
`func builtin why <job>` about a job with no `@job` declaration printed the
right verdict — `WOULD RUN` — and exited **2**, the code the documented
exit-code table assigns to a usage or config error. The verdict was being
returned through the explain pipeline's *error* channel, so the `--json`
payload claimed `state: "unknown"` while simultaneously claiming
`will_run: true`. `why` is the command the docs and the shipped skill point at
when a job does not appear to run, so a scripted `func builtin why <job> && …`
health check stopped its chain on a perfectly healthy job.

The exit code now answers *"was the question answered about a runnable job?"*
rather than *"is the job up to date?"*. Every answered verdict — would run,
and every skip — exits 0; non-zero is reserved for what the table already
means: 3 for a refusal or failed precondition, 5 for a job blocked at a gate,
2 for a job that cannot be resolved. A declared-but-stale job had exited 4,
appropriating `ExitCode.STALE`, which the table reserves for a `--check`
stale-check failure and which the shipped skill's exit-code table says no
current command produces; that claim is true again. The run/not-run
distinction a script needs was always data — `will_run` and `state` in the
`--json` payload, the headline in the prose — and still is. The composition
guide, its doc-verify scenario, and the two example labs now teach that
branch instead of the retired exit-4.

### Fixed — `func --help` offers the emit surface, and a bad `--emit-format` value says so

A first-time author could not find out, from the keyboard, how a job's output
reaches stdout. `func --help` listed fourteen globals and not `--emit-format`,
`--force` or `--prompt-gates`: those three configure a run, are parsed before
boot, and are deliberately not declared on the group that also serves
`func builtin`. A job that returns a value prints nothing — by design — and
nothing in help said so, so the silent version was the one people wrote.

`func --help` now has a **Run options (before the job name)** section listing
the three, with `--emit-format`'s valid set read from the flag grammar, and a
sentence saying a return value is never printed and stdout is written with
`out.emit()` or `print()`. An app's own `--help` carries the same sentence on
its `--emit-format` row. `func builtin` still rejects all three.

`func --emit-format bogus greet` answered `Error: Unknown command 'bogus'.`
The flag takes an optional value, so the lookahead leaves a token outside the
valid set to be read as the command — which is what keeps
`func --emit-format greet` working. Once boot confirms that token names no job,
group or plugin command, `func` now reports it as a bad value, in the sentence
and exit code (1) that `--emit-format=bogus` already got. `--perf-report` gets
the same treatment.

Not changed: `func greet --emit-format json` is still `No such option` — globals
precede the job name, and help now says so.

### Added — a message-hygiene check, and the rule it reports

**Contributor-facing; no runtime behaviour changes.** A PR title, a PR body and
every commit message in the PR's range are published permanently by the squash
merge, and all three may carry what belongs to the tracker rather than to the
record: a tracker key or board URL, an internal task/run identifier, or a
machine identity — an agent, model, harness or automation account named as an
author, which arrives as a `Co-authored-by:` trailer. `message-hygiene` refuses
all three, reads text only, and reports on every PR.

The check names none of the strings it refuses. Attribution trailers are
validated against a maintainer address allow-list
(`MESSAGE_HYGIENE_REVIEWER_ALLOWLIST`) and fail closed, so an unset list refuses
every attributed trailer rather than accepting all of them; agent and model names
come from the repository variable `MESSAGE_HYGIENE_IDENTITY_DENYLIST`, which is a
setting rather than a file, so a name that must never be committed never is; and
the permitted `PREFIX-N` tokens are listed in the script, so an unlisted prefix
fails without any tracker being named. The identifier arm matches hex
case-insensitively — an uppercase run id is the same identifier, and nothing on
the copy path normalises it — while a tracker key stays case-sensitive, because a
key's case is part of the key. It is **reported but not yet required** —
registering it in the `master` ruleset is a repository-settings change, and both
variables must be set first.

Deliberate behaviour change: a branch name carries no ticket reference, so
nothing outside this repository links a PR back to the work item that asked for
it — make that link by hand in the tracker. This is the same convention the
branching rule already asked for, now enforced rather than requested.

### Fixed — a SQLite substrate folds its log before a write returns, and reports the fold a reader defers

`SQLiteSubstrate` keeps one connection per thread in `threading.local()`, and
nothing closed them. The port has no `close`, and a dropped connection does not
go away: a CPython `sqlite3.Connection` holds its statement cache, every cached
statement holds the connection back, and the resulting cycle is broken only by a
collection — so the connection stayed open, and the database's write-ahead log
un-checkpointed, until one happened to run. A collection can run anywhere,
including inside an unrelated call.

Two things were wrong, and closing connections fixes only the first:

- **A connection outlives its owner.** `SQLiteSubstrate.close()` releases this
  thread's connection and the next call opens a fresh one; the finalizer calls
  it, so a substrate that goes out of scope no longer waits for a collection.
- **The fold was left to whoever closed last.** Closing the last connection to
  a write-ahead-log database is what folds `-wal` back into the file and deletes
  it, so a deferred close rewrote a file a caller had been promised was
  untouched. Releasing connections on death is not enough: a substrate still
  referenced from a cycle — a store keeps its readers, a reader keeps its store
  — has no owner to release it, and its close is a collection away, at a moment
  nobody chose. The substrate now checkpoints at the end of a write that
  changed a document and at the end of every outermost lock scope, while the
  caller is still inside its call, and skips the checkpoint inside a transaction
  for the outermost one to take.

A checkpoint also needs every **reader** to be finished with the log, and a
second connection holding a read snapshot defers it. Discarding that result was
the other half of the defect, and the first push of this fix still had it: a
write returned `True` while its pages stayed in `-wal`, a later checkpoint on
the same file reported `(1, 2, 0)` — busy — and a per-write
`wal_checkpoint(TRUNCATE)` could sit on the write's own 10 s `busy_timeout`
during an ordinary long read. So the guarantee is stated with its condition, and
the condition is reported rather than assumed away:

- **A committed write is never reported as failed.** No fold failure reaches a
  caller as a write result: `write`, `delete`, `clear` and the lock scope report
  only what they did. A fold that could not run — a reader holding the log
  included — is reported separately, at warning level, naming the retry.
- **A deferred fold is retryable, and distinct.** `SQLiteSubstrate.checkpoint()`
  is public and raises `SqliteCheckpointBusyError` (`retryable = True`) when
  another connection holds a read or write transaction. That error says only
  that the checkpoint was busy: it can also occur with an empty WAL and no
  committed write. It returns quietly when the file is already at rest. The
  write's own result never carries it.
- **The wait is bounded.** The checkpoint attempt runs under a 100 ms
  `busy_timeout` restored to the write's 10 s afterwards, so a read elsewhere in
  the process cannot hold a caller inside a write it has already committed. A
  refused compare-and-swap and a delete that removed nothing fold nothing, so
  they wait for nothing.

Measured against a second connection holding a read snapshot: the write returned
`True` in 0.10 s with `wal = 8272`, another connection read the committed value,
and `checkpoint()` raised the retryable error in 0.10 s; after the reader closed,
`checkpoint()` folded in 4 ms and `-wal` was 0 bytes. The change departs from the
shape's I-8 ("`substrate.py`'s behaviour is unchanged") and is recorded as that
deviation in `.spec/STATUS.md` → *sqlite-runtime-provider*.

Measured on the plugin's offline import, whose guard is that a dry run leaves
the file byte-identical. Before, with a cold bytecode cache, the database read
`main=4096 wal=74192` when the guard took its first digest, and the close that
folded the log landed *inside* the dry run: the guard failed 6 of 6. With both
halves it reads `main=12288 wal=0`, the digests before and after the dry run are
equal, and the guard passes 5 of 5 — as does the plugin's full test directory,
cold, on 3.11 and 3.13. The same failure was already found and fixed this way
once, in `SecretsVault._session`: commit and checkpoint before the caller sees
control return.

## [0.4.0] - 2026-09-24

### Added — a measured capability matrix for seven storage backends

**Contributor-facing; no runtime behaviour changes.** `contributor/reference/substrate-capability-matrix.md`
records what seven candidate storage backends actually do, asked by running
operations against them rather than by reading their documentation (substrate-capability-probe).
Ten fields, eight columns, 80 cells — 76 measured and 4 explicitly not, every
one of the latter with its reason.

The probe that produced it lives in `tests/substrate_probe/` and is part of the
default test run. It stays green on a machine with no network, no Docker and no
cloud account: backends whose credentials are absent skip at module level and
record `NOT MEASURED`, never a failure and never a fallback to a fake. The five
measured columns — all eight, from the JSON filesystem and local SQLite
through AWS S3, AWS DynamoDB, Cloudflare R2, Turso/libSQL and Supabase Postgres
to Cloudflare D1 — carry `measured (real service)` cells; D1's column is the one
mixed row, six of ten, and the AWS pair was first
measured against a local emulator and re-measured against AWS on 2026-09-23,
because a stand-in's behaviour is evidence about the stand-in, and Turso was
measured the same day once its credentials arrived.

Two findings are worth a reader's time before they pick a backend. DynamoDB's
`TransactWriteItems` held under contention — eight writers racing one
conditional key while carrying a sibling write produced exactly one winner and
no orphaned sibling — and a conditional `PutObject` serialised eight concurrent
creators down to one. Both are measured against the real services.

A third is worth it for anyone tempted to trust an emulator: all twenty AWS
values were identical between the emulator and AWS, but a round trip took 5 ms
against the emulator and 105 ms against AWS. The `remote` answer was right
either way; its consequence, which a read-modify-write loop pays per step, was
out by twenty-fold. An emulator cannot measure latency.

Also added: `FUNCTUALIZE_PROBE_R2_*` in `.env.example`, for the question the
probe could not answer when this entry was written — whether Cloudflare R2's
conditional `PutObject` is atomic under concurrent writers. **It is, and that
was measured on 2026-09-23 rather than borrowed from S3**: eight writers raced
one absent key and exactly one won, the other seven refused. R2 has no emulator,
which is why S3's answer was never accepted for it.

### Changed — a storage plugin offers its backend, and boot asks for it

The engine is now built **with** its storage, at one point in boot, after
configuration has resolved (runtime-persistence-ports). That settled which backend a project uses
once rather than on first use — and it left a storage plugin that reads its own
configuration nowhere to stand: registration runs before configuration resolves,
and `APP_READY` runs after the choice has been made.

`functualize-substrate-sqlite` was the plugin that fell through. With
`[plugin.substrate-sqlite] db_path = …` set, the database went to the default
location or the install was refused outright, and in both cases the project ran
on whatever boot had picked. It now honours `db_path` again.

- **New: `app.offer_substrate(offer)`.** A plugin calls it from its
  registration call; boot calls `offer(app)` once, while it selects the store —
  after configuration, before the engine exists — and uses what it returns.
  `app.install_substrate(substrate)` stays for a plugin whose choice needs no
  configuration.
- **Breaking for plugin authors: installing from `APP_READY` now stops boot.**
  It was refused before as well, but the refusal was logged and boot carried on
  over the filesystem, which is the silent fallback a storage plugin must never
  have. It is now a `SubstrateInstallError` that leaves `FunctualizeApp(...)`.
  Move the install into `__call__`, or offer instead.
- **Two storage plugins refuse to boot, naming both.** Before, the one whose
  install happened to land first won, which made storage depend on plugin load
  order. Disable all but one.
- **A storage plugin that fails while registering stops boot** instead of being
  logged and skipped, on both boot paths.
- **Fully static wiring does no filesystem IO again.** The project's
  filesystem substrate finds its directory on first use rather than at boot.

### Fixed — a superseded runner could overwrite live job state, and three more persistence defects beside it

**Breaking, pre-release.** Four defects in the document stores, repaired before
anything migrates them (`runtime-persistence-defects`). A runner whose claim had been superseded was
correctly refused on its *record* write and then wrote the job's state anyway;
two runners claiming the same scope at the same instant could both be told they
won; a storage plugin that failed to install left the engine running on the
filesystem the user had explicitly not chosen; and the TUI's `!` history and
`func builtin history` wrote and read different backends whenever a substrate
plugin was installed.

- **`rc.state` writes now pass the fence.** Job state moved out of the scope
  record into `scope-state/<id>` and the fencing generation stayed behind with
  the record, so the half a job actually writes was unfenced. All five write
  paths — `set_state`, `delete_state`, `clear_state`, `state_batch` (at entry
  and before its exit write) and `discard_state` — now check the lease through
  one private seam, and the generation is read at write time rather than handed
  to the state store at construction, which a memoized instance would never see
  again. The two *reads* are deliberately left unfenced, so a CLI, a purge or a
  job running outside a walk pays nothing. A scope whose state is not held is
  unfenced exactly as before.
- **A refused state write raises `StaleGenerationError`.** It is not translated
  into a state-transition error and not logged and dropped. Inside a workflow
  walk the pre-existing catch in `WorkflowWalker.run()` stops the walk with
  `SUPERSEDED` — which is how `cancel` wins a scope a walk is still holding.
  Everywhere else the exception reaches the caller. A job that used to succeed
  while stale now stops instead.
- **A claim is atomic.** `scopes.json` and `scope-state/<id>` are written with
  `expect=<the revision just read>`, inside a bounded retry loop, so a write by
  a runner that lost the race is refused rather than applied. The advisory file
  lock stays as defence in depth: the compare-and-swap is the mechanism, and
  that is what holds on a network filesystem or a backend whose lock is a no-op.
  One limit is unchanged and now stated in the code — `write(..., expect=None)`
  is unconditional, so a document's *first* write cannot be compared and swapped;
  for `scopes.json` that write is the record `ensure_scope` creates before any
  claim.
- **A substrate that fails to install now fails boot.** The SQLite plugin has
  raised on an install failure since #45, but the `APP_READY` hook loop caught
  `Exception` one frame up, so the raise never escaped and `func` quietly ran on
  the filesystem substrate the user had replaced. `SubstrateInstallError` — new,
  and exported from `functualize.plugin` — is now exempt from that swallow on
  both boot paths. Every *other* `APP_READY` failure is still logged and
  swallowed: the hook contract for every other plugin is unchanged.
- **The TUI and the CLI agree on where shell history lives.** The `!` handoff
  recorded through `ShellHistoryStore.for_project(...)` while `func builtin
  history` read through the installed substrate, so a `!` command disappeared
  from the journal it was written to. The handoff now records through
  `app.substrate`, which both halves already resolve through.
- **`Stored.revision` is an opaque token.** It is
  `Revision = NewType("Revision", str)` rather than `int`, so comparing two
  revisions is the only thing the type allows: the prose that asked callers not
  to order it or do arithmetic on it is now enforced by `mypy`. The one
  surviving arithmetic site is the SQLite substrate's own SQL minter, which is
  where a revision is minted.

**Deliberately not here:** cross-document atomicity — one commit point across
`scopes.json` and `scope-state/<id>`, and the fence at a single place rather
than one per document. That is `runtime-persistence-ports`'s `RuntimeTransaction`. This change
makes each document safe on its own and leaves the two-document transaction to
that wave.

### Fixed — `plugins_directories` was never read, and now is

**Breaking, pre-release.** `[tool.functualize] plugins_directories` has been
documented since `0.2.3` and has never worked. Not "worked partially" — the code
that reads it was unreachable on every path:

```python
if hasattr(app, "_resolution_chain"):      # False, always, here
    resolved = app._resolution_chain.resolve("plugins_directories", ...)
```

`load_all` has exactly one production call site — boot **step 4** — and the
resolution chain is built at **step 6**. Loading plugins first is deliberate
(ADR-007: a plugin must be able to register a config *format provider* before
the chain reads any file), so the attribute cannot exist yet, so the branch
never ran. Discovery fell through to an exact match on
`Path.cwd() / ".functualize" / "plugins"`, and nothing said so — at
`--log-level debug`, the most verbose setting available, the string
`plugins_directories` never appeared once.

Three things change:

- **A declared directory is read.** Resolution moved to the composition root,
  which reads the project once before plugins load. Declared directories now
  come with the same precedence chain as `jobs_directories` —
  `CLI + ENV + File + Convention + Global` — so a value declared in an ancestor
  is inherited, `root = true` stops that inheritance, and an org-wide directory
  in `~/.config/functualize/config.toml` applies to projects that declare none.
- **The convention directory is found by walking up to the project root** —
  the same directory `func builtin info` reports as `Mode: project` and writes
  `fresh.json` into — rather than requiring your shell to be sitting in it. If
  you worked around this by running `func` from a parent directory with
  `--discovery-depth` raised, you no longer need to.
- **Declared and convention compose.** Previously a declared value returned
  early and would have suppressed your own `.functualize/plugins/`. Both are
  scanned now, declared first; the existing first-wins duplicate-name rule
  settles collisions.

A declared directory that is missing, or that contains no loadable plugin, now
warns on a normal run and names the path. An absent convention directory stays
silent — it is the ordinary case.

`PluginSources(ambient_directory=False)` is unchanged and still refuses only the
convention directory, which is what its documentation always claimed.

### Fixed — `[<domain>] provider` was never read either

**Breaking, pre-release.** The identical guard sat in the domain registry, which
runs at boot step 4b — also before the chain. So `provider = "..."` under a
domain's config section had never been read, and every project that set it
silently got the auto-selected default. It is now read from the same
project-config pass.

One limit worth stating: this reads the File, Convention and Global layers, not
CLI flags or environment variables. Those live on the resolution chain, which
cannot exist this early. The value resolved to nothing at all before, so no
project loses anything.

### Changed — hook registration moved to `app.hooks` (0.3.0, undocumented until now)

**Breaking.** This landed in `0.3.0` and was not written down. Six groups of
`FunctualizeApp` methods moved onto facades, taking the public surface from 71
members to 37. For plugin authors the one that bites is hook registration:

```python
# 0.2.x
app.before_job(fn)

# 0.3.0+
app.hooks.before_job(fn)
```

A plugin written against `0.2.x` is **skipped at boot with a warning** rather
than failing the app, so the symptom is a plugin that quietly does nothing:

```
Plugin 'my-plugin' (entry point 'my-plugin') raised an error during
registration: 'FunctualizeApp' object has no attribute 'before_job'
```

The rename is intentional and there is no deprecation shim — this project is
pre-1.0 and does not carry compatibility shims. Update the call.

### Changed — installing a plugin does something

**Breaking, pre-release.** Three entry-point groups were declared by shipped
distributions and read by nothing. Installing `functualize-state-sqlite` or
`functualize-inline` from PyPI registered a plugin into a group no call site
ever passed to `entry_points(group=…)`, so the install succeeded, the plugin
loaded never, and the only symptom was that nothing changed.

The cause was that `functualize.<x>_providers` is a *mechanism*, not a naming
convention: such a group is scanned out of the `entry_point_group` field of a
live `DomainMetadata` published under `functualize.domains`. Exactly two domain
SDKs exist — `ai` and `tasks` — so a `_providers` group with no domain behind it
has no reader by construction. ADR-022 removed the `state` domain; there was
never an `interactivity` or a `vault_key` one.

| was | is |
|---|---|
| `functualize.state_providers` | `functualize.plugins` |
| `functualize.interactivity_providers` | `functualize.plugins` |
| `functualize.vault_key_providers` | removed — nothing ever read it, and core imports its two key providers directly |

**If you ship a plugin registering in one of the first two, move it** — it is
not loading today either. `functualize.plugins` is the general extension point
and needs no other change.

A test now walks every shipped `pyproject.toml` and fails, naming the file, if a
declared group is neither one core reads nor the provider group of an installed
domain SDK. The rule it enforces is the one that replaces the guesswork: every
`functualize.*` group a manifest declares is readable, or it is dead on arrival.

### Changed — `functualize-state-sqlite` is `functualize-substrate-sqlite`

**Breaking, pre-release.** The word *state* named a domain ADR-022 retired. The
distribution stores a *substrate* — the storage every store sits on — and now
says so, in all six places the old name reached.

| was | is |
|---|---|
| `pip install functualize-state-sqlite` | `pip install functualize-substrate-sqlite` |
| `import functualize_state_sqlite` | `import functualize_substrate_sqlite` |
| `SQLiteStatePlugin` | `SQLiteSubstratePlugin` |
| `[plugin.sqlite-state]` in `.functualize.toml` | `[plugin.substrate-sqlite]` |
| `disabled = ["sqlite"]` under `[plugins]` | `disabled = ["substrate-sqlite"]` |

No shim distribution and no `DeprecationWarning`; the old PyPI name is abandoned
at 0.2.3. **A `[plugin.sqlite-state]` block stops being read** — rename the
section or the plugin runs on its defaults.

`SQLiteSubstrate` keeps its name. The package's README documented five classes
where it exports two, and its `persistent_counter` example imported a
`SQLiteStateBackend` defined nowhere in the repository — both were unnoticed
because `testpaths = ["tests"]` never collected that directory. Both are
rewritten, and the example now demonstrates the compare-and-swap write.

### Fixed — a substrate plugin no longer litters, and the CLI reads what the run wrote

Three defects that only became reachable once the plugins above actually loaded.

- **`.functualize/` was created wherever you stood.** `SQLiteStatePlugin`
  resolved its database path from the current directory, and creating that
  directory is the documented switch from standalone to project mode — so
  installing the plugin silently promoted every directory you ran in and left a
  database beside every loose script. Its own comment claimed it followed "the
  same rule the filesystem substrate follows"; it did not. It now routes through
  the same `resolve_fresh_location` call the filesystem substrate makes: a loose
  directory is left **empty**, a declared project gets `.functualize/state.db`.

- **Five commands read the wrong backend.** `data show`, `data clear`,
  `run list`, `run show` and `history` built their stores from the filesystem
  while the run wrote to the configured substrate, so `why` could report a
  project up to date while `data show` reported *Fingerprints: 0* about the same
  project. They now resolve storage from the app, as `builtin workflow` already
  did.

- **`[plugins] disabled` was obeyed by jobs and ignored by everything else.**
  Three job handlers read the key; the CLI that builds every builtin command did
  not, so a plugin you had disabled still loaded for `func builtin …`.

### Fixed — concurrent task updates no longer lose a task

`LocalTaskProvider` held a lock and then wrote with no compare-and-swap, which
is safe only on a backend whose `lock()` is real. The substrate port explicitly
permits a no-op lock — an object store is one — and there two writers both won,
silently dropping one task. Every mutation is now a compare-and-swap with a
bounded retry, under the lock as well: the lock is real on both shipped
substrates, and the CAS is what survives the ones where it is not.

Two defects went with it, all three caused by one wrapper that pretended a
document was a key-value store:

- **Listing N tasks cost `1 + N` substrate reads** — one to enumerate the ids
  and one per task, each re-reading the whole document. It is one read.
- **`func builtin data show` rendered escaped JSON**, because each task was
  `json.dumps`ed into a value the substrate then encoded again. Tasks are
  ordinary nested mappings now, and print as fields.

**Breaking, pre-release — the `tasks` document changes shape, with no
migration.** Tasks written by 0.3.x are keyed `tasks:<id>` and hold a JSON
string; they are now keyed `<id>` and hold a mapping. Old entries are **skipped,
not deleted** — they survive in `.functualize/` untouched and are carried
through every later write, but nothing reads them, so an upgraded project shows
an empty task list. Re-create the tasks, or lift them out of the document by
hand; `json.loads` on each old value gives the fields back verbatim.

### Fixed — a plugin that claims a protocol has to satisfy it

`MCPAdapterPlugin` declared `adapter_type = "mcp"` and said *"Implements the
AdapterPlugin protocol"* in its docstring while missing two of that protocol's
three members. Nothing checked, because the one function that would have —
`validate_adapter` — was called from tests only.

It now has `run` and `shutdown`: `run` is the body of `func mcp serve`, so the
command is its caller rather than a closure, and `shutdown` releases the server.
The loader warns — it does not refuse — when any plugin declares `adapter_type`
without satisfying the protocol, naming the entry point and the missing members.

### Changed — the AI SDK reads its own `[ai]` section

**Behaviour change.** `resolve_ai_provider(app=…)` guarded on
`hasattr(app, "resolve_model")`, which is always `False` — `resolve_model` lives
on `app.configuration`, never on the app — so the guard had never once passed
and every caller received `AIConfig()` defaults. An `[ai]` block in your config
was read and discarded.

It is now read. **If you have an `[ai]` section, it takes effect for the first
time** — check it says what you want before upgrading.

Separately, `functualize_ai` resolved its exports through a `__getattr__` table
with no `TYPE_CHECKING` block, so a type checker saw variables where you import
types. `from functualize_ai import AI, AIConfig` now yields types, with the lazy
import intact: mypy errors in `functualize-ai-pydantic` fall **56 → 11** and in
`functualize-ai` **46 → 23**.

## [0.3.0] - 2026-09-18

### Added — a code of conduct, and one more layer contract enforced

`CODE_OF_CONDUCT.md` adopts the Contributor Covenant 2.1, referenced from both
contributing guides.

The `Internal never imports public` import-linter contract was narrower than the
rule `contributor/reference/layer-rules.md` documents: `_gate` was missing from
its source modules and `functualize.ui` from its forbidden set, so an internal
layer could import the display surface while `lint-imports` still reported 7/7
kept. Both are closed. Nothing in the tree violated either gap, so no code moved
— but the check now fails if something does.

### Changed — functualize is Apache-2.0

The project moves from MIT to the Apache License 2.0, effective with this
release. `v0.2.3` and earlier remain MIT — a relicence is not retroactive, and
nothing already published changes terms.

What you gain over MIT is an express patent grant and its termination clause
(§3). What you take on, if you redistribute, is §4: carry the licence, preserve
`NOTICE`, and state your changes.

`LICENSE` is the verbatim upstream text, so the copyright notice lives in a new
`NOTICE` file rather than in the licence's appendix. All thirteen packages —
`functualize` and the twelve plugins — declare `Apache-2.0`, and each plugin
wheel now ships the licence text itself, which none of them did before.

Nothing about a *generated* project changes: `func scaffold` still writes
`license = "MIT"` into the project it creates for you, because that is your
choice to make rather than ours.

Recorded in [ADR-024](contributor/adr/024-apache-2-0-relicensing.md).

### Added — a secret you have, not only one a provider holds

The encrypted vault was a cache for values fetched from AWS Secrets Manager or
Bitwarden. It is now also somewhere to put one secret you already have, with no
provider, no account and no preset:

```bash
func builtin vault init                    # once per machine
func builtin vault put deploy.api_token    # masked prompt
func deploy                                # the job receives it
```

`deploy.api_token` is the job's published name plus one of its config fields,
which must be declared `Secret[str]` or marked secret — the vault stores only
what a job has said is sensitive. The path is validated against the live job
schema *before* the value is read, so a typo costs you nothing already typed.
The stored value resolves through the ordinary chain, above the environment and
below an explicit argument.

Four commands (`init`, `put`, `inspect`, `remove`) and the same lifecycle as
public API in `functualize.app.vault`, so an embedding application does not
shell out to `func`. Nothing changes for a project that has never used the
vault, and a boot that finds no vault file imports no cipher.

`keyring` becomes an optional extra, `functualize[keychain]`. It was previously
undeclared and relied upon to be present transitively. `init` without it refuses
and names both ways forward rather than failing obscurely.

### Changed — a stored vault entry is used, or the run stops

**Behavioural.** Resolution used to fall through to the environment or a config
file whenever the vault could not be opened — including when the vault held a
value for the key being resolved. The job then ran on a different secret than
the one provisioned, and reported success.

Now:

```text
the vault holds nothing for this key  ->  falls through, as before
the vault HOLDS a value for this key  ->  the run refuses
```

The first case is unchanged, which is what keeps a first run after adding an
annotation possible and offline work working. The refusal names three
recoveries, two of which need no key (`vault remove`, `vault clear`).

CI is structurally unaffected: a fresh runner has no vault file, so no entries,
so nothing to refuse. If you cache `~/.local/share/functualize` across runs
*and* rotate the key, `vault sync` now refuses before writing and names what it
would have stranded, rather than adding rows that can never be read again.

Recorded in [ADR-023](contributor/adr/023-local-vault-access.md), which amends
ADR-016 §5 and §7.

### Changed — one vault key per user, not per project

**Behavioural.** The keychain provider stored a key per project while the
environment provider held one for all of them, so which scope applied depended
on whether `$FUNCTUALIZE_VAULT_KEY` happened to be exported. Both are now
user-scoped; the vaults stay separate, one encrypted file each.

Nothing in functualize has ever written a keychain key, so in practice this
affects only someone who ran `keyring set functualize-vault <project-id>` by
hand. `func builtin vault init` is the supported way to create one.

### Changed — `vault list --json` gains nullable fields

`provider`, `annotation` and `synced_at` may now be `null`: they describe where
a value was *fetched from*, and a value typed in through `vault put` was not
fetched from anywhere. `origin`, `created_at` and `updated_at` are added. No
field is removed or renamed, but a consumer that assumed `provider` was always a
string must handle `null`.

The store gains those columns and upgrades itself in place on first open.
Existing rows and their ciphertext are preserved byte for byte.

### Changed — a cycle in a workflow graph is refused instead of run once

**Breaking.** A `@workflow` whose edges form a cycle now raises
`WorkflowDeclarationError` at decoration time, naming the cycle.

It used to be accepted. The walk prunes nodes it has already visited, so the
second pass was dropped with no message — a loop that never looped, which is
indistinguishable from a loop whose condition was false. The declaration said
one thing, the run did another, and nothing said so. Nothing validated it
either: the existing guard covers cycles *between nested workflows*, not edges
inside one graph.

```
Workflow graph has a cycle with no declared bound: check -> work -> check.
```

Diamonds and conditionals whose branches rejoin are unaffected — reaching a node
twice by different paths is not a cycle, and refusing that would break the most
common non-linear graph there is.

If you have a graph that relies on the old behaviour, it was running once:
remove the edge that closes the cycle. An explicit bounded repetition is coming
in the same release.

### Added — the run log is readable

Every execution has been recorded since 0.3.0 and read by nothing. `runs.json`
knew what ran, through which door, with which parent and how it ended, and there
was no way to ask.

**`func builtin run`**, and MCP verb for verb:

| CLI | MCP | |
|---|---|---|
| `run list` | `list_runs` | Survey runs, newest first: `--job`, `--surface`, `--state`, `--scope`, `--limit` |
| `run show <id>` | `get_run` | One run in full; `--tree` nests what it set off |
| `run show <id> --events` | `get_run_events` | Its event log, in sequence order |

Both surfaces render **one projection** (`app/_run_view.py`), so `--format json`
and the MCP tools return the same rows — asserted by a test, not promised in
prose.

Runs and workflow scopes answer different questions and are deliberately
separate: a scope is a workflow's *position* and exists to be resumed; a run is
one *execution* and exists to be read afterwards. A workflow that blocked and
resumed three times is one scope and four runs, and
`run list --scope <id>` is how the four are found. See
[Run Commands](docs/cli/run.md).

`--state` filters on a **derived** state, so "which runs never finished" is
askable. It adds one value to the stored vocabulary: `abandoned`, a run with no
recorded end whose runner is not this process. **It currently over-reports** —
a live job on another machine reads as abandoned — which is the deliberate
direction, because a misleading row gets re-checked while a dead run reported as
`running` is hidden for ever.

### Added — two runners can no longer walk one workflow

0.3.0 shipped a known limitation: two `resume` invocations on the same scope
both advanced it, each believing it was alone, interleaving two walks' decisions
into one record. A running walk now holds a **lease** with a monotonically
increasing generation, and every write to that scope carries the generation it
was acquired under. A write carrying an old one is **refused, not merged**.

The generation is the mechanism; the expiry only decides *when* someone may take
over. A lease with just an owner and an expiry cannot work: two machines
disagree about the time, so each one's evidence is its own clock.

**`cancel` now wins against a running walk.** It did not before, and fencing
alone would not have fixed it — the running walk holds the *current* generation,
so its `COMPLETED` stamp is a legal write and lands on top of the cancellation.
`cancel` takes the lease, so the walk's next write is refused and what the
record says is what the person who cancelled meant.

**A new derived state, `abandoned`**: a scope whose runner stopped renewing.
Without it, a dead run and a live one are indistinguishable — both read
`running` for ever, because nothing reaps them.

> It means *nothing has heard from that runner*, not *that runner is dead*. A
> long step on a machine with a slow clock looks the same. Nothing reclaims
> automatically, reading never repairs, and an abandoned scope is not purgeable
> — collecting it would delete the evidence of whatever went wrong.

**`func builtin workflow reclaim <id>`** (and `reclaim_workflow` over MCP) takes
an abandoned scope so it can be resumed. Not destructive: every step record,
gate payload and position stays; only the generation moves. Refused for a scope
whose lease is still live — that one is in use, and `cancel` is the verb for
taking it.

### Added — a run's events are persisted

`EventBus` emitted and forgot; nothing wrote an event anywhere, so a run's
account of itself lasted as long as the process. A subscriber now persists them
per run, readable through `func builtin run show <id> --events` and
`get_run_events`.

The bus itself gains no file I/O and no write lands on the emit path: events are
buffered and flushed once when the run ends. A run with nothing listening costs
nothing.

### Changed — `state.json` is `fresh.json`, and `builtin state` is `builtin data`

**Breaking, pre-release.** The word *state* meant three different things, and
the collision had a live cost: a user who wrote `rc.state.set(...)` and then ran
`func builtin state clear` cleared the wrong thing — their data survived, their
freshness cache did not.

| was | is | why |
|---|---|---|
| `.functualize/state.json` | `.functualize/fresh.json` | it holds only freshness verdicts now; the name is the definition rather than an approximation |
| `func builtin state` | `func builtin data` | the group covers **five** files, so naming it after any one of them under-describes it |
| `StateStore` (runtime) | `FreshStore` | there were two classes called `StateStore`; now there are none |

`func builtin data clear` gains `--runs` and `--all` beside the existing
`--scopes`. Its default is unchanged, and so is the asymmetry that matters:
**derived data is deleted, records are moved aside.** `scopes.json` holds gate
payloads a human deposited, so `--scopes` renames the file and reports where it
went — which is also the escape hatch from a scope file that cannot be parsed.

`func builtin data show` now reports every store — freshness, scopes, scope
state, the run log and shell history — with counts, sizes and paths.

**No migration, and no compatibility alias.** An old `state.json` is simply not
found, so the next run recomputes its freshness verdicts and writes
`fresh.json`. The worst case is one extra run of each job, which is exactly the
worst case that file's discard rule already accepts. Delete the stale file if
you want the disk back.

### Changed — a run's state no longer costs the project's history

`rc.state` became durable in this cycle by living inside the scope record, which
put a per-run value in a project-wide file: one `set` parsed and rewrote every
scope record the project had ever made. Measured against a store holding 2,000
past runs, a write was **116× slower** than the same write on an empty one, and
a read **102×**.

A run's state now lives in its own file (`.functualize/scope-state/<id>.json`).
Steady-state writes and reads are **at parity** with an empty project. Unrelated
runs also stop contending: one file meant one lock, so two jobs sharing nothing
serialized on every write.

`scopes.json` gains a cap (500 records) that **never evicts a live scope** — a
workflow parked at a gate survives any amount of unrelated traffic, and a file
holding nothing finished stays over the cap rather than discarding something
resumable. Non-workflow scopes now reach a terminal status when their run ends,
so `func builtin workflow purge` can finally collect them; before, they were
immortal *and* hidden. `func builtin state show` reports the scope file's count,
cap and size, and the state directory's — the defect's real cost was that
nobody could see it.

**Breaking, pre-release:** a run *in flight* across this upgrade resumes with
empty state. Its step records, gates and position are unaffected. The
`get_job_state` / `list_job_namespaces` pair is removed from `StateStoreProtocol`
— a job namespace is a key prefix (`state.set("fetch.rows", n)`), not an API.

### Fixed

- **A `prompt: Prompt` parameter could not prompt.** Its factory built the
  capability with no collector and nothing ever bound one, so every call raised
  `InputNotAvailable` while `rc.prompts` — the documented door — answered
  normally. They are one class now, reached two ways.
- A nested run's log entry recorded `scope_id: null`, so a run tree could not
  say which scope its branches ran in.
- `state.batch()` held the wrong file's lock after state moved, silently voiding
  its all-or-nothing guarantee.

### Added — a workflow can be driven to completion without a shell

**`answer` records. `resume` advances.** One meaning each, on every surface.

Until now every verb called *resume* on every surface was a **deposit**. The
CLI's `builtin workflow resume` said so in its own docstring — *"Accepting input
does not run the workflow"* — and MCP's `resume_gate` and `resume_workflow` did
the same. The only thing that advanced a blocked walk was re-invoking the job
process, which an agent driving the workflow over MCP cannot do. So a workflow
could be inspected and answered by an agent, and finished only by a human at a
terminal.

The vocabulary now matches what the repository already documented:
`docs/guides/mcp.md` described `resume_workflow` as *"Advance a paused
workflow"* long before anything did.

**`func builtin workflow`** goes from four verbs to seven:

| Verb | |
|---|---|
| `list` | now filters by `--workflow`, `--state`, `--blocked-on` |
| `show` | **replaces `state`** — the full projection, not five fields |
| `answer` | **new** — record gate input, partial or whole, or correct it |
| `resume` | **advances the walk** rather than depositing |
| `gate-tool` | **new** — run a tool a waiting gate offers |
| `cancel` | unchanged in spelling, now enforced |
| `purge` | **new** — delete finished scopes |

**MCP** matches it verb for verb, held by a parity test that derives both sets
from the live surfaces — so neither can grow a verb or a parameter the other
lacks without failing. `list_active_workflows` becomes `list_workflows` with the
same three filters; `resume_gate` becomes `answer_gate`; `get_gate_draft` and
`purge_workflows` are new.

**Seven `--wf-*` flags** on a job that declares a `@workflow`, for the invoker
who already knows which workflow it is:

```bash
func release                       # blocks at the gate, exit 5
func release --wf-status           # its scopes, then exit 0
func release --wf-resume --wf-input '{"approved": true}'   # answer and finish
```

Plus `--wf-gate`, `--wf-show`, `--wf-retry-epilogue` and `--wf-run-id`. A plain
`@job` carries none of them.

**Gates can be answered a field at a time.** Input accumulates in a draft and
the gate opens only when the draft validates whole, so two actors can fill
different fields of one gate and neither has to hold the whole answer.
`--reopen` corrects an answer that has not yet been consumed by the walk.

**A derived `state`** — `waiting`, `ready`, `running`, `completed`, `stalled`,
`failed`, `cancelled`. `ready` is exactly the set `resume` can advance without
input, and exactly what a scheduler polls for; before it, an answered scope read
`blocked` with no pending gates and looked stuck. Derived, not stored: no format
version moves.

**`MCPConfig.job_tools`** — `"all"` (default, unchanged), `"tagged"`, `"none"`.
A per-job tool duplicates `run_job(name, config)` completely and costs a full
JSON Schema per job in every session's connect-time tool list. Turning them off
used to cost information; it no longer does (see below).

### Changed

- **Every MCP execution door returns `metadata`.** An agent that blocked a
  workflow received `"Blocked"` and nothing else: the executor built
  `{workflow_scope, workflow_status, blocked_on, blocked_reason}` all along and
  all four doors dropped it, so the agent's honest next move was to list every
  live scope in the project and guess which was its own. The key is always
  present, `{}` when empty.
- **`status` is a lowercase string on every MCP door.** `_execute_job` returned
  the raw `RunStatus` enum into a dict that then had to survive JSON
  serialization while `run_job` returned `.value`; and the wire value was
  `"Blocked"` where every document describing the protocol says `"blocked"`.
  `RunStatus` itself is unchanged — this is a boundary normalization.
- **One gate, one stored shape.** `deposit_gate_input` validated with
  `model(**payload)` and then stored the *raw dict*, discarding every default
  and coercion the validation had just applied, while the walker's own strategy
  path stored `model_dump()`. The same gate produced different objects depending
  on who answered it. `payload` is now only ever a complete, successful
  validation, dumped.
- **`func builtin workflow show --format json` and MCP `get_workflow_state`
  return byte-identical JSON** — asserted, not intended. The CLI's projection
  emitted five fields over records that held the graph, each step's return value
  and resolved inputs, and every gate's schema.

### Fixed

- **`cancel` means something.** Its description said *"Cancelled scopes are not
  resumable"* and the string `cancelled` appeared **zero** times across the
  executor, the walker and the runner — so invoking the job against a cancelled
  scope walked it to completion and overwrote the status. Enforced in
  `WorkflowRunner.prelude`, the one point every continuation passes through.
- **`func file.py job` works from the file's own directory.** It crashed with an
  unhandled `ValueError` while the identical command from one directory up
  worked — the common case was the broken one.

### Removed

- **`--scope-id`, in both spellings.** BREAKING. Use `--wf-resume` to advance an
  existing scope, or `--wf-run-id` to start one under a chosen id.

  The pre-command form was the only member of `_GLOBAL_OPTIONS_ALWAYS_VALUE`
  addressing *persisted state* rather than discovery, config or performance, so
  `func --help` listed it among global config flags where it silently did
  nothing on a non-workflow job. Per-command coverage was already complete
  across every dispatch mode, cold and warm.

  It also minted phantom runs. `WorkflowRunner` does `scope_id or
  new_scope_id()` and the walk creates the scope, so a **typo'd id silently
  became a blocked run under the typo** — one the caller could not find, while
  the real run stayed blocked. Splitting *start under an id* (`--wf-run-id`)
  from *advance an id* (`--wf-resume`, which requires the scope to exist) fixes
  that while keeping idempotent start.

  No deprecation shim: `func --scope-id X job` now exits 1 with
  `Error: Unknown command 'scope-id'`. Confusing, but loud, non-zero, and
  incapable of running the wrong thing. `app._workflow_scope_id` remains as an
  API-only seam for embedded hosts.
- **MCP `resume_gate` and `list_active_workflows`.** Replaced by `answer_gate`
  and `list_workflows`. Removed, not aliased — the addressing changed, not just
  the name.
- **`func builtin workflow state`.** Replaced by `show`: same argument, strictly
  more output.

### Upgrade notes

- Scripts calling `func <workflow> --scope-id X` become
  `func <workflow> --wf-resume X`.
- **`builtin workflow resume` now returns the walk's exit code**, so a run still
  blocked exits 5 where it used to exit 0. This is the point — a script
  resuming in a loop needs to know whether it finished — but it will change the
  behaviour of a script that ignored the code.
- Agents calling `resume_gate(gate, input)` become
  `answer_gate(input, gate=gate)`, then `resume_workflow(id)` to advance.

### Changed — workflow scopes are their own file

Persisted workflow scopes move out of `.functualize/state.json` into
`.functualize/scopes.json`, with their own format version.

They should never have shared an envelope. `state.json` holds derived data —
fingerprints, run history, the session precondition cache — all of it recomputable, so a
`format_version` mismatch discards the file and the worst case is one extra run. Scopes
are not derived. A scope is the only record of an in-flight run: which steps completed,
which branch the walk took, where it stopped, and the gate payload a human deposited when
they approved something.

Two ordinary actions destroyed them, silently:

- **a version bump.** Bumping `STATE_VERSION` is what a release does. The next unrelated
  write then persisted an empty envelope over every in-flight run — no error, no warning,
  no backup.
- **`func builtin state clear`**, whose help text named only "fingerprints, history".

Now:

- A `STATE_VERSION` bump leaves every scope untouched. The two versions are independent.
- `state clear` keeps scopes and reports how many: *"Kept 3 workflow scopes — pass
  --scopes to clear those too."* `--scopes` discards them, **moving the file aside** rather
  than deleting it, and says where it went.
- An unreadable scope file **refuses** instead of reading as "no scopes" — exit 2 from the
  CLI, `{"error": "scope_store_unreadable"}` from the MCP tools. The refusal leaves the
  file in place so it is repeatable, reports a count rather than content (scope records may
  hold secrets), and names `state clear --scopes` as the way out.
- `state show` and `builtin info` report the scope file's path and version. `state show`
  on an unreadable store prints every other statistic and marks the scope line as the
  fault before exiting 2.
- The walk writes the scope file **once per node** instead of three times.

**Upgrading:** there is no migration. A project holding an in-flight run in the old
`state.json` loses that run once, on the upgrade. Finish or re-start blocked workflows
before upgrading if they matter. (Pre-1.0: breaking changes are free, and a permanent
read-time shim for a one-time transition is the two-store shape this change exists to
remove.)

### Changed — `_events/` no longer reaches into `_config/`

Installing the config event sink moved out of `_events/adapter.py` into a new
`_app/event_wiring.py`. `EventBusAdapter` itself did not move — it depends on
`EventBus` alone and was always legal in `_events/`. Only the wiring, which
touches two peer layers at once, was in the wrong place.

Behaviour is unchanged: the install is still idempotent, still tolerates a
missing `_config._emit`, and still replaces `set_event_sink` with a raising
stub afterwards. Nothing public moved, and `install_adapter` was internal with
a single caller.

The constitution already forbade this import, and nothing caught it. A sixth
import-linter contract, **`Events depends on foundation only`**, now does —
verified by re-adding the import and watching the contract break.

One direction remains ungoverned: `exclude_type_checking_imports = true` hides
`_config → _events` (`EventBus` under `if TYPE_CHECKING:` in `chain.py` and
`sources.py`) from every contract. Documented rather than assumed safe.

### Added — architecture diagrams

Five interactive diagrams under `docs/diagrams/`, covering the layer contract,
system data flow, boot sequence, execution lifecycle, and job/config
resolution. Each carries guided views. JSON specs in
`contributor/architecture/diagrams/` are the source of truth; the HTML is a
reproducible build product.

Mermaid diagrams in the docs are now pannable and zoomable (hold `alt`) via
`mkdocs-panzoom-plugin`.

### Fixed — the documented layer contract did not match the enforced one

`.spec/CONSTITUTION.md` and `docs/guides/architecture.md` both described four
peer layers and five public packages. There are **five** peer layers — `_gate/`
was missing from both — and **six** public packages, `workflow/` being the
omission. Both now name `[tool.importlinter]` in `pyproject.toml` as the source
of truth and present themselves as summaries of it.

### Added — the remote configuration layer

`remote_first()` stops being a lie. It returned `config_resolution_chain=None`
for its whole shipped life, which boot turned into the classic chain, so an
operator selecting it for AWS Secrets Manager got local files and environment
variables with no warning. Selecting it with no remote provider registered now
**raises at construction** rather than degrading (ADR-016).

A config value can name where a credential lives instead of carrying it:

```toml
[data-sync]
password = "aws-sm://prod/db-password"
```

Those are fetched by `func builtin vault sync` and written to a per-project
encrypted vault (AES-256-GCM, one file per project). **Job runs read the vault
and never the network** — resolving live would put a 30-second timeout between
the operator and every run, including runs of jobs that use no secret, and
would end offline work.

- **`func builtin vault`** — `sync`, `list`, `status`, `clear`, `keygen`.
  `list` and `status` need no key: `key`, `annotation`, `provider` and
  `synced_at` are stored in clear on purpose, and only the value is encrypted.
  No surface renders a value.
- **`functualize-aws`** — `aws-sm` (Secrets Manager) and `aws-ssm` (Parameter
  Store, including `SecureString`), with per-value `?profile=`, `?role=`,
  `?region=` and `?account=` overrides.
- **`functualize-bitwarden`** — `bws` (Bitwarden **Secrets Manager**, not
  Password Manager; Vaultwarden cannot serve it).
- **Vault keys** through a new `VaultKeyProvider` protocol:
  `$FUNCTUALIZE_VAULT_KEY` first, the OS keyring only on a real terminal. With
  no key the vault does not open, and there is no plaintext fallback.
- **Three loud degradations, none of them fatal.** A key declared remotely with
  nothing synced falls through and warns, naming which source answered instead.
  A vault older than `[vault] max_age` (default `24h`) warns and still runs. An
  annotation whose plugin is not installed is reported rather than read as a
  literal.
- `functualize.types.http_status_for_status` — the one `RunStatus` → HTTP
  mapping, now consumed by the Lambda and HTTP trigger plugins, which both
  returned a constant `200` regardless of outcome.

`cryptography` is now a core dependency. For `functualize[all]` that costs
nothing — Authlib, SecretStorage, google-auth and joserfc already required it
unconditionally, on every one of the seven build targets. For a bare
`pip install functualize` it is new, and it is not small: 15.9 MB of the
27.1 MB installed footprint.

**`functualize-bitwarden` is not part of `functualize[all]`.** Its
`bitwarden-sdk` dependency is a Rust extension published as wheels for glibc,
macOS and Windows only, with no source fallback, so including it makes `[all]`
impossible to resolve on musl — and `[all]` is what the standalone binaries
bake, so both Alpine/distroless targets could not have been built. There is no
PEP 508 marker for musl, so it cannot be excluded conditionally. Install it
directly: `pip install functualize-bitwarden`.

### Changed — two breaking changes to the skills surface

**`func builtin skills path` prints one directory per line.** It printed
exactly one path, so it composed by substitution:

```bash
npx skills add "$(func builtin skills path)"          # no longer correct
```

A third-party distribution can now host its own skills, so a single path could
only ever be core's, and answering with core's alone silently hid the rest.
Substituting a multi-line string passes it as one argument and fails with a
confusing "No such file or directory". Loop instead:

```bash
func builtin skills path | while read -r dir; do
  npx skills add "$dir"
done
```

**`builtin info --json`'s `skills` key is a list, not an object.** It was an
object or `null`; it is now always a list, `[]` when empty — the same rule
`config` and `discovery_failures` follow. Each entry carries its own
`distribution` and `version`, because a skill read from a host's directory
describes *that host's* release.

### Added — seams for building on functualize

Five places a host distribution could not reach before. `docs/guides/hosting.md`
covers them end to end.

- **`functualize.app.packaging`** is public: how this program was installed
  (`detect_from_process()`, `InstallMode`, `Detection`) and what argv would
  change it (`update_commands`, `install_commands`, `uninstall_commands`).
  Planning returns commands or raises — it never prints, prompts, or spawns —
  so a host with no terminal can call it. The owning distribution is resolved
  rather than assumed, so an application built on functualize upgrades
  *itself*.
- **A distribution can ship its own agent skills** through the
  `functualize.skills` entry point. Every `builtin skills` command reports them
  alongside core's, stamped with their own distribution and version;
  materialization writes `<distribution>-<version>` while core keeps
  `func-<version>`. A broken entry point warns and is skipped — this path is
  reachable from `--help`.
- **`functualize.plugin.ModulePreFilter`** and `DiscoveryConfig.pre_filter`: a
  host whose jobs no `require_*` setting can describe supplies its own
  pre-import predicate. It is ANDed onto the built-in stack rather than
  replacing it. `fingerprint()` is part of the contract — the discovery cache
  replays negative decisions, and hashing the object would rescan every boot
  because `str()` carries its address. A filter without one is refused.
- **`builtin info --job <name>`** now reports what `@job` declared: `category`,
  `tags`, `examples`, `extra_description`. A job declared by convention renders
  the same shape with empty values, so a consumer never branches on which kind
  it is looking at.
- **`[tool.functualize] skill`** in a PEP 723 block is a known key. Parsed and
  exposed on `ScriptMetadata`; nothing consumes it yet.

### Fixed — discovery and gates

- **`JobSources.job_providers` and `functions` are honoured on both boot
  paths.** A caller who declared a provider there got an empty job list and no
  diagnostic; both boot paths now wire them.
- **`builtin info` reports what discovery could not read.** Modules that failed
  to import, parse, or scan are retained and published under
  `discovery_failures`, above the job list — so a short job list explains
  itself instead of looking correct.
- **An unresolvable gate blocks with a reason instead of raising.** The run
  reports `blocked_reason` rather than surfacing a `ValueError` from the
  strategy registry.
- **A dynamically registered job reports its config fields.** `register_dynamic_job`
  now extracts parameters and field descriptors, so such a job renders like a
  discovered one.


### Known limitation

**Concurrent `resume` is not fenced.** Two invocations against the same scope
will both walk it. The scope-file lock serializes the *writes*, so the file
never corrupts, but neither walker knows the other exists and the second
overwrites the first's step records. Making `resume` easy makes this race easy;
the fix is a lease with a fencing token, which belongs with the durable run
layer rather than being half-built here.

## [0.2.3] - 2026-09-04

### Fixed — the seventh binary

`aarch64-unknown-linux-musl` was the one target 0.2.2 could not build, and the
only one that has to compile anything: every other platform gets wheels for all
sixteen tree-sitter grammars `textual[syntax]` pulls in.

Three things were wrong, in order of discovery:

- **The wrong compiler.** python-build-standalone builds its aarch64-musl
  interpreter with clang and bakes clang-only flags into the sysconfig every
  extension build inherits (`--rtlib=compiler-rt`). Alpine's `cc` is gcc, which
  rejects that outright. The x86_64-musl distribution carries no such flag,
  which is why exactly one target failed and why it could not be reproduced on
  any other.

- **No headers.** The grammar sdists ship `src/parser.c` and omit every header
  it includes — `tree_sitter_json-0.24.8.tar.gz`'s entire `src/` is one `.c`
  file. Nothing else supplies them: Alpine's `tree-sitter-dev` has only the
  runtime `api.h`, and the `tree-sitter` wheel has no headers at all. The core
  headers are now vendored from tree-sitter at a pinned tag.

- **One sdist that cannot be repaired from outside.** `tree-sitter-xml` wants
  `"../../common/scanner.h"`, and the copy at its own `v0.7.0` tag then wants
  `"./ts_assert.h"`, a file that tag does not contain — its published sdist was
  built from some later commit.

So this target installs **the one grammar the code actually uses** rather than
all sixteen. `TextArea.code_editor(language="python")` in the shortcut-save
modal is the only syntax-highlighted widget in the tree, and
`tree-sitter-python` publishes an aarch64-musl wheel. Highlighting is
unaffected; the fifteen unused grammars are simply not installed.

Narrowed for that target alone. x86_64-musl builds all sixteen without trouble
and is untouched — degrading a platform that works, for symmetry with one that
cannot, would trade real functionality for tidiness.

**All seven platforms now build.**

## [0.2.2] - 2026-09-04

### Added — the standalone binary manages itself

`func builtin self update` on a standalone install now **replaces the binary**.
It reads the release source baked into the distribution, fetches that release,
verifies the archive against its `SHA256SUMS` *before unpacking*, and swaps the
file through a staged `os.replace` in the target's own directory — atomic, so
an interrupted update leaves one working binary or the other, never a truncated
file. An archive the checksums file does not mention is refused exactly like one
that fails to match.

`self install`, `self uninstall`, `plugin install` and `plugin uninstall` work
on a standalone install too, through the bundled interpreter's own pip. A binary
is the install method for a machine with no Python toolchain, so requiring `uv`
on `PATH` to add a dependency would defeat it — and the baked distribution ships
no uv. `self python -- ...` remains the escape hatch; `self uv` is the one
command a standalone install does not have.

The release source is baked, never hard-coded. An application that builds its
own PyApp binary over functualize writes its own `standalone-release.json` and
points its users at its own releases; its absence refuses cleanly rather than
offering functualize's artifact to somebody else's users.

### Fixed — the binaries 0.2.1 announced and could not build

**All seven `binaries` jobs failed on 0.2.1.** The reported error was PyApp
panicking without `PYAPP_DISTRIBUTION_PYTHON_PATH`, but fixing that alone was
not enough: building a binary locally showed the baked artifact was unusable in
a second, quieter way.

- **A virtual environment is not a distribution.** The bake produced
  `uv venv --relocatable`, whose `bin/python` is a symlink to the interpreter it
  was created from and whose standard library lives in that interpreter's
  prefix. Unpacked on another machine it contains no Python at all, and the
  binary died on launch with `project execution failed / No such file or
  directory (os error 2)`. The bake now copies the python-build-standalone
  installation itself.

- **uv installs a workspace root as editable by default**, writing a `.pth`
  that points at the build machine and leaving no package in site-packages — a
  binary that starts and then imports nothing. The bake passes `--no-editable`
  and asserts no editable `.pth` survives.

- **`uv python install` offers only the host libc's distributions**, so a musl
  target baked on a glibc runner would embed a glibc interpreter. The musl bakes
  run inside Alpine, with `build-base` installed because aarch64-musl has no
  published wheel for one dependency.

- **The size-measurement step failed six working builds.** `ls a b` exits
  non-zero when one of the two names is absent, and under `set -o pipefail`
  that failed the job *after* a successful ten-minute build.

- **A `python.exe` at the distribution root**, not under `Scripts/`, is the
  Windows layout for a standalone install.

### Fixed — a standalone install could not be identified

PyApp launches the application as `python -c "..."`, so `argv[0]` is the literal
string `-c`. Self-management reverse-maps that to a distribution, found nothing,
and read a healthy binary as a degraded install: every mutating command refused
with exit `3`, `self doctor` reported "self-management is unavailable here", and
the installation registry recorded `<prefix>/bin/-c` — a path that never existed
— which it then correctly reported as stale on the run that created it.

Identity now comes from PyApp itself, which supplies the executable's absolute
path in `PYAPP` when built with `PYAPP_PASS_LOCATION=1`. A standalone install is
no longer degraded for want of an owning distribution: it has none by
construction, because it is a file rather than a package.

`self update` previously delegated to `func pyapp update`. That command does not
work on a pre-baked binary: PyApp hides it unless `PYAPP_EXPOSE_UPDATE=1`,
refuses it outright under `PYAPP_SKIP_INSTALL=1`, and would `pip install
--upgrade` from an index if it ran — dissolving the offline-complete
distribution the binary exists to be.

`install.sh` and `install.ps1` work from **this** release onward; 0.2.1's note
to that effect was premature, as it shipped no binaries.

## [0.2.1] - 2026-09-04

### Fixed — the release pipeline that could not deliver 0.2.0's binaries

**No library changes.** This release exists to ship the standalone binaries that
0.2.0 announced and could not produce. If you install from PyPI, 0.2.1 and 0.2.0
are the same code.

The binary pipeline shipped in 0.2.0 and ran for the first time on its tag —
these stages cannot execute before a tag exists, so the tag *was* the first test.
Three defects surfaced:

- **The `macos-13` runner label was retired on 2025-12-04.** A workflow naming a
  dead label does not fail — it queues forever. The release sat "in progress"
  for an hour with no runner ever assigned. Now `macos-15-intel`, which is the
  last x86_64 macOS image GitHub will offer.

- **The binary and checksum stages required their entire upstream matrix to
  succeed.** `needs.<job>.result` is the aggregate across a matrix, so one
  target failing skipped all seven — `fail-fast: false` buys nothing across a
  stage boundary. A broken platform now costs its own binary and nothing else.

- **The GitHub Release depended on the binaries.** A failed binary build
  therefore skipped the release entirely, leaving PyPI with the version and
  GitHub with a bare tag. It is now gated on the PyPI publish alone; the wheel
  is the primary artifact and the binaries ride along.

`install.sh` and `install.ps1` work from this release onward. 0.2.0 remains a
PyPI-only release.

## [0.2.0] - 2026-09-04

### Added — a standalone binary, and installations that manage themselves

- **A single executable with Python and every first-party plugin inside it.**
  No prerequisites, and **the first run needs no network** — the distribution is
  baked into the binary rather than downloaded on first launch.

  ```bash
  curl -LsSf https://raw.githubusercontent.com/raicing-ai/functualize/master/install.sh | sh
  # Windows: irm .../install.ps1 | iex
  ```

  Seven targets, named by Rust target triple, with a checksum file covering all
  of them. **musl is included**, because the audience for a Python-free install
  is disproportionately on Alpine or in a container where glibc is absent, and
  the install script picks it by reading which dynamic loader is present rather
  than by guessing from the distribution name.

- **`func builtin self doctor`** reports how this `func` was installed, which
  distribution owns it, whether the CLI can actually boot here, and every other
  `func` that has run on this machine. It is intercepted **before the app
  boots**, so it still answers when the thing you are diagnosing is boot itself.

- **`func builtin self update`** upgrades in place and then restores what you
  had added — including packages installed through the escape hatch that were
  never recorded anywhere. It works out which of `uv tool upgrade`,
  `pipx upgrade`, `uv lock && uv sync` or the binary's own updater applies.

- **`func builtin self install <package>`** for a dependency your jobs import,
  and **`func builtin plugin list|install|uninstall`** for extensions. The two
  are recorded separately: `plugin list` never shows a plain dependency.

- **`func builtin self python -- <args>`** and **`self uv -- <args>`** run the
  owned environment directly, for anything these commands decline to do. Bare,
  each prints exactly one absolute path and nothing else, so it stays capturable.

- **`func builtin info`** gains the install mode and owning distribution.

### Changed

- **Every mutating self-management command prints the exact command it will run
  before running it**, and does nothing without confirmation. `--yes` skips the
  prompt, never the printing.

- **An installation functualize does not own refuses to be managed.** A bare
  `pip install` into a system interpreter prints guidance naming the tool that
  *does* own it, changes nothing, and exits `3`. A script can tell that apart
  from "the action ran and failed".

- **`func builtin skills install` now takes the terminal in the inline shell.**
  It shells out to `npx skills add`, which prompts; on the TUI's worker path the
  child was drawing onto the terminal underneath the interface.

### Fixed

- **A builtin subcommand name declared terminal-owning by one command family no
  longer matches in every other family.** `config edit` owning the terminal did
  not imply `skills edit` would, but the check was flat and could not tell them
  apart.

## [0.1.3] - 2026-09-03

### Changed — the config ladder is now whole for booleans

- **A boolean set `true` in a config file can be turned off from the command
  line.** The ladder has always promised `CLI > env > file`. For booleans it was
  three-quarters true and nothing said so: no spelling could override a
  configured `true`, on either surface.

  ```bash
  func deploy run --no-verbose     # a job's config-model boolean
  func deploy --no-strict run      # a GroupOptions boolean, mid-path
  ```

  Every boolean now renders as a `--x / --no-x` pair. Absence is still absence —
  the option carries `default=None`, so a flag nobody typed resolves from env,
  file and default exactly as before.

  There were previously **four boolean shapes rendering three different ways**,
  with no rule a reader could infer: a plain signature bool got a pair, the same
  bool carrying a short flag did not, and neither config-model nor `GroupOptions`
  booleans did. One rule now decides for all of them, and both CLI surfaces ask
  the same function — otherwise `--no-cache` could mean different things
  depending on how the program was invoked.

  **When a field is literally named `no_x`,** it owns `--no-x`, and `x` renders
  with no negative form. Click enforces nothing here and binds by declaration
  order, so the same two fields used to give opposite results depending on which
  was written first. The guarantee is determinism, not detection.

### Fixed

- **A `@workflow` job no longer walks its graph before rejecting a bad launch
  argument.** `app.execute("release", verison="1.4")` used to run every step,
  block at the gate, wait for a person to approve the release, and only then
  fail at the epilogue — spending the approval on a run that could never have
  succeeded. A plain job rejected the same typo immediately.

  Arguments are bound and validated before the graph walks. Nothing is written
  to the run state store, so a refused resume leaves an approved, blocked scope
  untouched and still resumable. This matters most through the trigger plugins,
  whose whole job is turning an external event into a run.

- **A config field's short flag now works on a cold boot.** `Option("-s")` was
  recovered only from the cached descriptor, so `-s` worked on a warm boot and
  was unknown on the first run of a project.

### Removed

- **`--flag=value` is no longer accepted for a boolean.** It worked on exactly
  one of four combinations — a `GroupOptions` boolean on the `func` surface —
  because that parser never asked whether the flag was a boolean, while click
  always refuses a value on a flag. The identical command therefore succeeded
  on one surface and failed on the other. Both refuse now, and `func` names
  `--no-<flag>` as the replacement.

### Migration

Help output changes for every boolean config field (`--dry-run` becomes
`--dry-run / --no-dry-run`); update any assertion on exact help text. Replace
`--flag=false` with `--no-flag`. No other command line stops working — adding a
spelling is additive.


## [0.1.2] - 2026-08-31

### Added — the agent-facing surface

- **`func builtin info` grew subcommands — job discovery without prose parsing.**
  Core could describe a job's inputs as JSON Schema, but only through the
  `functualize-mcp` plugin; without it an agent had to parse a prose listing or
  walk every group's `--help` one command at a time.

  ```bash
  func builtin info schema                 # every command's arguments as JSON Schema
  func builtin info schema --kind job      # the project's jobs only
  func builtin info schema --kind builtin  # func's own commands only
  func builtin info schema <name>          # one command, by dotted path
  func builtin info jobs [--json]          # the catalogue
  func builtin info jobs <job>             # one job in detail
  func builtin info all [--json]           # jobs + config + environment, one document
  ```

  It covers **jobs and builtins alike**, by walking the one command tree rather
  than the job list — `CommandNode`'s own contract is that "nothing here
  distinguishes a job from a builtin". Otherwise an agent would still have had
  to walk `--help` down through the ~30 builtin subcommands. Each entry carries
  `kind` and `path` (the segments to type, as an array) alongside the MCP tool
  fields.

  Bare `func builtin info` is unchanged — it is what every skill and doc points
  at. `--help` gained a labelled `For AI agents:` block naming the schema
  command and both its filters, `FUNCTUALIZE_CLI_OUTPUT`, and `skills list`, so
  the whole command surface is one call away from the first thing anyone runs.

  The block renders on **both** entry points — `func` and a project's own
  `main.py` — spelled for whichever was invoked, so it never tells you to run a
  `func` that may not be on PATH. For a program name long enough that the
  aligned table would exceed 72 columns it drops the description column rather
  than overflow, because a block emitted verbatim has nothing to re-wrap it.

  The JSON Schema renderer moved into core (`functualize.app.utils.job_input_schema`)
  and the MCP plugin now calls it, so an MCP tool definition and
  `func builtin info schema` cannot describe a job differently.

- **`func builtin skills` — the agent skills that ship with your functualize.**
  Functualize ships four Agent Skills (`functualize`, `functualize-app`,
  `functualize-cli`, `functualize-skill`) that teach a coding agent the contracts
  which are invisible from the file it is editing: capabilities are injected by
  parameter type, a returned value is not printed, discovery is convention plus
  filters, `func` is often not on PATH. They now travel *inside the
  distribution*, so what an agent reads is the version you actually installed.

  ```bash
  func builtin skills list          # what ships, with descriptions
  func builtin skills install       # into this project, via the skills CLI
  func builtin skills path          # composes: npx skills add "$(…)"
  func builtin skills materialize   # copy to $XDG_DATA_HOME, version-stamped
  ```

  `install` sources the *local* directory rather than a git ref, which is what
  pins the skills to the installed release — retiring the version-drift cost
  ADR-006 accepted, without building the agent-path installer it deferred.
  Without Node, `cp -R "$(func builtin skills path)"/* .claude/skills/` does the
  same job. The location is surfaced in the `func --help` epilog and in
  `func builtin info`, both computed rather than hardcoded.

- **A fourth skill, `functualize-cli`,** covering the operator surface: install
  and upgrade, which environment `func` lives in, the XDG config and data
  layout, settings precedence, the TUI, cache and runtime state, and shell
  completions.

### Changed — the agent-facing surface

- **`[cli] output` now selects a renderer instead of being ignored.** The
  setting resolved, validated against `{rich, plain, json}` and warned on bad
  values — and was read by nothing except `config show` printing it back.
  It now drives the `builtin info` family: `json` emits structure with no flag
  (`export FUNCTUALIZE_CLI_OUTPUT=json`), `plain` drops the box-drawing
  characters that made piped output unparseable, `rich` stays the default. An
  explicit `--json` overrides it. Named in both `func --help` and
  `func builtin info --help`, because a setting nobody can discover is worth
  about as much as one that does nothing.

- **`skills/` is now packaged.** Force-included into the wheel as
  `functualize/_skills` and added to the sdist. Previously it shipped in neither
  artifact and was referenced by no document in the repository.

### Fixed — surfaces that disagreed with each other

- **Three agent-facing surfaces worked only when invoked as `func`.** All found
  by the dual-surface `cli_run` harness, running each test against `func` *and*
  against a project's own `main.py`:

  - `FUNCTUALIZE_CLI_OUTPUT` did nothing on a project's own app. The variable is
    folded into the CLI settings store, and a project's `main.py` builds no
    store — so the documented "export it once instead of passing a flag" path
    silently failed on the entry point an agent inside a project actually runs.
    The environment is now read as a fallback, leaving `func`'s precedence
    unchanged.
  - `info all` omitted its `config` key on that same surface, so the shape of a
    document meant to be *parsed* depended on which entry point produced it.
    The key is always present now, with nulls when there is no store.
  - The `For AI agents:` `--help` block did not render there at all (see above).

- **Builtin command flags were published as untyped strings, under the wrong
  names.** Three defects in the command tree, all invisible while nothing read
  it — `CommandNode.params()` had no production consumer before `info schema`:
  click's type vocabulary (`integer`, `boolean`, `choice`) was absent from
  `TYPE_MAP`, so every builtin flag degraded to `"type": "string"`; the
  published name was the Python identifier rather than the flag, so
  `@click.option("--json", "json_out")` would have told a caller to type
  `--json-out`; and click's `Sentinel.UNSET` (its marker for "no default", which
  is not `None`) serialized through as the literal string `"Sentinel.UNSET"`.

- **Engine-injected capabilities were published as required *tool* arguments.**
  The same drift fixed below under "a job taking `sh: Shell` broke on its second
  invocation" had a second victim nobody had looked at: a job declaring
  `out: Stdout, sh: Shell` advertised `out` and `sh` as **required string
  inputs** on every descriptor-driven surface, live MCP tools included. The CLI
  was unaffected because it tests the live annotation on a separate path, which
  is why the leak survived — the only surface that leaked was the one with no
  test comparing it to another.

  Both surfaces now render from `_primitives/job_schema.py` and subtract the one
  list in `_primitives/capability_names.py`, and
  `tests/discovery/test_capability_parity.py` checks the *behaviour* — that
  extraction really drops those parameters, on the live public types and under
  deferred annotations.

  The existing property test could not have caught this: it builds its stub
  types *from* the same list, so it verified "everything in the list is
  excluded" and was blind to anything the list forgot.

- **Agent skills described APIs that do not exist.** Found by the new
  `tests/skills/` conformance suite, which checks every claim in the shipped
  prose against the running framework: the capability table called the
  per-invocation `State` capability "persistence across runs"; `TestRunContext`
  was documented as a constructor when it is a builder reached via `.create()`;
  tests asserted on a `CapturingLog.messages` attribute that does not exist
  (the record is `.calls`, holding `(level, message)` tuples); the `--output`
  vocabulary omitted its default `auto`; and the install suggestion omitted the
  `[cli]` extra, which is where `click`, `rich` and `textual` live — a bare
  `functualize` install produces a `func` that cannot run.

### Fixed — the pipeline features did not work

`functualize` declared four pipeline features that did not behave as
documented, and accepted one declaration it never acted on. Each defect hid the
next, which is why they shipped together: the first made every job re-run, so
the false clean the third would have produced was never reached, and the second
made a warm boot silently swallow the exit code that would have shown it.

- **A job with a `Log` (or any capability) parameter could never report fresh.**
  The fingerprint key hashed the *whole* of the call arguments, including the
  DI-injected capability instances, and an object's `repr` carries its memory
  address. So the key changed every run: the job re-ran forever and its
  `.functualize/state.json` grew without bound. The key is now a function of the
  job's resolved config plus the arguments the **caller** passed — the executor
  subtracts its own injections exactly, because it records them as it makes them.

- **`FromJob` silently delivered nothing across processes.** Three readers
  addressed the fingerprint record under `compute_args_hash(None, {})` while the
  writer wrote under the resolved config, so for any job with a config class
  they read a key nobody had written. The consumer's body did not run, no error
  was raised, and the process **exited 0**. Every reader and the writer now
  derive the key through one function.

- **`func builtin why` contradicted the run that had just happened.** Same root
  cause, at the explain site — and at *both* verdict sites, the dependency line
  and the headline.

- **A job annotated with a pydantic return type, or consuming a `FromJob`
  parameter, failed with a `ValidationError` before its body ran.** There were
  **seven** copies of "which parameter is this job's config class", and they had
  drifted: one iterated the type-hints mapping's *values*, so a return
  annotation became the config class; one resolved hints without
  `include_extras=True`, so `Annotated[Envelope, FromJob(...)]` collapsed to
  `Envelope`; one unwrapped `Annotated` deliberately and took the upstream
  envelope as config; one read raw annotations, so under
  `from __future__ import annotations` it could never find a config class at
  all. One rule now, in one place.

- **A pydantic model in a jobs module could not be instantiated if it referenced
  another model by name.** The discovery scan exec'd job modules without
  registering them in `sys.modules`, and pydantic resolves forward references
  through `sys.modules[cls.__module__]` — which `from __future__ import
  annotations` makes universal. The error named a class defined ten lines above
  it.

- **A job that raised exited 0, in silence, on warm boot.** The command wrapper
  built from the discovery cache — used for every invocation after the first —
  returned its result and inspected nothing. A gate pause exited 0 instead of 5,
  and a refusal exited 0 instead of 3. The exit-code table is a contract with
  scripts and agents; it held only on a project's very first run. Both command
  builders now route through one boundary.

- **A job taking `sh: Shell` broke on its second invocation** with
  `Error: Missing argument 'SH'`, and `out: Stdout` broke on every invocation.
  The discovery scan's list of engine-injected parameter types was one of five
  hand-maintained copies, and was missing both. One list now.

- **A job reported up to date with the artifact it promised to produce
  deleted.** `Fingerprint(method="checksum")` never consulted `generates`;
  `method="timestamp"` always had. Two methods of one feature disagreeing.

### Fixed — the follow-up audit

An independent audit re-implemented the target pipeline from scratch, against
the branch above, and found three defects the nine-criterion gate could not see.
Two of them are that branch's own thesis turned back on it: it consolidated the
*result* half of the cold/warm command pair and left the *parameter* half as two
copies, and it fixed three instances of "one fact, N hand-maintained lists"
without changing the pattern.

- **An app resolved a config field to its pydantic default from its second run
  onward, and a required config field made the app uninvocable.** On a
  `FunctualizeApp` + `CliAdapter` entry point, warm boot builds commands from
  the cached descriptor, and the two parameter builders disagreed: the cold one
  passes `default=None` so the resolution ladder stays reachable, the warm one
  passed the model's default *explicitly* — which lands in the top precedence
  tier and outranks the config file, the environment, and every other source. A
  **required** field additionally became a positional argument, so the app
  answered `Error: Missing argument 'TOKEN'` from its second run onward.

  This also broke the "one fingerprint key for every reader and writer"
  guarantee through the config half: the writer hashed the config the run
  received, the reader hashed the config the resolver returns, so `builtin why`
  contradicted the run and a `FromJob` consumer read a key the upstream's warm
  runs never wrote. The bare `func` CLI was immune, which is why nothing caught
  it. The discovery cache version is bumped (18 → 19) and rebuilds on first use.

- **`Fingerprint(generates=["dist/*.whl"])` could never report fresh** — the
  form the `@job` docstring itself advertises. `sources` were globbed;
  `generates` were tested as literal paths, and `(root / "dist/*.whl").exists()`
  is always false, so the job reported `output missing` and rebuilt forever with
  no error to say why.

- **Declared inputs could not live outside the project.** Absolute patterns,
  `../` patterns and patterns reaching through a symlinked directory were all
  globbed and then discarded by a containment check that had been there since
  the first commit, justified by one docstring line about the storage format.

- **A `@workflow` `Gate` was unresumable from an app entry point.** `--scope-id`
  was a pre-command flag of the bare `func` CLI only, so a gate on a
  `FunctualizeApp` blocked at exit 5 forever and the deposited input was never
  read.

### Added

- **`Sources`** — a job can read the inputs its own `Fingerprint` declared,
  without restating the glob:

  ```python
  @job(cache=Fingerprint(sources=["src/**/*.yaml"], generates=["out.json"]))
  def parse(sources: Sources) -> Parsed:
      files = {path: Path(path).read_text() for path in sources.keys()}
  ```

  Each entry carries `mtime`, `size` and `sha256` — the record the pre-flight
  already computed on every run and discarded. `sources.declared` distinguishes
  "declared no sources" from "declared sources that matched nothing".
  See [ADR-012](contributor/adr/012-resolved-sources.md).

- **`RunStatus.REFUSED`** — a job that declined to run because a declared
  precondition for running it was not met. Exits **3**.

- **`--force`** — run a job even when it is up to date. A pre-command global on
  both CLIs (`func --force build`, `app.py --force build`). It overrides a fresh
  fingerprint and a satisfied `status` guard; it does **not** override a failing
  `Precondition` (still 3) or a gate awaiting input (still 5) — those say the
  declared conditions for running were not met, which `--force` does not change.
  Previously the only way to re-run a fresh job was to touch a source file or
  delete a state directory whose location was reported nowhere.

- **`func builtin why <job> --json`**, and `why` exited non-zero when the job
  would run. `ExitCode.STALE` (4) had been pinned in the exit-code table since
  the table was written and was produced nowhere; 0.1.2 gave it its first
  producer and made `why` scriptable. **Superseded** — that producer was retired
  again (see the unreleased change at the top of this file): every answered
  verdict exits **0**, would-run included, and the run/not-run distinction is
  data — `will_run` and `state` in the payload, the headline in the prose. The
  JSON is built from the same guard verdicts the prose renders, so the two forms
  cannot disagree.

- **`--scope-id` on a job command**, on both surfaces: `app.py walk --scope-id
  <id>`. The pre-command `func --scope-id <id> walk` still works.

- **The shared `cli_run` test fixture is parameterised over both entry
  points** (`func` | `app`), with an explicit `surfaces(...)` marker for the
  cases where the second is not meaningful. 23 test files exercised only the
  bare `func` CLI, which is why the config defect above survived —
  `test_secret_surface_parity.py`, whose stated job is cross-surface config
  agreement, was among them. Two genuine cross-surface gaps surfaced
  immediately and are recorded rather than closed: a group listing answers
  exit 0 on stdout from `func` and exit 2 on stderr from an app, and the app
  surface has none of the pre-command discovery-filter flags.

- **`contributor/reference/execution-lifecycle.md`** — the twenty steps of
  `_execute_lifecycle` and the constraint that fixes each one's position,
  with a test that fails if the source order changes. The constraints existed
  only as comments inside a 323-line method.

- **`func builtin state show` and `builtin info` report the state-store mode.**
  There are two — `project` (a `.functualize/` directory was found; the ledger
  lives in your project) and `standalone` (the `$XDG_CACHE_HOME` fallback for a
  loose script). That has always been the behaviour and was documented nowhere;
  `mkdir .functualize` is the switch, and the task-runner guide now says so
  beside `Fingerprint`.

### Changed (breaking)

- **A stage whose declared inputs resolve to no files now refuses and exits 3.**
  It previously reported "up to date — 0 sources unchanged" and exited 0: a
  checksum run over an empty source map compares nothing and finds nothing
  changed. A stage could certify success having verified nothing.

- **A failing `Precondition` now exits 3, not 1**, and reports
  `RunStatus.REFUSED` rather than `RunStatus.FAILURE`. Its own docstring has
  always described refusal semantics ("non-zero = refuse"); reported as a
  failure it was indistinguishable from a job that ran and threw. **If your CI
  greps for exit 1 to detect a failed precondition, it must now look for 3.**

- **A job that raises now exits 1 on a warm boot**, where it previously exited
  0. This is the fix above, stated as the compatibility break it is: a pipeline
  that appeared to pass may now correctly fail.

- **Every stored fingerprint key changes once.** Excluding capabilities and
  unifying the readers changes the key for every job. Existing records become
  unreachable, so each job runs one extra time after upgrading. Nothing is lost
  and no action is needed.

- **`Fingerprint.generates` entries are glob patterns.** `dist/*.whl` now means
  a wheel whose version is not known in advance, not a file literally named
  `*.whl`. A pattern matching **nothing** is a missing output and forces a run —
  the same verdict as an absent literal path. Nobody can have relied on the old
  behaviour, because the old behaviour was "rebuild every time".

- **`Fingerprint.sources` and `generates` may name paths outside the project**,
  and each path is recorded as written. A pattern that silently matched nothing
  may now match, so a job that reported `declared sources resolved to no files`
  may now run. Existing records are unaffected: every key in the wild came from
  an in-project relative declaration, and those are byte-identical under the new
  rule. A record keyed by an *absolute* path will not match on another machine,
  so that machine re-runs the job once. See
  [ADR-013](contributor/adr/013-declared-paths-anywhere.md).

- **`func builtin why` no longer always exited 0.** It exited 4 when the job
  would run, 3 when it would refuse, 5 when it is blocked at a gate, so a script
  doing `func builtin why <job> && …` changed meaning: the verdict became
  something a script could branch on. **Superseded in part** — the exit-4 branch
  was retired with the change above. 3 and 5 still hold, a would-run job answers
  0, and the verdict to branch on is `will_run` in the `--json` payload.

- **Every run status routes through the exit-code table.** `deliver_job_result`
  hand-coded `BLOCKED` and `REFUSED` and let every other status fall through to
  exit 0. No currently-observable exit code changes — nothing reaches that
  fall-through today — but an unmapped status now exits 1 rather than 0.

- **`@job(matrix=...)` now raises `TypeError`**, and `NodeKind.MATRIX` is
  removed. The keyword was accepted, validated, serialized and cached, and read
  by nothing — matrix expansion was dropped by decision and only the declaration
  surface survived, so a job declaring it ran once with its axis parameter
  unbound and no error. `NodeKind.MATRIX` was constructed nowhere.

  The discovery cache version is bumped (17 → 18) and rebuilds on first use.

## [0.1.1] - 2026-08-29

### Fixed — the job metadata cache ignored your discovery settings

- **`exclude_patterns` and `--exclude` did nothing against a warm cache**, in both
  directions. Adding `[discovery] exclude_patterns` to your config after having
  run the tool once was silently ignored until you knew to run
  `func builtin cache clear`.

  Worse, and the reason this is a patch release: a **single `--exclude`
  invocation removed the excluded jobs from your CLI permanently**. No flag set,
  no config entry, no diagnostic — `func <job>` simply answered
  `Unknown command`. The job was not shadowed or deprioritised; it was gone until
  the cache was cleared by hand.

  The filters themselves were correct, and `func builtin config show` reported
  your settings correctly. The cache header fingerprinted the format version, the
  package version, the Python version and your dependencies — and not the
  discovery filter settings that decide what the cache contains. It now carries a
  `discovery_hash`, and a mismatch discards the cache the same way a format
  change does. See [ADR-010](contributor/adr/010-discovery-cache-filter-awareness.md).

  **If you ran `--exclude` on 0.1.0, you have a poisoned cache on disk right
  now.** The cache format version bump repairs it on your first command after
  upgrading; you do not need to do anything.

### Fixed — three more places the cache and the filters disagreed

Found by an adversarial review of the fix above. All three are follow-ons from it
rather than new ground: see
[ADR-011](contributor/adr/011-discovery-fingerprint-completeness.md).

- **`exclude_patterns` only applied to your first jobs directory.** It was matched
  relative to `jobs_directories[0]`, and any file that was not under that
  directory was admitted without being judged at all. So in a project with two
  job directories, one exclusion governed the first and silently skipped the
  second. It now matches relative to whichever scan root contains the file, which
  is what the documentation already described.

  This is a **behaviour change**: an exclusion that previously applied to one of
  your job directories now applies to all of them. It only ever excludes more,
  never fewer.

  The same gap made the cache wrong. That first directory is not one of the
  settings `discovery_hash` covers, so *reordering* `jobs_directories` changed
  what the cache should hold while the fingerprint stayed identical — the warm
  cache then replayed the wrong answer. Fixing the filter closes both.

- **`func builtin cache rebuild` threw away its own work.** It wrote no
  fingerprint, so the very next command decided the cache was stale and rescanned
  — printing a warning, in every project, even with no filters configured. It also
  ignored your filters while rebuilding. It now rebuilds under the filters in
  effect, including flags on its own invocation, and the result is reused.

- **Monorepo parent projects rescanned on every boot.** A child project declared
  with `children=` wrote into its *parent's* cache file and erased the parent's
  entries, and the parent then re-scanned every single boot with a warning on
  stderr. Child projects now keep their own cache.

The cache format version moves to 17, so the first command after upgrading
rebuilds once. You do not need to do anything.

### Fixed — examples and their guards

- **`examples/plugins/file_based_plugin` published four commands**, three of which
  were its own test suite, against the one its README documents. Its tests moved
  under `tests/`, below the default scan depth.

- Two guards added for the class of defect that produced it, both of which would
  have caught it: a doc-verify scenario that runs the command that page
  publishes, and a CI job that runs each published example command **from a clean
  clone**. The originating defects were files that existed on a developer's disk
  and not in git, which every existing job structurally could not see.


### Fixed — the interactive shell under `GroupOptions`

- **Nine defects, one cause.** A `GroupOptions` subclass declares flags at a
  *group* that every job beneath it inherits, typed mid-path:
  `func deploy --env prod web run v1.2`. The kernel shipped working; the shell
  did not follow. Its **read** paths walked the group tree while every
  **write-back** path still read the bar's first token as the job — and under a
  group, that token is the group.

  Editing any field truncated the command to `deploy`; the bar was rewritten in
  a dotted spelling its own resolver refuses; the group flags the user typed
  vanished; a path segment bound to the job's first positional (`image` became
  `"web"`, silently); Ctrl+S saved a shortcut naming a group, which cannot be
  invoked; no config panel appeared for any grouped job; readiness was computed
  against the group, so the bar read READY whatever the job was missing;
  missing-argument detection reported "not a command"; and completion spilled
  path segments and a deeper group's flags into the job's own arguments,
  retiring flags the user had not used.

  None of it was reachable without a project declaring a `GroupOptions`
  subclass, and none existed until now — see
  `examples/standalone/group_options_lab/`.

### Fixed — a scrutiny pass over the above (2026-08-28)

Reviewing the work above against its own intent found eight more defects, six
reproduced against a running app. They are recorded as amendments and new
decisions in ADR-009 because each was a rule the branch had already written
down and not enforced.

- **Editing a group's row in the config table discarded the edit.** The row
  was handed to the emitter as one of the job's own, so `[deploy] --env` came
  out as `deploy web run v1.2 -e prod` — a *job* flag named `env`. The walk
  hands that back as no group value at all, the bar still read Ready, and the
  job ran on the group's unedited value with nothing reported anywhere.
- **`r` on a group's row did nothing.** A value typed on the bar reached the
  row marked as un-edited, so reset short-circuited; and the handler cleared
  the job's overrides, which is not where a group's value lives. There was no
  way to clear a group override from the panel.
- **Every builtin greyed out in a project declaring `GroupOptions`.** The
  group tree holds jobs, so `builtin env` resolved to nothing and the bar
  refused it — and Enter, which fires only on Ready, became a silent no-op.
- **`--image v1.2` read Ready and could not run.** A positional is a click
  argument with no flag spelling; the new unknown-flag check compared names,
  not shapes. A boolean carrying a short flag has no `--no-` half either, and
  that spelling was accepted. Both are now derived from the same param builder
  the CLI runs.
- **A value containing a space resolved to nothing.** The emitters quote; every
  reader split on whitespace. One shlex-based tokenizer now owns the inverse.
- **The Config Files panel showed only the deepest group's fields.** It read
  one section — the job's — so `[deploy]`'s `env`, in the same file two lines
  above `[deploy.web]`'s `region`, was never listed.
- **An app's own entry point refused mid-path flags entirely.**
  `glab deploy --env prod web run v1.2` answered `No such option '--env'`
  while `func` ran it: the adapter builds a real click tree and never reaches
  the dispatcher's walk. Each group now carries its declared options as click
  params. **The two entry points are one surface again.**
- **The grep gate was a comment, not a check.** It is now a test, and it
  caught a new violation the same day it was written.

### Added

- **Group options render in the shell's panels.** The Config Table, pre-flight
  summary and diff show each inherited flag with a dimmed `[deploy]` prefix
  naming the group that declared it, after the job's own fields and outermost
  group first. Rows filter by group as well as by field name. A group option
  declared `Secret[str]` masks exactly as a job's credential does.
- **The Job Browser shows commands as they are typed** — `deploy web run`,
  not `deploy.web.run` — and its filter accepts dots, spaces or hyphens.
- **The pre-flight header renders the CLI spelling.** It printed the dotted
  name directly beneath a bar showing the spaced one; the dotted form is a
  spelling the shell does not accept back. This changes the header for
  ungrouped projects too.
- **An unknown job flag no longer reads READY.** Position is what separates a
  group's flag from the job's own, so `deploy web run --env prod` asks for a
  job flag named `env` and there is none. The shell used to show Ready and a
  full pre-flight panel listing `--env` one line above under `[deploy]`, then
  fail at dispatch. It now says `Unknown flag: --env`.

  **This applies to every project, grouped or not**: `greet --nonsense bob`
  now greys out too. A boolean's negative spelling is still accepted, because
  click renders a job's boolean as a pair — `--verbose/--no-verbose` — and the
  negative half is a real flag even though no field is named `no_verbose`. A
  **group's** boolean has no such pair (`_flag_aliases` in `_cli/dispatch.py`
  builds only the positive form), so `deploy --no-dry-run web run` is refused
  by the shell exactly as dispatch refuses it.
- **`examples/standalone/group_options_lab/`** — two levels of group
  inheritance, a job under both, an ungrouped control, a required positional
  and a group credential.

### Performance

- **Boot scans installed entry points once instead of seven times.** Constructing
  a `FunctualizeApp` asks seven questions of the same package metadata — plugins,
  domains, the ai/state/tasks provider groups, and the format and remote config
  provider groups — and `importlib.metadata.entry_points()` walks every installed
  distribution on each call, because the group argument filters the result rather
  than narrowing the scan. The seven now share one snapshot taken on first use.
  Measured over 16 interleaved runs on a 215-distribution environment: median
  construction **111.9 ms to 73.3 ms, a 34% reduction**, paid back on every
  surface — CLI, TUI, MCP, and direct run alike. A process that needs to observe
  a newly installed distribution can drop the snapshot with
  `functualize._primitives.entry_points.clear_entry_point_cache()`.

### Removed — silently wrong values

These three read config in ways that outranked the documented convention, so the
correct value was *unreachable* while they stood. They are removed outright with
no deprecation window: this project is pre-1.0, and `.spec/CONSTITUTION.md`
forbids compat shims.

- **A bare, unprefixed `FIELD` environment variable no longer populates a job
  config field.** `_config/job_config.py` read `os.environ[FIELD.upper()]` ahead
  of everything else, so a field named `user` resolved to your shell's `$USER`
  and its declared default could never be reached. On a field named `token`,
  `password`, `path`, `home` or `shell` that is credential and path
  substitution from ambient state. No configuration made it safe.
- **`JOB__FIELD` (double underscore) no longer resolves a job config field.**
  It was undocumented, named only by an error message, and outranked the
  `JOB_FIELD` form that `docs/guides/job-config.md` teaches, that
  `func builtin env` emits, and that `info --job` reports. `JOB_FIELD` is now
  the only spelling. *(Group options are a different feature and keep
  `SCOPE__FIELD` — `DEPLOY__ENV`, `DEPLOY_WEB__ENV` — because a nested group
  path is flattened with single underscores, so `DEPLOY_WEB_ENV` would be
  ambiguous with a group `deploy` carrying a field named `web_env`.)*
- **`.ini` and `.cfg` config files are no longer read by default** (ADR-007).
  TOML is the only format registered at boot. `IniFormatProvider` remains
  in-tree; register it from a plugin — boot loads plugins before it builds the
  resolution chain, which registering on `app.config_registry` afterwards is too
  late to do. To convert instead, quote the values by hand: TOML and INI share
  section headers, and a project the framework cannot read now warns at boot
  naming both ways out rather than running on model defaults in silence.

The `tui.sensitive_keywords` setting is also gone. It was registered, schema'd
and documented, and had no consumer.

### Security

- **Credentials were rendered in cleartext on three of the surfaces that show
  configuration.** The inline TUI's preflight summary, the Config Table panel
  and the source-chain detail view applied no secret test at all, so a field
  declared `Secret[str]` or marked `json_schema_extra={"secret": True}` appeared
  in full — on the screen a user studies immediately before running the job —
  while `func builtin env` and `info --job` masked it. All three now mask, and
  the source-chain view masks *losing* sources too. Provenance glyphs stay
  visible; the value never is.
- **A secret is masked in the SmartBar while it is being typed**, and the
  autocomplete dropdown is suppressed for that field — a completion list under a
  masked input would re-render the value one row below the mask.
- **`_collect_job_secrets` always returned an empty set.** It asked a
  `JobConfigView` for `model_fields`, found none, and fell through to iterating
  `dir()`, which yielded four bound methods. Output redaction for job secrets
  was therefore inert. It now reads the config model the job actually receives.
- **A credential passed on the command line was written to stdout in full.**
  The first fix for the above re-resolved the config from the job name with
  `cli_values={}`, so the redaction set came from a different object than the
  job did. The same credential in an environment variable masked, which is why
  every test passed. Redaction is now armed from the resolved instance, after
  config resolution — which also removes a duplicate resolution that re-fetched
  every remote source.
- Detection is by declaration, never by name. A name-based regex
  (`secret|password|token|key`) masked `sort_key`, `keywords` and `monkey_patch`
  while leaving a field named `credential` in cleartext.

### Fixed

- **`--scope-id` was ignored on a workflow's first run and honoured on every
  one after it.** The pre-boot enumeration that routes a command only knows
  file *stems*, so a function-level job whose name differs from its file's —
  `trip_planner` inside `weather.py`, the shape every workflow example uses —
  classifies as `Mode.UNKNOWN` until the discovery cache is warm. `main()`
  hands UNKNOWN straight to the same `_handle_job` that `Mode.JOB` uses, but
  passed neither `scope_id` nor `prompt_gates`, and both default to
  `None`/`False`.

  The visible effect was a workflow that blocked at its gate under a
  *generated* scope id rather than the one the caller passed, so an id minted
  before the run addressed nothing: `workflow list` did not show it and
  `workflow resume <id>` could not reach the scope that had just blocked. The
  second invocation, now warm, routed as `Mode.JOB` and behaved correctly —
  which is why this survived: it reproduces only against a cold cache, and any
  attempt to check it by hand warms one on the first try.

  `tests/cli/test_unknown_mode_gate_flags_e2e.py` runs against an isolated
  `XDG_CACHE_HOME` so the cold path is the path under test.

- **Every surface that reports configuration now agrees with the run.** Four
  independent resolvers disagreed about *values*, not just formatting:
  `USER=root-ambient func builtin info --job sync` reported `service-account`
  while the run received `root-ambient`. A display that lies in the moment
  before execution is worse than no display.

  `info --job` and `func builtin env` read one `ResolvedField` seam.
  The **TUI panels deliberately do not**: reaching that seam means importing
  the job module, and the panels rebuild while you type, so it would forfeit
  true-lazy boot. They share the *detector* instead — the model's
  `secret`/`required`/`default`, carried through the discovery cache — and read
  values from the same `ResolutionChain` the seam reads. See ADR-008,
  Addendum A1.
  `tests/config/test_secret_surface_parity.py` guards the CLI surfaces and
  `tests/config/test_descriptor_cache_fidelity.py` guards the cache the TUI
  trusts.
- **A required field with no default read as `••• model default`.** Both
  `info --job` and the TUI preflight tested `default is not None and default is
  not ...`, but a Pydantic v2 required field's default is `PydanticUndefined` —
  neither — so "not set (required)" was unreachable for *every* required field,
  and a missing credential rendered as though it were configured. It now reads
  as missing and names the variable that would set it.
- **`func builtin env` crashed on the case it exists for.** A job with an
  unresolved required field raised `ValidationError` out of the command whose
  whole purpose is answering "what does this job need?". It now reports the
  field instead.
- **`func builtin env` could not tell a set secret from an unset one.** Both
  printed `export SYNC_TOKEN='•••'`. Unset fields are now emitted commented out
  with why, which makes the output a ready `.env` skeleton, and an *empty*
  secret renders as empty rather than as a mask — masking nothing manufactures
  the appearance of a configured credential.
- **`Secret[str]` could not be used as a config field type.** It raised
  `PydanticSchemaGenerationError` on a plain `BaseModel`; with
  `arbitrary_types_allowed` it then refused the plain strings that config and
  environment resolution supply, and `SUPPORTED_TYPES` rejected it
  independently. It now validates from `str`, serializes to the mask **in JSON**
  (`model_dump_json()`, `model_dump(mode="json")`), and advertises itself in
  JSON schema so the descriptor cache carries its secretness to every surface.
  A plain `model_dump()` returns the `Secret` object: the framework passes
  config models between jobs by dumping and rebuilding them, and masking there
  handed a child job `•••` instead of the credential. `Secret[int]` and friends
  are now refused at registration — `Secret` stores `str(value)`, so any other
  parameter was a claim it could not keep.
- **A validation error now names the environment variable that would fix it**,
  not only which config files were read.
- **`_config/migration.py`, `migrate_ini_to_toml` and `MigrationError` are
  deleted, and there is no `func builtin config migrate`.** The helper had zero
  callers and zero tests; a command was built to reach it and then removed with
  it. A conversion command exists to carry a user population across a break, and
  pre-1.0 — with the format narrowed by hard removal — there is none to carry,
  so the command's only caller would again have been the test suite. What the
  narrowing owes its users is the diagnostic below, not an automated rewrite of
  a file small enough to have been an INI file.
- **A project the framework could no longer read ran in silence.** With TOML the
  only registered format, `config.base.ini` failed the extension check in
  config-path discovery — so it never anchored a directory, never reached the
  file reader, and `builtin info` reported "No config files found" with the file
  in the project root. Boot now warns once per such file, naming both ways
  out — convert to TOML, or register a provider from a plugin, with the note
  that plugins load before the resolution chain is built — and `builtin info`
  lists them.
- **`builtin info` echoed every config value verbatim**, including a credential
  written into a config file — two panels above the `JobConfig` table that masks
  the same value. The panel was built with `configparser` and
  `ExtendedInterpolation` over `os.environ` (so it also expanded `${VAR}` before
  printing) and rendered as `ini`: debris from before TOML-only. It now renders
  the provider-parsed values and masks declared secrets.
- **A secret's default was written into `cache.json` in cleartext.** A field
  marked `json_schema_extra={"secret": True}` with a plain-`str` default had that
  default serialized into the discovery cache, in a predictable XDG location.
  `Secret[str]` defaults escaped only because `json.dumps` cannot serialize a
  `Secret`. Secret defaults are now dropped on the declaration.
- **A `list[T]` config field ignored every source.** `list[T]` becomes a click
  option with `multiple=True`, and click supplies `()` when the flag is absent —
  `() is not None`, so an unpassed flag won the whole precedence ladder and the
  field resolved to `[]` regardless of the environment, the config file, or the
  model's own default. The documented comma-separated form
  (`DEPLOY_TARGETS=a,b,c`) now works, for the same reason: `coerce_value`, which
  implements it, had no production caller at all.
- **A value set with `config.set()` was invisible to every surface.** The
  resolution seam reached past `JobConfigView` for its private chain, skipping
  the override layer that `get()` consults first — so the run used one value and
  every display reported another.
- Enum and list values render in the form that *sets* them (`thorough`,
  `a,b,c`) rather than in Python's repr (`Mode.THOROUGH`, `['a', 'b']`). These
  surfaces exist to tell an operator what to put in a variable.

- **A namespaced job was unreachable by the only name it published.**
  `NamespaceTransform` canonicalized the prefix when *writing* names but matched
  the raw spelling when *reading* them, so `NamespaceTransform("my_ns")` listed
  `my-ns.job` and then answered lookups only for `my_ns.job` — the one name it
  advertised was the one name it refused. Matching is now on the canonical
  prefix, with the raw spelling still accepted, so either spelling resolves and
  the published name works. A single-word prefix was already canonical, which is
  why the failure only appeared once a prefix needed normalizing.
- **A multi-word `JOB_GROUP` failed registration outright.**
  `qualified_name` validates the group it is handed as a Python identifier — by
  design, since a non-identifier `JOB_GROUP` is an authoring mistake — but
  `registry.py` and `sync.py` normalized the group *before* passing it, and a
  hyphenated segment is never an identifier. The result was that
  `JOB_GROUP = "data_ops"`, this changelog's own documented example, raised
  `ValueError` at registration. Both call sites now pass the raw group and keep
  the normalized form only for the descriptor's `group` field.
  `NamespaceTransform` was already correct here. Single-word groups such as
  `infra` and `deploy` worked throughout, which is why the fixtures missed it.
- **Config discovery no longer stats every file between the CWD and `$HOME`.**
  `discover_config_path` tested `is_file()` — a syscall — before the two pure
  string predicates that reject almost every entry. Since the walk covers every
  entry of every ancestor directory, a boot from a directory under a busy `/tmp`
  paid roughly 17,000 stats before concluding there was no config file. The
  predicates are pure, so reordering them cannot change which directory is
  chosen.
- `rc.log(...)` now emits through the job's own `Log` capability — the same
  instance an injected `log: Log` parameter receives — instead of writing
  straight to its stdlib logger. A job that logs both ways can no longer end
  up with two different sinks, and anything wrapping `Log` sees both routes.
  A job that never asks for `Log` has no instance to route to, so `rc.log()`
  falls back to the `functualize.job.<name>` logger exactly as before.
  `TestRunContext.captured_logs()` therefore observes `rc.log(...)`; the 0.1.0
  known limitation is lifted.

### Changed

- An invalid `level` passed to `rc.log(...)` now raises `ValueError` (the error
  the `Log` capability already raised) rather than `AttributeError`, and raises
  it before any log callback runs. Levels that stdlib logging accepts but the
  `Log` capability never did — `exception`, `warn`, `fatal` — are rejected
  consistently now instead of depending on which sink was behind the call.
  `CapturingLog` validates levels the same way, so a level production would
  refuse can no longer pass silently in a test.

## [0.1.0] - 2026-08-04

First public release. Functualize turns plain Python functions into jobs that run
from a CLI, an interactive TUI, an MCP server, or another job — without the
function knowing which.

### Jobs and execution

- **Auto-discovery** of job functions by directory scan, with per-function
  qualification rules (`require_job_prefix`, `require_job_postfix`,
  `require_job_decorators`, `require_file_marker`) settable by config file,
  environment variable, or CLI flag. A filtered-out job is unreachable by name,
  not merely hidden from listings.
- **Dependency injection by type annotation** (FastAPI / pytest-fixture style).
  Capabilities: `Log`, `Invoke`, `Prompt`, `Perf`, `Shell`, `State`, `Stdout`,
  `TTY`, `Live`, plus `JobConfigView` and `RunContext` itself.
- **`FromJob`** — declare a parameter as another job's return value. The
  annotation is both the dependency edge and the injection, so there is no second
  place to keep in sync. `FromJob(..., run=False)` reads a recorded value without
  causing work.
- **`@job(...)` declarations**: `Deps`, `Fingerprint`, `Guards`, `Exec`, `Retry`,
  `Precondition`. Fingerprints and guards give skip-if-fresh behavior, and
  `func builtin why <job>` explains any verdict — including a return value with
  no serializable form, which still caches but cannot feed a `FromJob` dependent.
- **Lazy boot is the default.** Warm boot imports zero job modules; invoking a job
  imports exactly that one module. Two consequences worth knowing: a job module's
  import-time side effects run at first invocation rather than at boot, and
  DI-binding errors for warm-cached jobs surface at first use rather than at boot.
  `JobSources(lazy=False)` restores fully eager boot.

### Naming

- **Job and group names are canonical lowercase-hyphenated.** `def data_sync`
  registers, displays, and is invoked as `data-sync`; a grouped
  `JOB_GROUP = "data_ops"` job becomes `data-ops.run-etl`. Python identifiers
  cannot contain hyphens and command names conventionally do, so the same job
  otherwise has two spellings and each consumer picks one.
- **Typing the Python spelling still works** — `func data_sync`,
  `rc.invoke("data_sync")`, and `Deps("data_sync")` all reach `data-sync`. That is
  normalization onto the one real name, not an alias.
- Environment variables keep underscores (`DATA_SYNC_BATCH_SIZE`), since no shell
  can export a hyphen, and config sections are read either way (`[data_sync]` and
  `[data-sync]`).
- Two functions that normalize to one name are rejected at registration instead of
  one silently replacing the other.

### CLI

- `func` / `functualize` entry points, click-native, with single-file, group, and
  CWD-discovery modes. Importing `functualize.app` or `functualize.job` loads no
  CLI dependency.
- **Global flags go before the group name** — `func --log-level DEBUG infra deploy`,
  matching the git idiom. A global flag placed after a group is a clear error with
  a hint, not a silent no-op. Options after the job name belong to the job.
- **First-party commands live under `builtin`**, so no first-party name is a name a
  job cannot have: `cache`, `state`, `config`, `domains`, `scaffold`, `workflow`,
  `parallel`, `history`, `env`, `shell-init`, `why`, `version`, `info`.
- **Group options** — `class DeployOptions(GroupOptions, group="deploy")` declares
  flags every job beneath the group accepts, typed *before* the group segment that
  owns them (`func deploy --env prod web run`). Position is what separates a
  group's flag from the job's own. They resolve as
  `flag > DEPLOY__ENV > [deploy] > default`, identically for `app.execute()` and
  `rc.invoke()`, and appear in MCP tool schemas.
- **Pinned exit codes**: `0` success · `1` the job raised · `2` usage/config error ·
  `3` refused pre-flight · `4` stale check · `5` blocked awaiting gate input. A
  broken pipe (`func generate | head`) exits `0` quietly.
- **Explicit stdout.** A job writes through the injected `Stdout` capability
  (`out.emit` / `out.write`); a return value is programmatic — for `FromJob` and
  callers — and is never auto-printed. `--output json|ndjson|raw|none` selects the
  emit format.
- `sh(...)` splits its channels: the command echo (`$ git status`) goes to stderr
  like `log()`, and `sh(..., stream=True)` sends the command's own output to
  stdout, so `func build | grep …` sees the build output rather than the echo.
- **Executable scripts (PEP 723)** — a script with `#!/usr/bin/env -S func` and a
  `[tool.functualize] job = "…"` table runs as a program, handing its arguments to
  the declared job. `dependencies` in the same block resolve through `uv run`.
- **`func builtin shell-init <bash|zsh|fish>`** emits a static completion script
  containing no `func` call, so TAB has no Python start-up cost.

### Configuration

- Layered resolution (CLI → env → files → remote → defaults) with the presets
  `classic()`, `twelve_factor()`, `env_only()`, and `remote_first()`.
- One Pydantic model per job drives CLI options, TUI form fields, and runtime
  validation.
- **Environment overlays** — `config.base.*` merges beneath the active
  environment's `config.<env>.*`, resolved as
  `FUNCTUALIZE_ENV` > `ENVIRONMENT` > `ENV` > `DEV`. Precedence is
  directory-major, band-minor: the nearest directory wins overall, and within a
  directory the overlay beats base, so the project > parents > global ladder holds.
- `FunctualizeApp.config_files(job_name=None)` reports every discovered file with
  its environment slot, role, merge precedence, and own values. Inactive and
  unparsable files are included on purpose, so a file that plainly exists but is
  not taking effect can be explained rather than omitted.
- **Missing required config is prompted for** on an interactive surface, masked for
  secret fields. Off one (a pipe, CI, MCP) it is a field-level error naming the
  field and the environment variable that sets it, exit 2 — never a hang on a
  prompt nothing can answer.
- Boot-time `.env` loading via `dotenv` / `dotenv_path` (or `FUNCTUALIZE_DOTENV` /
  `FUNCTUALIZE_DOTENV_PATH`), loaded with `override=False` so shell values win.

### Workflows

- `@workflow(steps=..., edges=...)` graphs with conditional edges and **gates** that
  pause for human, AI, or programmatic resolution.
- Persisted scopes are inspectable and resumable from the CLI
  (`func builtin workflow list | state | resume | cancel`, with `--format table|json`)
  and over MCP, through one shared code path so the two surfaces cannot drift.
- A job that is both a dependency and a workflow node runs once per scope, and a
  step whose `Deps` names a node the graph orders *after* it is rejected at boot as
  the contradiction it is.
- A gate inside a nested workflow blocks its parent rather than failing it; the
  child scope is stable across re-entry (`<parent-scope>::<step-name>`).

### Surfaces and TUI

- A job declares where it renders directly in its signature. `tty: TTY` grants
  terminal ownership for a job-owned UI and is refused pre-flight in non-terminal
  contexts (piped, CI, MCP) with an actionable message. `tty: TTY | None` is a
  preference, so one unmodified job renders as a full-screen app or a live view
  depending on the surface. `live: Live` is an always-injected, degrading
  live-display channel.
- **Inline TUI** — SmartBar command input with autocomplete and readiness colors,
  config inspection and editing panels, a job browser, live execution monitoring,
  and a detail view that stages edits (`i`) and removals (`d`) against any writable
  source and writes them atomically (`Ctrl+S`).
- Settings are real and live in the real config files — the same layers
  `resolve_cli_config` merges, so there is no parallel settings file the rest of
  `func` ignores. Invalid values fall through to the next layer instead of breaking
  the TUI.
- Displays co-locate with jobs and are discovered through the job cache.
  `DisplayProvider.refresh()` runs on a worker with a per-provider timeout, so a
  display doing I/O cannot freeze the interface.
- Selecting a `tty: TTY` job in the shell hands the terminal over and relaunches the
  shell afterward.

### Plugins and integrations

- Entry-point plugin system plus zero-packaging `.functualize/plugins/*.py`
  discovery. The `[all]` extra ships 11 first-party plugins: domain SDKs (ai,
  interactivity, state, tasks), implementations (ai-pydantic, inline, state-sqlite,
  tasks-local), delivery adapters (http, lambda, mcp), and flow visualization.
- **MCP** — jobs are exposed as tools with structured group metadata
  (`{"namespace": ["infra", "aws"], "kind": "job"}`), and plugin-declared workflows
  report their real steps and edges. A `requires_tty` job is omitted rather than
  offered and then failed.
- Lifecycle hooks (`HookRegistry`) and observation events (`EventBus`), strictly
  non-overlapping. The event vocabulary is a documented stability contract; framework
  events reach the EventBus only and are filtered out of the surface fan-out.

### Tooling

- `func builtin scaffold init` generates projects, jobs, plugins, screens, and domains.
- `func builtin parallel <job…>` runs jobs concurrently. `--timeout N` bounds the
  batch and `--output interleaved|grouped|prefixed` chooses how concurrent output is
  presented (`grouped` emits GitHub Actions `::group::` / `::error::` markers). The
  per-job summary goes to stderr and the verdict to the exit code, so
  `func builtin parallel a b | jq` sees only what the jobs emitted.
- `func builtin history` shows recent runs newest-first across job runs and shell
  commands. Arguments are stored only as a hash, never in the clear.
- `func builtin env <job>` exports a job's resolved config for tools that are not
  functualize, in print form (`eval $(func builtin env deploy)`) or exec form
  (`func builtin env deploy -- kubectl apply …`, propagating the exit code). Secret
  fields are masked in the print form and omitted from the exec environment unless
  `--include-secrets` is given.

### Testing

- First-class test doubles in `functualize.testing`: `TestRunContext`,
  `CapturingLog`, `MockInvoke`, `AutoPrompt`, `NoopPerf`. Each double subclasses
  the capability it stands in for, so it satisfies the DI registry's type check
  and can be injected anywhere the real capability is accepted.

### Known limitations

- `TestRunContext.captured_logs()` does not observe `rc.log(...)`.
  `RunContext.log()` writes directly to its stdlib logger and never consults the
  DI registry, so messages emitted that way are not recorded and the call returns
  an empty list. Assert on log output by passing the double to the job directly
  (`log = CapturingLog(); my_job(config, log); assert (...) in log.calls`), which
  is the style the scaffolded job template demonstrates. Routing `RunContext.log`
  through the injected `Log` is deferred to a later release.
  *(Fixed in 0.1.1.)*

[Unreleased]: https://github.com/raicing-ai/functualize/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/raicing-ai/functualize/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/raicing-ai/functualize/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/raicing-ai/functualize/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/raicing-ai/functualize/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/raicing-ai/functualize/compare/v0.2.3...v0.3.0
[0.2.3]: https://github.com/raicing-ai/functualize/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/raicing-ai/functualize/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/raicing-ai/functualize/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/raicing-ai/functualize/compare/v0.1.3...v0.2.0
[0.1.3]: https://github.com/raicing-ai/functualize/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/raicing-ai/functualize/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/raicing-ai/functualize/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/raicing-ai/functualize/releases/tag/v0.1.0
