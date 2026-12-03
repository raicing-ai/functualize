## Tasks — single-file job identity

**Authority:** `shape.md` at `f2155c0010861ac7cfb9c80721e8bb9584f60b26`; confirmed `spec.md`/`contracts.md` at `8a392379661dcaffc1639627aa39282275e2a5e0`; architecture in `plan.md`. Execute only after member review of this task graph and the plan's `## Surviving smells`. Each checkbox requires a committed change and the named evidence; Wave N+1 waits for every Wave N checkbox. `[F]` is the allowed file set; tests may write private temporary projects outside the repository. No production edit belongs to Wave 0.

### Wave 0 — falsify on the unfixed base

- [ ] **0.1 G8 declaration, probe, matrix and baseline.** Inputs: shape §11 G8, spec B1–B9/AC-11, contracts C2/C5, the existing `tests/surfaces/_parity_project.py` and `_parity_probe.py` pattern, `tests/group_options/test_combination_matrix.py`, `tests/plugins/test_three_doors_agree.py`, `tests/conftest.py::cli_run`. [F] `tests/surfaces/_job_identity_project.py`, `tests/surfaces/test_job_identity_parity.py`, `.spec/features/single-file-job-identity/matrix/unfixed-g8.md`. Generate one project from a declaration table; record all valid door × cwd × location × job-shape × collision × cold/warm × observable cells listed in shape §11, and give every invalid pairing an unreachable reason. Subprocess doors use the real `func`, a fresh `HOME` and all three XDG roots; in-process doors use `cli_run`. A probe emits C2 observables; assert the env variable that resolves, not merely its hint. Keep one final oracle/comparison over the collected matrix. Assert refusals by exact text. Mark the known class-method cell strict xfail with MCH-343. Run against the **unfixed** `8a392379` source before any production edit, using bounded test slices if needed to respect the 600-second local cap, and write the actual command, source SHA, complete red output, cell classification and timing to `unfixed-g8.md`. Every red cell outside gaps 0–3 and D1 requires a filed Multica issue plus a strict xfail naming its key in the matrix **in this task**; update spec §6's per-cell issue table if one is found. Do not silently widen this fix. Dependencies: none. Completion: a committed G8 and baseline red record; AC-1–AC-9's known gaps are red, G8 covers all axes, every other red has a filed issue/strict xfail, no cell is unclassified. This task remains unchecked if the matrix or classification is incomplete.

- [ ] **0.2 G9 entry-point regression and baseline.** Inputs: shape §5 lazy fallback/G9, contracts C3, `tests/execution/test_lazy_materialization.py::TestInvokeByCallableFallback`, `_discovery/providers.py`'s `<entry_point>` descriptor. [F] `tests/execution/test_lazy_materialization.py`, `.spec/features/single-file-job-identity/matrix/unfixed-g9.md`. Add a test that `invoke(imported_fn)` resolves one still-lazy entry point without materializing it, and that two matches raise the existing `AmbiguousJobError`. Run it against the **unfixed** source and record command/SHA/full output; expected green, as measured in the approved shape. Dependencies: none. Completion: committed G9 and green baseline, with the proxy still lazy. This is a regression gate, not a reason to change `Invoke`'s base resolver.

**Wave-0 checkpoint:** both tasks must be checked, the baseline output committed, and the G8 non-scope reds filed/xfail-marked before Wave 1. `tasks.md`/`spec.md` may change only to record newly filed issues and their strict xfails; the confirmed behavior itself does not change. If a red cell disproves the spec's premise or decomposition, stop Execute and return to Specify/Plan for member confirmation rather than planning around it. The PEP 723 `maybe_delegate_to_uv` row gets an explicit measured disposition here.

### Wave 1 — shared site rule

- [ ] **1.1 Foundation identity helper.** Inputs: G8 red cells; shape §5; `JobDescriptor` in `_types/descriptors.py`; `normalize_name` in `_types/naming.py`. [F] `src/functualize/_primitives/job_identity.py`, `tests/discovery/test_class_identity.py`. Add a pure helper for real-source classification, unwrapped callable site, descriptor site, and the three-step identity decision. Use resolved paths, Python name and owner class; never descriptor `.function` or module spelling. No mutable global, peer import or new `FunctualizeApp` API. Tests cover a same-file duplicate import, symlink/`..`, lazy descriptor without `.function`, different-file copy, group/canonical spelling and ambiguity-preserving site comparisons. Dependencies: 0.1, 0.2. Completion: those focused tests pass and S1/S2/S3 would turn their named G8 rows red; `uv run lint-imports` keeps 7/7.

### Wave 2 — discovery reuse

- [ ] **1.2 Reuse the one source-marker and site projection in discovery.** Inputs: 1.1 helper and `_discovery/collisions.py::claim_order`/`_PROVENANCE_MARKERS`. [F] `src/functualize/_discovery/collisions.py`, `tests/discovery/test_class_identity.py`. Move the marker set to the helper and import it here; make claimant site projection consistent while preserving existing deterministic sort order and all existing collision diagnostics. No second marker literal list. Dependencies: 1.1. Completion: `tests/discovery/test_class_identity.py` and collision tests pass cold and warm; `lint-imports` remains 7/7. This task is serialized after 1.1 because the test file and helper are producer/consumer.

### Wave 3 — script name facade

