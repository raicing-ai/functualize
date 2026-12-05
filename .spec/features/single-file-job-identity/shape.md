| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring (revision 3) |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | Rev 1 (`6cba57a5`) sent back 2026-12-02: add the job-identity parity matrix (G8), and close normalization, script-door spelling and in-process identity. Rev 2 (`5b648b38`) sent back 2026-12-03: D1 accepted; the `invoke(fn)` lazy fallback keeps the module-name lookup for lazy entries with no filesystem source |
| Carried by | MCH-332 |
| Depends on | None |
| Related | MCH-343 (class job via the script door, filed from G8); MCH-330 / PR #154 (Bitwarden Tier 1, blocking finding 1); MCH-333 (separate, §8); MCH-189 (`name_`); MCH-194 (one job namespace); `CHANGELOG.md:17` (the claim this restores); SD/3080295 v3 |

## 1. The shape at a glance (shape)

One job has one identity, whichever door reaches it. Inside a project whose `pyproject.toml` declares `jobs_directories = ["jobs"]`:

```console
$ cd p
$ func ship-by-string
RAN ship-by-string
RAN deploy
$ func jobs/deploy.py ship_by_string        # script door, Python spelling
RAN ship-by-string
RAN deploy
$ func jobs/deploy.py ship-by-string        # script door, canonical spelling — accepted now
RAN ship-by-string
RAN deploy
$ func jobs/decorated.py rotate_keys        # a grouped job keeps its group
RAN ops.rotate-keys
$ cd .. && func p/jobs/deploy.py ship_by_string
RAN ship-by-string
RAN deploy
```

(`RAN <name>` is the job printing `rc.name`; the second line is the job it invoked.)

The identity is **the canonical name of the job's definition site**: the name discovery gives that function in that file. The registry key, `rc.name`, the run record, the environment prefix, the config section, the vault entry and every other per-job key take that one name. Only a *different* file defining a job whose canonical name is already taken gets a file-qualified name, and that qualified name is used on every observable alike.

A parity matrix (G8, §11) holds this for every door, under every condition that can change the name, cold and warm.

## 2. Problem

Today (`6699d442`), one job's name depends on the door, the working directory and the spelling. Measured, same project, cold and warm cache identical:

```console
$ cd p
$ func ship-by-string
RAN ship-by-string
RAN deploy
$ func jobs/deploy.py ship_by_string
RAN deploy.ship_by_string                 # file-qualified, and not canonical
RAN deploy
$ func jobs/deploy.py ship-by-string
Error: Function 'ship-by-string' not found in module 'p/jobs/deploy.py'
$ func jobs/decorated.py rotate_keys
RAN decorated.rotate_keys                 # the project calls it ops.rotate-keys
$ cd .. && func p/jobs/deploy.py ship_by_string
RAN ship_by_string                        # a third spelling
RAN deploy
```

Every per-job lookup keys on that name, so each spelling is a different job to the vault, the config chain and the run history:

```console
$ cd p
$ PUSH_RELEASE_API_KEY=k1 func push-release
RAN push-release k1
$ PUSH_RELEASE_API_KEY=k1 func jobs/needs.py push_release
✗ Validation failed for needs.push_release … You can also set NEEDS_PUSH_RELEASE_<FIELD> in the environment.
```

And in one process the same function can be two jobs. Under `func jobs/deploy.py deploy` the direct target runs as `deploy.deploy`, while `invoke("deploy")` and `invoke(deploy)` from a sibling run it as `deploy`.

Worse: when a different file collides, `invoke(fn)` can run **another file's code**. `scripts/deploy.py` defines its own `deploy` and a `ship_by_ref` that calls `invoke(deploy)`:

```console
$ cd p
$ func scripts/deploy.py ship_by_ref        # cold cache
Error: JobNotFoundError: Callable 'deploy' is not registered in the job registry
$ func scripts/deploy.py ship_by_ref        # warm cache
RAN-SCRIPT deploy.ship_by_ref
RAN deploy                                 # the PROJECT's jobs/deploy.py ran, not the script's own deploy
```

The release's changelog (`CHANGELOG.md:17`) says injection "now works the same through `func file.py job`, through `func job` from a project". This is not true for any job file a project discovers.

## 3. Current reality

Measured on a scratch copy of `src/` at `6699d442`. The real `func` entry point (`functualize._cli.main:main`) was run in a subprocess, with a private `HOME` and `XDG_CONFIG_HOME` / `XDG_CACHE_HOME` / `XDG_DATA_HOME` / `XDG_STATE_HOME`. The discovery cache was cleared, then every command ran twice (cold, warm). The project:

