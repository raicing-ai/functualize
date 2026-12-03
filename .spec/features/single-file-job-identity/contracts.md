## Contracts — `single-file-job-identity`

External interfaces only. Each one is a surface a user, another package, or a test drives. Internal types, and where `identity` / `site` live, are Plan's to decide (shape §7, provisional). No public Python signature changes.

### C1 — Command line: the script door

```text
func <file.py> <job> [job args...]
func <file.py>                     # with PEP 723 [tool.functualize] job = "<job>": runs it
func <file.py>                     # without one: lists the file's jobs
```

| Input | Contract |
| --- | --- |
| `<job>` | Any spelling `resolve_name` (`functualize._types.naming.resolve_name`, `naming.py:131`) resolves against the file's own jobs: the Python name, the canonical name, camel case. The same rule applies to the PEP 723 `job` value. |
| The job that runs | The function the user named in that file, never another file's (B5, B6). |
| The name it runs under | `identity(fn)` (spec B1). |
| Unknown `<job>` | stderr `Error: Function '<job>' not found in module '<path>'`, exit 1. Unchanged. |
| Listing | `Available functions in <file name>:`, a blank line, then `  <python name>  — <first docstring line>` per function, exit 0. Unchanged (the Python name, not the canonical one). |

### C2 — The identity every observable carries

For one run, each of the following equals `identity(fn)` (spec B1, B2). Spellings are shown for `jobs/needs.py::push_release` inside project `p`:

| Observable | Value |
| --- | --- |
| `rc.name` | `push-release` |
| Validation panel title | `Validation failed for push-release` |
| Env hint | `You can also set PUSH_RELEASE_<FIELD> in the environment.` |
| Env variable that resolves | `PUSH_RELEASE_API_KEY` (the rule in `tests/config/test_env_name_rule_parity.py`) |
| Config section | `[push-release]` in `config.<slot>.toml` |
| Vault entry read / written by `func builtin vault sync` | `push-release` |
| Run record, `--emit-format json` job name | `push-release` |
| Fingerprint, freshness and history keys; hook and event `job_name` | keyed by `push-release` |
| `func builtin info` name, completion | `push-release` |

For a collision (spec B5), each row carries `normalize_name(<stem>.<canonical>)` instead, for example `deploy.deploy` / `DEPLOY_DEPLOY_<FIELD>`.

### C3 — `rc.invoke(fn)` resolution (`functualize.job.Invoke`)

The public call is unchanged: `invoke(job_or_fn, ...)`. What it resolves `fn` to:

| Order | Registration | Match | Result |
| --- | --- | --- | --- |
| 1 | live (materialized) | `entry.function is fn`, or `__wrapped__` either way | that job (unchanged) |
| 2 | lazy, with a filesystem source | same definition site as `fn` | one match: that job; more than one: `AmbiguousJobError` |
| 3 | lazy, `source_file` empty or in `_PROVENANCE_MARKERS` (`<entry_point>`, `<dynamic>`) | `__module__` + `__qualname__`, only if order 2 found none | one match: that job; more than one: `AmbiguousJobError` |
| — | none | | `JobNotFoundError` (unchanged message: `Callable '<name>' is not registered in the job registry`) |

A lazy registration with a real source file is never matched by order 3.

Errors raised are the existing types, with no new error class: `functualize._types.errors.AmbiguousJobError` (message `Ambiguous job name '<qualname>'. Candidates: [...]. Use the qualified form.`) and `JobNotFoundError`.

### C4 — CLI refusals that do not change

```text
$ func infra.provision-db
Error: 'infra.provision-db' crosses a group; navigate groups with spaces: func infra provision-db
$ func provision-db
Error: Unknown command 'provision-db'.
```

### C5 — Test surface (the gates' own contract)

| Gate | Where | Contract |
| --- | --- | --- |
| G8 | a new matrix test under `tests/surfaces/` (file name provisional) | One declaration table generates one project. The real `func` runs in a subprocess, cold then warm, with a probe plugin dumping each C2 observable. Each cell is green, a refusal asserted by its text, unreachable with a reason, or a strict xfail naming a filed issue. There is **one** comparison over the matrix. |
| G9 | `tests/engine/` or beside G8 (provisional) | A still-lazy entry-point registration resolves via C3 order 3 without materializing; two such registrations raise `AmbiguousJobError`. |
| G4 | `plugins/credentials/functualize-secrets-bitwarden/tests/test_journey_pairs.py::test_single_file_mode_reads_the_synced_value` (PR #154) | Passes without its `strict xfail` once this feature is on PR #154's base. |
| MCH-343 cell | in G8 | `func jobs/db.py start_up` is a strict xfail whose reason names MCH-343. |

### C6 — Documentation surfaces

These are spec AC-12:

- `docs/cli/modes.md` (Mode A);
- `docs/guides/modes.md` (Single-File Mode);
- `docs/guides/configuration.md` (row 11 of the declarations table);
- `contributor/architecture/developer-modes.md` (Mode D rows, and the `invoke(<callable>)` sentence);
- `CHANGELOG.md` `[Unreleased]`: one entry.

They describe B7 (the script door discovers the project from the working directory) and C3. The changelog entry names the renamed identities and the grouped-job env-prefix change.
