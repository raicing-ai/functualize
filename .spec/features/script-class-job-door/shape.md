# Shape Intent: script door for registered class jobs

| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed; reporter approval required at this file's committed SHA |
| Owner | Functualize maintainer |
| Product | Functualize |
| Last reviewed | 2026-12-06 (draft for review) |
| Carried by | MCH-343; integrates into MCH-332's feature branch before its master merge |
| Depends on | MCH-332 shape at `f2155c0010861ac7cfb9c80721e8bb9584f60b26` (approved on parent); base `c75009a5e644d44666f257e6e0cffce2ad7124bd` |
| Related | SD Shape Intent template page 3080295 version 4; MCH-343 Option A member decision of 2026-12-06 |

**Review orientation.** Decided: Option A, registered group/job selection from a file and `pg.start-up` identity. Change: add a file-scoped class-job route and make C-01 pass. Kept: module-function script calls and MCH-332 identity rules. Open: Q1–Q2 below. Last accepted revision for this child: none. This draft changes no production behavior and grants no Specify, Plan, Execute, or merge approval.

## 1. The shape at a glance

```python
# jobs/db.py
from pydantic import BaseModel
from functualize.job import job

@job(group="pg")
class LocalDb(BaseModel):
    host: str = "localhost"

    def start_up(self) -> str:
        return "started"
```

```console
$ func pg start-up
RAN pg.start-up
$ func jobs/db.py pg start-up
RAN pg.start-up
```

The file path limits discovery; `pg start-up` selects its registered job. Both commands use the same job identity, config, environment and vault entry. `RAN` represents the run-name line, with the exact renderer inherited from the existing CLI.

## 2. Problem

Current transcript from the child issue's measured case (cold and warm discovery cache):

```console
$ func pg start-up
RAN pg.start-up
$ func jobs/db.py start_up
Error: Function 'start_up' not found in module '…/p/jobs/db.py'
```

An author who names the file cannot reach the registered class method. They must switch to the project door, even when the file is known. The proposed three-part spelling above makes the registered selection explicit.

## 3. Current reality

At base `c75009a5e644d44666f257e6e0cffce2ad7124bd`, `src/functualize/app/utils.py:556` exposes `import_job(path, function_name)`. Its named-function branch at line 591 resolves only the file's own module functions, then calls `getattr(module, python_name)`. The unnamed branch lists module functions. `src/functualize/_cli/main.py:1756` calls that function for the script door. `tests/surfaces/test_job_identity_parity.py:585` defines C-01 as a strict xfail; C-02 proves the project door reaches `pg.start-up`. The fixture is `tests/surfaces/_job_identity_project.py:387`. This is evidence of today's behavior, not a claim that the proposed command already runs.

| Before | After proposed |
| --- | --- |
| `func jobs/db.py start_up` → function not found | `func jobs/db.py pg start-up` → registered class job `pg.start-up` |
| `func jobs/functions.py deploy` → existing module function | Same command and behavior |
| C-01 strict xfail | C-01 passes cold and warm |

## 4. Use cases

### UC-1 — author runs a class method from a known file

Given §1's declaration and an existing project config `[pg.start-up]`, the author runs `func jobs/db.py pg start-up`. File discovery finds the registered descriptor for that source file. The job runs through the normal engine as `pg.start-up`; the exit code is 0, and a run record uses that same name. The project door `func pg start-up` remains equivalent.

### UC-2 — author keeps a module-function script

```python
# jobs/functions.py
def deploy() -> str:
    return "deployed"
```

```console
$ func jobs/functions.py deploy
RAN deploy
```

The two-part script command continues to select the file's module function. Its existing MCH-332 identity and collision rules still apply. Exit code 0.

### UC-3 — author refuses a missing or ambiguous registered selection

```console
$ func jobs/db.py other start-up
Error: Registered job 'other.start-up' not found in 'jobs/db.py'
$ func jobs/db.py pg start-up   # if that file has two claimants for pg.start-up
Error: Ambiguous registered job 'pg.start-up' in 'jobs/db.py'
```

Both are nonzero and execute no job. The exact wording is provisional in §7; a diagnostic must identify the file and requested registered name. Existing strict collision policy must determine whether the ambiguous descriptor is registered at all.

