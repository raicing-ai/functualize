# Shape Intent: file-scoped registered job paths

| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring — revision 4 |
| Authority | Proposed; reporter approval of the final committed revision required |
| Owner | Functualize maintainer |
| Product | Functualize |
| Last reviewed | 2026-12-06 |
| Carried by | MCH-343; integrates into MCH-332 before master merge |
| Base | MCH-332 implementation `c75009a5e644d44666f257e6e0cffce2ad7124bd` |
| Previous draft | `115618306b591fc9b266ce55bd3e9d6ddb714793` |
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

Use the same registered tree and validation as project mode. No compatibility-first fallback, longest-match guess, or --job-path escape. Root/group conflict must follow project hierarchy validation and refuse ambiguous paths rather than silently run a different definition. Consume only route tokens up to the leaf; pass remaining job arguments and -- separator unchanged. A missing group, missing leaf, obsolete grouped shorthand, or unsupported dotted route refuses with canonical guidance and executes nothing. File selection cannot hide strict class collision or collapse duplicate claimants before resolution. Preserve PEP entry-point argument boundary and public helper contract. GroupOptions semantics match project mode for applicable declarations, including ancestor vs leaf flag precedence. Exact diagnostic wording and internal implementation are Specify details; the refusal and no-execution guarantees are binding.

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
| Root/group conflict and positional args | Project-equivalent validation; no legacy fallback, no ambiguous execution |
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

## 12. Reporter review

The member has selected canonical-only registered routes and confirmed default grouping precedence. No compatibility-first Q1 or escape syntax remains. File/group/leaf listing, help, completion and reachable GroupOptions follow the project grammar. Reporter reviews this exact committed revision before Specify/Plan; unresolved implementation details are not a reason to re-ask settled product choices.

## 13. Outcome

Draft revision 4, no production code or approval. Reporter must review final permalink, set Shape state approved, and comment matching exact SHA under native rules. Parent holds master merge pending child integration. Child artifacts and parent addendum are proposed together; existing parent approval/history remains untouched until combined change-control is accepted.
