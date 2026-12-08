## External contracts — file-scoped registered paths

**Status:** Specify revision 4 (proposed 2026-12-08; consolidation clarifications). Revision 3a was confirmed at `62d15088c9c981b4ffc3317f0704b6b2e2855db0` (member decisions G-1/G-2/G-3 applied; command grammar consolidation); C1–C8 were confirmed at `10613cf75acc935044e06595d63b543a563dbd46` and are unchanged except where C9/C10/C11 make the grammar authority and its compatibility explicit. Binding source: approved `shape.md` revision 9 at `62d15088c9c981b4ffc3317f0704b6b2e2855db0` (revisions 1–8 at `21e570c4f37d91585ac871334f38a5683bc6c47e`), with the matching reporter approval. This file describes caller-visible syntax, imports and responses; a later confirmed Plan will own internal types and files.

### C1. CLI grammar and route resolution

```text
func [global flags] <registered-token> ... <job-token> [job inputs]
func [global flags] <file.py> <registered-token> ... <job-token> [job inputs]
func [global flags] <file.py> [--help]
func [global flags] <file.py> <group> ... [--help]
```

The optional file path constrains candidates to that file and changes no token grammar. A registered command token is the normalized segment of `JobDescriptor.command_path`; the full registry identity remains the descriptor name. `func jobs/db.py pg start-up` and `func pg start-up` select the same class method and identity. `func jobs/database.py infra db backup-now` and its project form select the same nested function. Single-token canonical root jobs retain their command. A dot embedded in a descriptor's one ungrouped leaf remains in that leaf.

Group tokens are navigational. The longest valid explicit child path is selected by tokens, not by guessing a legacy selector. An option's value is consumed according to that option's arity and cannot become a child token. At a dual node, a child token navigates; an exact node with ready inputs runs its job; a group-only node lists. `--` is a literal parsing boundary, after which tokens are positional input to the current job. Explicit help and completion never execute. PEP 723 `[tool.functualize] job` remains a fixed entry point and forwards its existing argv boundary.

File-only aliases retired for 0.5.0 include raw Python names for grouped jobs (`provision_db`, `start_up`), dot-joined group names supplied as one token (`infra.provision-db`), and camel/underscore spellings that differ from canonical tokens (`provisionDb`, `provision_db`). They refuse with the canonical route, rather than selecting another job. This does not alter project CLI normalization for supported project forms or the public import helper below.

### C2. Discovery and grouping declaration

```python
JOB_GROUP = "infra"                    # default module path
@job(group=None)                       # inherit module default
def status(): ...
@job(group="ops.db")                   # replace module default completely
def backup_now(): ...

@job                                   # Postgres under JOB_GROUP.postgres
class Postgres(BaseModel):
    def start_up(self): ...
@job(group="db")                        # replace default and class segment
class LocalDb(BaseModel):
    def start_up(self): ...
```

Undecorated and bare-decorated ordinary functions inherit `JOB_GROUP`. With no module group, they remain root jobs. Class methods may add operational metadata but cannot move outside the owning class group. Group segments are valid Python identifiers before normalization; empty group strings are invalid. Default filesystem discovery obeys this table; explicit providers and transforms keep their declared identity.

### C3. Public function helper remains separate

```python
from functualize.app.utils import import_job
import_job(path: str | Path, function_name: str | None = None)
    -> Callable[..., Any] | list[Callable[..., Any]]
```

The existing helper keeps its signature, list-of-module-functions result, public-function restriction, accepted spelling resolution, and `ImportError` / `LookupError` contract. It does not become the grouped/class CLI route API. CLI selection may share discovery but must not silently change this helper's return type. The current declaration is at `src/functualize/app/utils.py:556`.

### C4. Missing-input marker and request authorization

```python
from functualize.job import PromptIfMissing
from functualize.plugin import PromptCollector  # existing protocol
from functualize.types import RunRequest

class PromptIfMissing:                   # proposed public marker
    def __init__(self) -> None: ...

RunRequest(
    job_name="deploy.app.web",
    surface="app.execute",
    kwargs={"image": "nginx:1.27"},
    group_option_values={"region": "eu-west-1"},
    input_collector=my_collector,        # proposed optional request field
)
```

