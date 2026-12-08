# Shape Intent: file-scoped registered job paths

| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring — revision 8 |
| Authority | Proposed; reporter approval of the final committed revision required |
| Owner | Functualize maintainer |
| Product | Functualize |
| Last reviewed | 2026-12-07 |
| Carried by | MCH-343; integrates into MCH-332 before master merge |
| Base | MCH-332 implementation `c75009a5e644d44666f257e6e0cffce2ad7124bd` |
| Previous draft | `18f384a21c0bdc70f3584487c311802ff872b1d5` |
| Related | Parent approved shape `f2155c0010861ac7cfb9c80721e8bb9584f60b26`; parent spec alignment addendum on this child branch |

**Review orientation.** Member selected registered job semantics (Option A) and requested analysis of grouped and nested module functions and alignment with MCH-332. This revision generalizes the new selector to all file-owned registered job kinds rather than adding a class-only special case. The member subsequently directed removal of inconsistent legacy file selectors by 0.5.0 (MCH-343 comment 01a24c20-6c4f-75ac-859b-d42738fd98af). This revision preserves identity, replaces selector compatibility with canonical-only routing, and incorporates the full grouping precedence review. This is a draft, not a graph or Execute approval.

## 1. Shape at a glance

```python
# jobs/infra.py
from functualize.job import job
JOB_GROUP = "infra"

@job
def provision_db():
    return "provisioned"

@job(group="infra.db")
def backup_now():
    return "backed up"
```

```console
$ func infra provision-db
$ func jobs/infra.py infra provision-db
# both select the same definition, identity infra.provision-db

$ func infra db backup-now
$ func jobs/infra.py infra db backup-now
# both select infra.db.backup-now
```

```python
# jobs/db.py
from pydantic import BaseModel
from functualize.job import job

@job(group="pg")
class LocalDb(BaseModel):
    host: str = "localhost"
    def start_up(self) -> str:
        return self.host
```

```console
$ func pg start-up
$ func jobs/db.py pg start-up
# both select pg.start-up, same class configuration and execution contract
```

File path scopes **selection**, not the surrounding project's config, registry, or dependencies. A selected definition uses the existing MCH-332 identity rule, not a new path-derived name.

### Grouping precedence — default filesystem discovery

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

Full function combination matrix (leaf `run`):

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

Full class combination matrix (class Postgres, method start_up):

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

Provenance: maintainer's grouping review in ChatGPT, 2026-12-07; verified at c75009a5 against docs/guides/jobs-discovery.md, docs/guides/job-classes.md, docs/guides/group-options.md, _discovery/sync.py (_job_class_group and method conflict), _discovery/registry.py and _discovery/providers.py. No fresh matrix execution claimed.

## 2. Problem and current reality

Static inspection at the pinned base, plus committed test evidence (not a fresh runtime measurement):

| Witness | Current behavior/evidence |
| --- | --- |
| Project group and nested group | G8 P-06, P-09, P-11 navigate tokens |
| Legacy module-group function | G8 S-06: file + provision_db -> infra.provision-db |
| Decorator override | G8 S-05: file + rotate_keys -> ops.rotate-keys |
| Nested module group | G8 S-21/S-22: file + backup_now -> infra.db.backup-now, including parent CWD |
| Dotted legacy spelling | tests/test_import_job.py:279–297 verifies ops.rotate-keys and infra.provision-db |
| Class | C-01 strict xfail on file + start_up; C-02 project pg start-up green |
| New multi-token file route | _handle_single_file consumes exactly one selector token; remaining tokens are job arguments. No hierarchical file selection in this handler. |
| Listing | _handle_single_file enumerates module functions and prints Python names; no registered tree here |
| PEP 723 | metadata.job fixes selector and leaves every following token as job arguments; dependency delegation happens before import |

Parent verification.md records 8 passed, 1 skipped, 1 xfailed (138.66s) for the expanded G8 suite and 155 passed/14 skipped for focused regressions. These are historical checkpoint results, not evidence that the new paths work.

## 3. Scope and grammar

