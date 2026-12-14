# Reconciled repair checkpoint

Repository-native Execute, Wave 8 continuation, under the Option D amendment in `tasks.md`. This is a partial implementation checkpoint. The historical parent and child evidence remains available at its original revisions.

| Input | Exact SHA |
| --- | --- |
| Parent input | `4ddbef7319de66764d0cc01b2c584362ae8f7ab7` |
| Child input | `760c59cfe95e8680f971d8801722e270939b1af5` |
| Parent-first unrepaired merge | `b0c7a71ff614f6d8fa407e8af0c9a33b5103a5cf` |
| Authorized implementation base | `eaccc5cc77a0602c3120b7a897d595c245436939` |
| Plugin reference for the pending disposable rerun | `6565840588504753d495483d3a9523ff1979751f` |

## Reference alignment

Resolved the current F1RB manifest live before implementation. Edition 12 at reference commit `74d6fd13c7186ae8a7b400c65e25097f2cfe9819` pins reading blob `d8350a15aa4f3340a410942b2e419d0c9157691a`, which matched the downloaded edition. Chapter 03 flexible placement and explicitly consumed group owners are aligned with 8.3 and R4. Chapter 05 catalog metadata, one preparation and stale-context validation are aligned with Q2. The app epoch is a derived implementation choice. Chapter 07 retains hard refusal and redaction for unreadable credentials, with the direct app envelope still under owner decision. Chapter 08 retains no attempts or inherited authority before successful preparation. Chapter 10 covers the terminal ownership model; host switching remains a separate 0.6.0 obligation. No reference revision is required for the implemented slice.

## Verified checkpoints

- **8.3** `b855617aee9cbc29d04c364df201644c1cb6f50e`. The pinned fixture failed step 6 with actual exit 0. The updated command checks `env      = prod` with exit 0. The sibling still refuses with exit 2 and its current `No such option: --region` diagnostic. The unrelated ungrouped control still passes. The focused shell scenario passed all eight steps. Restoring only the step 6 refusal expectation gave exit 1, and restoring the fix gave exit 0.
- **8.4** `fce978a5533d47ddc4641b8046127258f3b6a920` plus type-only `1be8e77db1bc5b75d367f438edece99ea99d13ce`. The new normal `app.execute(request_for(...))` witness initially returned success after registration. With an app-owned generation and a fresh read at token consumption, it returned `prepared_token_invalid`, emptied the token store, read and prompted once, evaluated the default once and left the body uncalled. A fresh call read the new source value exactly once. Stable, no-op refresh, failed refresh with the existing catalog installed, duplicate registration and cold/warm lazy controls passed. Single-site reuse of the preparation generation made the witness red, then restoration returned it to green. The binding, eager boot, workflow and effect recovery, facade and API selection returned 462 passes and one skip.
- **R1** `83daeb19fe31f277dc4d5f71f3bf1abc8dad8e5c`. Both duplicated-prefix cases, both absent enum-choice cases and the first narrow matrix case reproduced. Typed positional argument help shares the effective contract with Click-free projection. The slow help oracle checks actual rendered labels and metadata. The bounded command paths, parameter types and matrix rows 5 eager and 6 postponed-annotations returned 58 passes, eight skips and two R2 deselections. Duplicating the prefix and suppressing the argument rows independently made their selected witnesses red. The restored probes passed.
- **R2** `2cc3c01e943b1274205e0388b92ab37de1f515b9`. Reproduced the exact legacy wording and lost declaration findings, plus `PT1H` conversion and missing-input envelope cases. The CLI reports both the independently known declaration and argv errors for a refused job. Typed date diagnostics still identify the parameter and type, and TUI ISO duration conversion uses the same validation authority as binding. The bounded CLI and slow matrix selection returned 67 passes and two skips. Suppressing the declaration finding and bypassing ISO duration conversion independently failed and passed on restoration.
- **R3** `01daa6409918a92107b15522800252f819041f1b`. The AST hygiene rejection and real PTY Ctrl-C traceback both reproduced. Raw terminal diagnostics avoid reentering the broken log handler and omit user content. The entry point exits 130 on interruption. Six TUI/PTY tests passed. Removing the log diagnostic and re-raising the interrupt made their respective witnesses fail and pass after restoration.


