# Discovery (Internal)

The job discovery system lives in the internal `functualize._discovery` package. End users interact with discovery through:

- **`functualize.types.JobDescriptor`** — the public type representing a discovered job
- **`functualize.app.JobSources`** — the public configuration for discovery
- **`func` CLI** — handles discovery automatically via the `FunctualizeApp` constructor

## Public API

```python
from functualize.types import JobDescriptor, FieldDescriptor
from functualize.app import JobSources
```

## `JobDescriptor`

**Location:** `functualize.types` (defined in `functualize._types.descriptors`)

A frozen dataclass representing a registered job's full metadata. Accessible via `app.get_jobs()`, `app.get_job(name)`, or `rc.discovery.get_job_schema(name)`.

### Primary fields

| Field | Type | Description |
|---|---|---|
| `name` | `str` | The unique job name. |
| `group` | `str \| None` | Effective normalized group, after discovery and explicit registration/transform rules. |
| `function` | `Callable \| None` | The job function (None for cache-only descriptors). |
| `docstring` | `str \| None` | The job function's docstring. |
| `parameters` | `list[FieldDescriptor]` | Structured parameter schema for the job's configuration fields. |
| `source` | `str` | Module path or file path. |
| `metadata` | `dict[str, Any]` | Plugin extension data (JSON-serializable dict). Consumer-facing description/tags/category live on `declaration`. |
| `declaration` | `JobDeclaration \| None` | Frozen declaration from `@job(...)` — carries deps, cache, guards, exec. |

### Internal fields (for tooling/CLI/caching)

| Field | Type | Description |
|---|---|---|
| `module_path` | `str` | Dotted module path for lazy import. |
| `source_file` | `str` | Filesystem path to source file (for cache invalidation). |
| `source_mtime` | `float` | Last modification time of source file. |
| `content_hash` | `str` | Content hash for cache invalidation. |
| `config_fields` | `list[FieldDescriptor]` | Alias for `parameters` (backward-compatible). |
| `dependencies` | `dict[str, str]` | First-level in-project imports. |
| `requires_tty` | `bool` | True if the signature requires a `tty: TTY` capability. |
| `optional_tty` | `bool` | True if the signature declares `tty: TTY \| None`. |
| `uses_live` | `bool` | True if the signature declares a `live: Live` capability. |
| `suppress_live` | `tuple[str, ...]` | Ambient live constructs this job opts out of. |
| `decorators` | `tuple[str, ...]` | Decorator root names from AST extraction. |
| `surface_hint` | `str \| None` | Per-job render-surface preference. |
| `workflow` | `WorkflowShape \| None` | Cache-serializable topology from `@workflow(...)`. |
| `from_job_deps` | `tuple[str, ...]` | Names of jobs consumed via `FromJob` parameters. |
| `python_name` | `str` | Original Python function name. |

## `FieldDescriptor`

**Location:** `functualize.types`

A frozen dataclass providing structured parameter schema for a job's configuration fields.

### Fields

| Field | Type | Description |
|---|---|---|
| `name` | `str` | Parameter name. |
| `type_annotation` | `str` | Type as a string (e.g., `"str"`, `"int"`, `"list[str]"`). |
| `default` | `Any \| None` | Default value, if any. |
| `description` | `str` | Human-readable description. |
| `required` | `bool` | Whether the parameter must be provided. |
| `choices` | `list[str] \| None` | Valid choices for Enum types. |
| `positional` | `bool` | True if marked with `Arg()` — a positional CLI argument. |
| `short_flag` | `str \| None` | Short flag alias (e.g., `-t`) from `Option()` marker. |
| `is_stdin` | `bool` | True if marked with `Stdin()` — reads from a pipe. |
| `stdin_flag` | `str \| None` | Explicit flag name from `Stdin(flag=...)`. |
| `secret` | `bool` | True when the field is masked in listings and rendered output (derived at discovery time so the warm-cache path never imports the config model). |
| `from_config_model` | `bool` | True when this field came from a job's config model rather than its plain signature. |
| `type` (property) | `str` | Backward-compatible alias for `type_annotation`. |

## `@job` Decorator

**Location:** `functualize.job`

Attaches a `JobDeclaration` to a job function for metadata, dependencies, caching, guards, and execution control.

```python
from functualize.job.decorators import job, Deps, Fingerprint

@job(
    group="infra",
    extra_description="Deploy the application to production",
    tags=["deploy", "production"],
    deps=Deps("lint", "test"),
    cache=Fingerprint(sources=["src/**/*.py"]),
)
def deploy(rc):
    ...
```

!!! note "Replaces @job_metadata"
    The `@job_metadata` decorator has been removed. Use `@job` for all metadata,
    dependency, caching, guard, and execution declarations.

## Grouping and canonical command paths

The following grouping rules describe default filesystem discovery. The file-scoped hierarchical command examples are the 0.5.0 target tracked by MCH-343 (not claimed shipped until its combined verification is complete). Ordinary project commands and grouping semantics already exist.


`JOB_GROUP` (singular, uppercase) is the module default namespace. A function with no decorator, bare `@job`, or `@job(group=None)` inherits it. A non-None decorator group replaces the complete module group, not a relative subgroup. No module group means a root function. An empty group string is invalid; there is no root-escape decorator. Group segments are Python identifiers before normalization, dots separate segments, and CLI uses normalized hyphenated tokens.

```python
# jobs/database.py
from functualize.job import job

JOB_GROUP = "infra"

def status():
    return "healthy"

@job
def restart():
    return "restarted"

@job(group="db")
def migrate():
    return "migrated"

@job(group="infra.db")
def backup_now():
    return "backed up"
```

```text
func
├── infra
│   ├── status
│   ├── restart
│   └── db
│       └── backup-now
└── db
    └── migrate
```

| Function | Registered identity | Project command | File command |
| --- | --- | --- | --- |
| status | infra.status | `func infra status` | `func jobs/database.py infra status` |
| restart | infra.restart | `func infra restart` | `func jobs/database.py infra restart` |
| migrate | db.migrate | `func db migrate` | `func jobs/database.py db migrate` |
| backup_now | infra.db.backup-now | `func infra db backup-now` | `func jobs/database.py infra db backup-now` |

Full function combination table (leaf `run`):