Canonical syntax: `func <file.py> <group> ... <subgroup> <job> [job args]`, arbitrary depth and the same registered command-path grammar as project mode. Root jobs use one token. File/group listing, help, completion and ancestor GroupOptions use the same command projection. File-scoped selection never invents a filename group or selects an unrelated file. External files, context, site identity and genuine collisions obey the parent rules.

Remove the inconsistent single-file-only bare grouped selector, dotted group-qualified selector, raw Python selector aliases and camel/underscore variants accepted only by the old file parser. Canonical root jobs remain valid; do not remove shared project normalization policy, programmatic dotted identities, public import_job(path, function_name) helper contract, or PEP 723 metadata-selected entry-point argv. Specify must enumerate exact retired spellings relative to the project grammar and migration/refusal tests, not silently reinterpret an old invocation. A literal dot in a genuinely ungrouped descriptor leaf is not a group separator (use descriptor.command_path).

## 4. Disambiguation and refusal

Use the same registered tree and validation as project mode. No compatibility-first fallback, longest-match guess, or --job-path escape. A valid dual job/group node is not a collision: readiness-based terminal execution supersedes group-first navigation (see §11d). Actual ambiguous or invalid paths refuse rather than silently selecting another definition. Consume only route tokens up to the leaf; pass remaining job arguments and -- separator unchanged. A missing group, missing leaf, obsolete grouped shorthand, or unsupported dotted route refuses with canonical guidance and executes nothing. File selection cannot hide strict class collision or collapse duplicate claimants before resolution. Preserve PEP entry-point argument boundary and public helper contract. GroupOptions semantics match project mode for applicable declarations, including ancestor vs leaf flag precedence. Exact diagnostic wording and internal implementation are Specify details; the refusal and no-execution guarantees are binding.

## 5. Architecture and identity

Before:
- _cli/main.py:_handle_single_file (1698+) extracts one function selector, calls app.utils.import_job, derives canonical via own_job_canonicals, constructs app, registers module peers, then builds a Click command directly from target function.
- app/utils.py:556+ imports a module and returns its own public module functions; _primitives/job_identity.py:109+ builds a canonical-to-Python-name dict from inspect.isfunction. It cannot represent class descriptors and can discard duplicate canonical claimants. This is an observed structural risk, not a reproduced collision failure.
- _cli/main.py:_dispatch_group (966+) already builds a group trie from descriptors and uses _cli/dispatch.py:walk_group_path; reuse that command hierarchy and flag semantics where applicable.
- _discovery/lazy_wrapper.py:156+ resolves owner_class into ClassJobMethod using merged descriptor declaration, not an ad hoc method binding.
- _primitives/job_identity.py:40–96 already identifies resolved source file, Python name and owner class; same site reuses registered name, otherwise canonical or file-qualified for genuine different-site collision. Do not weaken existing strict class collision behavior to force a path.

After (conceptual, not prescribed implementation):
```text
file path -> file-owned descriptor candidates -> shared route selection
project   -> project descriptor candidates    -> shared route selection
                      |
         site reconciliation (MCH-332)
                      |
   registered descriptor / normal materialization
                      |
   existing schema, config, DI, engine, vault and run observables
```

The selector is distinct from runtime identity: a canonical route from an explicitly selected colliding file can execute that file under the existing qualified identity, never the other file's job/secret. Same-file, symlink and .. reuse; cold/warm equivalent; byte-identical different file remains different. Preserve class owner/config/tags and lazy materialization; don't synthesize an unbound method or use a module function signature to construct class CLI. Preserve registered peers and invocation by name/callable within existing behavior. Keep the app/public facade boundary and seven import contracts; no new _cli to internal-layer imports. Do not expand public API by accident.

File is a target-selection scope, **not an isolation sandbox**: MCH-332 keeps surrounding project discovery from CWD (declared directories, excludes implicit CWD and ambient plugins as currently implemented). Existing project peers can still be called by the selected job; they must not become selectable merely because their name matches a path in the file.

## 6. Use cases and observable contracts