`PromptIfMissing()` is an `Annotated` marker on one supported direct input or on a config/class/GroupOptions **field**. It is not a marker on an injected model receiver, capability, dataflow reference, Gate or AgentStep. It is zero-argument in 0.5.0; field description/help/constraints continue through `Field`, `Option` and the existing schema. It does not join the mutually exclusive Arg/Option/Stdin marker set.

`RunRequest.input_collector: PromptCollector | None = None` is the proposed explicit, run-scoped authorization channel for programmatic execution. It is a host-neutral stable endpoint for one run, not the terminal host or a process-global lookup. `None` never falls back to process TTY, `active_collector` or registered app surface for automatic missing-input collection. A non-None collector may collect only marked, wholly eligible missing fields. Existing `functualize.plugin.PromptCollector.collect(PromptRequest) -> PromptResponse` supplies the interaction; no new plugin collector protocol is created. The request field is a live capability, excluded from equality/hash, `repr`, envelope conversion, wire serialization, persistence, traces and redacted diagnostic rendering. Existing request-copy helpers must not silently copy it into a child. An interactive CLI/TUI attaches the collector for its actual submission through the host's collector window; HTTP/MCP/Lambda envelopes cannot carry one. Invoke, Deps and reached Step children receive it only when their caller explicitly authorizes that child in the same interaction; AgentStep/tool dispatch and uncoordinated parallel execution do not inherit it. Existing `prompt_gates` remains a separate Gate control.

An interactive host still uses the existing terminal-selection contract: `terminal_host(app, descriptor, *, uses_live, output_format=None)` chooses the surface; `PromptDock`, `inline_prompt_session` and `prompt_answers` provide the corresponding presentation/answer seam. This feature binds the resulting collector to the submitted run and does not add another terminal router. Direct CLI with no STDOUT zone, STDOUT zone, TUI PANEL, handoff and Textual app retain their host choices. `json`/`ndjson` stdout stays machine-clean, with authorized prompt UI on stderr. A missing headless secret causes no `stdin` read, `getpass` call or warning. The separate typed-choice stdout intent fix is a proposed integration, not a premise that it has shipped. Future host switching keeps pending prompts attached to their run/session; simultaneous interactive prompts require separately proven coordination. The terminal-host branch is an integration overlap, not a 0.6.0 prerequisite: whichever branch lands second rebases and the combined host/collector matrix in the spec is rerun.

The member must confirm this exact request field as part of Specify before Plan. The shape binds explicit request authorization but leaves its carrier to native Specify. The new public marker and request field require a durable public-API ADR under `contributor/adr/` before merge, under `AGENTS.md`'s public-surface rule.

### C5. Input schemas and storage addresses

The existing request/wire split remains:

```json
{"arguments":{"image":"nginx:1.27"},"group_option_values":{"region":"eu-west-1"}}
```

`RunRequest.kwargs` and generic HTTP/Lambda/MCP `arguments` hold job-owned inputs. `group_option_values` holds consumed path or off-path GroupOptions values by their unique canonical wire keys. The per-job MCP tool exposes a flat argument schema and maps fields back to their owners. An off-path group does not create a CLI ancestor. `Invoke("monitoring.check", group_option_values={"target":"prod"})` and the equivalent exact-name adapters use the declaring group's storage address.

Job configuration for `deploy.app.web` uses `[deploy.app.web]` and `DEPLOY_APP_WEB_<FIELD>`; class instance fields use the class's effective group. A GroupOptions field declared at `deploy.app` uses `[deploy.app]` and `DEPLOY_APP__<FIELD>`. A secret vault key retains scope `job` or `group` with its declared identity even if a TOML section or field spelling is shared. These are storage addresses, not extra command tokens. GroupOptions injection is opt-in. The selected job alone determines which supplied fields must be consumed.

One catalog-derived Effective Input Contract lists each accepted field once with canonical key, owner path, required/default status, type/constraints, aliases, allowed CLI placement and secret marker. It does not disclose secret values or live source data. The same contract drives shared preparation, job help, completion, TUI input, MCP per-job tools and exact-name adapters. Preview/cache materializes metadata only: it does not invoke default factories, instantiate models, resolve live values or trigger effects. Submission reuses the established binder and field resolver, aggregates independently evaluable findings, resolves live values once, and re-prepares after a changed declaration/catalog generation. A CLI, adapter or workflow route may not build a competing input contract.

