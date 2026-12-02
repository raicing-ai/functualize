| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | Awaiting review |
| Carried by | MCH-332 |
| Depends on | None |
| Related | MCH-330 / PR #154 (Bitwarden Tier 1, blocking finding 1); MCH-333 (separate, see §8); `CHANGELOG.md:17` (the claim this restores); SD/3080295 v3 |

## 1. The shape at a glance (shape)

One job file, two ways to run it, one identity. Inside a project whose `pyproject.toml` declares `jobs_directories = ["jobs"]`:

```console
$ cd p
$ func deploy
╭─ ✗ Validation failed for deploy (1 error) ─────────────╮
│ token  Field required  {}                              │
│ … You can also set DEPLOY_<FIELD> in the environment.  │
╰────────────────────────────────────────────────────────╯
exit 2
$ func jobs/deploy.py deploy
╭─ ✗ Validation failed for deploy (1 error) ─────────────╮
│ token  Field required  {}                              │
│ … You can also set DEPLOY_<FIELD> in the environment.  │
╰────────────────────────────────────────────────────────╯
exit 2
$ DEPLOY_TOKEN=s3cret func jobs/deploy.py deploy     # the project-mode variable now reaches it
exit 0
```

`jobs/deploy.py`'s `deploy` is the job the project already knows as `deploy`, so the script door runs it under that name: the same environment prefix, the same `[deploy]` config section, the same vault entry. Only a *different* file that defines a job of the same name gets a file-qualified identity.

## 2. Problem

Today (`6699d442`), the same file gets a different identity depending on the door and on the working directory:

```console
$ cd p
$ func deploy
╭─ ✗ Validation failed for deploy (1 error) ───────────────╮
│ … You can also set DEPLOY_<FIELD> in the environment.    │
$ func jobs/deploy.py deploy
╭─ ✗ Validation failed for deploy.deploy (1 error) ────────╮
│ … You can also set DEPLOY_DEPLOY_<FIELD> in the environment. │
$ cd .. && func p/jobs/deploy.py deploy
╭─ ✗ Validation failed for deploy (1 error) ───────────────╮
│ … You can also set DEPLOY_<FIELD> in the environment.    │
```

It hurts because identity is what every per-job lookup keys on. The vault keys a synced secret by job name, so after `func builtin vault sync` in the project, `func jobs/deploy.py deploy` looks under `deploy.deploy`, finds nothing, and falls through to the missing-value path. A user who exported `DEPLOY_TOKEN` for project mode is told to set `DEPLOY_DEPLOY_TOKEN` instead. The release's own changelog (`CHANGELOG.md:17`) says injection "now works the same through `func file.py job`, through `func job` from a project" — that claim is false for any job file inside a declared jobs directory.

## 3. Current reality

Measured on a scratch copy of `src/` at `6699d442` with the project above (`jobs/deploy.py` defines `deploy(config: DeployConfig)` where `DeployConfig.token: Secret[str]`). The transcripts in §2 are that run's output, trimmed.

The rename is `src/functualize/_cli/main.py:1883-1886`:

```python
existing = app.get_job(function_name)
run_name = function_name
if existing is not None and existing.function is not target_fn:
    run_name = f"{file_path.stem}.{function_name}"
```

Single-file mode still discovers the surrounding project (it drops only the implicit working directory, `main.py:1805-1834`), so a declared `jobs/` directory is scanned and `deploy` is registered before the target is imported. The target is then imported a second time by `import_job` (`src/functualize/app/utils.py:579`, module name = file stem). The guard compares the two by object identity, and that comparison can never be true here — **for two different reasons, depending on the discovery cache**, measured by printing the registered descriptor inside the guard:

| Discovery cache | `existing.function` | `existing.source_file` | `existing.python_name` | guard |
| --- | --- | --- | --- | --- |
| cold (first run) | a real function, a different object from `target_fn` | `…/p/jobs/deploy.py` | `'deploy'` | fires |
| warm (every later run) | `None` — the descriptor is lazy | `…/p/jobs/deploy.py` | `'deploy'` | fires |

So the premise "the freshly imported function is a different object" is true only on a cold cache; on a warm cache there is no function object to compare at all. Any rule must be stated on what the descriptor carries in both states: `source_file` (absolute, resolved) and `python_name` / `owner_class`.

