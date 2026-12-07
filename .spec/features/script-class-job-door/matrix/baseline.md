## Wave 0 route and grouping baseline

Source tree: `4d6ca7b64805f4225256324e9588ed23e82c7dc2`, whose production merge base and parent target are `c75009a5e644d44666f257e6e0cffce2ad7124bd`. No production file differs between these commits. This is observation of the unfixed implementation, not a feature success claim. All subprocesses use the real `python -m functualize`, private HOME/XDG directories and independent cold project/file copies. Project second-process observations have a created descriptor cache with unchanged path, digest and mtime. Grouped/class file refusals create no cache: their second invocation is a **repeat refusal**, not warm. `tests/surfaces/_script_door_project.py` fixes expectations from approved shape §11b before invoking discovery. `test_script_class_job_door.py` observes the actual run record, printed source/owner marker, configured class field, exit status, cache snapshot and import counter.

| Shape cells | Project cold/cache-present second process | File cold/repeated second process | Oracle and current verdict |
| --- | --- | --- | --- |
| F01 | green/green | green/green | root `run`; all four result markers and run records agree |
| F02–F03 | green/green | refusal/refusal | explicit single/nested decorator group; file parser treats first group token as Python function |
| F04, F07 | green/green | refusal/refusal | inherited single/nested `JOB_GROUP`; file parser treats first group token as Python function |
| F05–F06, F08–F09 | green/green | refusal/refusal | decorator override replaces complete module group, not a relative suffix |
| C01–C09 | green/green | refusal/refusal | class owner and canonical `start-up` path; project returns actual `configured-Cxx` host from its group config section; file parser cannot find the first group token |

The 18 row IDs × `PC/PW/FC/FR` are 72 actual observations: **38 successful, 34 refused**. Historical logs below used `FW` for the fourth observation before cache inspection established that 17 rows have no file cache; those labels mean repeated invocation, not warm state. Each historical refusal now has a separate exact-error characterization. The 17 future-success tests have a strict xfail restricted to the known exact refusal exception; an unrelated error fails, and an unexpected success is a strict XPASS failure. F01 passes the existing success checks. Historical parent G8 `C-01` remains a separate strict xfail in its original test; local shape `C01` is one of nine new class combinations. None of the 34 refusals is called green.

Additional independent declarations: `test_bare_and_none_decorator_inherit_module_group` covers bare `@job` and `@job(group=None)` (two green project runs). `test_dual_node_project_lists_while_file_runs_legacy_function` uses separate files to expose the current dual job/group split: project lists a child while the legacy file parser runs the module function. Wave 5 replaces this baseline oracle with the approved readiness rule. The new class rows all read real `host` values from `config.base.toml`, so default-only instantiation cannot make them pass.

### Review repair: exact refusal and cache evidence

The repaired test separates green historical characterization from a future canonical-success assertion. The historical assertion requires exit 1, empty stdout, no run record, and the exact `Error: Function '<first token>' not found in module '<absolute source>'` stderr for each of the 17 grouped/class file cells, on both first and second invocations. The future assertion is `xfail(strict=True, raises=KnownRefusalError)` and raises that exception only after both exact refusals pass. Any unrelated error fails; a future success fails as strict XPASS until the characterization is intentionally revised at the implementation wave. F01 is already successful and skipped only by that future assertion.

For all 18 project cells, `PC` creates a cache containing the expected descriptor and `PW` sees the same cache path, SHA-256, mtime and descriptor name. The import counter increases once because executing the callback imports its source; it is not evidence that discovery rescanned. F01's file route likewise creates and retains the same descriptor cache. Each of the other 17 file routes has no cache on either attempt, so `FR` is a repeated refusal. The source probe sets distinct HOME and all four XDG roots for the project and file doors.

`timeout 570 uv run pytest -q -rx --no-header tests/surfaces/test_script_class_job_door.py`

```text
39 passed, 1 skipped, 17 xfailed in 121.74s
```

After the final F01 cache assertion and exception-name formatting, `timeout 90 uv run pytest -q -rx --no-header tests/surfaces/test_script_class_job_door.py -k 'F01 or F02'` returned `4 passed, 1 skipped, 1 xfailed, 51 deselected in 12.98s`. The bounded selection retained the original 18-cell coverage, and the last targeted run verifies the touched F01/F02 paths.

