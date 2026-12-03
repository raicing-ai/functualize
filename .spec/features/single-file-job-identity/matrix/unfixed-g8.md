# G8 — job-identity parity matrix, unfixed baseline

Wave 0 of `single-file-job-identity`. Run against the **unfixed** source at
`0b6367a44a11dedfa8d5a03d282fe5bcb447efd7` (branch `sdd/single-file-job-identity`)
before any fix landed. This records every red cell so the fix cannot widen silently.

- **Command:** `uv run pytest tests/surfaces/test_job_identity_parity.py -p no:cacheprovider`
- **Base SHA:** `0b6367a44a11dedfa8d5a03d282fe5bcb447efd7`
- **Result:** `1 failed, 4 passed in 50.75s` (the failure is `test_identity_matrix_agrees`,
  the oracle; the 4 passing are the classification, refusal, observable and
  unreachable-reason tests).

The oracle (`test_identity_matrix_agrees`) is red on the unfixed base **by design**:
the cells the shape assigns to "fixed here" (gaps 0–3/D1) diverge today. Every red
below is inside those gaps. No red falls outside gaps 0–3/D1, so **no out-of-scope
Multica issue was filed and no strict xfail is required in Wave 0**.

## Cell classification (shape §11 per-cell scope table)

| Cell | Door | Expect (post-fix) | Measured on base | Gap | Status |
| --- | --- | --- | --- | --- | --- |
| P-01…P-10 | project | canonical / qualified | `deploy`, `ship-by-string`, `infra.provision-db`, `ops.rotate-keys`, `name-kwarg`, … | — | green (regression) |
| P-07, P-08 | project | — | refused (`crosses a group` / `Unknown command`) | — | refusal (by design, §8) |
| S-01 | script `jobs/deploy.py deploy` | `deploy.deploy` | `deploy.deploy` | 0 | green (identity already matches; gap-0 is the qualification mechanism) |
| **S-02** | script `jobs/deploy.py ship_by_string` | `deploy.ship-by-string` | `deploy.ship_by_string` | **1** | **red** |
| S-03 | script `scripts/deploy.py deploy` | `deploy.deploy` | `deploy.deploy` | 0 | green |
| **S-04** | script `jobs/deploy.py name_kwarg` | `deploy.name-kwarg` | `deploy.name_kwarg` | **1** | **red** |
| **S-05** | script `jobs/decorated.py rotate_keys` | `ops.rotate-keys` | `decorated.rotate_keys` | **1** | **red** |
| **S-06** | script `jobs/infra.py provision_db` | `infra.provision-db` | `infra.provision_db` | **1** | **red** |
| **S-07** | script `jobs/deploy.py ship-by-string` | `deploy.ship-by-string` | `Function 'ship-by-string' not found` | **2** | **red** |
| **S-08** | script `jobs/deploy.py shipByString` | `deploy.ship-by-string` | `Function 'shipByString' not found` | **2** | **red** |
| **S-09** | script `scripts/copy_of_deploy.py ship_by_string` | `copy-of-deploy.ship-by-string` | `copy_of_deploy.ship_by_string` | **1** | **red** |
| C-01 | script `jobs/db.py start_up` | `pg.start-up` | — | — | **xfail** → MCH-343 (class-method cell; strict xfail from the start) |
| C-02 | project `pg start-up` | `pg.start-up` | `pg.start-up` | — | green (regression) |
| **E-01** | PEP 723 `scripts/entry.py` | `ship-it` | `ship_it` | **1** | **red** |
| J-01 | project `plugin-widget` | `plugin-widget` | `plugin-widget` | — | green (regression) |
| J-02 | project `ns hello` (child mount) | — | — | — | **unreachable** (see below) |
| I-01 | `rc.invoke("deploy")` via `ship-by-string` | `deploy` | `deploy` | — | green (regression) |
| I-02 | `rc.invoke("provision-db")` bare via `call-bare` | `infra.provision-db` | `infra.provision-db` | — | green (regression) |
| I-03 | `rc.invoke("infra.provision-db")` via `call-dotted` | `infra.provision-db` | `infra.provision-db` | — | green (regression) |

## Red cells (all inside gaps 0–3/D1)

Eight red cells, every one assigned by the shape §11 table to "fixed here":

- **Gap 1 (raw un-canonicalized name):** S-02, S-04, S-05, S-06, S-09, E-01. The
  script door registers the raw module attribute (e.g. `deploy.ship_by_string`)
  instead of the canonical qualified name (`deploy.ship-by-string`).
- **Gap 2 (spelling not resolved at the script door):** S-07, S-08. Canonical and
  camel spellings raise `Function … not found` because the script door looks up the
  exact Python attribute rather than resolving via `normalize_name`/`resolve_name`.

Gap 0 (S-01/S-03) is green: the collision-qualified identity `deploy.deploy` is
already produced on the base. The gap-0 work is the qualification *mechanism*
(the shared site rule), not a change to this observable.

Gap 3 (direct-door identity = invoked identity) and D1 are measured by the invoke
rows (I-01…I-03) and S-01/S-03 comparison; those are green/consistent on the base.

## Unreachable cells (reasons)

- `MCP-file` — MCP never takes a file path, so a script-door cell is unreachable.
- `HTTP-file` — HTTP takes a registered job name, never a file path.
- `Lambda-file` — Lambda dispatches `{"job": name}`; a file path is not a job name.
- `TUI-file` — the TUI resolves registered job names, not file paths.
- `pep723-warm` — a PEP 723 entry runs once per process; there is no warm
  script-door cell distinct from the project-door cache.
