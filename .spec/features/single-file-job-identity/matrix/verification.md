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

### AC-9 coverage gap and downstream vault journey

The original G8 declaration includes `ship_by_ref` in the generated script
files but its matrix does not execute it. A focused test now runs the real
`func` twice per source file from one fresh project, so the first boot is cold
and the second reuses that project's cache. It checks the child's run record
for `deploy.deploy` from `scripts/deploy.py` and
`copy-of-deploy.deploy` from the byte-identical copy. The existing collision
CLI tests verify the target file's own code; this new test verifies the callable
peer's identity on both boots.

```console
$ HOME="$task_root/home" XDG_CONFIG_HOME="$task_root/config" XDG_DATA_HOME="$task_root/data" XDG_CACHE_HOME="$task_root/cache" uv run --no-sync pytest -q --no-header tests/surfaces/test_job_identity_parity.py -k test_callable_peer_keeps_its_own_file_cold_and_warm
..                                                                       [100%]
2 passed, 5 deselected in 7.21s
exit 0
```

PR #154 head `6565840588504753d495483d3a9523ff1979751f` was fetched into a
disposable local worktree, then combined with feature checkpoint
`452d92325a9ee9b407c03f3715fce7faecc01ced` as local merge
`3bbb0310db635c7b4407689d054d9cb4146f74b5`. The only merge conflict was
the two independent Unreleased changelog entries, retained together there;
neither source branch was edited by this verification. The journey's strict
xfail remains on the plugin PR; `--runxfail` measures the real test body.

```console
$ HOME="$task_root/home" XDG_CONFIG_HOME="$task_root/config" XDG_DATA_HOME="$task_root/data" XDG_CACHE_HOME="$task_root/cache" uv run pytest plugins/credentials/functualize-secrets-bitwarden/tests/test_journey_pairs.py -k single_file_mode --runxfail -q
.                                                                        [100%]
1 passed, 9 deselected in 4.09s
exit 0
```

### Final focused gates at the committed assertions

The following G8 command ran on `fa8a6be31bc56c73b2ffb339dc14b31398bba126`.
It proves every *implemented* cell and the AC-9 supplement; it does not prove
that the binding shape's cell set is complete (audit below).

```console
$ HOME="$task_root/home" XDG_CONFIG_HOME="$task_root/config" XDG_DATA_HOME="$task_root/data" XDG_CACHE_HOME="$task_root/cache" uv run --no-sync pytest -q --no-header tests/surfaces/test_job_identity_parity.py
.......                                                                  [100%]
7 passed in 61.35s
exit 0

$ HOME="$task_root/home" XDG_CONFIG_HOME="$task_root/config" XDG_DATA_HOME="$task_root/data" XDG_CACHE_HOME="$task_root/cache" uv run --no-sync pytest -q --no-header tests/cli/test_cli_integration.py -k 'single_file_lists_functions or single_file_execution'
.s.s                                                                     [100%]
2 passed, 2 skipped, 98 deselected in 1.14s
exit 0

$ uv run --no-sync ruff check src/ tests/ plugins/ examples/
All checks passed!
exit 0
$ uv run --no-sync ruff format --check src/ tests/ plugins/ examples/
1822 files already formatted
exit 0
$ uv run --no-sync mypy src/
Success: no issues found in 423 source files
exit 0
$ uv run --no-sync lint-imports
Contracts: 7 kept, 0 broken.
exit 0
$ git diff --check
exit 0
```

AC-14's four CLI surfaces were also compared byte-for-byte against the unfixed
source `0b6367a44a11dedfa8d5a03d282fe5bcb447efd7` using a fresh generated
project per case and `PYTHONPATH` set to each source tree in turn. All four
triples `(exit code, stdout, stderr)` matched: `func jobs/deploy.py`,
`func jobs/deploy.py no_such_job`, `func infra.provision-db`, and
`func provision-db`. The listing starts `Available functions in deploy.py:`;
the unknown message is `Function 'no_such_job' not found in module '<path>'`;
the two project refusals retain the exact G8 strings. An initial exploratory
comparison reused one project for all four pairs and reported one mismatch on
the dotted refusal; rerunning that pair produced identical output, and the
controlled comparison with a fresh project per case returned four matches,
exit 0. The shared-project exploratory command exited 1 and is not used as
the acceptance evidence.