Immutable parent evidence mapping at `c75009a5`:

Independent expected outcomes retained for the historical controls are: a byte-identical copy has qualified identity `copy-of-deploy.ship-by-string`; both symlink/`..` routes reuse `ship-by-string`; one source-less entry point resolves `entry-deploy` while ambiguous registrations refuse; the plugin job remains `plugin-widget`; PEP 723 fixes `ship-it` before argv re-entry. These are control expectations, not new success measurements. The original matrix and regression tests remain the executable witnesses at their recorded parent SHA.

| Child obligation | Historical parent witness / disposition |
| --- | --- |
| Different-file collision, byte-identical copy, symlink/`..`, external CWD | `tests/surfaces/test_job_identity_parity.py` cells `S-09`, `S-13`, `S-14`, `S-20`, `I-07`; historical `unfixed-g8.md` retained |
| Source-less provider and lazy entry point | G8 `J-01`/`I-11`; `tests/execution/test_lazy_materialization.py::TestInvokeByCallableEntryPoint` remains green |
| PEP 723 fixed entry and re-entry | G8 `E-01`–`E-03`; original baseline retained, no selector reinterpretation claimed |
| Parent G8 C-01, AC-11 and AC-14 | Original strict xfail for the class file attempt; original refusal/listing assertions remain historical. Child canonical route and retired selectors require later replacement witnesses on combined head. |
| Parent G9 | `unfixed-g9.md` and the two lazy entry-point tests; no materialization or ambiguity regression observed in the selected run |
| Parent AC-13 / disposable Bitwarden journey | Historical parent verification record only; exact combined core/plugin proof reserved for child 8.2, not claimed by this baseline |

Preservation hashes (SHA-256): `unfixed-g8.md` `9f372def58c521bdaf39edf7e926dd57d9d2dcb387c0c60785e370fe62930f70`; `unfixed-g9.md` `56db5c1b5b9969add78dd7eded8a324b536794a5fc3c04ac0d2f4c860ad136c1`; parent `verification.md` `7819292d9591fdefe1ecd40e94ab568eb090fc0e8c33277c80598c0d3bd476a5`. These files were not edited.

Full command output follows. One selected parent class receiver test was skipped by its `surfaces("func")` marker under this root invocation; the new class rows did execute and observed configured values. That skip is not used as class config evidence.

### Grouping command

`timeout 570 uv run pytest -q -s --no-header tests/surfaces/test_script_class_job_door.py` (the 18 parametrized grouping cases; supplemental tests were added afterward).