### UC-4 — CI promotes the parity cell

CI runs the existing G8 parity matrix with isolated `HOME` and XDG roots, first cold, then warm. C-01 changes from strict xfail to passing and asserts the same name, config section, resolving env variable, vault read/write key, run record and completion identity as C-02. A warm-only failure falsifies the shape.

## 5. The shape, surface by surface

**Authoring and library API.** The `@job(group="pg")` class and method declaration in §1 is unchanged. No new decorator or public Python API is requested.

**Command line.** The new form is `func <file.py> <registered group> <registered job>`, exemplified in §1. The path is a discovery scope, not a prefix in the job's identity. The legacy `func <file.py> <module function>` form in UC-2 remains. A bare method name in the two-part form does not silently select a class method; use the explicit registered form. Existing `func <file.py>` listing and PEP 723 behavior remain, subject to Q2's presentation choice.

**Configuration and environment.** For §1, project and script doors resolve the same `[pg.start-up]` section, active environment and `PG_START_UP_<FIELD>` style environment key computed by the existing naming rule. For example, `PG_START_UP_HOST=db.internal func jobs/db.py pg start-up` supplies `host=db.internal`, exactly as it does for `func pg start-up`. The spelling of the generated env key is an illustrative example to check against the actual resolver before Specify; parity, including the value that resolves, is binding.

**Vault and observable artifacts.** A secret synced under registered identity `pg.start-up` is read by either door from the same vault key; `vault sync` writes that key. The run record, JSON emit name, history/freshness/fingerprint keys, hook/event job name, `builtin info` schema name and completion entry agree with the project door. The file path does not create `db.pg.start-up` or a second key.

**Help and completion.** Invoking `func jobs/db.py --help` (or the file listing form where the CLI uses it) must make the registered `pg start-up` route discoverable without hiding existing module functions. Shell completion must offer `pg` then `start-up` after `jobs/db.py`; it must use the existing schema for job inputs. Presentation details are Q2.

**Wire / HTTP / UI.** Not touched. Existing HTTP, MCP, Lambda and TUI project-registry doors keep their `pg.start-up` identity; this work adds no file argument to them.

**Errors.** UC-3 shows missing and ambiguous registered selections. `func jobs/db.py start_up` retains the current function-not-found refusal unless a module function with that name exists. No silent fallback from a three-part registered request to a module function.

## 6. Diagrams

```text
Structure (proposed)
func CLI (_cli) → public app utility / file-scoped discovery → registered JobDescriptor
                                                       ↓
                                            normal app/engine execution
                                                       ↓
                                   config + env + vault + run observables
Project CLI ────────────────→ same descriptor identity and engine
```

```text
Behavior, UC-1
author → func jobs/db.py pg start-up
       → resolve jobs/db.py and discover its registered jobs
       → select exact registered pg.start-up or refuse
       → execute pg.start-up through normal engine
       → emit pg.start-up; read matching config/env/vault
```

```text
Lifecycle: cold discovery → optional warm cache → file-scope validation
          → registered selection → normal execution → run record
          A stale or colliding cache entry must not make warm differ from cold.
```

## 7. Binding, provisional and illustrative

| Item | Mark |
| --- | --- |
| `func <file.py> <registered group> <registered job>`; file-scoped selection; `pg.start-up` identity equal to project mode | Binding (member Option A) |
| Legacy two-part module-function commands, including MCH-332 identity/collision behavior | Binding |
| No bare class-method fallback; no three-part fallback to a module function; missing/ambiguous request executes nothing | Binding, subject to Q1 for how conflicts are surfaced |
| Config section, active environment, resolving env value, vault read/sync key and other §5 observables equal project mode | Binding |
| Cold/warm C-01 passes; help and completion expose the registered route | Binding |
| Exact error text, exact listing format, internal helper names and file split | Provisional for Specify, constrained by UC-3 and Q2 |
| `jobs/db.py`, `LocalDb`, `pg`, `start_up`, `start-up`, `host`, `db.internal`, `functions.py`, `deploy`, `other` and output value `started` | Illustrative fixture data; registered spelling/identity rule is binding |
| `RAN` line and `PG_START_UP_HOST` spelling | Illustrative renderer/key examples; existing renderer and resolver decide exact bytes |