| Case | Expected |
| --- | --- |
| Root function, inherited module group, explicit single/nested override | Canonical project/file routes select same registered definition; §1 tables |
| Mixed module/class file, nested class group | Correct owner, class fields, injection and actual output |
| External file, parent/subdir/unrelated cwd, symlink and .. | Existing context/site identity rules; only named file selects |
| Same leaf in different groups | Full registered path disambiguates; shorthand refuses |
| Different-file collision | Parent qualification and strict collision policies; no cross-file secret or execution |
| Root/group duality and positional args | Selected tree uses readiness and explicit child navigation (§11d); no legacy fallback, no ambiguous execution |
| Listing, help, completion | File-owned registered tree, canonical paths only |
| Group options and leaf options | Same recognized ancestor options, precedence and argument boundary |
| PEP 723 entry point and reexec | Existing fixed entry point, argv and exit contract |
| Class configuration and vault | Actual distinct config/env/vault values resolved via both doors |
| Retired selector or unknown path | Actionable canonical guidance, no execution |

Observable parity: rc.name, registry key, run record and JSON emit, validation title, actual config section/value, resolved env value, vault sync/write/read identity, history/freshness/fingerprint, hooks/events, builtin info and completion. Use targeted sentinels; §11a/11b specify coverage. No file argument in HTTP/MCP/Lambda/TUI/programmatic APIs.

## 7. Binding and provisional

Member direction: canonical file-scoped registered paths for functions/classes, remove inconsistent legacy selectors by 0.5.0, existing grouping precedence as §1, shared discoverability and applicable GroupOptions, integrate into MCH-332 before master. Parent identity/collision contract remains binding. Exact diagnostic text, listing layout and implementation scope require native Specify/Plan. Preserve PEP metadata and programmatic APIs; no unrelated project routing changes.

## 8. Parent alignment and scope boundaries

Change control supersedes parent B4, affected B8/AC14 listing, old selector spellings and C-01 disposition only upon approved combined shape/spec. Historical checkpoint evidence remains immutable. Replace old successful grouped file-selector acceptance rows with canonical success plus obsolete-selector refusal witnesses. Preserve unrelated project dotted/bare refusals, PEP argv, programmatic import_job, site collision and all unrelated G8/G9 assertions. New baseline against c75009a5, exact combined-head verification and native scope/task review required.

## 9. Candidate models

Selected: shared registered path navigation, canonical-only grammar (member decision). Rejected: class-only dispatch, raw Python attribute selection, compatibility-first aliases and escape mechanism. PEP fixed-entry metadata is separate, not a legacy selector.

## 10. Risks

Wrong-file or wrong-site selection, duplicate canonical names collapsed by dict, accidental positional argument consumption, stale warm cache owner metadata, class declaration/config lost by dynamic function registration, completion diverges from execution, strict collision accidentally bypassed, listing now imports unrelated modules. Specify/Plan must falsify these with source/reference analysis, use existing descriptor and command infrastructure, and declare any unavoidable architecture compromise.

## 11. Test and integration strategy

First build focused red tests on pinned parent c75009a5, using actual CLI subprocesses and isolated HOME/XDG, then small implementation iterations. Add explicit grouped and nested routes using existing G8 fixtures S-05/06/21/22 and P-11; retain their historical evidence; replace old selector success obligations with canonical success and retired-selector refusals. Change C-01 invocation from unsupported bare method to explicit pg start-up, promote to green and retain bare-method refusal as a new named row. Add class outside configured directories, mixed/nested file, collision/ambiguity, positional arg, group flag, help/list/completion, PEP and source isolation witnesses. Assert actual execution via distinguishing outputs and vault/env values, cold/warm. Test selector/materialization sabotage: wrong site, stripped owner/group, wrong argument boundary, hidden completion; record red/restore. Retest existing import_job public contract, collision, cwd isolation, class discovery and PEP suites. Existing G8 suite took 138.66s; use bounded slices under 600s, then final combined oracle. Re-run parent affected ACs including revised AC14, G9 and Bitwarden PR154 disposable integration; independent review/QA at combined exact head. Preserve native graph/file scope/architecture/CI gates; no master merge until both features validated, durable artifacts migrated and deletion-only final push.

