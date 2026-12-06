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

## Nested group/job duality and configuration ownership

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

## Internal Location

The implementation details are in `functualize._discovery/`:

- `_discovery/providers.py` — DirectoryScanProvider, EntryPointProvider, and `StaticProvider` (CachedDirectoryScanProvider lives in `_discovery/cached_provider.py`). **`StaticProvider` is public**: import it from `functualize.plugin`, beside the `Job` it consumes — it is the supported way to turn callables or `Job`s into a provider for `add_job_provider`. The others are internal.
- `_discovery/transforms.py` — Namespace, GroupByModule, NamespaceTransform (child composition)
- `_discovery/cached_provider.py` — Cache persistence + sync
- `_discovery/hierarchy.py` — Child project definitions
- `_discovery/pipeline.py` — ResolutionPipeline

!!! warning "Internal API"
    Modules under `functualize._discovery` are implementation details. Import from `functualize.types` or `functualize.app` instead.