### AC-1–AC-14 verdict at the Wave-7 checkpoint

| Criterion | Verdict and evidence |
| --- | --- |
| AC-1 | Green on implemented G8 S-01/P-01. |
| AC-2 | Green on S-02 and I-01; the invoked child has the registered name. |
| AC-3 | Green on S-07/S-08; S4 sabotage makes both red. |
| AC-4 | **Incomplete matrix**: parent, subdirectory, unrelated cwd, symlink and `..` pairs are not G8 cells. Foundation unit tests cover path resolution, but no full door-by-cwd matrix exists. |
| AC-5 | S-04/E-01 green; the loose no-project file is generated but has no G8 cell. |
| AC-6 | S-05/S-06 green; grouped out-of-project conditions are missing. |
| AC-7 | **Incomplete observable proof**: the probe computes an env variable name but does not set and assert the variable that actually resolves. |
| AC-8 | S-03/S-09 and the focused own-code collision suite green. |
| AC-9 | The new test passes cold and warm for both callable collision files; S6 turns the colliding peer red. |
| AC-10 | The focused execution suite includes G9 and was green (155 passed/14 skipped overall); S7 turns both entry-point rows red. |
| AC-11 | **Incomplete** despite the seven passing tests: binding G8 axis cells and observables listed below are absent. |
| AC-12 | Wave-6 documentation and changelog committed at `9ed8ccc4601c8bdd629b01eb6b765cb9dfe9ddd0`; no new prose change in this wave. |
| AC-13 | Disposable PR #154 plus feature merge: `--runxfail` journey passes, 1 passed/9 deselected, exit 0. Plugin PR retains its strict xfail for its owner to remove. |
| AC-14 | Four CLI surfaces byte-identical to the unfixed source in the controlled per-case comparison; focused listing test 2 passed/2 skipped; G8 refusal strings exact. |

### Binding G8 coverage gap — Execute stops here

Shape §11 requires a measured cell or an explicit unreachable reason for every
valid door × condition × observable pairing, cold then warm. The G8 declaration
has project, script, PEP 723, and three `rc.invoke(name)` cells. It does not
drive the shape's `main.py`/`cli_run`, `app.execute`, `rc.invoke(fn)`,
`invoke.parallel`/`builtin parallel`, `Deps`, `@workflow`, MCP, HTTP, Lambda,
or TUI doors. The `J-02` child mount is classified unreachable because the
fixture cannot drive it through TOML, but shape §11 also calls for its
programmatic `JobSources(children=...)` path. Its cwd axis contains root only;
the parent, project subdirectory and unrelated directory have no cells, even
though the generated project includes a symlink and a loose file. The
`pep723-warm` reason covers only one invalid pairing; it does not account for
the omitted valid ones.

The probe computes vault, completion, info, config and fingerprint fields, but
`test_observables_agree_on_the_registry` asserts only info-name equality,
derived env-variable spelling and fingerprint prefix. It does not assert the
vault key/read/write, completion, history/freshness, hooks/events, panels,
`rc.name`, JSON emit name, or actual env value resolution required by the
observable axis. Those omissions cannot be classified green or unreachable.

This is a missing Wave-0 declaration and unfixed baseline, not a red cell
outside the fix's scope. Task 0.1's completion rule says it remains unchecked
when classification is incomplete, but it was already checked and accepted.
Wave 7's `[F]` set excludes the declaration helper
`tests/surfaces/_job_identity_project.py` and `matrix/unfixed-g8.md`, so this
wave cannot retroactively supply the missing cells and their unfixed outputs.
Task 4.3 stays unchecked; tip CI and the PR handoff wait for the Board Driver's
native scope/graph correction. The independent Wave-4 correction review is
also still scheduled and has not been treated as approval.