## 11a. Cross-surface coverage contract (revision 3)

Audit at parent checkpoint c75009a5: G8 is a sparse *marginal* matrix, not a proof of all relevant interactions. AXIS_WITNESSES and test_shape_axes_have_reachable_witnesses assert that named values have a cell ID and at least one non-unreachable cell, not that each independent selector/materializer path is exercised with a complex job. PROBE_SOURCE._doors hardcodes deploy (ungrouped module function), and D-01–08 repeat it for adapters. D-09–13 use deploy for parallel/Deps/workflow; I-02/03 reach a grouped module job by string but not its callable or nested/class variants. C-01/C-02 only cover CLI class access. The class fixture returns a constant rather than proving config/instance binding. The probe obtains info/completion and several identity keys from the project registry, not the file-selected command tree. The SmartBar witness checks a candidate, not execution. Its inline witness calls parser + app.execute, not the full UI event path. Preserve these useful checks but label evidence accurately.

There is a particularly high-value source-level hypothesis: _types/job_declaration.py:_ref_name (32–71) uses callable __name__ and decorator group; it does not itself consult module JOB_GROUP, owner_class or a registered definition site. _types/workflow.py:_job_ref_name delegates to it; Step.name, FromJob.name, FromStep.name and serialized call/Deps references depend on it. The comment documents a previous grouped-callable failure. WiredInvoke._resolve_job_name has a different live/wrapped/site lookup path. This is a risk to falsify, not a claim that all such cases fail (boot reconciliation may correct them). Cold/warm reference serialization, explicit decorator versus inherited module group, class owner, mounted namespace and qualified collision are the high-risk intersections. Public workflow API at this SHA exports Step (registered job node), Gate, AgentStep, Tool and FromStep; no JobStep export in this facade. Check the actual internal JobStep or equivalent if present; do not invent a separate public syntax.

### Required sparse interaction obligations

Use a compact shared fixture family: root job (control), module JOB_GROUP nested function, decorator nested function (override), class job with actual class fields/injection, nested class job with same leaf as another group, and a same-named job in a different file returning a distinct site marker. Include a grouped workflow and caller jobs. Each executed target should return or record a definition marker + canonical/qualified rc.name + resolved input; verify exact records and counts, not just name substring.

| Boundary | Minimum high-value witnesses (actual supported forms only) |
| --- | --- |
| CLI, app.cli_command / cli_run, file route | Nested module and class via project + file, obsolete spelling refusal, outside source and warm; actual file help/completion; descriptor command_path distinguishes a literal dotted leaf from true group segments (docs/guides/jobs-discovery.md:80–88). |
| app.execute / RunRequest | Nested function and class by full registered name, lazy then materialized, with explicit group options or class input as applicable. |
| Invoke / rc.invoke | Nested module by string and callable, decorator group callable, class by registered string and callable only if public contract supports that reference. Test file-launched caller reaching its own peer versus project peer; live/wrapped/lazy and different-site collision. Verify result and actual child run. |
| Invoke.parallel / builtin parallel | Mixed nested function and class; string/callable where accepted; assert all result identities, input order, actual child sites and failure behavior, not just membership of one expected name. |
| Deps / call(...) | Explicit decorator vs JOB_GROUP inherited callable, registered string, parameterized call, class registered name; cold/warm serialized graph and actual dependency execution; two parameterizations not accidentally deduplicated. Probe supported class reference form, unknown/ambiguous refusal. |
| FromJob | Grouped upstream by string and callable; triggering form and read-only run=False, prove data and run counts; same-leaf other group must not satisfy it. |
| workflow / Step | Grouped workflow launched by project and file, Step(name) and Step(callable) targeting decorator/inherited nested group, class Step by registered name; nested workflow as a step and workflow as Deps target. Verify graph node keys, edge traversal, child records, epilogue and returned result. Test class callable only where supported; otherwise record actual refusal. |
| FromStep / Gate Tool / AgentStep tool | Grouped node result read by name/callable, epilogue and one bound Tool reference if supported; prove no accidental re-execution. Gate/AgentStep are not registered job nodes themselves; only their registered tool dispatch is relevant. Use fake/local executor, no LLM or real external side effects. Resume/skip/refusal only where identity key is involved. |
| MCP | Per-job generated tool for nested function and class, generic run_job and async with terminal status; test advertised tool name/schema maps to registered target and actual response/record. |
| HTTP / Lambda | Nested function and class through supported request/handler routes, actual input/output and terminal status. |
| TUI | Inline parser/execute plus actual supported dispatch harness for nested/class; SmartBar candidates with full path, exact completion tokens, then execution where supported. Keep candidate-only evidence distinct. |
| Plugin/child mount/entry point | Existing source-less and programmatic child controls; at least one nested mounted namespace and warm source-less resolution; no invented file path for source-less registrations. Existing PEP re-entry and argv regression. |
| Observables | Actual per-surface return, result name, new run record/source marker and success status; selected representative class/nested config/env/vault write+read, hooks/event, freshness/history and group option value on project/file/composition paths. Registry-derived metadata alone is not proof of execution. |

