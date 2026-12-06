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

## Internal Location

The implementation details are in `functualize._discovery/`:

- `_discovery/providers.py` — DirectoryScanProvider, EntryPointProvider, and `StaticProvider` (CachedDirectoryScanProvider lives in `_discovery/cached_provider.py`). **`StaticProvider` is public**: import it from `functualize.plugin`, beside the `Job` it consumes — it is the supported way to turn callables or `Job`s into a provider for `add_job_provider`. The others are internal.
- `_discovery/transforms.py` — Namespace, GroupByModule, NamespaceTransform (child composition)
- `_discovery/cached_provider.py` — Cache persistence + sync
- `_discovery/hierarchy.py` — Child project definitions
- `_discovery/pipeline.py` — ResolutionPipeline

!!! warning "Internal API"
    Modules under `functualize._discovery` are implementation details. Import from `functualize.types` or `functualize.app` instead.