- **R4 checkpoint** `eb7391643a36870d741e12e0646f1b98f9c68c2b`. The ordered integration and completion reproduction recorded an injected class's `_group.py` from the preceding project's directory while the current group's metadata named its own `_group.py`. The discovery import scopes the conflicting sibling group module while it extracts descriptors. Qualified ownership and ambiguity matching did not change. The four focused project/app and cold/warm projection cases passed. Disabling the scoping caused the three reproduced ownership failures and gave four passes after restoration. Dependency execution and both freshness lookups now pass only shared owner/field values to upstreams. The force and freshness composition witness passed for both app and `func`, and the separately bounded broad composition selection reached its limit. An additional mixed-project runtime control returned `first` for the first cold app, `second` for the second cold app, then incorrectly returned `first` for the warm second app. The warm loader in `_discovery/lazy_wrapper.py::_import_real_function` switches the job module but leaves the sibling alias shared. That file is outside R4’s allowlist. R4 remains open for the scope decision and a green warm runtime witness.

## Reproduction commands

Commands ran from the reconciled checkout with `TERM=xterm-256color`, the frozen all-extras/all-packages environment, and isolated test scratch paths. The original matrix records remain the source for the outstanding complete selections.

```sh
uv run --no-sync python .agents/skills/doc-verify/scripts/run-scenario examples/docs/scenarios/k-group-options.toml --engine shell --allow-skips
uv run --no-sync pytest -q --no-header tests/engine/test_binding_door.py tests/app/test_eager_boot_provider.py tests/workflow/test_input_preparation_walk.py tests/workflow/test_effecting_recovery.py tests/test_facade_loc_limits.py tests/test_public_api_surface.py
uv run --no-sync pytest -q --no-header --run-slow tests/cli/test_command_path_surface.py tests/cli/test_parameter_types.py 'tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows5-eager]' 'tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows6-pep563]' -k 'not test_it_names_the_parameter_and_the_expected_form'
uv run --no-sync pytest -q --no-header --run-slow tests/cli/test_invalid_call_rendering.py tests/cli/test_handle_group_integration.py tests/cli/test_parameter_types.py 'tests/surfaces/test_parameter_surface_parity.py::test_every_surface_follows_the_rows_verdict[rows1-eager]'
uv run --no-sync pytest -q --no-header --run-slow tests/_cli/test_exception_hygiene_regression.py tests/_cli/test_job_execution_thread_worker.py tests/e2e/test_interactive.py::TestSignalHandling::test_ctrl_c_exits_cleanly tests/surfaces/test_script_class_job_door.py::test_tui_live_submission_uses_shared_preparation_post_64
uv run --no-sync pytest -q --no-header tests/integration/test_surface_feature_matrix.py tests/pipeline/test_completions_data.py -k 'test_the_flag_reaches_the_job or test_cold_and_warm_projection_parity_without_click_imports_or_eval or test_extract_completion_data_cold_and_warm_zero_click'
uv run --no-sync pytest -q --no-header examples/standalone/composition_lab/tests/test_composition_lab_e2e.py -k test_force_overrides_freshness
```

## Remaining gates

R5 CLI and direct app baselines reproduced. The direct app envelope stays held for owner disposition. R6 reproduced 15 failures, including the old in-memory scope assertion. Strict MkDocs reproduced three broken relative ADR links in R7. The graph probe reported source content changed since the recorded build. R8's frozen skill-router gate stays held for owner disposition. No historical baseline was overwritten.

Task 8.2 remains unchecked. The full combined AC-1–14, G8/G9, disposable pinned Bitwarden, all child obligations, 21 historical probes and exact-head CI acceptance remain part of the final gate. The consolidated independent author-aware cross-family review still needs its dedicated Wave 4 section, followed by separate QA on the same final head.