Coverage is not a full Cartesian product. Specify/Plan must enumerate supported public forms and actual resolver families, use pairwise or targeted higher-order witnesses where paths diverge, preserve existing tests, reuse fixtures and consolidate cold/warm boots. A file path is a CLI selector only; do not require a file argument in adapters/Invoke/Deps/Step. Explicitly distinguish CLI path, registry address, workflow node key, adapter alias/tool name and Python reference; they need correct mapping, not necessarily identical spelling. Existing unsupported combinations require concrete source/test evidence and no-execution refusal; an unsupported raw class method reference is not automatically a new feature. If baseline reveals a pre-existing semantic bug outside approved scope, file it and classify strict xfail only with reporter decision where it affects the stated combined guarantees; do not silently waive or expand production scope.

### Oracle strengthening and economics

- Replace marginal coverage-only assertions with an explicit obligation -> cell(s) -> measured evidence map. Each required interaction must have an actual executable witness or evidenced refusal; strict xfail does not satisfy a newly promised success.
- Parameterize PROBE_SOURCE._doors by target shape, preserve cold/warm phases and actual adapter statuses (HTTP code, MCP is_error/status, Lambda statusCode, RunResult names). Record all requested results for parallel and parent/child relations for composition. Use parent_run_id/scope/step keys where exposed, rather than selecting the last non-caller record. Distinguish source markers and actual resolved values from derived metadata.
- First probe grouped callable serialization and class materialization; then file routing; then adapter/composition slices. Reuse existing feature-specific tests if they prove the same interaction at exact combined head, with explicit mapping and commands. Avoid adding duplicate end-to-end subprocesses for each combination; share booted fixtures and batch calls. Establish baseline on c75009a5; compare new red/green and final combined head; respect existing 600s cap and seek split approval if needed. Require negative/sabotage checks for dropped group, wrong source/owner, wrong graph key and swapped adapter target. Preserve prior baseline and sabotage history.

## 11b. Exhaustive grouping precedence obligations (revision 4)

Each cell below requires four actual execution observations: project cold (PC), project warm (PW), file cold (FC), file warm (FW). Use independent cold fixtures or invalidate cache before each cold witness; warm means valid persisted metadata in a fresh process. Reuse fixture modules, batch local descriptor checks and share warmed projects when safe. No result is claimed yet.

| Ordinary function module group | No explicit group | Single explicit group | Nested explicit group |
| --- | --- | --- | --- |
| None | F01 PC/PW/FC/FW | F02 PC/PW/FC/FW | F03 PC/PW/FC/FW |
| Single | F04 PC/PW/FC/FW | F05 PC/PW/FC/FW | F06 PC/PW/FC/FW |
| Nested | F07 PC/PW/FC/FW | F08 PC/PW/FC/FW | F09 PC/PW/FC/FW |