| Module JOB_GROUP | No explicit decorator group | group="ops" | group="ops.db" |
| --- | --- | --- | --- |
| Not declared | run | ops.run | ops.db.run |
| "infra" | infra.run | ops.run | ops.db.run |
| "infra.aws" | infra.aws.run | ops.run | ops.db.run |

Class jobs require `@job` on a BaseModel subclass. Without explicit class group, normalized class name contributes one segment beneath the module group (or at root if absent). Explicit class group replaces the whole default, including the class name.

```python
from pydantic import BaseModel
from functualize.job import job

JOB_GROUP = "infra"

@job
class Postgres(BaseModel):
    host: str = "localhost"

    def start_up(self):
        return f"Starting {self.host}"

    def shut_down(self):
        return f"Stopping {self.host}"
```

```console
$ func infra postgres start-up
$ func jobs/database.py infra postgres start-up
$ func infra postgres shut-down
$ func jobs/database.py infra postgres shut-down
```

If the class is instead declared as `@job(group="db")`, both paths become `func db start-up` and `func jobs/database.py db start-up`; not infra.db or db.postgres.

Full class combination table (class Postgres, method start_up):

| Module JOB_GROUP | No explicit class group | group="db" | group="ops.db" |
| --- | --- | --- | --- |
| Not declared | postgres.start-up | db.start-up | ops.db.start-up |
| "infra" | infra.postgres.start-up | db.start-up | ops.db.start-up |
| "infra.aws" | infra.aws.postgres.start-up | db.start-up | ops.db.start-up |

Methods may declare operational metadata, but must not change their owning class group:

```python
@job(group="db")
class Postgres(BaseModel):
    @job(group="other")
    def start_up(self):
        return "never registered"
```

The conflicting method is refused at discovery. Class instance config belongs to the effective class group; ordinary function config belongs to the job, and inherited GroupOptions belong to their declaring group. The same definition must resolve actual values and vault addresses consistently across both doors. These are distinct address domains, not forced identical strings.

Custom providers and explicit transforms (e.g. GroupByModuleTransform) may intentionally supply different registered identities; preserve their public contracts. Default filesystem discovery uses the above precedence. Both standard doors consume the effective registered descriptor, not a competing interpretation of decorators or module globals. Explicit static wiring is not silently converted to filesystem discovery.