```text
p/pyproject.toml          jobs_directories = ["jobs"]
p/jobs/deploy.py          deploy, ship_by_string (invoke "deploy"), ship_by_ref (invoke(deploy)), name_
p/jobs/infra.py           JOB_GROUP = "infra"; provision_db
p/jobs/decorated.py       @job(group="ops") rotate_keys
p/jobs/db.py              @job(group="pg") class LocalDb: start_up
p/jobs/needs.py           push_release(config: Cfg[api_key: str])
p/jobs/callers.py         call_bare → invoke("provision_db"); call_dotted → invoke("infra.provision-db")
p/scripts/deploy.py       a different deploy; ship_by_ref → invoke(deploy)
p/scripts/copy_of_deploy.py   byte copy of jobs/deploy.py
p/scripts/entry.py        PEP 723 `[tool.functualize] job = "ship_it"`
elsewhere/linked.py       symlink → ../p/jobs/deploy.py
loose/tool_kit.py         make_thing (no project)
$XDG_CONFIG_HOME/functualize/config.toml   [aliases] sbs = "ship-by-string"
```

Results. Each row was identical cold and warm unless marked:

| cwd | Command | Ran as (`rc.name`) → invoked child | Correct? |
| --- | --- | --- | --- |
| `p` | `func deploy` | `deploy` | ✓ |
| `p` | `func jobs/deploy.py deploy` | `deploy.deploy` | ✗ qualified |
| `p` | `func ship-by-string` / `ship_by_string` / `shipByString` | `ship-by-string` → `deploy` | ✓ |
| `p` | `func sbs` (alias) | `ship-by-string` → `deploy` | ✓ |
| `p` | `func jobs/deploy.py ship_by_string` | `deploy.ship_by_string` → `deploy` | ✗ qualified, raw |
| `p` | `func jobs/deploy.py ship-by-string` | `Error: Function 'ship-by-string' not found` | ✗ spelling refused |
| `p` | `func jobs/deploy.py ship_by_ref` | `deploy.ship_by_ref` → `deploy` | ✗ qualified, raw |
| `p` | `func name` / `func name_` | `name` | ✓ |
| `p` | `func jobs/deploy.py name_` | `deploy.name_` | ✗ |
| `p` | `func infra provision-db` / `infra provision_db` | `infra.provision-db` | ✓ |
| `p` | `func infra.provision-db` | `Error: 'infra.provision-db' crosses a group; navigate groups with spaces: func infra provision-db` | refusal by design |
| `p` | `func provision-db` | `Error: Unknown command 'provision-db'.` | refusal by design |
| `p` | `func call-bare` / `func call-dotted` | `call-bare` → `infra.provision-db` | ✓ |
| `p` | `func jobs/infra.py provision_db` | `infra.provision_db` (the file stem, which happens to equal the group) | ✗ |
| `p` | `func ops rotate-keys` | `ops.rotate-keys` | ✓ |
| `p` | `func jobs/decorated.py rotate_keys` | `decorated.rotate_keys` | ✗ group lost |
| `p` | `func pg start-up` | `pg.start-up` | ✓ |
| `p` | `func jobs/db.py start_up` | `Error: Function 'start_up' not found` | ✗ class job unreachable |
| `p` | `func scripts/deploy.py deploy` | `deploy.deploy` (script's code) | ✓ collision |
| `p` | `func scripts/copy_of_deploy.py ship_by_string` | `copy_of_deploy.ship_by_string` → `deploy` | ✓ collision, raw spelling |
| `p` | `func scripts/deploy.py ship_by_ref` | cold: `JobNotFoundError`; **warm: → project's `deploy`** | ✗ wrong code |
| `p` | `func scripts/copy_of_deploy.py ship_by_ref` | `JobNotFoundError` | ✗ |
| `p` | `func scripts/entry.py` (PEP 723) | `ship_it` | ✗ raw |
| `p/sub` | `func ../jobs/deploy.py ship_by_string` | `deploy.ship_by_string` | ✗ |
| `p/sub` | `func ship-by-string` | `ship-by-string` | ✓ |
| parent | `func p/jobs/deploy.py ship_by_string` | `ship_by_string` | ✗ raw |
| parent | `func p/jobs/deploy.py deploy` | `deploy` | ✓ (one word) |
| parent | `func p/jobs/infra.py provision_db` | `provision_db` | ✗ group lost |
| `elsewhere` | `func linked.py ship_by_string` | `ship_by_string` | ✗ raw |
| `p` | `func ../elsewhere/linked.py ship_by_string` | `deploy.ship_by_string` | ✗ symlink |
| `loose` | `func tool_kit.py make_thing` | `make_thing` | ✗ raw |
| `p` | `func jobs/needs.py push_release` | panel `needs.push_release`; resolves `NEEDS_PUSH_RELEASE_API_KEY`, not `PUSH_RELEASE_API_KEY` | ✗ |

The causes, each with its location:

1. **The rename guard compares objects.** It is at `src/functualize/_cli/main.py:1883-1886`, and it is never true for a discovered file. On a cold cache the registered `JobDescriptor.function` is a different object. On a warm cache it is `None`, because the descriptor is lazy. The descriptor carries `source_file` (absolute) and `python_name` in both states (rev 1 §3).
2. **The guard looks the target up by its raw Python name.** `app.get_job("rotate_keys")` resolves to `ops.rotate-keys` (that is why the guard fires there), and the run then registers `run_name = function_name`, the raw spelling. No path canonicalizes.
3. **The script door does its own name lookup.** `import_job` (`src/functualize/app/utils.py:549-604`) does `getattr(module, function_name)`, so neither `resolve_name` (`src/functualize/_types/naming.py:131`) nor class jobs reach it.
4. **Peer registration skips any name that is already taken** (`main.py:1654-1694`). In a colliding file, the file's own peers are never registered, so `invoke(peer)` fails.
5. **The lazy-entry fallback of `invoke(fn)` matches on `__module__` + `__qualname__`** (`src/functualize/_engine/capabilities/invoke.py:733-748`). `import_job` names a module after the file stem (`utils.py:579`), and so does discovery's `module_path`. So `scripts/deploy.py`'s `deploy` matches the project's lazy `jobs/deploy.py` `deploy`, but only when that entry is lazy (warm cache).
6. **The env hint and the resolved variable follow the registry key** (`src/functualize/app/adapters/cli.py:297`). The comment at `main.py:1879-1882` ("a job with no collision keeps its config prefix") is false.

## 4. Use cases (shape)

### UC-1 — A developer runs a project job through the script door

**Actor and goal:** a developer in `p` runs one job file directly from an editor action, spelling the job either way.

```console
$ cd p
$ export PUSH_RELEASE_API_KEY=k1
$ func push-release
RAN push-release k1
$ func jobs/needs.py push_release
RAN push-release k1
$ func jobs/needs.py push-release
RAN push-release k1
```

**Outcome:** one job, `push-release`. All three runs resolve `PUSH_RELEASE_API_KEY` and record the job as `push-release`.

### UC-2 — A secret synced in project mode is read by the script door

```console
$ cd p
$ func builtin vault sync
$ func jobs/deploy.py deploy            # no DEPLOY_TOKEN set, no terminal
exit 0                                  # the value came from the vault entry `deploy`
```

**Outcome:** the vault entry `deploy` is read, and no provider is contacted at run time. This is PR #154's `test_journey_pairs.py::test_single_file_mode_reads_the_synced_value`, a strict xfail today. After this change it passes, and PR #154 removes the marker.

### UC-3 — A grouped job through the script door

```console
$ cd p
$ func jobs/decorated.py rotate_keys
RAN ops.rotate-keys
$ cd .. && func p/jobs/infra.py provision_db
RAN infra.provision-db
```

**Outcome:** the group a file declares (`@job(group=)`, `JOB_GROUP`) is part of the identity through every door, inside a project or not.

### UC-4 — A different file defines the same job (the collision)

```console
$ cd p
$ export DEPLOY_TOKEN=production-token
$ func scripts/deploy.py deploy
✗ Validation failed for deploy.deploy … You can also set DEPLOY_DEPLOY_<FIELD> in the environment.
exit 2
$ func scripts/deploy.py ship_by_ref    # the script's own deploy, cold and warm
RAN-SCRIPT deploy.ship-by-ref
RAN-SCRIPT deploy.deploy
$ func scripts/copy_of_deploy.py ship_by_string
RAN copy-of-deploy.ship-by-string
RAN deploy                              # by string, "deploy" is the project's job — as written
```

**Outcome:** the colliding file never receives the project job's `DEPLOY_TOKEN`, `[deploy]` section or vault entry. It runs only its own code. Its qualified name is the same in `rc.name`, the panel, the env hint and every other observable.

### UC-5 — A job reached through a symlink or a `..` path

```console
$ cd p/sub && func ../jobs/deploy.py ship_by_string
RAN ship-by-string
$ cd ../../elsewhere && func linked.py ship_by_string     # symlink to p/jobs/deploy.py, no project here
RAN ship-by-string
```

### UC-6 — CI holds the matrix (non-human actor)

```console
$ uv run pytest tests/surfaces/test_job_identity_parity.py -q
… passed, … xfailed (each xfail names its issue)
$ uv run pytest plugins/credentials/functualize-secrets-bitwarden/tests/test_journey_pairs.py -k single_file_mode -q
1 passed
```

### UC-7 — Refusals keep their wording

```console
$ cd p
$ func jobs/deploy.py no_such_job
Error: Function 'no_such_job' not found in module '…/p/jobs/deploy.py'
$ func infra.provision-db
Error: 'infra.provision-db' crosses a group; navigate groups with spaces: func infra provision-db
```

## 5. The shape, surface by surface (shape)

| Surface | Example |
| --- | --- |
| Authoring / library API | Not touched. `FunctualizeApp`, `register_dynamic_job`, `@job`, `JOB_GROUP`, `JobDescriptor` and `rc.invoke` keep their signatures. `rc.invoke(fn)` now resolves a function to the job defined at that function's site (UC-4). |
| Command line | `func <file.py> <job>` accepts every spelling `resolve_name` accepts for the file's own jobs (`ship_by_string`, `ship-by-string`, `shipByString`). `func <file.py>` listing output is unchanged (G7). Project-door spellings are unchanged. |
| Configuration | A job reads its canonical name's section and `<CANONICAL>_<FIELD>` variables through every door (UC-1). A colliding file reads its qualified name's (`DEPLOY_DEPLOY_<FIELD>`). |
| Wire / file formats | No format change. Vault entries, run records, fingerprints and history are keyed by the canonical name. |
| UI / TUI | Not touched. The TUI reaches jobs through the project registry, which already holds canonical names; G8 asserts it. |
| Errors and refusals | The panel title and env hint follow the identity (`Validation failed for push-release` / `PUSH_RELEASE_<FIELD>`). Unknown functions keep `Function '<x>' not found in module '<path>'`. The CLI refusals in UC-7 are unchanged. No new message. |
| Generated / observable artifacts | `rc.name`, the run record, `--emit-format json` job name, hook and event `job_name`, and `builtin info` all name `ship-by-string` for UC-1. |

### The identity rule (binding)

```text
site(fn)       = (resolve(defining file of fn), fn's qualified name, owning class or None)
                 — read from the code object after unwrapping decorators; for a registered
                   descriptor, from source_file / python_name / owner_class, never from .function

canonical(fn)  = the name discovery derives for fn from its own file:
                 normalize_name(<declared group>.<function or method name>)
                 where the declared group is @job(group=) / JOB_GROUP / the class job's group;
                 a project's directory-derived groups apply only when the project discovers the file

identity(fn):
  1. a registered job has site(fn)                    → that job's registered name
  2. else canonical(fn) is free                       → canonical(fn)
  3. else canonical(fn) belongs to a different site   → normalize_name(<file stem>.<canonical(fn)>)
```

- **Step 1 matches by site, not by name.** It finds the registered `ops.rotate-keys` for `rotate_keys`. It finds the project job reached through a symlink or a `..` path, and the same file imported under two module names (module name is not part of `site`). It holds whether the descriptor is lazy or materialized.
- **Step 2 is the bare canonical name** for a file no project discovers: `ship-by-string`, `make-thing`, `infra.provision-db`, `name` for `name_`.
- **Step 3 is the only path to a file-qualified name.** It is used for a different file, including a byte-identical copy. It replaces today's raw `<stem>.<function_name>`, so `copy_of_deploy.ship_by_string` becomes `copy-of-deploy.ship-by-string`. The env prefix is unchanged (`COPY_OF_DEPLOY_SHIP_BY_STRING_`), and so is `deploy.deploy` / `DEPLOY_DEPLOY_`.
- **One rule, three call sites.** The same `identity(fn)` decides (a) the script-door target (`main.py:1883-1886`); (b) each peer the script door registers (`main.py:1654-1694`), so a colliding file's own peers exist under their qualified names; and (c) the lazy-entry fallback of `invoke(fn)` (`invoke.py:733-753`). Without (b) and (c), UC-4's `invoke(deploy)` keeps running another file's code on a warm cache. D1 accepted these in scope (2026-12-03).

### The `invoke(fn)` lazy fallback (binding)

The identity and `__wrapped__` checks that come before the fallback (`invoke.py:719-731`) are unchanged. The fallback then runs two passes over **lazy entries only**:

```text
1. site pass      lazy entries WITH a filesystem source, whose site == site(fn)
                    exactly one  → that job
                    more than one → AmbiguousJobError (the existing refusal, invoke.py:749-752)
2. legacy pass    only if pass 1 found none:
                  lazy entries WITHOUT a filesystem source, whose __module__ + __qualname__ == fn's
                    exactly one  → that job
                    more than one → AmbiguousJobError
3. neither        → JobNotFoundError (unchanged)
```

- **"Has a filesystem source"** means the entry's descriptor has a non-empty `source_file` that is not one of discovery's provenance markers. The marker set already exists: `_PROVENANCE_MARKERS = {"<entry_point>", "<dynamic>"}` at `_discovery/collisions.py:203`. The rule reuses that one set and does not start a second list. Entry-point jobs carry `source_file="<entry_point>"` (`_discovery/providers.py:924-926`, and also `:973`, `:1020-1022`).
- **A lazy entry with a real source path never takes the legacy pass.** If `scripts/deploy.py`'s `deploy` misses the project's `jobs/deploy.py` entry on site, it may not then match it on `__module__ == "deploy"`. That one-way rule is what closes UC-4.
- **Pass 2 keeps today's entry-point lookup.** An installed plugin job registered from an entry point stays lazy, and has no file to compare. A caller that imports the plugin's function and calls `invoke(that_function)` still finds it through `__module__` + `__qualname__`, as it does today.
- **The script door resolves the typed name through `resolve_name`**, over the file's own jobs (their canonical names), before importing the function. `ship-by-string` and `shipByString` find `ship_by_string`. An unknown name keeps today's `Function '<x>' not found` message.

## 6. Diagrams (shape)

Structure, BEFORE and AFTER:

```text
BEFORE                                              AFTER
_cli/main.py _handle_single_file                    _cli/main.py _handle_single_file
  import_job(file, raw name) ── getattr               resolve_name(typed, file's canonical names)
  get_job(raw) ── name lookup                         identity(fn) ── one rule (site → name)
  existing.function is not fn → "<stem>.<raw>"          ├─ target registration
  run_name = raw                                       ├─ peer registration
  peers: skip if name taken                            └─ (shared with) _engine invoke(fn) fallback
_engine/capabilities/invoke.py                      _engine/capabilities/invoke.py
  lazy fallback: __module__ + __qualname__            lazy fallback: site pass; then module pass for
                                                      entries with no filesystem source only

  every per-job key reads the run's name:  registry · rc.name · run record · config section
                                           env prefix · vault entry · fingerprint/history · events
```

Where `identity` lives is the spec's choice (provisional, §7). The direction constraint is binding: `_cli` may not import an internal layer (`.spec/CONSTITUTION.md` → *Forbidden Patterns*). So the rule sits in a layer both `_cli` (through a public re-export, as `_detect_config_class` does) and `_engine` may import.

Behaviour, UC-1 after:

```text
 user          func (script door)                 registry (discovered)
  │ jobs/needs.py push_release │                        │
  │───────────────────────────►│ auto_discover(p) ─────►│ push-release (lazy: source_file, python_name)
  │                            │ resolve_name("push_release", [push-release]) → push_release
  │                            │ import fn; site(fn) == site(push-release)?  yes
  │                            │ run as "push-release" ─► config [push-release], PUSH_RELEASE_*, vault "push-release"
  │◄──────── RAN push-release k1 ───────────────────────│
```

State: not applicable. Identity is decided once per resolution and holds no state.

## 7. Binding, provisional and illustrative (shape)

| Item | Mark |
| --- | --- |
| `identity(fn)` steps 1–3 and `site(fn)` as written in §5 | Binding |
| `site` reads descriptor fields only; correct for lazy and materialized descriptors | Binding |
| Module name is not part of `site`; resolved path is | Binding |
| Same rule for the target, the script door's peers, and the `invoke(fn)` lazy fallback | Binding (D1 accepted) |
| `invoke(fn)` lazy fallback: site pass first; module + qualname pass only for lazy entries with no filesystem source (`_PROVENANCE_MARKERS`); the existing `AmbiguousJobError` in both passes; no module-name fallback after a site miss | Binding |
| Canonical name = discovery's name for the function in its own file (declared group + `normalize_name`) | Binding |
| Collision name = `normalize_name(<file stem>.<canonical>)`; collision env prefix stays file-qualified (`DEPLOY_DEPLOY_`) | Binding (prefix unchanged from rev 1 Q3) |
| The script door accepts every spelling `resolve_name` accepts for the file's own jobs | Binding |
| Listing output of `func <file.py>`; unknown-function message; the two CLI refusals in UC-7 | Binding (unchanged) |
| No alias or migration for values stored under an old name (`deploy.deploy`, `ship_by_string`) | Binding (rev 1 Q4) |
| Where `identity` and `site` live; their function names | Provisional — the spec decides |
| Test file name `tests/surfaces/test_job_identity_parity.py` | Provisional |
| `p`, `q`, every job, file and value name in §1–§4 | Illustrative |

## 8. Boundaries and non-goals

- **MCH-333 stays out.** It is a different code path (the missing-value prompt), it does not gate UC-2, and it ships as its own issue.
- No plugin code changes. PR #154 changes only by deleting its `strict xfail` marker.
- Discovery, the cache format, `FunctualizeApp`'s public API and the vault format are not changed. The CLI's project-door dispatch, aliases and group navigation are not changed.
- **Not fixed here, filed instead:** reaching a class job's method through the script door (`func jobs/db.py start_up`). Today it is refused with `Function 'start_up' not found`. That is a missing door, not a split identity, and making it work is new script-door behaviour. Filed as its own issue; G8 carries that cell as a strict xfail naming it (§11).
- **Refusals by design, asserted as refusals:** `func infra.provision-db` (MCH-194 chose spaces to navigate groups at the CLI; the refusal names the spelling to use) and a bare last segment at the CLI, `func provision-db`. `resolve_name`'s own docstring (`naming.py:131`) defers CLI dispatch to the group trie (phase A3). Neither produces a second identity: they produce no run.
- `<stem>` qualification is not unique across directories (`scripts/deploy.py` and `tools/deploy.py` both give `deploy.deploy`). Only one script-door target runs per invocation; a directory-encoding scheme is out of scope (§10 R3).

| Surface | Owner | Rule |
| --- | --- | --- |
| Identity decision (`identity`, `site`) | core, a layer `_cli` and `_engine` may both import | decided from sites and canonical names, never from object identity |
| Script-door name resolution | core CLI (`_cli`) | the one `resolve_name` policy |
| `invoke(fn)` lazy fallback | core engine (`_engine/capabilities`) | site first; module + qualname only for entries with no filesystem source |
| Vault keying | core vault | keyed by the run's name; unchanged |
| Bitwarden journey test | plugin (PR #154) | only the xfail marker moves |

## 9. Candidate models

**A — object identity (today, rejected).**

```console
$ func jobs/deploy.py ship_by_string   →  RAN deploy.ship_by_string
```

**B — compare the two functions' `__code__.co_filename` + `__qualname__` (rejected).** Correct on a cold cache. On a warm cache the registered function is `None`, so every run after the first falls back to the rename.

**C — rev 1: compare the descriptor's site with the target's site, keep `run_name = function_name` (rejected as incomplete).**

```console
$ func jobs/deploy.py ship_by_string   →  RAN ship_by_string        (the project says ship-by-string)
$ func jobs/decorated.py rotate_keys   →  RAN rotate_keys           (the project says ops.rotate-keys)
$ func scripts/deploy.py ship_by_ref   →  warm: runs the project's deploy
```

**C2 — `identity(fn)`: site lookup, canonical name, one rule at three call sites (selected).**

```console
$ func jobs/deploy.py ship_by_string   →  RAN ship-by-string
$ func jobs/decorated.py rotate_keys   →  RAN ops.rotate-keys
$ func scripts/deploy.py ship_by_ref   →  RAN-SCRIPT deploy.ship-by-ref / RAN-SCRIPT deploy.deploy
```

**D — the named file always takes the bare name and replaces the registered job (rejected).**

```console
$ DEPLOY_TOKEN=prod func scripts/deploy.py deploy   →  exit 0, the scratch script ran with the production token
```

**Collision prefix — keep file-qualified (selected) vs bare prefix (rejected).** A bare prefix would hand the project job's credentials to a different file's code (UC-4). Unchanged from rev 1.

## 10. Hypotheses and risks

- **H1** Every discovery path that registers a job fills `source_file` (absolute) and `python_name`, and `owner_class` for a class job. Verified for the directory scan, cold and warm (rev 1 §3). The matrix's plugin-`JobProvider` and child-mount cells are what verify the rest. A descriptor with no `source_file` never matches a site, so it behaves as today (it collides).
- **H2** "The name discovery derives for `fn` from its own file" is computable without scanning a project. Declared groups (`JOB_GROUP`, `@job(group=)`, a class job's group) live in the file. If discovery also derives a group from the directory under a jobs root, only a project can supply it, and step 1 already covers files the project discovers.
- **H3** (revised in rev 3) Rev 2 assumed every lazy entry has a real `source_file`. That is false: entry-point jobs carry `source_file="<entry_point>"` (`_discovery/providers.py:924-926`), and today they resolve only through the module-name lookup (`invoke.py:733-753`). A site-only rule would make `invoke(fn)` against such an entry raise `JobNotFoundError`. The two-pass rule in §5 keeps that lookup for entries with no filesystem source, and only for them. G9 guards it. What remains to verify: every lazy entry whose descriptor names a real file has a `source_file` that resolves to that file. The matrix's plugin `JobProvider` and child-mount cells check this.
- **R1** Values stored under an old name (`deploy.deploy`, `ship_by_string`) become unread. Pre-release; re-sync (binding, no alias).
- **R2** Outside a project, a multi-word or grouped job's env prefix changes (`provision_db` → `infra.provision-db`, so `PROVISION_DB_` → `INFRA_PROVISION_DB_`). That is the fix, but it is user-visible; the changelog entry says so.
- **R3** `<stem>` qualification can coincide across directories (§8).
- **R4** The subprocess half of G8 is heavy (cold+warm × doors × shapes). The test-tier rule forbids any single pytest command expected to exceed 600 s. The spec splits the matrix into tier-sized files or marks the heavy half for the full leg. It never drops a cell.

## 11. Next falsifiable experiment and gates

**Experiment.** Rebuild §3's project and run §3's table on the branch with the change. Expected: every ✗ row reads as in §1 and UC-1 to UC-5. The rows marked ✓ and "refusal by design" are unchanged. The class-job row is still refused. The direction is **falsified** if any of these happens:
- a warm run differs from its cold run;
- `func jobs/decorated.py rotate_keys` runs as anything but `ops.rotate-keys`;
- `func scripts/deploy.py ship_by_ref` runs the project's `deploy`.

**Gates the implementer is held to.** G1–G7 carry over from rev 1, with each one now running a multi-word job (`ship_by_string` / `push_release`) beside `deploy`.

| Gate | Pass |
| --- | --- |
| G1 | `func <job>` and `func jobs/<file>.py <job>` inside `p`, cold and warm: one name, one hint, for `deploy` and `ship-by-string` |
| G2 | from the parent and from `p/sub`: the same name as G1 |
| G3 | collision: `func scripts/deploy.py deploy` → `deploy.deploy` / `DEPLOY_DEPLOY_<FIELD>`, and the script's own code ran |
| G4 | PR #154's journey test with `--runxfail` on the fix passes |
| G5 | sabotage: restore `existing.function is not target_fn` → G1 and the in-project script-door rows of G8 go red |
| G6 | sabotage: compare function to function (model B) → G1's warm run and G8's warm in-project rows go red |
| G7 | `func jobs/deploy.py` listing output unchanged |
| **G8** | **the job-identity parity matrix, below** |
| **G9** | regression, entry-point `invoke(fn)`. A job is registered from an entry point and is still lazy: `function` is a `LazyJobFunction`, and `source_file == "<entry_point>"`. A caller imports the real function from that module and calls `rc.invoke(fn)`. Pass: it resolves to the entry-point job's name, **without materializing the entry first**. A second entry-point entry with the same module + qualname raises the existing `AmbiguousJobError`. Red under S7. Measured green at `6699d442` through `WiredInvoke._resolve_job_name` (`invoke.py:706`), driven directly with a registry holding one, then two, `LazyJobFunction` entries for `source_file="<entry_point>"`: one entry resolved to `ep-job` with `_real_fn` still `None`; two entries raised `AmbiguousJobError … Candidates: ['ep-job', 'ep-job-2']`. It must stay green. |

### G8 — the job-identity parity matrix (binding)

**Claim.** For any job, every door, under every condition, yields one identity: `identity(fn)` from §5. That is the canonical name of the job's definition site, or for a genuine collision the qualified name. Every observable agrees on it.

**Form (binding; follow the existing patterns, no new one):**
- Generate one project from a declaration table and drive the **real `func` in a subprocess**, cold then warm, through a probe plugin that dumps each observable. The model is `tests/surfaces/_parity_project.py` + `_parity_probe.py` behind `test_parameter_surface_parity.py`. Set `HOME` and all of `XDG_*` (AGENTS.md).
- Use axes with marked unreachable cells, after `tests/group_options/test_combination_matrix.py`. An unreachable cell carries its reason; no cell is faked or silently skipped.
- **One comparison over the whole matrix, not a test per door**, for the reason `tests/plugins/test_three_doors_agree.py` gives: per-door tests drift while each keeps passing.
- Run the in-process doors through `cli_run` (`tests/conftest.py:822`), as `tests/integration/test_surface_feature_matrix.py` does.
- The env observable reuses the rule in `tests/config/test_env_name_rule_parity.py`, and asserts the variable that **actually resolves**, not only the hint.

**Axis 1 — doors.**
- `func <job>`, with its Python spellings (snake, camel) and a global `[aliases]` alias;
- group navigation `func <group> <job>`;
- `func <file.py> <job>`, in snake and canonical spelling;
- `func <file.py>` with a PEP 723 `[tool.functualize] job` (`main.py:1737`), including the `maybe_delegate_to_uv` re-exec;
- the project's own `main.py` door (`cli_run`);
- `app.execute(RunRequest(job=…))`;
- `rc.invoke("name")`, including a bare last segment and a dotted name;
- `rc.invoke(fn)`, covering identity, `__wrapped__` and both passes of the lazy fallback (a real-file lazy entry, and a still-lazy entry-point entry);
- `invoke.parallel` and `func builtin parallel`;
- `Deps("name")` and `Deps(fn)`;
- a `@workflow` step;
- MCP: the per-job tool, `run_job` and `run_job_async`;
- HTTP `POST /jobs/<name>/execute`;
- Lambda `{"job": …}`;
- the TUI door (SmartBar / inline).

**Axis 2 — conditions.**
- Cache: cold, then warm.
- cwd: project root, a project subdirectory, the parent, an unrelated directory.
- File location: inside `jobs_directories`; inside the project but outside it (`scripts/`); no project; through a symlink; through `..`.
- Job shape: one word; multi-word snake; trailing underscore (`name_`, MCH-189); `JOB_GROUP` module; nested group; `@job(group=)`; class / subject-method job (`owner_class`); plugin `JobProvider` job (no `source_file`); child-project job (`children` mount).
- Collision: none; the same file under two module names; a different file with the same name; a byte-identical copy.

**Axis 3 — observables that must all agree.**
- registry key and `rc.name`;
- run record and `--emit-format json` job name;
- validation panel title;
- env hint and the variable that resolves;
- config section read;
- vault entry read, and the key `vault sync` writes;
- fingerprint, freshness and history keys;
- hook and event `job_name`;
- `builtin info` schema name, and completion.

Not every pairing exists (for example, MCP never takes a file path). Such a cell is marked unreachable with its reason, per the form above.

**Sabotage for G8 (each must turn the named rows red):**

| Sabotage | Red rows |
| --- | --- |
| S1 = G5, object identity | every in-project script-door row |
| S2 = G6, function-to-function | every warm in-project script-door row |
| S3 `run_name = function_name` (no canonicalization) | every multi-word, trailing-underscore and grouped script-door row, inside and outside a project |
| S4 remove `resolve_name` from the script door | the canonical-spelling and camel-spelling script-door rows |
| S5 let real-file lazy entries fall through to the `__module__` + `__qualname__` pass after a site miss | `test_real_file_lazy_entry_never_falls_to_module_pass` (both execution suites): passes intact; red when the site-miss guard is removed |
| S6 restore skip-if-taken peer registration | the cold `scripts/deploy.py ship_by_ref` and `scripts/copy_of_deploy.py ship_by_ref` rows |
| S7 make the fallback site-only (drop the module + qualname pass) | G9 |

### Per-cell scope — what MCH-332 fixes, and what is recorded instead

"Fixed here" means the row is green on the MCH-332 branch. "xfail" means a strict xfail whose reason names a filed issue. "Refusal" means the cell asserts the refusal text.

| Cell (measured at `6699d442` unless marked) | Today | Scope |
| --- | --- | --- |
| script door, one-word job, inside the project (`deploy`) | `deploy.deploy` | **fixed here** (gap 0, rev 1) |
| script door, multi-word, inside the project or `p/sub` | `deploy.ship_by_string` | **fixed here** (gap 1) |
| script door, multi-word, parent / unrelated dir / no project | `ship_by_string` | **fixed here** (gap 1) |
| script door, trailing underscore (`name_`) | `deploy.name_` | **fixed here** (gap 1) |
| script door, `@job(group=)` / `JOB_GROUP`, inside or outside the project | `decorated.rotate_keys`, `provision_db` | **fixed here** (gap 1: canonical includes the declared group; new evidence, see the reply) |
| script door, canonical / camel spelling | `Function … not found` | **fixed here** (gap 2) |
| script door through a symlink or `..` | `deploy.ship_by_string` | **fixed here** (gap 1, by `site` on the resolved path) |
| direct-door identity = invoked identity in one process (`deploy` vs `invoke("deploy")` / `invoke(deploy)`) | `deploy.deploy` vs `deploy` | **fixed here** (gap 3) |
| collision: different file / byte-identical copy | `deploy.deploy` ✓, `copy_of_deploy.ship_by_string` (raw) | **fixed here**: kept qualified, now canonical (`copy-of-deploy.ship-by-string`) |
| collision file's own `invoke(fn)` — wrong code on warm, `JobNotFoundError` on cold | ✗ | **fixed here** (D1 accepted) |
| `invoke(fn)` against a still-lazy entry-point job | ✓ (module-name lookup, `invoke.py:733-753`) | **regression row** (G9); must stay green |
| PEP 723 entry point, no re-exec | `ship_it` | **fixed here** (gap 1) |
| PEP 723 entry point, `maybe_delegate_to_uv` re-exec | not measured | **fixed here** if it is the same script-door code path in the child process; otherwise xfail on a new issue. Wave 0 decides (below) |
| project door: `func <job>`, spellings, alias, group navigation | ✓ | regression row (already green) |
| `rc.invoke("name")`, bare segment, dotted | ✓ | regression row |
| script door, class / subject-method job | `Function 'start_up' not found` | **xfail** → MCH-343 (filed with this revision) |
| CLI dotted `func infra.provision-db`; CLI bare segment `func provision-db` | refused | **refusal** (by design, §8) |
| `app.execute`, `cli_run` main.py door, `invoke.parallel`, `builtin parallel`, `Deps`, `@workflow` step, MCP ×3, HTTP, Lambda, TUI | not measured | project-registry doors: predicted green, since they read the registered name. Wave 0 measures them |
| plugin `JobProvider` job; child-mount job | not measured | Wave 0 measures them; Q5 (no `source_file` → no site match) holds |
| observables beyond `rc.name`, panel and env (vault-sync key, fingerprint/history, events, `builtin info`, completion) | not measured | Wave 0 measures them |

**Wave 0 rule (binding for the plan).** The first wave builds G8 and runs it against the unfixed base before any fix lands. It records every red cell. A red cell this table assigns to "fixed here" is expected. A red cell outside gaps 0–3 and D1 gets a filed issue and a strict xfail naming it, inside Wave 0. Its issue key is added to this table in the spec. No cell may be left without a status, and the fix is not widened silently. The 0.5.0 bar: the matrix exists, and every cell is green, a refusal, an unreachable-with-reason, or a strict xfail on a filed issue.

## 12. Open questions

**D1 (closed, accepted 2026-12-03)** — `invoke(fn)` and the script door's peers adopt the same rule in MCH-332. The warm-cache case runs a different file's job, so this is a correctness fix, not a naming one. The member's condition on accepting it is the two-pass fallback in §5: site first, and the module-name lookup kept only for lazy entries with no filesystem source.

```console
$ func scripts/deploy.py ship_by_ref     # cold and warm, after
RAN-SCRIPT deploy.ship-by-ref
RAN-SCRIPT deploy.deploy
```

**Q4 (closed, binding)** — no alias or migration for old names.

**Q5 (closed, binding)** — a descriptor with no `source_file` never matches a site, so it keeps today's collision behaviour.

## 13. Outcome

Rev 1 `6cba57a5` sent back 2026-12-02. Rev 2 `5b648b38` sent back 2026-12-03 (D1 accepted, with the entry-point condition). Rev 3 awaiting review.