| Class method module group | No explicit class group | Single explicit group | Nested explicit group |
| --- | --- | --- | --- |
| None | C01 PC/PW/FC/FW | C02 PC/PW/FC/FW | C03 PC/PW/FC/FW |
| Single | C04 PC/PW/FC/FW | C05 PC/PW/FC/FW | C06 PC/PW/FC/FW |
| Nested | C07 PC/PW/FC/FW | C08 PC/PW/FC/FW | C09 PC/PW/FC/FW |

18 semantic cells × 2 doors × 2 cache states = 72 required observations (IDs here are local grouping obligations, not historical G8 C-01 IDs). Independently authored expectations come from §1 grouping tables, not resolver output. For each verify canonical identity, complete command tokens, source/owner marker, actual result, resolved config identity and value, run status; representative actual env/vault values including class group, group options and function job. Check no decorator/bare decorator/explicit None equivalence separately; method group conflict, invalid/empty groups, same-leaf across groups, file-owned selection vs peer, normalized names, class collision, root/group conflict, rejected retired selectors, discovery marker/filter parity, cache invalidation after group/override changes, and warm lazy materialization. No fake internal resolver or executor. Preserve old G8 historical evidence but require new canonical-path witnesses and refusals for retired spellings; retain unrelated PEP, programmatic and collision contracts. Bind each obligation to real test IDs and measured results; reuse existing tests only if they prove the same behavior at the combined head. §11a remains mandatory for sparse cross-surface interactions, not a Cartesian multiplication of all 72 observations by all adapters.

## 11c. Nested group/job duality and configuration ownership (revision 5 baseline)

**Revision 6 overrides the historical group-first and flag-shadowing outcomes below.** The registry/configuration examples remain useful; current baseline behavior is not the target. Use §11d for normative routing, uniqueness, placement and acceptance; N01/N03/N04/N08 must apply the revised rules.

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

Group and job share the textual TOML section at a dual node: distinct fields work; equal field names cannot be independently set in that same table. No new TOML namespace is invented here. Group vs job env keys use double vs single underscore; vault identities distinguish scope=group vs scope=job even if target/field/environment are identical (tests/cli/test_vault_commands.py::test_group_and_job_entries_with_the_same_text_stay_distinct). Only declared secret fields are eligible; demonstrate a separate fixture with Secret[str] on both schemas. GroupOptions is opt-in by parameter annotation (not automatic injection into arbitrary jobs); a same-name nested group flag shadows its ancestor for routing. The request group_option_values map is flat, not one independently addressed dictionary per ancestor; test actual precedence and avoid claiming separately addressable same-name overrides. A leaf's own flags follow its job token. Bare Invoke/Step do not inherit the caller's group flags; explicit Invoke/RunRequest and wire envelopes may set them. Class-job instance fields resolve by class group, not method name, as in §1. No secret plaintext in output.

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

The three Steps deliberately execute three jobs, not namespace navigation; FromStep reads the recorded node result, never launches another run. Configure workflow steps through their own resolved configuration; no implicit propagation of CLI mid-path flags. Test callable variants and FromJob/Deps according to §11a; distinguish registry identity from graph key and schema/wire alias. MCP per-job tool aliases must be taken from discovery/schema, not guessed. TUI and embedded CLI must be characterized separately (existing project CLI behavior not assumed automatically for them). For exposed HTTP/MCP/Lambda use configured host/auth; snippets are local/test protocol forms.

### Nested hierarchy conformance obligations (in addition to §11a and §11b)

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

Reuse §11a fixtures and boot cycles where possible, do not multiply all 72 observations by every adapter. A real failed advertised behavior must be reported, not silently hidden; newly required success within file selector scope needs a fix; broader pre-existing divergence requires explicit change-control disposition. Provenance: docs/guides/group-options.md, docs/guides/job-classes.md, docs/cli/modes.md, contributor/architecture/group-trie.md, _cli/main.py:1093, _cli/dispatch.py, tests/cli/test_group_dispatch_trie.py, tests/cli/test_vault_commands.py, pinned c75009a5; member review 2026-12-07. No new runtime results claimed.