## Recovery checkpoints

The prior worktree held the implementation checkpoints when the remote was still at the approved plan. The recovery fast-forwarded the reconciled branch through the verified checkpoints in order. The pinned parent and child branches and historical evidence stayed at the recorded inputs. The current F1RB manifest still resolves to edition 12 at `74d6fd13c7186ae8a7b400c65e25097f2cfe9819`.

| Row | Checkpoint and evidence |
| --- | --- |
| R4 | The mixed-project warm runtime control still reproduces `first` on the second app’s warm boot. The second app’s cold boot returns `second`. The existing warm loader in `_discovery/lazy_wrapper.py` is outside the repair allowlist. Scoped approval for that loader and its existing regression test is pending. |
| R5 CLI | `2d78bb3d7d11cf246581259c4caaa4b05d748b53`. The focused baseline gave three failures at exit 2 with missing-input diagnostics. CLI preparation now preserves the typed vault refusal and rejects legacy inline provider declarations before a stronger source can hide them. The scoped CLI plus preparation selection had 23 passes and one historical xfail; the inline declaration test independently passed with zero provider calls. Both source mutations returned red, then green after restoration. The pinned loopback AWS wrong-key fixture passed on Python 3.11, 3.12 and 3.13 with provider-contact assertions intact. The direct application envelope remains open for its owner disposition. |
| R6 | `06338ea044d0c5dc1c7b7e9e6a592089627ee86e`. Reproduced the stale missing-input wording, the obsolete terminal probe and the old in-memory scope assertion. Fifteen affected tests passed. The test probes the current console collector and verifies the actual pipe sentinel after refusal. The effecting-workflow witness verifies no in-memory or durable scope, no attempt calls and no body. Restoring the old wording and supplying a valid workflow launch independently turned their tests red, with both green on restoration. |
| R7 docs build | `e374d2fe957eb34ecf026d8b2ca1e0228a17b9db`. Strict MkDocs reproduced three broken links. All three now point at the same accessible, pinned ADR. Restoring one invalid link reproduced the warning and strict exit 1. Its restoration returned the build to green. End-to-end documentation acceptance still includes the full fast suite, with the frozen skill-router disposition pending. |
| R8 frozen gate | The exact lock witness returned `CorpusError`. Observed digest `c93f63c6ec581c8e8ba21a77d165c25cb7c8ce97320ac42b8563af6cbbf27cae` differs from frozen digest `0926d53b37307c6db89ac2a998a31c9edb473dbece7f016958a8f3008e0073c3`. The frozen corpus, lock and gate retain their original contents. |

## Recovered combined verification

The executable source for the selections below is pinned at `e374d2fe957eb34ecf026d8b2ca1e0228a17b9db`. The graph refresh and evidence commit change graph and spec artifacts only. The historical `combined-proof.md` and `verification.md` contain the full argument lists for the G8/G9, mandatory 16-target host/input, lineage, legacy and child-obligation selections. Each rerun used Python 3.13 with the frozen all-extras/all-packages environment, including SQLite, and bounded timeouts. The exact source mutation worktree was detached at the same source revision with separate logs.