- **J-02 (child-mount job via project config)** — the `[children]` key is not a
  parsed config `Setting` (no `children`/`children_glob` key in
  `src/functualize/_types/functualize_settings.py:23-231`), so child mounting is a
  programmatic `JobSources(children=...)` feature only
  (`tests/integration/test_child_lazy_boot.py:39`). `func ns hello` driven by
  `.functualize.toml` `[children] ns = "child"` therefore never registers the
  namespace (`Unknown command 'ns'`) — the pairing "TOML `[children]` config ×
  project door" does not exist. Measured: `func ns hello` → `Unknown command 'ns'`;
  job list shows no `ns` namespace. A child-mount identity cell is only reachable
  through the programmatic `JobSources` path, which the matrix's real-`func`
  subprocess form cannot drive. Recorded as unreachable-with-reason, not skipped.

## PEP 723 `maybe_delegate_to_uv` disposition (Wave-0 decision)

The shape requires an explicit measured disposition for the
`maybe_delegate_to_uv` re-exec row. **Disposition: fixed here (gap 1), same
script-door code path in the child.** `maybe_delegate_to_uv`
(`src/functualize/_pep723/pep723.py:295-307`) spawns
`uv run --with functualize --with <deps> -- python -m functualize <original cli_args>`
with a recursion guard `_FUNCTUALIZE_PEP723_DEPTH` (max 1) and
`sys.exit(subprocess.call(...))`. The child re-enters `main()` → `detect_mode` →
`Mode.SINGLE_FILE` → `_handle_single_file` — the **same** script-door registration
path that S-02/E-01 measure. So the re-exec row inherits gap 1 exactly; once
S-02/E-01 are fixed, the re-exec child is fixed with them. No separate xfail needed.

## Out-of-scope reds

**None.** Every red is inside gaps 0–3/D1. Per the Wave-0 rule, a red outside those
gaps would require a filed Multica issue plus a strict xfail naming its key in this
wave; none occurred. The only strict xfail is C-01 (class-method cell) on the
pre-filed MCH-343, carried from the start as the task requires.

## Full output (base `0b6367a4`)

```console
$ uv run pytest tests/surfaces/test_job_identity_parity.py -p no:cacheprovider
============================= test session starts ==============================
platform linux -- Python 3.13.15, pytest-9.0.3, pluggy-1.6.0
rootdir: /home/ubuntu/multica_workspaces/machine-72f392eec472/mch-332-ba5f8a1bf878/workdir/functualize
configfile: pyproject.toml
plugins: hypothesis-6.153.0, cov-7.1.0, syrupy-5.3.2, textual-snapshot-1.0.0, logfire-4.37.0, asyncio-4.13.0, xdist-3.8.0, anyio-4.13.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_fixture_loop_scope=function
collected 5 items

tests/surfaces/test_job_identity_parity.py ..F..                         [100%]

=================================== FAILURES ===================================
_________________________ test_identity_matrix_agrees __________________________
G8 identity matrix divergences:
  S-02 (script door, multi-word, inside jobs_directories): door assigned 'deploy.ship_by_string', spec expects 'deploy.ship-by-string'
  S-04 (script door, trailing underscore): door assigned 'deploy.name_kwarg', spec expects 'deploy.name-kwarg'
  S-05 (script door, @job(group=)): door assigned 'decorated.rotate_keys', spec expects 'ops.rotate-keys'
  S-06 (script door, JOB_GROUP module): door assigned 'infra.provision_db', spec expects 'infra.provision-db'
  S-07 (script door, canonical spelling): exited 1 — Error: Function 'ship-by-string' not found in module '.../g80/proj/jobs/deploy.py'
  S-08 (script door, camel spelling): exited 1 — Error: Function 'shipByString' not found in module '.../g80/proj/jobs/deploy.py'
  S-09 (byte-identical copy, qualified canonical): door assigned 'copy_of_deploy.ship_by_string', spec expects 'copy-of-deploy.ship-by-string'
  E-01 (PEP 723 entry point, no re-exec): door assigned 'ship_it', spec expects 'ship-it'
=========================== short test summary info ============================
FAILED tests/surfaces/test_job_identity_parity.py::test_identity_matrix_agrees - Failed: G8 identity matrix divergences:
  S-02 (script door, multi-word, inside jobs_directories): door assigned 'deploy.ship_by_string', spec expects 'deploy.ship-by-string'
  S-04 (script door, trailing underscore): door assigned 'deploy.name_kwarg', spec expects 'deploy.name-kwarg'
  S-05 (script door, @job(group=)): door assigned 'decorated.rotate_keys', spec expects 'ops.rotate-keys'
  S-06 (script door, JOB_GROUP module): door assigned 'infra.provision_db', spec expects 'infra.provision-db'
  S-07 (script door, canonical spelling): exited 1 — Error: Function 'ship-by-string' not found in module '.../g80/proj/jobs/deploy.py'
  S-08 (script door, camel spelling): exited 1 — Error: Function 'shipByString' not found in module '.../g80/proj/jobs/deploy.py'
  S-09 (byte-identical copy, qualified canonical): door assigned 'copy_of_deploy.ship_by_string', spec expects 'copy-of-deploy.ship-by-string'
  E-01 (PEP 723 entry point, no re-exec): door assigned 'ship_it', spec expects 'ship-it'
========================= 1 failed, 4 passed in 50.75s =========================
```