- [ ] **2.1 Resolve spelling and expose the CLI-facing facade.** Inputs: 1.2; `app/utils.py::import_job`, `_discovery/naming.py::qualified_name`, `_types/naming.py::resolve_name`; `tests/test_import_job.py`. [F] `src/functualize/app/utils.py`, `tests/test_import_job.py`. Keep `import_job(path, function_name=None)` signature and listing semantics. For a supplied spelling, resolve only the imported file's own public jobs using the established normalization policy; map the selected canonical descriptor to its Python attribute; preserve the unknown-function message. Add a narrow non-`__all__` facade to the foundation identity helper for `_cli` without a new documented job-author API. Tests cover snake/canonical/camel, grouped declarations, PEP 723 spelling, unknown name and a private/imported function refusal. Dependencies: 1.2. Completion: AC-3 and selection portion of AC-5/6 pass, AC-14 text unchanged; S4 would turn canonical/camel rows red.

### Wave 4 — target and peer wiring

- [ ] **2.2 Wire target and peers to the same identity.** Inputs: 2.1 and Wave-0 record; `_cli/main.py::_handle_single_file` and `_register_single_file_peers`; `app/core.py::get_jobs`. [F] `src/functualize/_cli/main.py`, `tests/cli/test_single_file_name_collision.py`, `tests/cli/test_single_file_cwd_isolation.py`. Snapshot discovered descriptors before dynamic registration; decide target and every public peer by the shared site rule. Reuse an existing same-site descriptor and preserve its registered canonical name. Register a different-site collision under canonical `<stem>.<canonical>` and never skip a colliding peer. Keep project discovery, listing, unknown text and group refusals unchanged. Dependencies: 2.1. Completion: AC-1–AC-9 (except lazy callable fallback in 3.1) and AC-14 script regressions pass cold and warm; four existing collision tests remain green; S1–S3/S6 turn their specified G8 cells red after a committed baseline.

### Wave 5 — callable lookup

- [ ] **3.1 Match lazy real-file entries by site, source-less entries by metadata.** Inputs: 1.2, 2.2, contracts C3; `WiredInvoke._resolve_job_name` references in `__call__`, `schema`, parallel; G9. [F] `src/functualize/_engine/capabilities/invoke.py`, `tests/execution/test_lazy_materialization.py`, `tests/execution/test_get_job_fallback.py`. Preserve live identity/`__wrapped__` first. Use the existing engine host descriptor lookup, without materialization, for the real-file lazy pass; return one or raise existing `AmbiguousJobError` for several. Only source-less lazy registrations take the module/qualname pass, then unchanged `JobNotFoundError`. Do not change the base `Invoke` resolver. Dependencies: 2.2. Completion: AC-9/10 and G8 lazy cells green cold and warm; G9 remains green/unmaterialized; S5 and S7 each turn their named rows red.

### Wave 6 — user-facing records

- [ ] **4.1 Correct the script-door and invoke documentation.** Inputs: AC-12, B6/B7, the measured passages. [F] `docs/cli/modes.md`, `docs/guides/modes.md`, `contributor/architecture/developer-modes.md`. Replace the project-bypass claims at `modes.md:9/11` and `developer-modes.md:16,36`; explain the site-first then source-less fallback at `developer-modes.md:173`. Dependencies: 3.1. Completion: prose accurately states the project discovery and lookup rule and no longer claims the script door universally skips project setup.

- [ ] **4.2 Correct configuration prose and changelog.** Inputs: AC-12/B9, grouped-job G8 cells. [F] `docs/guides/configuration.md`, `CHANGELOG.md`. Correct row 11's “no project involved” claim. Add exactly one `[Unreleased]` entry naming the identities renamed by this change, the grouped-job env-prefix change and the need to re-sync old vault keys; do not generate the changelog. Dependencies: 3.1. Completion: AC-12 prose and changelog verified against behavior.

### Wave 7 — feature gate and sabotage checkpoint

- [ ] **4.3 Feature gate and sabotage checkpoint.** Inputs: completed 4.1/4.2, G8/G9, spec AC-1–AC-14 and S1–S7, contracts C1–C6. [F] `.spec/features/single-file-job-identity/matrix/verification.md`, `tests/surfaces/test_job_identity_parity.py`, `tests/execution/test_lazy_materialization.py` (tests only for a proved gap). Run bounded focused pytest groups for G8/G9, CLI collision, naming/env and engine; run Ruff check, Ruff format check, mypy and `uv run lint-imports`. Commit before each sabotage; restore only the deliberate sabotage after recording its red result. Record each AC and sabotage verdict, cold/warm reachability, exact command/SHA and any strict xfail issue. Verify the PR #154 Bitwarden journey on a branch carrying the fix (the PR owner removes its xfail there; no plugin edit in this branch). Trigger full CI as the tip tier and hand its URL to the Board Driver without waiting. Dependencies: 4.1, 4.2. Completion: every in-scope G8 cell green; refusals and unreachable reasons explicit; all seven sabotages red where specified; seven import contracts kept; any unresolved failure returns to the owning wave rather than checking this task.

### Handoff after Execute

The Board Driver receives the implementation result and arranges independent review/verification and the PR #154 xfail handoff. The final feature PR follows the repository's two-push spec-artifact clearing sequence after validation; this Plan phase creates no PR, merges nothing and changes no issue status.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["0.1", "0.2"]},
    {"id": 1, "tasks": ["1.1"]},
    {"id": 2, "tasks": ["1.2"]},
    {"id": 3, "tasks": ["2.1"]},
    {"id": 4, "tasks": ["2.2"]},
    {"id": 5, "tasks": ["3.1"]},
    {"id": 6, "tasks": ["4.1", "4.2"]},
    {"id": 7, "tasks": ["4.3"]}
  ]
}
```