From the parent directory, `func p/jobs/deploy.py deploy` gets the bare name only because no project is discovered from that working directory, so there is nothing to collide with.

The rename's own comment (`main.py:1879-1882`) claims "a job with no collision keeps its config prefix too". It does not: the environment hint is derived from the registry key (`src/functualize/app/adapters/cli.py:297`), so `deploy.deploy` reads `DEPLOY_DEPLOY_*`.

The real collision the guard was written for still exists and must keep working. With `jobs/deploy.py` and an unrelated `scripts/deploy.py` that both define `deploy`:

```console
$ func scripts/deploy.py deploy
╭─ ✗ Validation failed for deploy.deploy (1 error) ──────────╮
│ … You can also set DEPLOY_DEPLOY_<FIELD> in the environment. │
```

| Surface | Before | After |
| --- | --- | --- |
| Registry key, `func jobs/deploy.py deploy` inside the project | `deploy.deploy` | `deploy` |
| Env prefix / hint, same run | `DEPLOY_DEPLOY_<FIELD>` | `DEPLOY_<FIELD>` |
| Vault entry read, same run | `deploy.deploy` (empty) | `deploy` (the synced value) |
| `func scripts/deploy.py deploy` (a different file) | `deploy.deploy`, `DEPLOY_DEPLOY_<FIELD>` | unchanged |
| `func p/jobs/deploy.py deploy` from the parent | `deploy` | unchanged |
| `func jobs/deploy.py` (listing) | lists `deploy  — Deploy.` | unchanged |

## 4. Use cases (shape)

### UC-1 — A developer runs a project job through the script door

**Actor and goal:** a developer in project `p` wants to run one job file directly, for example from an editor's "run this file" action.

```console
$ cd p
$ export DEPLOY_TOKEN=s3cret
$ func deploy
exit 0
$ func jobs/deploy.py deploy
exit 0
```

**Outcome:** both runs resolve `token` from `DEPLOY_TOKEN`; both run records name the job `deploy`.

### UC-2 — A secret synced in project mode is read by the script door

**Actor and goal:** an operator syncs the job's secrets once and expects every door to see them.

```console
$ cd p
$ func builtin vault sync
$ func jobs/deploy.py deploy            # no DEPLOY_TOKEN in the environment, no terminal
exit 0                                  # token came from the vault entry `deploy`
```

**Outcome:** the vault entry `deploy` is read; no provider is contacted at run time. This is `plugins/credentials/functualize-secrets-bitwarden/tests/test_journey_pairs.py::test_single_file_mode_reads_the_synced_value` on PR #154, a strict xfail today; after this change it passes and PR #154 removes the marker.

### UC-3 — Two different files define the same job name (refusal of sharing)

**Actor and goal:** a developer keeps a throwaway `scripts/deploy.py` beside the real `jobs/deploy.py` and runs the script.

```console
$ cd q
$ export DEPLOY_TOKEN=production-token
$ func scripts/deploy.py deploy
╭─ ✗ Validation failed for deploy.deploy (1 error) ──────────╮
│ … You can also set DEPLOY_DEPLOY_<FIELD> in the environment. │
╰────────────────────────────────────────────────────────────╯
exit 2
```

**Outcome:** the script's `deploy` is *not* the project's `deploy`, so it does not receive the project job's `DEPLOY_TOKEN`, its `[deploy]` config, or its vault entry. It runs its own code (not the project's) under `deploy.deploy`.

### UC-4 — CI runs the plugin journey (non-human actor)

```console
$ uv run pytest plugins/credentials/functualize-secrets-bitwarden/tests/test_journey_pairs.py -k single_file_mode -q
1 passed
```

Before this change the same command reports `1 xfailed`; with `--runxfail` it fails with `Missing required value 'token' … DEPLOY_DEPLOY_TOKEN`.

## 5. The shape, surface by surface (shape)