```console
$ uv run --no-sync python .github/scripts/dead_code_delta.py 08c8e009246c550ffd79b9eb0b6d5f766aabe403 fa8a6be31bc56c73b2ffb339dc14b31398bba126
dead-code delta 08c8e009246c..fa8a6be31bc5 (vulture 2.16, min confidence 60)
NEW_DEAD: 0  TESTS_ONLY: 0
exit 0
```

### Expanded G8 recovery and renewed Wave-7 verdict

The audit above was accurate at `4a25ae6e7028d97b7aa405fb73ec6ee8f293e8cb`;
the approved 0.1 recovery now supersedes its **incomplete** verdicts. The
reopened 0.1 was checked again at `3b0c536e127f032bc3da6f641f3f1e92949046e8`.
Only the two G8 test/fixture paths, `matrix/unfixed-g8.md`, and the 0.1
checkbox/recovery note changed in that range. The retrospective baseline at
original production SHA `8a392379661dcaffc1639627aa39282275e2a5e0`
records 32 in-scope red cells and two D1 callable-peer failures, with full
output and a measured PEP 723 child re-entry. No out-of-scope red appeared.

The expanded `CELLS` table and `AXIS_WITNESSES` classify the reachable door,
cwd, file location, job shape, collision, cache and observable witnesses.
`UNREACHABLE` plus J-02 give reasons for invalid pairings. C-01 is an executed
strict xfail for the filed class-method issue MCH-343. The one skipped pytest
item is the unused `[func]` fixture variant; the `[app]` variant runs the whole
matrix oracle. The probe checks actual vault sync write/read keys, hook/event
names, completion, info, fingerprint, actual environment and config values;
the CLI cells check JSON emission, validation panel, run records, history,
freshness, and the PEP delegate marker. The registry adapters are compared
cold and warm in the same oracle. AC-4's cwd and path witnesses, AC-7's actual
resolved env value, and AC-11's complete sparse matrix are therefore **green**.
All other AC-1–AC-14 verdicts above remain green. S1–S7's committed red and
restore evidence above remains valid because this recovery changed no
production source or sabotage target. The AC-14 controlled comparison and
the Bitwarden disposable-merge journey above remain valid for the same reason.

Commands on feature head `bef2353be7a0f6d034699ecafe7d1cff6d9accea`:

```console
$ uv run pytest tests/surfaces/test_job_identity_parity.py -q -p no:cacheprovider
...xs.....                                                               [100%]
8 passed, 1 skipped, 1 xfailed in 138.66s (0:02:18)
exit 0
```

Renewed focused and quality gates on `3b0c536e127f032bc3da6f641f3f1e92949046e8`:

```console
$ uv run --no-sync pytest -q --no-header tests/execution/test_lazy_materialization.py tests/execution/test_get_job_fallback.py tests/test_import_job.py tests/cli/test_single_file_name_collision.py tests/cli/test_single_file_cwd_isolation.py tests/cli/test_single_file_in_own_directory.py tests/config/test_env_name_rule_parity.py tests/config/test_vault_identity.py tests/discovery/test_class_identity.py
155 passed, 14 skipped in 9.46s
exit 0
$ uv run --no-sync ruff check src/ tests/ plugins/ examples/
All checks passed!
exit 0
$ uv run --no-sync ruff format --check src/ tests/ plugins/ examples/
1822 files already formatted
exit 0
$ uv run --no-sync mypy src/
Success: no issues found in 423 source files
exit 0
$ uv run --no-sync lint-imports
Contracts: 7 kept, 0 broken.
exit 0
$ git diff --check
exit 0
$ uv run --no-sync python .github/scripts/dead_code_delta.py 4a25ae6e7028d97b7aa405fb73ec6ee8f293e8cb HEAD
NEW_DEAD: 0  TESTS_ONLY: 0
exit 0
```

The S1–S7 sabotage and restore checkpoint above used committed source
`1559ae47d014d639a16a92c263aadaa5e1d5747b`; the strengthened G8 oracle
was committed before this renewed gate, and no new production call path was
introduced by the recovery. The independent Wave-4 correction review and final
independent verification remain external review gates; this implementer has
not performed either review.