## 8. Boundaries and non-goals

| Surface | Owner and rule |
| --- | --- |
| File path parsing and help/completion | CLI delivery; use public app capabilities |
| File-scoped descriptor selection | App/discovery; preserve strict collision and source-file rules |
| Execution and identity observables | Existing engine/config/vault path; no parallel executor |
| C-01 parity evidence | Existing G8 matrix; promote the child-owned cell and retain other cells |

No change to class declaration syntax, project-door navigation, HTTP/MCP/Lambda/TUI syntax, vault format, cache format, unrelated G8 cells, or MCH-332's completed evidence. This child integrates into `sdd/single-file-job-identity` before the parent merges to master. Independent review, QA, combined-head gates and exact-head approval remain separate later gates.

## 9. Candidate models

**A — registered selection (selected by member).** `func jobs/db.py pg start-up` → `pg.start-up`, the same identity as the project door. Explicit group and job avoid guessing which class method is meant.

**B — bare method lookup (rejected).** `func jobs/db.py start_up` → a class method by Python attribute. It collides with module-function spelling and does not state the registered group.

**C — refuse class jobs in script mode (rejected).** `func jobs/db.py pg start-up` → a message to use `func pg start-up`. It preserves the missing door and fails the member's integration requirement.

## 10. Hypotheses and risks

The file-scoped descriptor set must preserve the same registration decisions as project discovery for this file, including class group/name normalization and collisions. A cached descriptor must still carry enough source and owner information to select and materialize the class method; `src/functualize/_discovery/lazy_wrapper.py:156` already resolves an `owner_class` method in the project path. Risk: a newly assembled callable bypasses class config or causes a different vault identity. Risk: listing and completion expose only module functions while execution accepts a hidden route. UC-4 and Q2 guard these.

## 11. Next falsifiable experiment

On the implementation branch after separate approval, run the focused G8 command that selects C-01 and C-02, with the existing isolated-home fixture, cold and warm; inspect the matrix observables and full nonzero failures. Expected: C-01 and C-02 both pass with `pg.start-up`, equal config/env/vault identifiers, while UC-2 remains green. A C-01 xfail, warm-only failure, `db.pg.start-up` identity, or a mismatch in the resolved secret falsifies the proposed shape. Run `uv run pytest tests/surfaces/test_job_identity_parity.py -q --no-header` as the executable starting point; use its existing bounded slices if the full file approaches the repository's 600-second cap.

## 12. Open questions

**Q1 — simultaneous legacy function and registered claim.** Alternative A (recommended): `func file.py start_up` keeps the module function, while `func file.py pg start-up` selects the registered method; each exact form is unambiguous. Alternative B: reject both until the file changes. B would break legacy compatibility. The member owns the disposition; the shape review and unrelated parity work proceed while this is answered.

**Q2 — discoverability presentation.** Alternative A (recommended): the file listing/help shows both `deploy` and `pg start-up`, and completion follows the two-segment route. Alternative B: expose the route only in help prose while completion stays module-function-only. B makes a supported command hard to discover. The member owns the disposition; registration and identity decisions proceed regardless.

## 13. Outcome

Option A is selected in the MCH-343 member comment of 2026-12-06. This file is a proposed review revision based on `c75009a5e644d44666f257e6e0cffce2ad7124bd`. No child shape approval is recorded here. Approval requires the issue's `Shape intent` permalink to this committed revision, `Shape state = approved`, and the issue reporter's matching `Shape approved at <40-hex SHA>.` comment. A revision gets a new SHA and a new review.

## Shape completeness checklist (reviewer to confirm)

| Check | Draft evidence |
| --- | --- |
| §1 stands alone | Class declaration and both command outcomes |
| Every use case walked | UC-1–UC-4 |
| Every touched surface has an example | §5; exact diagnostics provisional in UC-3 |
| Structure and behavior diagrams | §6 |
| Names and messages classified | §7 |
| Constraints have examples | §§1, 4, 5 |
| Current and proposed separated | §§2–3 |
| Candidates show main use case | §9 |
| Experiment runnable | §11 |