| Selection | Result |
| --- | --- |
| Parent G8 identity parity and G9 lazy materialization | 52 passed, 1 intentional surface skip. C-01 ran canonically on cold and warm boots, bare selection refused, and source-less lookup and ambiguity passed. |
| Mandatory 0.5.0 host/input selection | 625 passed, 1 intentional surface skip, 1 historical exception-string xfail. Includes live request lineage, stale token disposal, collector ownership, replay and attempt-zero cases through document and SQLite stores. |
| Parent host lineage | 190 passed, including the cold/warm non-live plugin prompt controls. The 0.6.0 switching and simultaneous-terminal cases stay separate. |
| Child 18-target obligation selection | 346 passed, 31 intentional surface skips, 1 historical xfail. The 16 slow parameter surface cold/warm pairs passed separately. |
| Legacy routing, configuration, completions, group vault and workflow | 214 passed, 14 intentional surface skips. The full R6 workflow and headless fixture suites passed 57 tests, with four Python forkpty warnings during PTY tests. |
| Disposable Bitwarden PR #154 | 1 passed, 9 deselected. The unchanged `single_file_mode` fixture at the pinned plugin SHA proved the synced identity and used the fake provider with zero provider contact on the read. The separate virtualenv used private HOME/XDG directories and no real credentials. |
| Shell docs and examples | All eight AC-12 group-option steps passed. Composition step 30 passed; step 34 failed with exit 2. A separate `func lab --strict release` returned `Group option '--strict' was supplied but is not accepted by 'lab.release'.` The workflow declares no consumer for that flag. The approved unused-flag refusal stays in force. The composition fixture or example requires a scoped owner decision. The full examples selection returned 291 passes and the two held direct-app keyring exception failures. |
| Historical source mutations | All 21 selected witnesses failed under their individual mutations and passed after byte-for-byte restoration, including M10's actual project/file PTY collector probe. |
| Graph finalizer and freshness | `b87bda71a201cc13d551a54901f3c3f29f1b9e6b` refreshes only the two tracked graph outputs. `uv run --no-sync python scripts/index-preflight.py . --checks graph --mode gate` passed at fingerprint `fe252eb18142`. Substituting the old `graph.json` alone made the gate report stale, and restoring it returned it to fresh. |

### Parent acceptance at the recovered source

| Parent rows | Measured witnesses |
| --- | --- |
| AC-1–3 | Project and file produce the same recorded identity, including canonical multiword and retired-selector cases. |
| AC-4 | G8 executes the route from the project parent, subdirectory and unrelated CWD and checks the registered site, including symlink and dot-dot routes. |
| AC-5–6 | Loose-file and PEP 723 controls, grouped jobs and C-01 class methods pass; bare class selection still refuses. |
| AC-7 | G8 O-01 asserts the actual environment result `k1`, O-04 asserts TOML result `k2`, and O-02 keeps the qualified error and environment hint. |
| AC-8–10 | Collision and byte-copy identity, same-file peer invocation and G9 source-less lookup and ambiguity pass. |
| AC-11 | G8 compares actual runs, invocations and adapter decisions against the independent identity table, including completions, hooks, events and freshness. |
| AC-12 | Strict MkDocs and group-option fixture pass. Overall shell-documentation acceptance stays open on composition step 34 and the contribution scenario's full fast-tier gate. |
| AC-13 | Disposable unchanged Bitwarden journey passes at the pinned plugin source. |
| AC-14 | Parent dotted/bare refusals remain. The approved canonical file listing and retired-selector replacements pass and create no run. |

The internal Wave 4 commits `8a4747769a618e95eb0d300f06d09832ed983879` and `452348a72acab481a26cc1c80d5bc9924a351027` remain ancestors. The later independent review must cover the range from `868f0e0cd2f35e7074f3fea1716ea24c646d35a7`, include its dedicated Wave 4 section, and be followed by a separate QA on the same final head. The R4 warm ownership, R5 app envelope, R7 composition step and R8 frozen gate keep 8.5 and 8.2 open. Hosted fast/full verification is part of the exact-tip CI dispatch.

## Owner-decided repairs and final combined verification (2026-12-14)

Owner decisions of 2026-12-14T09:06Z closed the four held gates (decided rows D-R4, D-R5, D-composition and D-R8 in `tasks.md`, recorded at `e3b7b0dc`). Dispatch base `38781cb7f57154454c32faee768946a3c311c5d9`; pinned inputs unchanged (parent `4ddbef73`, child `760c59cf`). Each row: failing-first witness, committed green change, one deliberate mutation, restoration.

