## Feature verification — single-file job identity

Wave 7 checkpoint. Source head before the matrix correction:
`08c8e009246c550ffd79b9eb0b6d5f766aabe403`. This file records commands
run from the repository root. Subprocess tests use a fresh `HOME`,
`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, and `XDG_CACHE_HOME` under one private
`task_root=$(mktemp -d)` per group; G8 itself runs its subprocess cells cold
then warm against one generated project.

### G8 oracle correction and first green checkpoint

The five S rows in the old oracle had treated a discovered job in its own file
as a different-file collision. The approved identity rule preserves the
registered name at the same definition site. Expectations now read: S-01
`deploy`, S-02/S-07/S-08 `ship-by-string`, and S-04 `name-kwarg`. S-03 remains
`deploy.deploy` because `scripts/deploy.py` is a different file. No cell was
removed or skipped. The two project-door refusals now assert the exact C4
diagnostic strings. C-01 remains a strict xfail for MCH-343; J-02 and the
non-file doors retain their explicit unreachable reasons.

```console
$ HOME="$task_root/home" XDG_CONFIG_HOME="$task_root/config" XDG_DATA_HOME="$task_root/data" XDG_CACHE_HOME="$task_root/cache" uv run --no-sync pytest -q --no-header tests/surfaces/test_job_identity_parity.py
.....                                                                    [100%]
5 passed in 51.29s
exit 0

$ HOME="$task_root/home" XDG_CONFIG_HOME="$task_root/config" XDG_DATA_HOME="$task_root/data" XDG_CACHE_HOME="$task_root/cache" uv run --no-sync pytest -q --no-header tests/execution/test_lazy_materialization.py tests/execution/test_get_job_fallback.py tests/test_import_job.py tests/cli/test_single_file_name_collision.py tests/cli/test_single_file_cwd_isolation.py tests/cli/test_single_file_in_own_directory.py tests/config/test_env_name_rule_parity.py tests/config/test_vault_identity.py tests/discovery/test_class_identity.py
155 passed, 14 skipped in 10.02s
exit 0

$ uv run --no-sync pytest -q --no-header tests/surfaces/test_job_identity_parity.py -k refusal
1 passed, 4 deselected in 2.97s
exit 0
```

The refusal-only command was run after strengthening its exact-text assertion;
the full G8 command preceded that assertion edit. The full oracle and all other
G8 cells were unchanged by the refusal assertion. Full G8 will run again as a
later gate on the committed test file.

### S1–S7 sabotage and restore checkpoint

All mutations below started from committed source `1559ae47d014d639a16a92c263aadaa5e1d5747b`.
Each deliberate production mutation was restored with `git restore -- <file>`
after its red output was captured. The working tree was clean after S7.
For S1–S4, the G8 command was run with private `HOME` and all three `XDG_*`
roots as above:

```console
$ uv run --no-sync pytest -q --no-header tests/surfaces/test_job_identity_parity.py -k identity_matrix_agrees
```

| Sabotage | Deliberate mutation | Red result (exit 1) |
| --- | --- | --- |
| S1 | `_cli/main.py`: replace site-based target selection with `existing.function is target_fn` | S-01/S-02/S-04/S-05/S-06/S-07/S-08/S-09 red; `1 failed, 4 deselected in 41.32s`. S-01 assigned `deploy.deploy`, expected `deploy`. |
| S2 | `_primitives/job_identity.py`: compare descriptor function object to target object | S-01/S-02/S-04/S-05/S-06/S-07/S-08 red; `1 failed, 4 deselected in 40.02s`. S-02 assigned `deploy.ship-by-string`, expected `ship-by-string`. |
| S3 | `_cli/main.py`: use `function_name` as `run_name` | S-02/S-03/S-04/S-05/S-06/S-08/S-09/E-01 red; `1 failed, 4 deselected in 41.67s`. S-05 assigned `rotate_keys`, expected `ops.rotate-keys`. |
| S4 | `app/utils.py`: bypass `_resolve_job_spelling` and use the raw supplied name | S-07/S-08 red; `1 failed, 4 deselected in 42.82s`. `Function 'ship-by-string' not found` and `Function 'shipByString' not found`. |

S5–S7 used focused commands against the same committed source before restoring
each mutation:

```console
$ uv run --no-sync pytest -q --no-header tests/execution/test_lazy_materialization.py tests/execution/test_get_job_fallback.py -k test_real_file_lazy_entry_never_falls_to_module_pass
# S5: remove the real-file site-miss `continue` in `_engine/capabilities/invoke.py`
FAILED tests/execution/test_lazy_materialization.py::TestInvokeByCallableFallback::test_real_file_lazy_entry_never_falls_to_module_pass
FAILED tests/execution/test_get_job_fallback.py::TestLazyCallableTwoPass::test_real_file_lazy_entry_never_falls_to_module_pass
2 failed, 37 deselected in 0.30s — DID NOT RAISE JobNotFoundError
exit 1

$ uv run --no-sync pytest -q --no-header tests/cli/test_single_file_name_collision.py -k test_a_colliding_peer_runs_its_own_file_not_the_project_namesake
# S6: skip registration when the peer canonical is already taken in `_cli/main.py`
1 failed, 1 skipped, 10 deselected in 0.79s
Error: JobNotFoundError: Callable 'farewell' is not registered in the job registry
exit 1

$ uv run --no-sync pytest -q --no-header tests/execution/test_lazy_materialization.py -k 'EntryPoint or Fallback'
# S7: disable the source-less module fallback in `_engine/capabilities/invoke.py`
2 failed, 4 passed, 18 deselected in 0.34s
JobNotFoundError: Callable 'ship_it' is not registered in the job registry
exit 1
```

The S5 test is the member-approved unit-level red row; the live AC-9 path
resolves before that fallback and is not claimed as an S5 sabotage target.

### Restored-source quality and G8

```console
$ HOME="$task_root/home" XDG_CONFIG_HOME="$task_root/config" XDG_DATA_HOME="$task_root/data" XDG_CACHE_HOME="$task_root/cache" uv run --no-sync pytest -q --no-header tests/surfaces/test_job_identity_parity.py
5 passed in 48.68s
exit 0

$ uv run --no-sync ruff check src/ tests/ plugins/ examples/
All checks passed!
exit 0
$ uv run --no-sync ruff format --check src/ tests/ plugins/ examples/
1820 files already formatted
exit 0
$ uv run --no-sync lint-imports
7 kept, 0 broken
exit 0
$ uv run --no-sync mypy src/
Success: no issues found in 423 source files
exit 0
```
