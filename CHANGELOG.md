## [Unreleased]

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
  with: `functualize>=0.4.0,<0.5.0` for this release line, where it accepted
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