| Row | Commit | Failing first | Red/restore | Q1 legacy selection |
| --- | --- | --- | --- | --- |
| D-R4 warm and cold workspace isolation | `6d7e2d30` | `tests/test_lazy_wrapper.py`: loader witness (`first`→`first` on the second root) and the real mixed-project control (`['first','first','first']`) | warm loader keeps the foreign sibling → both witnesses red; discovery keeps it → control red; both restored green | discovery, execution, lazy materialization, R4 nodes, composition lab: 2612 passed, 84 skipped |
| D-R5 typed boundary for direct callers | `7414e29d` | the 4 held nodes (inline declaration `ValueError`, wrong-key `VaultEntryUnreadableError`, locked/absent keyring) passed with no test edit once direct `app.execute` resolves strictly | direct door lenient again → 4 red; restored 6 passed | vault CLI/e2e/keyring, group vault, headless refusal, config, engine, secrets lab: 2039 passed, 120 skipped, 1 xfail; AWS wrong-key journey 9 passed against the pinned floci emulator (Python 3.13) |
| 8.4 legacy-gate repair (in 8.4's/R5's `_app/boot.py`) | `e1af4215` | `tests/engine/test_class_job_receiver.py` 11 failed at the dispatch base: registration called the app facade, which a registration over the registries alone does not have | facade call restored → 11 red; repair restored → 11 passed | binding door with the Q2 witnesses: 374 passed, 1 skipped |
| D-composition | `06d9fd41` | `n-composition.toml` step 34: `Group option '--strict' ... not accepted by 'lab.release'` | removing the workflow's `LabOptions` consumer → step red; restored green | full scenario 39/39 steps; lab e2e 52 passed; `func lab --strict parse` still refuses (exit 2), guard unchanged |
| D-R8 versioned freeze | `dd74b74f` | v2 live lock test `CorpusError` (observed `c93f63c6…`, frozen `0926d53b…`) | v3 lock catalog digest altered → v3 test red; one v2 byte appended → historical pin red; both restored | skill-router suite 166 passed; v2 files byte-identical (sha256 recorded in the test) |
| R8 graph refresh | `6a9778d7` | — | — | native finalizer committed only `graph.json` and `GRAPH_REPORT.md`; gate fresh at fingerprint `1dd75004db08` |

### Final combined verification at source head `6a9778d7968a` (Python 3.13, frozen all-extras environment, `TERM=xterm-256color`)

| Selection | Result |
| --- | --- |
| Parent G8/G9 identity parity, lazy materialization, single-file routing, app output/prompt-gate surfaces, env-name parity, child grouping | 169 passed, 15 intentional surface skips |
| Mandatory 0.5.0 host/input selection (16 targets) | 625 passed, 1 intentional skip (eager `FromJob[...]`), 1 historical Wave 0 xfail |
| Parent host lineage | 190 passed |
| Child 18-target obligation suite plus completions, group vault and CLI/workflow parity | 411 passed, 31 intentional surface skips, 1 historical xfail |
| Disposable Bitwarden PR #154 at `6565840588504753d495483d3a9523ff1979751f` | 1 passed, 9 deselected (`--runxfail -k single_file_mode`, isolated virtualenv on this combined core, private HOME/XDG, fake provider, no credentials) |
| 21 historical source mutations (M1–M16, A14, host-lineage, host-request, file-class, config-hint) | every probe red on its named witness and green after byte-exact restoration |
| Shell documentation scenarios | 23 of 24 files run per file, 0 failing steps (k-group-options 9, n-composition 39, l-secrets 8, p-remote-vault 11, r-hosting-guide 12, …). `j-dev-contrib` runs the full fast tier, which exceeds one bounded local call; its verdict is the exact-head CI `doc-verify` job |
| Examples | 293 passed |
| Strict MkDocs | built without warnings |
| Static | ruff, ruff format (1906 files), mypy (434 files), 7/7 import contracts, `git diff --check`, index gate fresh |
| Dead-code delta `38781cb7..6a9778d7` | `NEW_DEAD: 0  TESTS_ONLY: 0` |

The full fast and full test tiers and the AWS fixture matrix on Python 3.11/3.12 run in exact-head CI. `spec-artifacts-cleared` is expected red while spec artifacts remain (cleanup is a separate owner-approved step). The PR #159 host switch and concurrent terminals stay a later 0.6.0 obligation.