### C6. Findings, refusals and surface envelopes

Preparation produces a list of independently evaluable findings before execution or collection. Each caller-visible finding carries:

```json
{"code":"input_missing","owner":"deploy.app.web","scope":"job","field":"image",
 "source":"declaration","severity":"error","message":"Required input image is missing"}
```

Stable codes proposed for 0.5.0: `unknown_job_path`, `obsolete_selector`, `ambiguous_job_path`, `ambiguous_group_declaration`, `input_name_conflict`, `unused_group_option`, `input_missing`, `input_invalid`, `input_unavailable`, `collection_cancelled`, and the grammar codes of C9: `unknown_option`, `option_misplaced`, `option_value_missing`, `input_repeat_conflict`, `surplus_argument`. A CLI refusal starts with `Error:`, names the failing route or field/owner and suggests the canonical command when a retired spelling has one. Unknown and incomplete group paths state the nearest valid canonical route. Secret values are redacted; the finding may identify the secret field and owner. No refusal executes a different job.

An interactive prompt carries selected job, optional workflow step, field owner, type/constraints, description, secret intent and an explicit cancel outcome. Boolean and enum offer typed choices; list/variadic tuple use validated collection input. A prompt-enabled fixed tuple or `dict[str,T]` uses an invocation-only JSON array/object answer; this grants no CLI spelling or Arg/Option/Stdin/config representation. An unmarked bare direct `bool` retains implicit `False`; marked no-default `bool` is required; explicit `False` is ready. Presence is distinct from explicit `None`, `False`, `0`, empty string, list and dict; `None` is valid only when the field admits null. Cancellation and one invalid answer end the submission. Findings are carried in the existing result/error envelope for each surface: CLI exits nonzero and prints findings plus applicable help; `JobResult` exposes them in redacted result metadata; HTTP/Lambda/MCP keep their existing status/response shape and include the same codes; a missing workflow step fails under existing semantics, not as a Gate. Cancellation before an effect attempt does not accidentally route through `OnFailure`. Exact transport status numbers and renderer wording may follow each adapter's existing conventions, but a missing or invalid input can never appear as success.

### C7. Composition and workflow references

`app.execute(RunRequest(job_name=<registered name>, ...))`, `Invoke(<registered name or supported callable>)`, Deps/FromJob and `Step(<registered name or supported callable>)` resolve to the registered definition, independent of file-route availability. String names remain dotted registry addresses, not CLI token arrays. Callable references retain live/wrapped/lazy and site rules. `Step.name` / `FromStep` are workflow graph keys, which must map to the registered job without being mistaken for a CLI alias. A file-launched caller may invoke a project peer that is not file-selectable. No new `JobStep` public syntax is introduced.

`PromptIfMissing` prepares workflow entry and reached step inputs under the authorized request context. An invalid `FromStep` marker pairing is rejected at declaration or graph admission before reachability skip logic. A reached Step prepares only its own inputs before any attempt; completed/skipped steps and replay do not auto-prompt. A retry or newly reached step may prepare under a fresh authorized context, including a nested scope. Missing or cancellation creates no attempting record; cancellation does not accidentally select `OnFailure`; an actual interrupted attempt retains recovery behavior. The marker neither creates a Gate nor changes `Gate(awaits=...)` answer/resume semantics. Headless AgentStep has no inherited human authority.

### C9. Command grammar (Functualize-owned)

One grammar reads argv for every Functualize-owned command — `func` project and file doors, an embedded application's job and group commands (eager and warm), and the TUI command bar. It is derived from catalog metadata only: registered command paths, each selected job's Effective Input Contract (C5) and the global flag vocabulary. Cold discovery may import job modules to build that metadata, as today; once the metadata exists (cold after discovery, or warm from the cache), grammar inspection, help, completion and preview neither materialize a job nor construct a delivery-framework command object, evaluate a default factory, read configuration or collect input.