| Surface | Example |
| --- | --- |
| Authoring / library API | Not touched. `FunctualizeApp`, `register_dynamic_job`, job decorators and `JobDescriptor` keep their signatures. |
| Command line | Not touched in spelling: `func <file.py> <job> [args]` and `func <file.py>` are typed exactly as today. Only the identity behind the command changes, per §1 and UC-1. |
| Configuration | The script-door run of a project job reads the project job's section and prefix: `[deploy]` in `config.<slot>.toml`, `DEPLOY_<FIELD>` in the environment. A colliding file (UC-3) reads `DEPLOY_DEPLOY_<FIELD>` and its file-qualified section, as today. |
| Wire / file formats | Vault entries are keyed by job name exactly as today; no format change, no new key. |
| UI | Not touched. |
| Errors and refusals | The validation panel title and env hint follow the identity: `Validation failed for deploy` / `DEPLOY_<FIELD>` for the same job through either door; `Validation failed for deploy.deploy` / `DEPLOY_DEPLOY_<FIELD>` only for a different file. No new message. |
| Generated / observable artifacts | Run records, `--emit-format json` output and fingerprints name the job `deploy` for UC-1/UC-2. |

**The identity rule (binding).** The single-file target is *the same job* as an already-registered job of the same name when both are defined at the same site:

```text
same job  ⇔  resolve(registered.source_file) == resolve(target's defining file)
             and registered.python_name == target.__name__
             and registered.owner_class == the target's owning class (None for a plain function)
```

- It is read from the descriptor's own fields, so it holds whether the descriptor is lazy (`function is None`, warm cache) or materialized (cold cache). The rule never dereferences `existing.function`.
- "Defining file" is the file the target's code object was compiled from (`target_fn.__code__.co_filename`, after unwrapping decorators), resolved with `Path.resolve()` so a relative path, `..`, or a symlink to the same file compare equal.
- **A file imported under two module names is one job.** Module name is deliberately not part of the rule: discovery and `import_job` may name the module differently (`_functualize_sync_.deploy_<id>`, `deploy`), and that must not split identity.
- Two different files are two jobs even when their contents are byte-identical (a copy, a hardlink compares by resolved path, which differs). They collide, and UC-3 applies.

**What the file-qualified name is still for (binding).** Only for a genuine collision as defined by the rule: a registered job of the same name whose definition site differs from the target's. Nothing wider: no other path produces `<stem>.<job>`.

## 6. Diagrams (shape)

Structure — who decides identity, and what reads it:

```text
  _cli/main.py  _handle_single_file
      │  import_job(file)  ──► target_fn  (module "deploy")
      │  auto_discover(cwd) ─► FunctualizeApp ─► registry: deploy → JobDescriptor
      │                                              (source_file, python_name, owner_class,
      │                                               function = fn | None)
      ▼
  identity decision  ── same site? ──► run_name = "deploy"
                     └─ different ──► run_name = "<stem>.deploy"
      │
      ▼ run_name is the one key every lookup reads
  engine registry · config section · env prefix (DEPLOY_ / DEPLOY_DEPLOY_) · vault entry · run record
```

Behaviour — UC-2, after:

```text
 user        func (single-file)         discovery/registry        vault
  │ jobs/deploy.py deploy │                     │                    │
  │──────────────────────►│ auto_discover(p) ──►│ deploy (lazy)      │
  │                       │ import_job ─► target_fn                  │
  │                       │ same site? (source_file, python_name) yes│
  │                       │ run_name = deploy                        │
  │                       │ resolve token ────────────────────────►  │ entry "deploy"
  │◄──── exit 0 ──────────│◄────────────────────────────── value ────│
```

State: not applicable — identity is decided once per invocation and holds no state.

## 7. Binding, provisional and illustrative (shape)

| Item | Mark |
| --- | --- |
| Same-site rule: resolved defining file + `python_name` + `owner_class`; module name excluded | Binding |
| Rule reads descriptor fields only; correct for lazy (`function is None`) and materialized descriptors | Binding |
| Same job through either door → bare job name as registry key, env prefix, config section, vault key | Binding |
| Different file, same job name → `<file stem>.<job>` registry key | Binding (unchanged) |
| Collision case keeps the file-qualified env prefix `DEPLOY_DEPLOY_` and section | Binding (unchanged; §9 Q3) |
| Command spelling `func <file.py> <job>`; listing `func <file.py>` output | Binding (unchanged) |
| Outside a project, the bare name | Binding (unchanged) |
| No alias or migration for vault entries under `<stem>.<job>` | Binding (§12 Q4) |
| Where the comparison lives (a helper in `_cli/main.py` vs on the descriptor) | Provisional — the spec decides |
| `p`, `q`, `jobs/deploy.py`, `scripts/deploy.py`, `deploy`, `token`, `s3cret`, `production-token` | Illustrative |