## 11d. Approved readiness routing, unique input ownership and flexible flags (revision 6)

Member decision 2026-12-07 supersedes revision 5's group-first delivery policy and the earlier position-based group/job flag clash and nested-group shadowing policy. This is a deliberate 0.5.0 breaking UX change; include migration/changelog, release examples and executable contracts. Preserve historical tests as baseline evidence, not as contradictory new success requirements. No new escape aliases. The implementation must reuse a common input contract rather than build another CLI-only resolver.

### Effective Input Contract (conceptual internal name, not a new public API)

Build one catalog-derived contract per selected job from its descriptor, existing ParameterContract/FieldDescriptor, own config/signature (including class fields and class storage scope), applicable path groups, actually injected GroupOptions models, capabilities and references. A field has a canonical wire key, owner (job or declaring group), config/vault address, CLI aliases and arity, constraints, required/default metadata, source/site and secret marker. Keep CLI flag ownership distinct from configuration storage: class config can be job-facing arguments stored at class group scope. Preserve opt-in GroupOptions consumption, including explicitly injected off-path group models with terminal flag exposure, as approved in R7-C. Cache only stable metadata, invalidate on declarations, filters/provider/catalog generation changes; do not cache live values or secrets as schema.

Registration rules accumulate independent typed findings before admitting an affected executable contract: one canonical wire key and normalized flag spelling/short alias/boolean positive-negative alias per effective path; refuse group-vs-job and ancestor-vs-descendant overlap, including aliases and normalized collisions, regardless of precedence. Unrelated jobs/sibling groups may reuse names. Group-only navigation and unrelated valid jobs remain available; no ambiguous executable schema or silent winner. Retain existing one GroupOptions declaration per path rule. Report owners, declaration sites and key, redact values. Preserve separate vault scopes as storage capability; historical same-text job/group entries may exist but the same exposed key cannot be admitted twice in one effective command. No new global prohibition or TOML namespace.

### Command path and placement

First resolve the selected command path, respecting option arity (value token is not child token), then bind known options using its effective contract. Once a group has been reached, its options can appear there, at any deeper node, or after the selected job, in any order; own job flags only after its selected job token. No flags before declaring group, no sibling group leakage. A supplied group option must be consumed by the selected job's declared parameter(s), otherwise structured unused_group_option refusal; same behavior for explicit HTTP/MCP/Invoke overrides. Do not infer implicit execution of namespace payloads. Preserve repeatable collections, bool positive/negative and aliases from ParameterContract; apply approved R7-A/R7-B below for positional boundary and duplicate scalar semantics. Root global options remain in their existing placement.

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
| Dual, missing/invalid required inputs | input diagnostic + combined help unless every missing input is prompt-enabled and the execution context authorizes collection (§11e) |
| Unknown path, wrong/unused flag, conflict | actionable structured refusal; no fallback to another job |
| Exact-name API | selected job or structured validation failure, never namespace listing |

Bare dual node becomes executable when all required inputs resolve, even if supplied by defaults/config/env/vault, so old scripts using bare group listing must migrate to --help. For example deploy.version required and absent yields error + combined help; deploy --version v1, DEPLOY_VERSION=v1 func deploy, or config.base.toml with [deploy] version="v1" executes. func deploy app web selects only web; missing deploy.version or deploy.app.revision (if job-owned rather than consumed group field) cannot block web. Group flags can bind on a dual node's own job if it consumes those GroupOptions. Approved §11e controls collection for both dual and leaf; non-interactive incomplete dual gives error and combined help, and previews/help never prompt. Explicit execution authorization, runtime Guards/Fingerprint, dependencies and workflow Gates are separate phases. A ready workflow may block normally at a Gate; a ready job may skip on freshness.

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

## 11e. Approved input collection policy (revision 8, 2026-12-07)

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

## 12. Reporter review