```text
invocation := global* [file.py] node-item* [ "--" literal* ]
node-item  := route-token                 # registered child of the current node; wins over a positional
            | option                      # group option (path or consumed off-path) or the selected job's own option
            | positional                  # value for the selected payload, only after its job token
option     := spelling                    # presence flag (bool): no value, inline value refused
            | spelling value              # value-required: consumes the next token, even one that names a child
            | spelling "=" value
spelling   := declared-long | declared-short | granted-negative | granted-stdin-flag
literal    := any token                   # positional of the selected payload; never a route or option
```

Route tokens, group options, job options and positionals interleave as B7 permits: `func deploy --target prod app web --target prod v1.2` reads `deploy`, `--target prod` (group `deploy`), `app`, `web`, `--target prod` (a second occurrence of the same group input), positional `v1.2`. Every occurrence is kept. Representations approved earlier are unchanged: `Arg` is positional only; `Option` grants its declared long/short; an implicit scalar is an option; a **stdin-only** input (`Stdin` with no flag) has no spelling and is read from the stream; a **granted stdin flag** (`Stdin` declaring a flag) is a value spelling that names the source and is distinct from stdin-only.

- **Spellings.** An input's accepted spellings are its declared long (default: `--` plus the field name with `_` replaced by `-`), its declared short, and for a single boolean its negative `--no-<name>` unless another admitted **value** input of the same declaration is named `no_<name>`. Non-value parameters (injected capabilities, model receivers, dataflow references, an injected parameter named `no_cache`) never suppress or create a spelling, and an input of another owner never suppresses one: a cross-owner equal spelling is an `input_name_conflict`. Nothing else: no invented `--<field_name>` underscore alias (decision G-1), no spelling for a positional, stdin-only, invocation-only (fixed tuple, `dict[str, T]`) or contractless input. A value-required option never takes `--x=v` and `--x v` differently. A presence flag refuses an inline value and names its negative form.
- **Placement.** A path GroupOptions spelling is accepted after its declaring group token, at a deeper node or after the selected job; an off-path injected spelling only after the job token; a job's own spelling only after its job token (B7). A spelling elsewhere refuses with `option_misplaced`, naming its owner and the canonical position.
- **Children, positionals and `--`.** At each node a registered child token navigates before it can be read as a positional value; an option value is consumed by arity first, so `--target app` gives `app` to `--target`. `--` ends routing and option reading; the rest is literal positional input of the selected payload; at a group-only node it refuses. `--help`/`-h` before `--` requests help and executes nothing.
- **Lossless parse.** The parse result carries, per input key, every occurrence in order as `(spelling, owner, raw value | presence, negated, node, position)`, and the literal tail. No default, requirement or type validation is applied in the parse; an omitted input is absent. Shared preparation (C5/C6) validates occurrences once: equal typed scalar repeats collapse, unequal ones refuse with `input_repeat_conflict` (values redacted for secrets), collections accumulate in order.
- **Refusals.** Unknown spellings (`unknown_option`), a value-required option at end of argv or followed by a known flag (`option_value_missing`), surplus positionals (`surplus_argument`) and the C1/C6 route codes are findings in the same list as input findings. A CLI exits 2 for grammar/usage refusals and keeps the C6 exit codes otherwise; stderr starts with `Error:`; machine formats keep stdout clean.
- **Projections.** Help (options, placement, required/default display from declared metadata), listing, completion candidates and TUI hints are read from this grammar, so they list exactly the accepted spellings. The published job schema (ADR-010) and per-job MCP arguments use the same owners and keys.

Example — one dual node, one parse on every surface (message wording illustrative):

```console
$ func deploy --target prod app web --target prod   # accepted, one value
$ func deploy --target prod app web --target staging
Error: deploy.app.web: --target was given twice with different values (owner deploy, field target)
$ func deploy -- app                                 # runs deploy with positional "app"
$ glab deploy --target prod app web                  # embedded app: same parse, same outcome
```

### C10. Delivery-framework compatibility boundary

Public compatibility kept for 0.5.0:

- `app.cli_command` still returns a framework group, `app.run()` still runs it, and `CliAdapter()(app, cli_group=<caller group>)` still mounts Functualize commands onto a caller-owned group; the caller's own options and callbacks keep their framework semantics.
- Builtins and plugin commands authored as framework commands keep their own parsing and help; they are composed into the command tree beside Functualize-owned commands.
- Exit codes, the `Error:` framing and usage line, stdout/stderr separation, terminal-host routing (C4) and `--version`/global-flag pre-boot behavior are unchanged.

What changes inside that boundary: a Functualize-owned command object exposed through the framework delegates argv reading, help content and completion to C9. Framework defaults, required checks, `multiple` accumulation, flag-value coercion and group-parameter callbacks no longer decide anything for those commands. Internal helpers that render framework parameters for metadata inspection are not public API and may be retired. No framework removal, replacement front end or project manifest is part of 0.5.0.

### C8. Migration and conformance

CLI modes, discovery/class/group guides, public API documentation, examples and the Unreleased changelog must show canonical file syntax, retired aliases, dual-node readiness, explicit collection and storage ownership. C9 and C10 add grammar conformance (spec A13/A14): independently authored expected parses for every Functualize-owned surface, metadata-only projection proof and red/restore probes for grammar bypass. Parent G8 C-01 changes from strict xfail to passing canonical-route proof; bare method is a separate refusal row. The 18-cell grouping table, D01–D32, nested N01–N08, sparse cross-surface obligations and red/restore probes in approved shape §§11a–e remain binding. The parent historical baseline, G9 and the disposable Bitwarden journey are rechecked on the combined head before exact-head review. The later Plan must provide actual module BEFORE/AFTER, module owners, surviving smells, all ingress and child policies, metadata cache boundaries, task DAG, D01–D32 and combined-parent proof; this Specify document itself claims no passing implementation result.

### C11. Existing syntax compatibility and conformance authority

The consolidated grammar must reproduce every syntax form the current implementation supports, with
the approved changes and no inherited parser limitation. The characterisation below is measured on the
`func` door at `62d15088` and is a conformance obligation, not an invitation to redesign:

| Form | Example | Required outcome |
| --- | --- | --- |
| Short presence cluster | `-vq` | both flags set |
| Short with attached value | `-nfoo` | `name="foo"` |
| Short with `=` | `-n=foo` | `name="=foo"` (POSIX reading, unchanged) |
| Long inline value | `--label=foo` | `label="foo"` |
| Value-required consumes the next token, even a flag-shaped or negative one | `--count -5`, `--label --verbose` | value `-5`; value `"--verbose"` |
| Negative number as a positional | `ship -5` | refused as an option; `--` is required |
| Options after positionals | `ship z --count 4` | accepted for the selected job's own options |
| Literal tail | `ship -v z -- -q` | positionals `["z","-q"]` |
| Collection repeat | `--tags a --tags b` | `["a","b"]`, order kept |
| Equal typed scalar repeat | `--count 2 --count 02` | one value, `2` |
| Unequal scalar repeat | `--count 2 --count 3` | `input_repeat_conflict` (approved change) |
| Group flag after the job token | `deploy ship --target prod` | accepted when that job consumes it (approved change) |
| Undeclared underscore spelling | `deploy --dry_run ship` | refused, guidance names `--dry-run` (G-1) |
| Presence flag with an inline value | `--dry-run=false` | refused, names the negative form |
| Stdin-only input | `echo hello \| func calc` | payload read from the stream; no spelling |
| Granted stdin flag | `func calc --data -` (as declared) | a value spelling naming the stream, distinct from stdin-only |
| Variadic `Arg` with a declared default | `items: Annotated[tuple[str, ...], Arg()] = ()` | follows the declaration: omitted is absent, default applies |

Long-option abbreviation is not supported today and is not added. A short cluster that mixes a
value-taking flag in the middle follows POSIX (the value consumes the rest), witnessed before relying
on it.

**Conformance authority.** Expected parses are authored from B1/B6–B10/B13, this file and the approved
shape — never from current output. Where the current implementation disagrees with those sources, the
sources win and the difference is recorded as a defect (the live `--dry_run` acceptance and the
cold/warm `no_cache` divergence are two such defects, `spec.md` revision 4). A test that asserts
current behavior against the contract is corrected deliberately, with the reason in the commit.

