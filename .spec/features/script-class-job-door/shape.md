# Shape Intent: file-scoped registered job paths

| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring — revision 2 |
| Authority | Proposed; reporter approval of the final committed revision required |
| Owner | Functualize maintainer |
| Product | Functualize |
| Last reviewed | 2026-12-06 |
| Carried by | MCH-343; integrates into MCH-332 before master merge |
| Base | MCH-332 implementation `c75009a5e644d44666f257e6e0cffce2ad7124bd` |
| Previous draft | `c8715afe161f1cccc35bf43bbc428552c306619e` |
| Related | Parent approved shape `f2155c0010861ac7cfb9c80721e8bb9584f60b26`; parent spec alignment addendum on this child branch |

**Review orientation.** Member selected registered job semantics (Option A) and requested analysis of grouped and nested module functions and alignment with MCH-332. This revision generalizes the new selector to all file-owned registered job kinds rather than adding a class-only special case. The identity rule and existing legacy spellings stay intact. Proposed disambiguation and discoverability are explicit below. This is a draft, not a graph or Execute approval.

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
$ func jobs/infra.py provision_db
$ func jobs/infra.py infra.provision-db
# all select the same definition, identity infra.provision-db

$ func infra db backup-now
$ func jobs/infra.py infra db backup-now
$ func jobs/infra.py backup_now
# all select infra.db.backup-now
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

Proposed canonical syntax: `func <file.py> <group> ... <subgroup> <job> [job args]`, arbitrary depth with the same normalization and registered command-path rules as project mode. A root job uses one token. `func <file.py>` lists file-owned jobs; group-only paths navigate/list when not shadowed by an existing executable legacy selector. `--help` and completion expose the same reachable paths. A file outside declared project sources still has explicit declared groups; project-derived groups and identities apply under the existing parent context/site rule, not invented from file stems. No discovery of arbitrary neighbouring files merely to select a file job.

Legacy module-function selector compatibility: retain Python, kebab, camel, trailing-underscore and accepted dotted spelling, and existing bare-last-segment lookup where unambiguous. Do not broaden legacy dotted syntax to the project CLI (its refusal remains). Do not promise dotted aliases for class jobs; canonical hierarchical class paths are required. Preserve public `import_job(path, function_name)` return types and behavior for existing module-function callers. Do not reinterpret PEP 723 entry point arguments as route tokens.

## 4. Disambiguation: routes are not merely argument count

A legacy function may accept positional arguments. Example: a root function `infra(value: str)` and a grouped function `infra.provision-db` may compete for `func file.py infra provision-db`. Blind longest-prefix matching could silently run a different job.

**Recommended policy (reporter decision Q1):** build the candidate registered tree with the same project command rules; preserve any previously successful legacy function invocation. Where a legacy executable selector conflicts with a group prefix, do not guess or silently steal positional arguments. Prefer the existing legacy selector for the old invocation, and expose the registered path through an explicit disambiguation mechanism for that collision (candidate `--job-path` before the file or an explicit file selector, exact spelling to be selected during Specify with reporter review). If project registration itself strictly refuses the collision, do not invent a callable route; report the actual refusal. If a registered route and legacy selector resolve to the same site, treat as one candidate. Do not infer uniqueness from a dict keyed by canonical name; collect claimants before resolution. Private/imported functions and unrelated files cannot satisfy a file selector. Missing registered path, ambiguity and strict class collision execute nothing; preserve unknown legacy function diagnostic.

For normal non-conflicting paths, consume only the path tokens before the leaf; then pass all remaining arguments unchanged to the existing command/schema. Missing subgroup or job refuses rather than guessing. A bare method name still does not select a class method. Existing leaf argument parsing, global flags, -- separator and PEP entry-point behavior must be preserved. Project group routing already supports declared ancestor GroupOptions mid-path; registered file routes should reuse that contract for reachable declarations, not implement another parser or import ambient neighbours. Specify must verify actual group-options ownership and precedence, including same flag at leaf, and escalate any incompatibility before execution.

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
| Root module function, explicit decorator group, JOB_GROUP, nested group | Legacy and canonical path forms same site and identity |
| Mixed module/class file, nested class group | Registered paths select intended descriptor; preserve class options, methods and injection |
| Project-discovered vs external file, parent/subdir/unrelated cwd, symlink and .. | Existing context and identity semantics; only named file selects |
| Two groups with same leaf; Python/canonical/camel variants; trailing underscore | Full path disambiguates; ambiguous shorthand refuses, never arbitrary winner |
| Different-file collision | Existing parent qualification and strict-collision policies; no cross-file execution or secret access |
| Group prefix versus legacy leaf with positional argument | Q1 policy; preserve existing invocation; no silent reroute |
| File list, group list, file/group/leaf --help, completion | Same file-owned tree; legacy names discoverable; no private/imported/unrelated jobs |
| Group options and leaf options | Same recognized ancestor option rules, precedence, argument boundary; no unrelated global grammar change |
| PEP 723 entry point and delegated dependency child | Existing entry point, argv and exit semantics unchanged; no new metadata syntax |
| Class configuration and vault | Actual distinct config/env/vault values resolved through both doors, same identity; no second key |
| Refusal | No job execution, actionable requested-path and file diagnostic; existing legacy unknown preserved |