The member has selected canonical-only registered routes and confirmed default grouping precedence. No compatibility-first Q1 or escape syntax remains. File/group/leaf listing, help, completion and reachable GroupOptions follow the project grammar. Member explicitly approved revision 6 recommendations, revision 7 R7-A/R7-B/R7-C and revision 8 §11e collection policy. All product decisions settled; native Specify/Plan pins details and test obligations. Record exact SHA approval in Multica. Do not re-ask settled grouping/ownership/readiness choices.

## 13. Outcome

Revision 8; member authorizes approval of the input-collection policy and complete interaction tables. Exact SHA approval must be recorded in Multica; no product decision remains open. No production code or Execute approval. Reporter must review final permalink, set Shape state approved, and comment matching exact SHA under native rules. Parent holds master merge pending child integration. Child artifacts and parent addendum are proposed together; existing parent approval/history remains untouched until combined change-control is accepted.

## 14. Revision 9 — command grammar clarification (member decisions G-1, G-2, G-3)

This revision changes no behavior approved in revisions 1–8 except the spelling rule below. It records the grammar authority that §3, R7-A and R7-B already presume.

- **One grammar.** Functualize-owned commands (`func` project and file doors, an embedded application's job and group commands, the TUI command bar) read argv with one Functualize-owned grammar derived from catalog metadata. Click remains the delivery and compatibility shell (help rendering, usage framing, exit codes, caller-owned groups, builtins, plugin commands); it is not the semantic parser for those commands.
- **G-1 — spellings.** An input accepts its declared long spelling (default: `--` plus the field name with `_` replaced by `-`), its declared short spelling, and for a single boolean the granted `--no-` negative. Explicitly declared valid spellings are kept. No underscore alias is invented: `func deploy --dry_run web run` is refused where it was accepted before, with guidance naming `--dry-run`. The migration is documented.
- **G-3 — messages.** The body of a usage refusal may change. Exit codes, finding codes, the `Error:` framing, usage guidance, stdout/stderr separation, machine-output integrity, secret redaction and the no-execution guarantee are unchanged.

```console
$ func deploy --dry_run web run
Error: unknown option '--dry_run' for group deploy. Use '--dry-run'.   # wording illustrative
$ func deploy --dry-run web run                                        # accepted
```

## 15. Amendment for confirmation — consolidation clarifications (2026-12-08)

Proposed with Specification revision 4. **No product behavior changes**: every clause restates an
already-approved decision or removes an ambiguity that let two implementations disagree. This section
becomes binding only when the reporter confirms it; until then §14 remains the shape authority for
B13.

1. **The grammar is complete, not illustrative.** Interleaved route tokens, group and job options,
   option values, positional values, repeated occurrences and the literal `--` boundary are all read
   by the one grammar. A route token wins over a positional; an option's declared arity consumes its
   value before any child or positional reading.
2. **Approved representations are preserved exactly.** `Arg` is positional-only; `Option` grants its
   declared spellings; a **stdin-only** input has no spelling; a **granted stdin flag** is a value
   spelling naming the stream. Neither stdin form is a boolean or an invented alias.
3. **Non-value parameters never touch negation.** Only admitted **value** inputs of the same
   declaration decide whether `--no-<name>` exists. An injected non-value parameter named `no_cache`
   neither suppresses `cache`'s negative nor creates `--no-no-cache`; an equal spelling across owners
   is a conflict, not a precedence contest.
4. **Metadata begins after discovery.** Cold discovery may import job modules to build catalog
   metadata. Once it exists, projection, preview, help, completion and schema materialize no job,
   evaluate no default factory, read no configuration or secret, collect no input and construct no
   delivery-framework command object for Functualize-owned commands.
5. **Presence survives.** Omission, explicit `None`, `False`, `0`, `""`, `[]` and `{}` stay distinct
   from parsing to shared preparation; readiness, collection, source precedence, workflow and effect
   semantics are those approved in revisions 7–8, unchanged.

Evidence behind this amendment (not new policy): the code at `8a304f48` still accepts an undeclared
underscore spelling for mid-path group flags and renders the injected-`no_cache` case differently cold
and warm, so the approved clauses above are correct and the implementation is behind them.