```text
F01 PC {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
F01 PW {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
F01 FC {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
F01 FW {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
.F02 PC {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F02 ops.run\n', 'stderr': ''}
F02 PW {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F02 ops.run\n', 'stderr': ''}
F02 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file1/file-door/project/jobs/subject.py'\n"}
F02 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file1/file-door/project/jobs/subject.py'\n"}
xF03 PC {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F03 ops.db.run\n', 'stderr': ''}
F03 PW {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F03 ops.db.run\n', 'stderr': ''}
F03 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file2/file-door/project/jobs/subject.py'\n"}
F03 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file2/file-door/project/jobs/subject.py'\n"}
xF04 PC {'code': 0, 'job': 'infra.run', 'stdout': 'W0_MARKER F04 infra.run\n', 'stderr': ''}
F04 PW {'code': 0, 'job': 'infra.run', 'stdout': 'W0_MARKER F04 infra.run\n', 'stderr': ''}
F04 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file3/file-door/project/jobs/subject.py'\n"}
F04 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file3/file-door/project/jobs/subject.py'\n"}
xF05 PC {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F05 ops.run\n', 'stderr': ''}
F05 PW {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F05 ops.run\n', 'stderr': "Plugin 'ai-pydantic' took 64ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\n"}
F05 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file4/file-door/project/jobs/subject.py'\n"}
F05 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file4/file-door/project/jobs/subject.py'\n"}
xF06 PC {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F06 ops.db.run\n', 'stderr': ''}
F06 PW {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F06 ops.db.run\n', 'stderr': ''}
F06 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file5/file-door/project/jobs/subject.py'\n"}
F06 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file5/file-door/project/jobs/subject.py'\n"}
xF07 PC {'code': 0, 'job': 'infra.aws.run', 'stdout': 'W0_MARKER F07 infra.aws.run\n', 'stderr': ''}
F07 PW {'code': 0, 'job': 'infra.aws.run', 'stdout': 'W0_MARKER F07 infra.aws.run\n', 'stderr': ''}
F07 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file6/file-door/project/jobs/subject.py'\n"}
F07 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file6/file-door/project/jobs/subject.py'\n"}
xF08 PC {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F08 ops.run\n', 'stderr': ''}
F08 PW {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F08 ops.run\n', 'stderr': ''}
F08 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file7/file-door/project/jobs/subject.py'\n"}
F08 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file7/file-door/project/jobs/subject.py'\n"}
xF09 PC {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F09 ops.db.run\n', 'stderr': ''}
F09 PW {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F09 ops.db.run\n', 'stderr': ''}
F09 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file8/file-door/project/jobs/subject.py'\n"}
F09 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file8/file-door/project/jobs/subject.py'\n"}
xC01 PC {'code': 0, 'job': 'postgres.start-up', 'stdout': 'W0_MARKER C01 postgres.start-up configured-C01\n', 'stderr': ''}
C01 PW {'code': 0, 'job': 'postgres.start-up', 'stdout': 'W0_MARKER C01 postgres.start-up configured-C01\n', 'stderr': ''}
C01 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'postgres' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file9/file-door/project/jobs/subject.py'\n"}
C01 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'postgres' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file9/file-door/project/jobs/subject.py'\n"}
xC02 PC {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C02 db.start-up configured-C02\n', 'stderr': ''}
C02 PW {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C02 db.start-up configured-C02\n', 'stderr': ''}
C02 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file10/file-door/project/jobs/subject.py'\n"}
C02 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file10/file-door/project/jobs/subject.py'\n"}
xC03 PC {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C03 ops.db.start-up configured-C03\n', 'stderr': ''}
C03 PW {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C03 ops.db.start-up configured-C03\n', 'stderr': "Plugin 'functualize-http' took 61ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\n"}
C03 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file11/file-door/project/jobs/subject.py'\n"}
C03 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file11/file-door/project/jobs/subject.py'\n"}
xC04 PC {'code': 0, 'job': 'infra.postgres.start-up', 'stdout': 'W0_MARKER C04 infra.postgres.start-up configured-C04\n', 'stderr': ''}
C04 PW {'code': 0, 'job': 'infra.postgres.start-up', 'stdout': 'W0_MARKER C04 infra.postgres.start-up configured-C04\n', 'stderr': "Plugin 'functualize-http' took 72ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\n"}
C04 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file12/file-door/project/jobs/subject.py'\n"}
C04 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file12/file-door/project/jobs/subject.py'\n"}
xC05 PC {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C05 db.start-up configured-C05\n', 'stderr': "Plugin 'functualize-http' took 50ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\n"}
C05 PW {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C05 db.start-up configured-C05\n', 'stderr': ''}
C05 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file13/file-door/project/jobs/subject.py'\n"}
C05 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file13/file-door/project/jobs/subject.py'\n"}
xC06 PC {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C06 ops.db.start-up configured-C06\n', 'stderr': ''}
C06 PW {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C06 ops.db.start-up configured-C06\n', 'stderr': ''}
C06 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file14/file-door/project/jobs/subject.py'\n"}
C06 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file14/file-door/project/jobs/subject.py'\n"}
xC07 PC {'code': 0, 'job': 'infra.aws.postgres.start-up', 'stdout': 'W0_MARKER C07 infra.aws.postgres.start-up configured-C07\n', 'stderr': ''}
C07 PW {'code': 0, 'job': 'infra.aws.postgres.start-up', 'stdout': 'W0_MARKER C07 infra.aws.postgres.start-up configured-C07\n', 'stderr': ''}
C07 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file15/file-door/project/jobs/subject.py'\n"}
C07 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file15/file-door/project/jobs/subject.py'\n"}
xC08 PC {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C08 db.start-up configured-C08\n', 'stderr': ''}
C08 PW {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C08 db.start-up configured-C08\n', 'stderr': ''}
C08 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file16/file-door/project/jobs/subject.py'\n"}
C08 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file16/file-door/project/jobs/subject.py'\n"}
xC09 PC {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C09 ops.db.start-up configured-C09\n', 'stderr': ''}
C09 PW {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C09 ops.db.start-up configured-C09\n', 'stderr': ''}
C09 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file17/file-door/project/jobs/subject.py'\n"}
C09 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-6/test_grouping_project_and_file17/file-door/project/jobs/subject.py'\n"}
x
1 passed, 17 xfailed in 169.29s (0:02:49)
```