Observable parity includes rc.name, registry key, run record and JSON emit, validation title, actual config section and value, resolved env value (derived using real resolver), vault sync write/read identity, history/freshness/fingerprint, hooks/events, builtin info and completion. Verify these by targeted sentinels, not every Cartesian combination. No new HTTP/MCP/Lambda/TUI file syntax; existing project routes remain unchanged.

## 7. Binding and provisional

Binding member direction: file-scoped registered paths, including grouped and nested module functions and classes; preserve legacy supported calls; merge into MCH-332 before master. Parent identity and collision contract remains binding. Proposed for approval: Q1 precedence/disambiguation and Q2 full discoverability; shared project group-option grammar for reachable file declarations. Exact fallback escape syntax, diagnostics, listing format, helper/module split are provisional, subject to native Specify/Plan and explicit review if behavior changes. Examples use existing declaration conventions; no new decorator, cache or vault schema. No new plugin implementation or changes to unrelated project routing.

## 8. Parent alignment and scope boundaries

Parent AC14/B8 currently preserve the listing byte-for-byte, and class route is out of scope with C-01 strict xfail. This child intentionally supersedes only the file listing/help compatibility assertion and C-01 disposition on the **combined** branch, after its own approval. Keep legacy listing entries discoverable; retain exact legacy missing-function message and project dotted/bare refusals. Do not rewrite historical evidence or pretend parent Wave 0 anticipated the new paths. Add new child baseline evidence against c75009a5, and combined final verdicts linked to the parent. Parent spec change-control addendum records these deltas. Keep prior parent implementation and all unrelated G8/G9 assertions.

## 9. Candidate models

A: shared registered path navigation for all file-owned job kinds, legacy compatibility (recommended). B: add a class-only two-segment dispatch branch (rejected: grouped module/nested navigation remains inconsistent). C: raw Python attributes such as LocalDb.start_up (rejected: bypasses registration). D: force all existing script invocations onto the tree with no compatibility (rejected: breaks existing scripts/PEP argv).

## 10. Risks

Wrong-file or wrong-site selection, duplicate canonical names collapsed by dict, accidental positional argument consumption, stale warm cache owner metadata, class declaration/config lost by dynamic function registration, completion diverges from execution, strict collision accidentally bypassed, listing now imports unrelated modules. Specify/Plan must falsify these with source/reference analysis, use existing descriptor and command infrastructure, and declare any unavoidable architecture compromise.

## 11. Test and integration strategy

First build focused red tests on pinned parent c75009a5, using actual CLI subprocesses and isolated HOME/XDG, then small implementation iterations. Add explicit grouped and nested routes using existing G8 fixtures S-05/06/21/22 and P-11; retain all those legacy witnesses. Change C-01 invocation from unsupported bare method to explicit pg start-up, promote to green and retain bare-method refusal as a new named row. Add class outside configured directories, mixed/nested file, collision/ambiguity, positional arg, group flag, help/list/completion, PEP and source isolation witnesses. Assert actual execution via distinguishing outputs and vault/env values, cold/warm. Test selector/materialization sabotage: wrong site, stripped owner/group, wrong argument boundary, hidden completion; record red/restore. Retest existing import_job public contract, collision, cwd isolation, class discovery and PEP suites. Existing G8 suite took 138.66s; use bounded slices under 600s, then final combined oracle. Re-run parent affected ACs including revised AC14, G9 and Bitwarden PR154 disposable integration; independent review/QA at combined exact head. Preserve native graph/file scope/architecture/CI gates; no master merge until both features validated, durable artifacts migrated and deletion-only final push.

## 12. Reporter review questions

Q1: approve the compatibility-first policy in §4, including a deliberate escape for a shadowed registered route (exact escape syntax subject to Specify review), rather than longest-match silently changing old argv semantics. Q2: approve file/group/leaf listing, help and completion from the same file-owned registered tree, preserving legacy discoverability. Q3: approve reuse of existing reachable project group-options semantics for new hierarchical file routes, while keeping legacy and PEP argv behavior intact. Recommend all three; any conflicting existing behavior discovered during Specify is escalated, not silently changed.

## 13. Outcome

Draft revision 2, no production code or approval. Reporter must review final permalink, set Shape state approved, and comment matching exact SHA under native rules. Parent holds master merge pending child integration. Child artifacts and parent addendum are proposed together; existing parent approval/history remains untouched until combined change-control is accepted.