## 8. Boundaries and non-goals

- **MCH-333 is out of this shape.** A missing secret in a non-TTY run calling `getpass` before refusing is a different code path (the missing-value prompt), it reproduces with no second door involved, and it does not gate UC-2: once identity is aligned the synced value is found and no prompt is reached. It ships in the same pass as its own issue and spec; including it here would put a second acceptance surface on the re-review of PR #154.
- No plugin code changes. PR #154 changes only by deleting its `strict xfail` marker.
- `FunctualizeApp`, discovery, the cache format, `register_dynamic_job` and the vault are not changed.
- Running a project job from **outside** the project (`func p/jobs/deploy.py deploy` from the parent) keeps the bare name; whether it should also find the project's vault and config is not this shape's question (no project is discovered from that directory today).
- The peer-registration loop (`main.py:1654-1694`) is not changed: it already skips an occupied name, and its comment records why.
- `<stem>.<job>` is not unique across directories (`jobs/deploy.py` and `scripts/deploy.py` both yield `deploy.deploy` for a *third* file's collision). Only one single-file target runs per invocation, so no registry clash follows; a scheme that encodes the directory is out of scope (§10 R3).

| Surface | Owner | Rule |
| --- | --- | --- |
| Identity decision for the single-file target | core CLI (`_cli`) | decided from descriptor fields; never from object identity |
| Vault keying | core vault | keyed by whatever name the run carries; unchanged |
| Bitwarden journey test | plugin (PR #154) | only the xfail marker moves |

## 9. Candidate models

**A — object identity (today, rejected).** `existing.function is not target_fn`. Main use case:

```console
$ func jobs/deploy.py deploy   →  Validation failed for deploy.deploy … DEPLOY_DEPLOY_<FIELD>
```

Rejected: never true for a project file (cold: different object; warm: `None`).

**B — compare `__code__.co_filename` + `__qualname__` of the two functions.** The trigger comment's reading.

```console
# cold cache:  func jobs/deploy.py deploy → deploy ✓
# warm cache:  existing.function is None → AttributeError, or (if guarded) falls back to deploy.deploy ✗
```

Rejected as stated: correct in intent, but the registered side has no function on a warm cache, so a function-to-function comparison fails on every run after the first. Kept as the *target* side of model C.

**C — descriptor definition site vs target definition site (selected).** Registered side from `source_file` / `python_name` / `owner_class`; target side from its code object's file and name.

```console
$ func jobs/deploy.py deploy        → deploy  / DEPLOY_<FIELD>   (cold and warm)
$ func scripts/deploy.py deploy     → deploy.deploy / DEPLOY_DEPLOY_<FIELD>
```

**D — no rename; the file the user named always takes the bare name and replaces the registered job.** 

```console
$ func scripts/deploy.py deploy     → deploy / DEPLOY_<FIELD>  — reads the project job's production token
```

Rejected: hands one job's secrets and config to a different file's code (UC-3).

**Q3 — the collision case's prefix and section: keep file-qualified (selected) vs bare prefix with only the registry key moved.**

```console
# keep (selected)                      # bare prefix, key moved
$ DEPLOY_TOKEN=prod func scripts/deploy.py deploy
Validation failed for deploy.deploy    exit 0   ← scratch script ran with the production token
```

Selected: keep. The prefix, section and vault entry are how a job's secrets reach it; if the colliding file shared the bare prefix it would read the project job's credentials, which is the confusion the rename exists to prevent. The message stays as today, so nothing user-visible changes for this case.

## 10. Hypotheses and risks

- **H1** Every discovery path that can register a job before the target fills `source_file` (absolute) and `python_name`. Verified for the directory scan on cold and warm cache (§3). Unverified: class jobs (`owner_class` set) and jobs registered by a plugin job provider; the spec must check both and, for a descriptor with no `source_file`, treat it as a different site (today's behaviour).
- **H2** `__code__.co_filename` of the imported target is the path `import_job` was given; for a decorated job, unwrapping reaches the user's function. A decorator that returns a function compiled elsewhere would read as a collision — the safe direction.
- **R1** Vault entries already synced under `deploy.deploy` become unread. Pre-release, no compatibility obligation (§12 Q4).
- **R2** `main.py:1879-1882` comment is false today; the implementer corrects it with the code.
- **R3** `<stem>.<job>` can coincide for different files with the same stem; out of scope (§8).

## 11. Next falsifiable experiment

On a branch with the change, in the repository root:

```bash
tmp=$(mktemp -d) && mkdir -p "$tmp/p/jobs" "$tmp/p/scripts"
printf '[project]\nname="p"\nversion="0"\n[tool.functualize]\njobs_directories=["jobs"]\n' > "$tmp/p/pyproject.toml"
cat > "$tmp/p/jobs/deploy.py" <<'EOF'
from pydantic import BaseModel, Field
from functualize.types import Secret
class DeployConfig(BaseModel):
    token: Secret[str] = Field(description="x")
def deploy(config: DeployConfig) -> str:
    return "project"
EOF
sed 's/"project"/"script"/' "$tmp/p/jobs/deploy.py" > "$tmp/p/scripts/deploy.py"
cd "$tmp/p"
for i in cold warm; do uv run --project "$OLDPWD" func jobs/deploy.py deploy </dev/null 2>&1 | grep -o 'Validation failed for [a-z.]*\|[A-Z_]*_<FIELD>'; done
uv run --project "$OLDPWD" func scripts/deploy.py deploy </dev/null 2>&1 | grep -o 'Validation failed for [a-z.]*\|[A-Z_]*_<FIELD>'
```

Expected: `deploy` / `DEPLOY_<FIELD>` twice (cold, then warm), then `deploy.deploy` / `DEPLOY_DEPLOY_<FIELD>`. Falsified if the warm run prints `deploy.deploy`, or the `scripts/` run prints `deploy`.

Executable gates the implementer is held to:

| Gate | Command | Pass |
| --- | --- | --- |
| G1 identity, both doors, inside the project, cold and warm cache | a core test under `tests/` running `func deploy` and `func jobs/deploy.py deploy` twice | panel title `deploy`, hint `DEPLOY_<FIELD>`, every run |
| G2 identity from the parent directory | `func p/jobs/deploy.py deploy` from the parent | `deploy` / `DEPLOY_<FIELD>` |
| G3 genuine collision keeps the file-qualified name | `func scripts/deploy.py deploy` beside `jobs/deploy.py` | `deploy.deploy` / `DEPLOY_DEPLOY_<FIELD>`, and the script's own code ran |
| G4 vault journey | `uv run pytest plugins/credentials/functualize-secrets-bitwarden/tests/test_journey_pairs.py -k single_file_mode --runxfail -q` on PR #154 rebased onto the fix | passes |
| G5 sabotage | restore `existing.function is not target_fn` (keeping the rest) | G1 and G4 go red; G3 stays green |
| G6 sabotage, warm path | replace the descriptor-field read with a function-to-function comparison (model B) | G1's warm run goes red |
| G7 listing unchanged | `func jobs/deploy.py` | `Available functions in deploy.py:` then `  deploy  — <docstring>`, exit 0 |

## 12. Open questions

**Q4 — alias or migration for values synced under `<stem>.<job>`?**

```text
none (recommended)                      alias
func jobs/deploy.py deploy              func jobs/deploy.py deploy
 → reads "deploy" only                   → reads "deploy", falls back to "deploy.deploy"
```

Recommendation: none. 0.5.0 is unreleased, the old key was the defect, and a fallback would keep a second identity alive in the read path. A user with a value under `deploy.deploy` re-runs `func builtin vault sync`. Bound as binding in §7 so it is not re-opened.

**Q5 — should a descriptor without `source_file` (a provider-registered job) ever match?** Recommendation: no; it reads as a different site and keeps today's rename. Proceeds regardless: the directory-scan case, which is the whole of the reported defect.

## 13. Outcome

Awaiting review.