### Supplemental declarations

`timeout 570 uv run pytest -q -s --no-header tests/surfaces/test_script_class_job_door.py -k 'dual_node or bare_and_none'`

```text
...
3 passed, 18 deselected in 8.34s
```

### Selected immutable parent witnesses

`timeout 570 uv run pytest -q -rs --no-header tests/surfaces/test_job_identity_parity.py::test_class_method_script_cell tests/surfaces/test_job_identity_parity.py::test_refusal_cells_refuse tests/execution/test_lazy_materialization.py::TestInvokeByCallableEntryPoint tests/cli/test_class_job_acceptance.py::TestTheReceiver::test_start_reads_the_group_section`

```text
x....s                                                                   [100%]
=========================== short test summary info ============================
SKIPPED [1] tests/cli/test_class_job_acceptance.py:212: restricted to surface(s) ['func']
4 passed, 1 skipped, 1 xfailed in 5.70s
```

### Final current-test selection

After the class config and additional assertions were complete, the entire new surface file ran with `timeout 570 uv run pytest -q -s --no-header tests/surfaces/test_script_class_job_door.py`. The 72 observation rows and three supplemental cases below are the task-ready test version.

```text
F01 PC {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
F01 PW {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
F01 FC {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
F01 FW {'code': 0, 'job': 'run', 'stdout': 'W0_MARKER F01 run\n', 'stderr': ''}
.F02 PC {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F02 ops.run\n', 'stderr': ''}
F02 PW {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F02 ops.run\n', 'stderr': ''}
F02 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file1/file-door/project/jobs/subject.py'\n"}
F02 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file1/file-door/project/jobs/subject.py'\n"}
xF03 PC {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F03 ops.db.run\n', 'stderr': ''}
F03 PW {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F03 ops.db.run\n', 'stderr': ''}
F03 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file2/file-door/project/jobs/subject.py'\n"}
F03 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file2/file-door/project/jobs/subject.py'\n"}
xF04 PC {'code': 0, 'job': 'infra.run', 'stdout': 'W0_MARKER F04 infra.run\n', 'stderr': ''}
F04 PW {'code': 0, 'job': 'infra.run', 'stdout': 'W0_MARKER F04 infra.run\n', 'stderr': ''}
F04 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file3/file-door/project/jobs/subject.py'\n"}
F04 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file3/file-door/project/jobs/subject.py'\n"}
xF05 PC {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F05 ops.run\n', 'stderr': ''}
F05 PW {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F05 ops.run\n', 'stderr': "Plugin 'substrate-sqlite' took 574ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\nPlugin 'flow-viz' took 54ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\nPlugin 'functualize-http' took 356ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\nPlugin 'ai-pydantic' took 62ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\n"}
F05 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file4/file-door/project/jobs/subject.py'\n"}
F05 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file4/file-door/project/jobs/subject.py'\n"}
xF06 PC {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F06 ops.db.run\n', 'stderr': ''}
F06 PW {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F06 ops.db.run\n', 'stderr': "Plugin 'functualize-http' took 60ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\n"}
F06 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file5/file-door/project/jobs/subject.py'\n"}
F06 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file5/file-door/project/jobs/subject.py'\n"}
xF07 PC {'code': 0, 'job': 'infra.aws.run', 'stdout': 'W0_MARKER F07 infra.aws.run\n', 'stderr': ''}
F07 PW {'code': 0, 'job': 'infra.aws.run', 'stdout': 'W0_MARKER F07 infra.aws.run\n', 'stderr': ''}
F07 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file6/file-door/project/jobs/subject.py'\n"}
F07 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file6/file-door/project/jobs/subject.py'\n"}
xF08 PC {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F08 ops.run\n', 'stderr': ''}
F08 PW {'code': 0, 'job': 'ops.run', 'stdout': 'W0_MARKER F08 ops.run\n', 'stderr': ''}
F08 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file7/file-door/project/jobs/subject.py'\n"}
F08 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file7/file-door/project/jobs/subject.py'\n"}
xF09 PC {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F09 ops.db.run\n', 'stderr': ''}
F09 PW {'code': 0, 'job': 'ops.db.run', 'stdout': 'W0_MARKER F09 ops.db.run\n', 'stderr': ''}
F09 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file8/file-door/project/jobs/subject.py'\n"}
F09 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file8/file-door/project/jobs/subject.py'\n"}
xC01 PC {'code': 0, 'job': 'postgres.start-up', 'stdout': 'W0_MARKER C01 postgres.start-up configured-C01\n', 'stderr': ''}
C01 PW {'code': 0, 'job': 'postgres.start-up', 'stdout': 'W0_MARKER C01 postgres.start-up configured-C01\n', 'stderr': ''}
C01 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'postgres' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file9/file-door/project/jobs/subject.py'\n"}
C01 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'postgres' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file9/file-door/project/jobs/subject.py'\n"}
xC02 PC {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C02 db.start-up configured-C02\n', 'stderr': ''}
C02 PW {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C02 db.start-up configured-C02\n', 'stderr': ''}
C02 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file10/file-door/project/jobs/subject.py'\n"}
C02 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file10/file-door/project/jobs/subject.py'\n"}
xC03 PC {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C03 ops.db.start-up configured-C03\n', 'stderr': "Plugin 'functualize-http' took 50ms to load (budget: 50ms). Consider deferring heavy imports to __call__() or first use.\n"}
C03 PW {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C03 ops.db.start-up configured-C03\n', 'stderr': ''}
C03 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file11/file-door/project/jobs/subject.py'\n"}
C03 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file11/file-door/project/jobs/subject.py'\n"}
xC04 PC {'code': 0, 'job': 'infra.postgres.start-up', 'stdout': 'W0_MARKER C04 infra.postgres.start-up configured-C04\n', 'stderr': ''}
C04 PW {'code': 0, 'job': 'infra.postgres.start-up', 'stdout': 'W0_MARKER C04 infra.postgres.start-up configured-C04\n', 'stderr': ''}
C04 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file12/file-door/project/jobs/subject.py'\n"}
C04 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file12/file-door/project/jobs/subject.py'\n"}
xC05 PC {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C05 db.start-up configured-C05\n', 'stderr': ''}
C05 PW {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C05 db.start-up configured-C05\n', 'stderr': ''}
C05 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file13/file-door/project/jobs/subject.py'\n"}
C05 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file13/file-door/project/jobs/subject.py'\n"}
xC06 PC {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C06 ops.db.start-up configured-C06\n', 'stderr': ''}
C06 PW {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C06 ops.db.start-up configured-C06\n', 'stderr': ''}
C06 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file14/file-door/project/jobs/subject.py'\n"}
C06 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file14/file-door/project/jobs/subject.py'\n"}
xC07 PC {'code': 0, 'job': 'infra.aws.postgres.start-up', 'stdout': 'W0_MARKER C07 infra.aws.postgres.start-up configured-C07\n', 'stderr': ''}
C07 PW {'code': 0, 'job': 'infra.aws.postgres.start-up', 'stdout': 'W0_MARKER C07 infra.aws.postgres.start-up configured-C07\n', 'stderr': ''}
C07 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file15/file-door/project/jobs/subject.py'\n"}
C07 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'infra' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file15/file-door/project/jobs/subject.py'\n"}
xC08 PC {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C08 db.start-up configured-C08\n', 'stderr': ''}
C08 PW {'code': 0, 'job': 'db.start-up', 'stdout': 'W0_MARKER C08 db.start-up configured-C08\n', 'stderr': ''}
C08 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file16/file-door/project/jobs/subject.py'\n"}
C08 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'db' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file16/file-door/project/jobs/subject.py'\n"}
xC09 PC {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C09 ops.db.start-up configured-C09\n', 'stderr': ''}
C09 PW {'code': 0, 'job': 'ops.db.start-up', 'stdout': 'W0_MARKER C09 ops.db.start-up configured-C09\n', 'stderr': ''}
C09 FC {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file17/file-door/project/jobs/subject.py'\n"}
C09 FW {'code': 1, 'job': None, 'stdout': '', 'stderr': "Error: Function 'ops' not found in module '/tmp/multica-codex-warm-316656618/tmp/pytest-of-ubuntu/pytest-16/test_grouping_project_and_file17/file-door/project/jobs/subject.py'\n"}
x...
4 passed, 17 xfailed in 153.77s (0:02:33)
```