For the complete conformance obligations see the [MCH-343 shape, §11b](https://github.com/raicing-ai/functualize/blob/21cd992f74dca1df50b2c08f560696900b6dee11/.spec/features/script-class-job-door/shape.md). The 18 grouping combinations must be verified through both project and file invocation, cold and warm. Programmatic job references continue to use registered identities, not CLI token strings.

## Nested group/job duality and configuration ownership (historical group-first baseline)

The approved 0.5.0 target below supersedes group-first routing and shadowed flags; the examples in this baseline section are retained for identity/configuration ownership, not final CLI behavior.

A registered command node may simultaneously be an executable job and a namespace. This is NOT a duplicate-job collision. The registry contains three distinct jobs, plus two GroupOptions declarations in this example. Default filesystem discovery supports this structure today. The current project CLI gives navigation precedence at dual nodes (ADR-004, tests/cli/test_group_dispatch_trie.py::test_a_duality_node_lists_rather_than_runs); do not silently change it in this child. The trie unit resolver can return a payload at a dual node, but the actual CLI chooses group listing. Making dual nodes directly executable using a new CLI syntax is a separate product decision, not implicit in canonical-only selection.

```python
# jobs/deployments.py
from pydantic import BaseModel
from functualize.job import GroupOptions, job

class DeployOptions(GroupOptions, group="deploy"):
    region: str = "us-east-1"

class AppOptions(GroupOptions, group="deploy.app"):
    namespace: str = "staging"

class DeployConfig(BaseModel):
    release: str = "current"

class AppConfig(BaseModel):
    revision: str = "main"

class WebConfig(BaseModel):
    image: str = "nginx"

def deploy(config: DeployConfig, fleet: DeployOptions) -> str:
    return f"deploy:{config.release}:{fleet.region}"

@job(group="deploy")
def app(config: AppConfig, fleet: DeployOptions, target: AppOptions) -> str:
    return f"app:{config.revision}:{fleet.region}:{target.namespace}"

@job(group="deploy.app")
def web(config: WebConfig, fleet: DeployOptions, target: AppOptions) -> str:
    return f"web:{config.image}:{fleet.region}:{target.namespace}"
```

```text
deploy                 JOB deploy + GROUP deploy
├─ job: release        JOB config
├─ group: region       GroupOptions
└─ app                 JOB deploy.app + GROUP deploy.app
   ├─ job: revision    JOB config
   ├─ group: namespace GroupOptions
   └─ web              JOB deploy.app.web (leaf)
      └─ job: image    JOB config
```

```toml
# config.base.toml
[deploy]
region = "eu-west-1"
release = "v1"

[deploy.app]
namespace = "production"
revision = "abc123"

[deploy.app.web]
image = "nginx:1.27"
```

| Registered name | Job's config section | Job env example | GroupOptions consumed | Group env examples |
| --- | --- | --- | --- | --- |
| deploy | [deploy] | DEPLOY_RELEASE | deploy | DEPLOY__REGION |
| deploy.app | [deploy.app] | DEPLOY_APP_REVISION | deploy, deploy.app | DEPLOY__REGION, DEPLOY_APP__NAMESPACE |
| deploy.app.web | [deploy.app.web] | DEPLOY_APP_WEB_IMAGE | deploy, deploy.app | DEPLOY__REGION, DEPLOY_APP__NAMESPACE |

Group and job share the textual TOML section at a dual node: distinct fields work; equal field names cannot be independently set in that same table. No new TOML namespace is invented here. Group vs job env keys use double vs single underscore; vault identities distinguish scope=group vs scope=job even if target/field/environment are identical (tests/cli/test_vault_commands.py::test_group_and_job_entries_with_the_same_text_stay_distinct). Only declared secret fields are eligible; demonstrate a separate fixture with Secret[str] on both schemas. GroupOptions is opt-in by parameter annotation (not automatic injection into arbitrary jobs); a same-name nested group flag shadows its ancestor for routing. The request group_option_values map is flat, not one independently addressed dictionary per ancestor; test actual precedence and avoid claiming separately addressable same-name overrides. A leaf's own flags follow its job token. Bare Invoke/Step do not inherit the caller's group flags; explicit Invoke/RunRequest and wire envelopes may set them. Class-job instance fields resolve by class group, not method name, as described above. No secret plaintext in output.

```console
$ func deploy
# group listing, no deploy execution
$ func deploy app
# nested group listing, no app execution
$ func deploy --region eu-west-1 app --namespace production web --image nginx:1.27
# executes deploy.app.web
$ func jobs/deployments.py deploy
# target: same file-owned dual node listing, no execution
$ func jobs/deployments.py deploy app
# target: same nested dual node listing
$ func jobs/deployments.py deploy --region eu-west-1 app --namespace production web --image nginx:1.27
# target: same leaf, same values
```

File scope projects the registered tree to file-owned jobs; if a parent payload is the only file-owned job at that route, the scoped node can be a leaf even if children exist elsewhere in project scope. Explicitly test mixed-file layout, help/listing and refusal to select peers in other files. Do not fabricate a new escape selector or claim project CLI directly runs dual payloads. Exact registered-name APIs below remain unambiguous. This is a selection-scope distinction, not a change of job identity.

| Surface | deploy | deploy.app | deploy.app.web |
| --- | --- | --- | --- |
| Registry/schema | exact job deploy | exact job deploy.app | exact job deploy.app.web |
| Project CLI | func deploy (list) | func deploy app (list) | func deploy app web (run) |
| File CLI (all in same file) | func jobs/deployments.py deploy (list) | func jobs/deployments.py deploy app (list) | func jobs/deployments.py deploy app web (run) |
| app.execute | request_for("deploy") | request_for("deploy.app") | request_for("deploy.app.web") |
| Invoke / rc.invoke | invoke("deploy") | invoke("deploy.app") | invoke("deploy.app.web") |
| HTTP POST | /jobs/deploy/execute | /jobs/deploy.app/execute | /jobs/deploy.app.web/execute |
| MCP run_job | name=deploy | name=deploy.app | name=deploy.app.web |
| Lambda event | job=deploy | job=deploy.app | job=deploy.app.web |
| Workflow Step | Step("deploy") | Step("deploy.app") | Step("deploy.app.web") |
| Deps / FromJob | registered name deploy | registered name deploy.app | registered name deploy.app.web |
| FromStep | node deploy | node deploy.app | node deploy.app.web |

```python
from functualize.types import RunRequest

app_instance.execute(RunRequest(
    job_name="deploy.app.web", surface="app.execute",
    kwargs={"image": "nginx:1.27"},
    group_option_values={"region": "eu-west-1", "namespace": "production"},
))
```

```python
from functualize.job import Invoke

def maintain(invoke: Invoke):
    for name in ("deploy", "deploy.app", "deploy.app.web"):
        invoke(name).raise_for_status()
    result = invoke("deploy.app.web", image="nginx:1.27",
                    group_option_values={"region": "eu-west-1", "namespace": "production"})
    result.raise_for_status()
    return result.return_value
```

```bash
curl -X POST http://localhost:8080/jobs/deploy.app.web/execute \
  -H 'Content-Type: application/json' \
  -d '{"arguments":{"image":"nginx:1.27"},"group_option_values":{"region":"eu-west-1","namespace":"production"}}'
```

```json
{"name":"run_job","arguments":{"name":"deploy.app.web","arguments":{"image":"nginx:1.27"},"group_option_values":{"region":"eu-west-1","namespace":"production"}}}
```

```json
{"job":"deploy.app.web","arguments":{"image":"nginx:1.27"},"group_option_values":{"region":"eu-west-1","namespace":"production"}}
```

```python
from typing import Annotated
from functualize.workflow import END, Edge, FromStep, Step, workflow

@workflow(
    steps=[Step("deploy"), Step("deploy.app"), Step("deploy.app.web")],
    edges=[Edge("deploy", "deploy.app"),
           Edge("deploy.app", "deploy.app.web"),
           Edge("deploy.app.web", END)],
)
def rollout(result: Annotated[str, FromStep("deploy.app.web")]) -> str:
    return result
```

The three Steps deliberately execute three jobs, not namespace navigation; FromStep reads the recorded node result, never launches another run. Configure workflow steps through their own resolved configuration; no implicit propagation of CLI mid-path flags. Test callable variants and FromJob/Deps according to the linked shape; distinguish registry identity from graph key and schema/wire alias. MCP per-job tool aliases must be taken from discovery/schema, not guessed. TUI and embedded CLI must be characterized separately (existing project CLI behavior not assumed automatically for them). For exposed HTTP/MCP/Lambda use configured host/auth; snippets are local/test protocol forms.

### Nested hierarchy conformance obligations 

| Obligation | Minimum actual evidence |
| --- | --- |
| N01 dual at root / nested / leaf | Registry contains all 3 jobs; project and file cold/warm same-file tree lists both dual nodes, runs only web; assert zero execution on listing/help; actual values |
| N02 mixed files | File-selected dual vs leaf based on file-owned children, same registered identity; other-file child refusal; project tree unchanged |
| N03 config ownership | Actual job and group model values for all 3; shared section, job vs group env keys, distinct same-field secret scopes, nearest group/duplicate flag behavior, no cross-scope leakage |
| N04 CLI options | Group flags at both depths plus leaf job flags, same-name group vs leaf, precedence and negative placement; help/completion schema vs execution; cache invalidation |
| N05 exact execution | app.execute, Invoke name and supported callable, HTTP, MCP generic/per-job/async, Lambda all 3 exact registered jobs; assert site, value, run count/status, not group listing |
| N06 composition | 3-node Step graph, FromStep result, Deps/FromJob and parallel across dual and leaf, explicit group options vs no inheritance; real child lineage |
| N07 alternative delivery | Embedded CLI and TUI listing/execution characterization and equivalent supported forms; unsupported or divergent forms recorded, no fabricated route |
| N08 regression/sabotage | Wrongly collapse job and group, strip ancestor, swap job/group config/secret, wrongly execute on listing or choose outside file, wrong graph key; red/restore proof |

Reuse grouping and cross-surface fixtures and boot cycles where possible, do not multiply all 72 observations by every adapter. A real failed advertised behavior must be reported, not silently hidden; newly required success within file selector scope needs a fix; broader pre-existing divergence requires explicit change-control disposition. Provenance: docs/guides/group-options.md, docs/guides/job-classes.md, docs/cli/modes.md, contributor/architecture/group-trie.md, _cli/main.py:1093, _cli/dispatch.py, tests/cli/test_group_dispatch_trie.py, tests/cli/test_vault_commands.py, pinned c75009a5; member review 2026-12-07. No new runtime results claimed.

[Full shape and conformance contract](https://github.com/raicing-ai/functualize/blob/b77f51ad400e08631020d1fe4c7dbbea207e82f2/.spec/features/script-class-job-door/shape.md).

## Approved 0.5.0 target: readiness and unique flag ownership

Member decision 2026-12-07 supersedes revision 5's group-first delivery policy and the earlier position-based group/job flag clash and nested-group shadowing policy. This is a deliberate 0.5.0 breaking UX change; include migration/changelog, release examples and executable contracts. Preserve historical tests as baseline evidence, not as contradictory new success requirements. No new escape aliases. The implementation must reuse a common input contract rather than build another CLI-only resolver.

### Effective Input Contract (conceptual internal name, not a new public API)

Build one catalog-derived contract per selected job from its descriptor, existing ParameterContract/FieldDescriptor, own config/signature (including class fields and class storage scope), applicable path groups, actually injected GroupOptions models, capabilities and references. A field has a canonical wire key, owner (job or declaring group), config/vault address, CLI aliases and arity, constraints, required/default metadata, source/site and secret marker. Keep CLI flag ownership distinct from configuration storage: class config can be job-facing arguments stored at class group scope. Preserve opt-in GroupOptions consumption, including explicitly injected off-path group models with terminal flag exposure, as approved in R7-C. Cache only stable metadata, invalidate on declarations, filters/provider/catalog generation changes; do not cache live values or secrets as schema.

Registration rules accumulate independent typed findings before admitting an affected executable contract: one canonical wire key and normalized flag spelling/short alias/boolean positive-negative alias per effective path; refuse group-vs-job and ancestor-vs-descendant overlap, including aliases and normalized collisions, regardless of precedence. Unrelated jobs/sibling groups may reuse names. Group-only navigation and unrelated valid jobs remain available; no ambiguous executable schema or silent winner. Retain existing one GroupOptions declaration per path rule. Report owners, declaration sites and key, redact values. Preserve separate vault scopes as storage capability; historical same-text job/group entries may exist but the same exposed key cannot be admitted twice in one effective command. No new global prohibition or TOML namespace.

### Command path and placement

First resolve the selected command path, respecting option arity (value token is not child token), then bind known options using its effective contract. Once a group has been reached, its options can appear there, at any deeper node, or after the selected job, in any order; own job flags only after its selected job token. No flags before declaring group, no sibling group leakage. A supplied group option must be consumed by the selected job's declared parameter(s), otherwise structured unused_group_option refusal; same behavior for explicit HTTP/MCP/Invoke overrides. Do not infer implicit execution of namespace payloads. Preserve repeatable collections, bool positive/negative and aliases from ParameterContract; apply approved R7-A/R7-B below. Root global options remain in their existing placement.

```python
class DeployOptions(GroupOptions, group="deploy"):
    target: str = "staging"

class AppOptions(GroupOptions, group="deploy.app"):
    revision: str

class WebConfig(BaseModel):
    image: str = "nginx"

@job(group="deploy.app")
def web(config: WebConfig, deployment: DeployOptions, application: AppOptions):
    return (deployment.target, application.revision, config.image)
```

| Flag | after deploy | after app | after web |
| --- | --- | --- | --- |
| --target | yes | yes | yes |
| --revision | no | yes | yes |
| --image | no | no | yes |

```console
func deploy --target prod app --revision 0.5 web
func deploy app --target prod --revision 0.5 web
func deploy app web --target prod --revision 0.5
func deploy --target prod app web --revision 0.5
func deploy app web --revision 0.5 --image nginx --target prod
```

Equivalent resolved values (image default nginx); repeat with optional file scope. The first four need not carry image in explicit kwargs; compare resolved input, not raw explicitness. Group options flatten only because owners are unique; both HTTP/Lambda envelope and generic MCP have arguments + group_option_values, per-job MCP tool has flat arguments split using contract, Invoke and RunRequest name the two maps. Step receives no implicit caller group override.

### Readiness routing and combined help

| Node / intent | Outcome |
| --- | --- |
| Explicit --help or discovery/completion | help/projection only, never run; dual help includes own job, group configuration, children |
| Group only, no child selected | group listing |
| Explicit child path | select child regardless of readiness of ancestor payload |
| Job only or dual, inputs valid and available | normal run lifecycle of selected job, not children |
| Dual, missing/invalid required inputs | non-interactive diagnostic + combined help; interactive prompting follows approved revision 8 below |
| Unknown path, wrong/unused flag, conflict | actionable structured refusal; no fallback to another job |
| Exact-name API | selected job or structured validation failure, never namespace listing |

Bare dual node becomes executable when all required inputs resolve, even if supplied by defaults/config/env/vault, so old scripts using bare group listing must migrate to --help. For example deploy.version required and absent yields error + combined help; deploy --version v1, DEPLOY_VERSION=v1 func deploy, or config.base.toml with [deploy] version="v1" executes. func deploy app web selects only web; missing deploy.version or deploy.app.revision (if job-owned rather than consumed group field) cannot block web. Group flags can bind on a dual node's own job if it consumes those GroupOptions. Interactive missing-input prompting follows approved revision 8; non-interactive incomplete dual gives error and combined help; previews/help never prompt. Explicit execution authorization, runtime Guards/Fingerprint, dependencies and workflow Gates are separate phases. A ready workflow may block normally at a Gate; a ready job may skip on freshness.

### Additive implementation requirement

Use existing ParameterContract, descriptors, GroupTrie, ResolvedField/resolve_job_fields and actual config/model resolver. An immutable selected-input contract + invocation context feeds a small ordered set of typed rule functions returning findings; aggregate all independently evaluable errors, defer checks whose prerequisites failed. No generic rules engine or new public plugin SPI. One resolution/validation pass per submission where feasible, shared model/provenance/owner information; no repeated secret fetch or model construction per rule. Preparation must not run jobs, guards, dependencies, remote synchronization, LLM, or effecting capability factories just to render help/readiness. Explicit execution revalidates stale context or consumes the prepared inputs with correct generation; never treat an advisory TUI preview as authorization. Live resolution failure distinct from missing and invalid; mask secrets in all diagnostics. Runtime guard/freshness Preflight remains separate.

```python
# conceptual internal architecture; not API
RULES = (KnownArguments(), ConsumedGroupOptions(), RequiredInputs(),
         ValidatedInputs(), AvailableSecrets(), AvailableCapabilities())

def evaluate_readiness(context):
    findings = tuple(f for rule in RULES for f in rule.evaluate(context))
    return ReadinessReport(findings=findings)
```

Catalog registration validation uses a separate rule set; consumers use shared structured findings (code, owner, scope, field, source, redacted message, severity), not independently re-derived logic. CLI standardized help: job config, declaring/inherited group config, subcommands, required/default/owner and input diagnostic preamble. TUI SmartBar, CLI, app CLI, HTTP/Lambda/MCP/Invoke and Step use the same contract and equivalent validation; exact API surfaces keep their own response/status envelopes. Prefer smallest cohesive refactor satisfying these guarantees in 0.5.0; defer broader catalog architecture overhaul to separate roadmap work.

### Required tests (additional to §11a–c, superseding conflicting outcomes)

| ID | Evidence |
| --- | --- |
| D01–D04 | job/group/dual at root/nested; selected child unaffected by ancestor job readiness; no/default/explicit/env/file/vault inputs; all placements, both doors and cache states |
| D05–D08 | invalid/missing/secret unavailable/capability; unique canonical key, long/short/bool aliases; ancestor overlap refusal, sibling reuse; supplied but unconsumed option refusal; positional/arity boundary |
| D09–D12 | explicit help/list/completion no execution; combined help correct; cold/warm, project/file and app CLI/TUI parity; cache change invalidation |
| D13–D17 | exact-name HTTP/MCP per-job/generic/async/Lambda/Invoke/RunRequest/Step; runtime Gate blocks and guards skip normally; aggregated findings and no readiness side effects; structured errors/exit semantics |
| D18 | independent positive/negative matrix across placements (declaring/deeper/end, before-owner, wrong sibling, unused, aliases, bool, collection); equal resolved input values, status and site; no repeated dependency/model/secret reads by rules |
| D19 | mutation/red-restore proof: duplicate admitted, ignored input, wrong scope, stale cache, readiness causing execution on help, silently executing ancestor, dropped diagnostic, falsey values treated missing |

Keep historical group-first tests and old MCP shadow behavior as retrospective baseline; replace those expectations in final tests with approved outcomes. Document migration and exact supported/refused forms. No claims of runtime implementation or passing tests.

### Binding revision 7 refinements — member approval 2026-12-07

**R7-A — Positional boundary.** At each node, a token matching a registered child selects that child before positional interpretation. An explicit `--` stops navigation and option interpretation; remaining tokens are literal positional argv of the current selected payload. It is not a new selector alias. `func deploy app` selects deploy.app; `func deploy -- app` selects deploy and supplies the positional string app. A group-only node cannot execute using this boundary. Honor option arity: `--target app` consumes app as the flag value, not a child. Keep PEP 723 fixed entry-point argv and normal leaf parser contracts. Diagnose invalid or surplus literal arguments without falling back to another job. Verify both file/project doors, nested dual nodes, option values matching children, help before vs after boundary, and refusal at group-only nodes.

**R7-B — Repeated scalar overrides.** Multiple occurrences of one scalar input, including normalized long/short/boolean aliases and mixed legal positions, are accepted only when their validated typed values are equal. Conflicting occurrences refuse before execution with a redacted field/owner diagnostic; never silently last-wins. Compare normalized typed values using the existing parameter contract (e.g. integer 01 and 1), not raw token spelling; invalid values remain invalid. Keep repeatable collection accumulation/order and established collection parsing semantics, and do not confuse a CLI override of a lower-priority configuration source with repeated explicit values. Preserve duplicate occurrences through parsing until checked; do not lose them by flattening early. Exact-name APIs use their existing request maps, validate input ownership and never silently resolve ambiguous aliases; duplicate wire-object-key parsing is a separate transport concern, not new public wire syntax. Test identical and conflicting repeats across placements/aliases, positive/negative booleans, typed equivalence, invalid input, repeatable collections and no execution on conflict.

**R7-C — Off-path GroupOptions.** Explicitly injected GroupOptions whose declared group is outside the selected path remain supported. Their flag names participate in the selected job's unique effective input namespace, with ownership and config/vault/env scope remaining the original group. CLI exposes these flags only after selection of the job token; do not invent a namespace node or permit them on ancestors. Consumed off-path fields appear in the selected job's schema/help/completion and MCP flat per-job tool, generic MCP/HTTP/Lambda/Invoke/RunRequest group_option_values uses the same keys. Unconsumed supplied fields refuse; colliding off-path vs own/path/other injected fields refuse registration of affected executable contract. Multiple parameters injecting the very same declaration refer to one owner, not independent claims. Example:

```python
class DeployOptions(GroupOptions, group="deploy"):
    target: str = "staging"

@job(group="monitoring")
def check(options: DeployOptions):
    return options.target
```

```console
func monitoring check --target prod
func jobs/monitor.py monitoring check --target prod
# both return prod; func monitoring --target prod check refuses
```

`invoke("monitoring.check", group_option_values={"target": "prod"})`; HTTP `POST /jobs/monitoring.check/execute` with `{"arguments":{},"group_option_values":{"target":"prod"}}`; per-job MCP `{"name":"monitoring.check","arguments":{"target":"prod"}}` (if exposed). Config remains [deploy], DEPLOY__TARGET and group vault scope deploy for secret fields; no monitoring.check-derived second group address. Workflow Step still resolves its own values and does not implicitly inherit caller overrides.

| Obligation | Required evidence |
| --- | --- |
| D20 | Child vs literal positional and --; arity-safe routing, group-only refusal, same project/file cold/warm semantics, help never executes except literal help token is ordinary positional |
| D21 | Same/conflicting scalar repetitions, mixed placements and aliases, typed equality, boolean negation, preserved repeatable collection ordering, rejected conflicts never execute |
| D22 | Off-path consumed field accepted after job, before-job and unused refused; unique ownership vs path/own/other injected models; actual config/env/vault and all exact-name/per-job schema paths; cold/warm and file/project parity |

## Approved input collection policy (revision 8, 2026-12-07)

The member approved the recommendations in the interactive-prompting and structured input/workflow discussion, including the complete combination tables. This supersedes implicit T45 missing-config prompting. `PromptIfMissing()` is the proposed public spelling used by this shape; native Specify pins import path, constructor and wire metadata. It is a collection policy, not a CLI marker, data source, default, authorization, or Gate. 0.5.0 target; existing behavior at c75009a5 is evidence, not implementation of this target. No remaining prompting product question.

### Baseline and scope

Current _engine/executor.py:_resolve_with_prompt tries the whole config resolver, catches top-level missing errors, uses _is_promptable (str/int/float/bool/Path/Decimal, Literal/Enum, Secret, nullable wrapper), then asks through active collector, masked for secret, revalidates once; config and consumed GroupOptions share it. It can ask for missing fields despite other invalid fields, and processes models sequentially. Missing nested/collection fields excluded because resolve_missing_value returns str, not a structured value. Current ParameterContract has a separate admission limit: list/variadic homogeneous tuple supported as CLI/config/API; set/dict with string keys/fixed tuple are invocation-only, refused as config fields; nested containers and arbitrary nested models are not general caller input shapes. Direct arguments bind via existing TypeAdapter; Click may reject required Arg/Option before engine, bare direct bool defaults false. Config fields are flags (Option supported), not positional or stdin. Secret[str] supported only in config. Stdin streaming has its own explicit contract. Current active collector can fall back to process TTY, not sufficient authorization. Existing explicit Prompt, sudo fallback and Gate strategies remain distinct; do not accidentally remove them.

### Orthogonal dimensions and compatibility

One underlying admitted type, one CLI representation (implicit or exactly one Arg/Option/Stdin), zero or one Field metadata declaration for constraints, zero or one PromptIfMissing policy; valid defaults satisfy the field. Dataflow (FromJob/FromStep) and provider injection (Provide/capability/config-model receiver) are not caller-input collection. Use PromptIfMissing on the fields of an injected config/group/class model, not on the injected model receiver. Field metadata on injected/dataflow parameters is outside the caller-input contract; do not claim support or add a new refusal to unrelated existing annotations. Diagonal means one occurrence, not duplicate markers.

| Pairwise caller-input matrix | Arg | Option | Stdin | Field | PromptIfMissing | Secret[str] | FromJob | FromStep | Provide |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Arg | ✓ | × | × | ✓ | ✓ | × | × | × | × |
| Option | × | ✓ | × | ✓ | ✓ | ✓¹ | × | × | × |
| Stdin | × | × | ✓ | ✓ | ✓² | × | × | × | × |
| Field | ✓ | ✓ | ✓ | ✓ | ✓ | ✓¹ | — | — | — |
| PromptIfMissing | ✓ | ✓ | ✓² | ✓ | ✓ | ✓¹ | × | × | × |
| Secret[str] | × | ✓¹ | × | ✓¹ | ✓¹ | ✓¹ | — | — | — |
| FromJob | × | × | × | — | × | — | ✓ | × | × |
| FromStep | × | × | × | — | × | — | × | ✓ | × |
| Provide | × | × | × | — | × | — | × | × | ✓ |

✓ allowed subject to site/type; × invalid combination in the proposed collection contract; — outside caller-input contract (not a promise about arbitrary injected-value validation). ¹ Secret[str] config/group/class fields only; ² non-streaming Stdin only. Combinations are closed under the rules, not merely pairwise: validate site and admitted shape, at most one CLI marker, source role, prompt support, aliases and required/default semantics. No widening of model-field positional/stdin or secret parameter support.

| Site | implicit | Arg | Option | Stdin | Field | PromptIfMissing | Secret[str] |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Function / class method caller parameter | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | × |
| Job config BaseModel field | ✓ | × | ✓ | × | ✓ | ✓ | ✓ |
| Class job instance field | ✓ | × | ✓ | × | ✓ | ✓ | ✓ |
| Consumed path/off-path GroupOptions field | ✓ | × | ✓ | × | ✓ | ✓ | ✓ |
| Injected model receiver/capability/dataflow | — | × | × | × | — | × | — |
| Gate awaits model field | ✓ | — | — | — | ✓ | ×³ | scoped |
| AgentStep node | — | — | — | — | — | × | — |

³ Gate input collection is governed by its declared strategy and model; do not interpret PromptIfMissing as a Gate strategy. No new secret Gate schema semantics implied.

### Complete constructive combinations for caller inputs

The following 16 cells enumerate the four representation choices crossed with Field and PromptIfMissing present/absent (type/site qualifiers apply). In the table A = Arg(), O = Option("-v"), S = Stdin(), F = Field(min_length=1), P = PromptIfMissing(). Each row is a valid function parameter declaration for a non-streaming supported str, using Annotated[str, ...] when metadata is nonempty; no default is shown. For config/class/group fields only implicit and O rows apply. With a valid default or resolved source P never asks.

| CLI representation | Neither F nor P | F only | P only | F + P |
| --- | --- | --- | --- | --- |
| implicit | v: str | v: Annotated[str,F] | v: Annotated[str,P] | v: Annotated[str,F,P] |
| Arg | Annotated[str,A] | Annotated[str,A,F] | Annotated[str,A,P] | Annotated[str,A,F,P] |
| Option | Annotated[str,O] | Annotated[str,O,F] | Annotated[str,O,P] | Annotated[str,O,F,P] |
| Stdin | Annotated[str,S] | Annotated[str,S,F] | Annotated[str,S,P] | Annotated[str,S,F,P] |

```python
from typing import Annotated
from pydantic import BaseModel, Field
from functualize.job import Arg, Option, Stdin, GroupOptions, PromptIfMissing

def deploy(version: Annotated[str, Arg(), PromptIfMissing()]):
    return version

def scale(replicas: Annotated[int, Option("-r"), Field(gt=0), PromptIfMissing()]):
    return replicas

class DeployOptions(GroupOptions, group="deploy"):
    target: Annotated[str, Option("-t"), Field(min_length=1), PromptIfMissing()]

class WebConfig(BaseModel):
    image: Annotated[str, Field(min_length=1), PromptIfMissing()] = "nginx"
```

CLI explicit value wins, missing eligible value prompts on authorized submission, default suppresses prompting. Group fields follow R7 placement; no unconsumed option or ambiguous ownership. Both direct Arg and Option missing must reach shared preparation rather than Click refusing prematurely. Parser omission must remain distinguishable from falsey values and default, including existing bare direct bool false default (document preserve; explicitly opt-in required bool semantics need precise Specify handling). Use one metadata normalization path for all descriptors/codecs/cache, do not append PromptIfMissing to the mutually exclusive CLI marker list. Ensure PEP 563, metadata order, aliases, model Field constraints and live TypeAdapter parity. No duplicate prompt policy. Prompt message/description/owner/type/help exposed without secret values.

### Type and collection contract

| Declared shape | Current CLI/config | Current exact API | Approved prompt target | Input presentation |
| --- | --- | --- | --- | --- |
| str, int, float, Decimal, Path, UUID, date/time/datetime/timedelta (admitted scalars) | yes | yes | yes | validated text/typed control |
| bool | yes | yes | yes | explicit true/false, no implied approval |
| admitted Literal/Enum | yes | yes | yes | typed choice (integer or string) |
| Secret[str] | config only | config only | yes, config only | masked |
| list[T] | yes | yes | yes | JSON array / repeatable or multiselect |
| tuple[T,...] | yes | yes | yes | ordered JSON array |
| tuple[T,U,...] fixed | no / refused | yes | yes on explicitly prompt-enabled direct input | fixed typed positions / JSON array |
| dict[str,T] | no / refused | yes | yes on explicitly prompt-enabled direct input | JSON object / key-value |
| set[T], frozenset[T] | no / refused | yes | JSON array codec candidate; no new CLI admission required in 0.5.0 | unordered collection |
| nested containers, arbitrary nested model caller field | refused | refused as general caller input | no widening | declaration finding |
| streaming Stdin | specialized | specialized | no | stream, never prompt on exhaustion |

The explicitly discussed dict/fixed tuple examples are a targeted extension: allow interactive terminal collection for an invocation-only direct input declaring P, do not imply an Arg/Option spelling, TOML/model support or a new wire protocol. Set/frozenset prompt admission beyond existing invocation-only support may be evaluated separately; no unapproved general expansion. Noninteractive exact-name APIs supply typed JSON values as before. Use one codec derived from ValueShape and live annotation: decode JSON array/object, validate typed Python value via existing TypeAdapter/model constraints, normalize tuple type, preserve list order; never eval Python or ambiguous split. UI richer controls optional, JSON fallback normative. For plain str keep raw text, masked for secrets; distinguish no answer/cancel from false, 0, empty string/collection and null when valid. Present explicit choice for bool/enum; validate once, invalid answers fail without interrogation. Required nullable no default is missing until supplied (including explicit null if valid), nullable default None is ready; verify existing resolver explicit-None handling. Default factory only for accepted invocation, never arbitrary effects for preview.

### Declaration and source outcomes

| Declaration/state | Required? | Interactive auto-prompt? |
| --- | --- | --- |
| str (no default) | yes | no |
| str = "default" | no | no |
| str or None, no default | yes | no |
| str or None = None | no | no |
| Annotated[str,P] | yes | yes if absent and authorized |
| Annotated[str,P] = "default" | no | no |
| Annotated[int,P] | yes | yes if absent and authorized |
| secret without P | yes if required | no |
| secret with P | yes if required | yes masked |
| unsupported shape with P | declaration invalid | no |
| explicit / env / file / vault / default valid | satisfied | no |
| explicit invalid / source unavailable / other hard blocker | not ready | no |
| missing nonpromptable sibling field | not ready | no prompts even for eligible fields |
| prompt response invalid or cancelled | not ready | structured failure/cancel, no execution |
| no collector or permission | not ready | structured failure |

### Invocation/surface/lifecycle matrix

| Selected invocation | Condition | Behavior |
| --- | --- | --- |
| group-only or child navigation | any ancestor payload inputs | listing/select child, never collect ancestor job inputs |
| bare or explicit dual/job leaf | ready | normal run |
| bare or explicit dual/job leaf | all blockers missing P-marked fields, interactive authorized | collect then revalidate |
| bare or explicit dual/job leaf | missing unmarked/invalid/unavailable input | all findings + applicable help, no prompts |
| --help, completion, listing, TUI typing | any | no prompt/execution |
| project/file/embedded interactive CLI, TUI submit | authorized collector | eligible collection |
| CI/piped/headless CLI, HTTP/MCP/Lambda | any | no terminal collection by default, structured failure |
| app.execute | explicit interactive context only | eligible collection |
| Invoke/Deps/Step | propagated authorized interactive context only | eligible collection at reached child, own input values |
| AgentStep/tool call | no inherited arbitrary human authority | structured failure by default |
| parallel jobs | no coordinated collector | refuse automatic collection, no competing terminal reads |

Authorization belongs to the request/child context, not incidental server TTY. Do not piggyback on prompt_gates; separate Gate resolution policy. Readiness states distinguish ready, needs_input, incomplete, invalid/unavailable; names conceptual, preserve existing result/error envelopes where possible. Aggregate independent findings across all job/group inputs and constraints first, derive collection plan only if no hard blockers; collect once with owner/job/step context then validate shared prepared values, never run job/deps/guards or effecting providers to preview. No implicit config/vault writes or remote sync; redact secret answers/provenance and use structured cancellation. Preserve separate runtime Prompt and Gate APIs.

### Workflow and agent interaction

| Mechanism | Trigger | Durable pending input | Headless |
| --- | --- | --- | --- |
| PromptIfMissing | preparation of selected/reached job, missing marked field | no | structured failure |
| explicit Prompt capability | job body | no by default | existing default/InputNotAvailable |
| Gate | graph reaches declared node | yes | strategy resolves or blocks; answer then resume |

Prepare graph-independent workflow entry/epilogue inputs before graph execution (current prelude walks before config resolution). Defer only actual graph-dependent FromStep/FromJob reads and binding until produced; do not collect inputs from every possible branch. At each reached Step, prepare its own inputs, including authorized collection, before body/deps/effect-attempt record. Current effecting recovery boundary must move as needed so missing/cancelled input never fabricates an in-doubt external effect. No new implicit Gate or automatic graph insertion; a missing field in headless Step yields structured failure under existing workflow failure/routing semantics, not BLOCKED. Use declared Gate(awaits=Model) and FromStep for deferred input, approval and durable multi-actor resume. Gate strategy/preset, answer and resume, existing effect recovery and agent capability requirements unchanged. AgentStepContext.inputs/tool_calls are transitional at baseline; no new typed agent flow claim.

| Workflow state | Prompt behavior |
| --- | --- |
| new workflow invocation | entry independent inputs before walk |
| reached Step with eligible missing input | collect only with authorized context |
| reached Step with missing unmarked/invalid input | fail preparation |
| skipped conditional branch | no prompt |
| completed Step replay | no prompt or rerun |
| failed Step retry / new Step on resume | prepare unresolved inputs under new caller context |
| nested workflow | independent child scope and same preparation phases |
| resumed via HTTP/MCP | no terminal collection |
| Gate answer | validate and record; no automatic job prompt |
| Gate resume | advance; new reached jobs follow policy |
| effecting Step missing input | no attempting record, no false recovery Gate |
| effecting Step interrupted after attempt | existing in-doubt Gate |
| AgentStep | registered executor; no implicit prompt authority |
| previously supplied secret | secure resolution, never reconstruct redacted logs |

Record redacted resolved-input/provenance metadata, not automatic persistent config. Reuse valid prepared inputs for an invocation, revalidate stale context; completed steps replay without preparation; unresolved inputs needed by a new/retried step/epilogue may need resolution on resume, no promise to persist raw secrets or reconstruct from logs. An approved Gate response remains recorded and is not replaced by prompting. Step currently accepts only a job reference; to pass explicit group overrides use Invoke wrapper, not implicit propagation. Example:

```python
class DeploymentInput(BaseModel):
    version: str
    replicas: int

def publish(settings: Annotated[DeploymentInput, FromStep("deployment-input")]):
    return f"Published {settings.version} with {settings.replicas} replicas"

@workflow(steps=[Gate("deployment-input", awaits=DeploymentInput), Step(publish)],
          edges=[Edge("deployment-input", "publish"), Edge("publish", END)])
def release(result: Annotated[str, FromStep("publish")]):
    return result
```

```console
func release
func builtin workflow answer <scope-id> deployment-input --input '{"version":"0.5.0","replicas":3}'
func builtin workflow resume <scope-id>
```

### Conformance additions (D23–D32)

| ID | Required executable evidence |
| --- | --- |
| D23 | 16 marker/Field/P combinations; site-specific positive/negative; all incompatible pairs; default/nullable/falsey, order and cache codecs |
| D24 | scalar supported types, constraints, typed bool/enum, secret masking, no prompt when resolved via explicit/config/env/vault/default |
| D25 | list, variadic/fixed tuple, dict structured JSON and typed validation; invalid shape/unsupported admission, empty valid collections, invalid/cancel response, no eval |
| D26 | group/path/off-path/class/own scope, consumed options, all legal placements and dual/leaf/child/help/project/file cold/warm; one shared collection plan |
| D27 | ordinary Arg/Option/Stdin omitted vs present, parser does not short-circuit eligible missing; streams never prompt at exhaustion; no competing stdin consumption |
| D28 | real interactive PTY/inline/fullscreen/embedded; headless pipe/HTTP/MCP/Lambda/Invoke, explicit collector propagation, no incidental server TTY, no hidden prompt in preview |
| D29 | multiple missing vs mixed invalid/unavailable across models; aggregate findings before prompt; cancel/one invalid retry ends; no effects or secret leakage |
| D30 | workflow entry before walk, reached vs skipped Step, FromStep/Gate explicit input, nested scope, replay/resume and failed retry, AgentStep authority, parallel refusal/coordinated collector |
| D31 | effecting Step input failure/cancel no attempting record; actual interruption still in-doubt; Gate answer vs resume unchanged; no raw secret persistence |
| D32 | mutation red/restore: implicit unmarked prompt, parser early refusal, missing -> implicit Gate, wrong type coercion, dropped blockers, repeated replay prompt, server TTY prompt, premature effect attempt |

Factored local combinations plus real end-to-end witnesses across surfaces; no exhaustive multiplication of all orthogonal axes. Keep old T45 tests as baseline and replace conflicting success expectations under the approved change, changelog migration to explicit P. Test baseline commit and final integrated exact head. No runtime proof yet. Source: _types/parameter_contract.py, _primitives/parameter_contract.py and argument_binding.py, _engine/executor.py:179–228,2618–2745, _engine/missing_value.py, _engine/surface_routing.py, _types/interactivity.py, _engine/workflow_orchestrator.py, _engine/workflow_walker.py, _types/run_request.py:nested_request, tests/config/test_missing_config_prompt.py, tests/group_options/test_group_options_missing_prompt.py (pinned c75009a5).

[Normative shape revision 8](https://github.com/raicing-ai/functualize/blob/21e570c4f37d91585ac871334f38a5683bc6c47e/.spec/features/script-class-job-door/shape.md). Implementation and conformance verification pending.

## Internal Location

The implementation details are in `functualize._discovery/`:

- `_discovery/providers.py` — DirectoryScanProvider, EntryPointProvider, and `StaticProvider` (CachedDirectoryScanProvider lives in `_discovery/cached_provider.py`). **`StaticProvider` is public**: import it from `functualize.plugin`, beside the `Job` it consumes — it is the supported way to turn callables or `Job`s into a provider for `add_job_provider`. The others are internal.
- `_discovery/transforms.py` — Namespace, GroupByModule, NamespaceTransform (child composition)
- `_discovery/cached_provider.py` — Cache persistence + sync
- `_discovery/hierarchy.py` — Child project definitions
- `_discovery/pipeline.py` — ResolutionPipeline

!!! warning "Internal API"
    Modules under `functualize._discovery` are implementation details. Import from `functualize.types` or `functualize.app` instead.
