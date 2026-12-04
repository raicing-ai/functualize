## Tasks — secrets-aws-tier-1 (remaining Execute work)

Pending tasks against confirmed `spec.md`/`contracts.md` at `4a856a35f7d123a8a1b2ba5869e85791bc6ce852` and approved `shape.md` at `9f74b81df432ea3dd552dc73e6803c3247a8838e`. Earlier implementation is already on this branch; historical green results in `research.md` do not close these new gates. No task below is complete. Paths below are relative to `plugins/credentials/functualize-secrets-aws/` unless prefixed with a repository directory. File scopes follow the measured symbol/search hits in `plan.md`.

### Wave 0 — red evidence and public claim

- [x] **P1. Pin empty-query refusal.** [F] `tests/test_reference.py`, `tests/test_reference_properties.py`, `tests/test_providers.py`. Inputs: B1/B8, C1/C2. Add a direct `parse_reference("prod/db?")` refusal and property coverage for a present empty query; call both public providers with such a reference while client creation is replaced by a fail-on-call sentinel. Gate: the focused new tests fail on the unchanged parser specifically for the missing empty-query refusal; record the red test names and traces without a secret. The green rerun belongs to P3. No AWS credentials.

- [x] **P2. Pin six read-only leak surfaces.** [F] `tests/test_harness.py`, `tests/test_journey.py`, `examples/vault_sync_journey/test_vault_sync_journey.py`. Inputs: B5/B9, C4. Add assertions requiring `status`, `list`, `inspect` each to yield a plain and JSON result at exit 0; a planted secret or credential sentinel in each result must make the scanner fail, and failure text must name only sentinel labels. Add journey and example assertions requiring the same helper plus stdout, stderr, logs and exception text at default/INFO. Preserve the DEBUG sync exception. Gate: the focused new assertions fail on the unchanged helper specifically because `inspect` is missing; record the red test names and traces without values. The six-surface green run belongs to P4.

- [x] **P0. Correct the public review claim.** [F] PR #155 body only. Inputs: B9, C4. Replace any claim that DEBUG `vault sync` is secret-free with the approved exception: botocore request headers and response bodies may expose secret values and an access-key ID. Gate: inspect the PR body and README wording together; no misleading clean-DEBUG claim remains. Evidence: PR body revision. No repository code edit.

Wave 0 evidence (unchanged parser and helper):

- P1: `pytest tests/test_reference.py tests/test_reference_properties.py tests/test_providers.py -q -k present_empty_query --tb=short` (from the plugin test paths) exited 1: four focused failures. The direct and property cases report `DID NOT RAISE InvalidReferenceError`; both public-provider cases report `AWS client reached before empty-query refusal` from the fail-on-call sentinel. The parser source is unchanged.
- P2: `pytest tests/test_harness.py -q -k all_six_read_only_vault_surfaces --tb=short` (from the plugin test path) exited 1: twelve focused failures. Every trace names missing `vault inspect` and `vault inspect --json` keys; no planted value appears in the trace. The shared helper is unchanged.
- P0: the existing PR body now states that DEBUG `vault sync` may expose secret values and an access-key ID through botocore request headers and response bodies, matching the package README. The public review claim was checked after the edit.

### Wave 1 — minimal source and shared harness

- [x] **P3. Reject an empty query before client creation.** [F] `src/functualize_secrets_aws/_reference.py`. Depends on P1. Inputs: B1/B8, C1/C2. A present `?` with zero entries raises `InvalidReferenceError`; existing empty/repeated/malformed override refusals and literal `+` stay intact. Gate: P1's red tests now pass, and `uv run pytest plugins/credentials/functualize-secrets-aws/tests/test_reference.py plugins/credentials/functualize-secrets-aws/tests/test_reference_properties.py plugins/credentials/functualize-secrets-aws/tests/test_providers.py -q` is green. Evidence: no fail-on-call client invocation. Do not change the provider API or grammar beyond the approved shape.

P3 evidence: the three reference/provider test files passed (`89 passed`, exit 0). After committing the parser guard, disabling it made all four focused empty-query tests fail again (exit 1), including both public provider paths; the committed guard was restored.

- [x] **P4. Capture inspect in the shared vault helper.** [F] `tests/_journey.py`. Depends on P2. Inputs: B9, C4. Use the `Project`'s declared job and field for `vault inspect`; capture `status`, `list`, `inspect` in plain and JSON forms, and assert command success before leak scanning. Gate: P2's red six-surface assertions now pass; the 18 journeys and example tests are green with emulator required, and `vault_surfaces` includes six distinct surfaces. Evidence: zero skipped journeys and example result. No production API change.

P4 evidence: with `FUNCTUALIZE_REQUIRE_EMULATOR=1` against the pinned floci image, `test_harness.py` plus `test_journey.py` passed (45 passed, zero skipped), including all 18 journey cells; all four published example tests passed (4 passed, zero skipped). The six-surface harness includes plain and JSON inspect. After committing the helper, removing inspect made the twelve focused six-surface cases fail again (exit 1), and the committed helper was restored.

### Wave 2 — full evidence and handoff

- [x] **P5. Verify the approved surface.** [F] none, evidence only. Depends on P0, P3, P4. Inputs: AC-1–AC-9, AC-11, C3–C8. Run the required emulator suite with `FUNCTUALIZE_REQUIRE_EMULATOR=1` and zero skips, examples, scenario manifest, wheel/sdist isolated-install check, plugin mypy, ruff, root mypy, `lint-imports`, and the repository step tier for the diff. Confirm public `clear_credential_cache()` isolation remains green. Gate: each criterion's command and observed result recorded; regressions remain open tasks, not `[x]` claims.

- [x] **P6. Deliver review and release handoff.** [F] PR #155 body only. Depends on P5. Inputs: B14–B16, AC-10/AC-12/AC-13, C3/C8. Keep live AWS as separately authorized, developer-run and optional; report `not run` if it is not run. Give the release operator the exact later `functualize>=0.5.0,<0.6.0` requirement beside the 0.5.0 core version bump; this branch keeps `>=0.1.0,<1.0.0`. No `[all]` or binary expansion. Gate: PR body and head diff agree with spec; hygiene scan passes. Spec artifacts are cleared only in the repository's later pre-merge cleanup sequence, never to make Plan CI green.

P5 evidence at `2acfcaa31a8c2e536c9f290685d9649b0f806c81` (commands from the repository root unless noted):

- AC-1/AC-2: `FUNCTUALIZE_REQUIRE_EMULATOR=1 AWS_ENDPOINT_URL=http://127.0.0.1:4566 uv run pytest plugins/credentials/functualize-secrets-aws/tests -q -rs` exited 0: 260 passed, zero skipped, including all 12 reference property cases and the empty-query refusal before client creation. `uv run pytest plugins/credentials/functualize-secrets-aws/tests -q -k property --collect-only` exited 0, selecting those 12 cases. With `AWS_ENDPOINT_URL` unset, `FUNCTUALIZE_REQUIRE_EMULATOR=1 uv run pytest plugins/credentials/functualize-secrets-aws/tests/test_integration_floci.py -q -x --tb=short` exited 1 as required, naming the missing emulator.
- AC-3/C3: From a clean local clone with isolated `HOME` and `XDG_*`, `python3 .github/scripts/check_plugin_wheel.py functualize-secrets-aws --python 3.12` exited 0: core and plugin wheel plus plugin sdist built; both plugin archives passed `twine check --strict`; `py.typed`, licence metadata, both entry points, fresh two-wheel install and `pip check` passed. The package test checked `LICENSE` and `NOTICE` in the wheel.
- AC-4/C4: The 18 journey cells in the 260-test suite passed: warm runs recorded zero connection attempts; six plain/JSON `status`/`list`/`inspect` outputs, stdout, stderr, logs and exception text were scanned for value and credential sentinels. Wave 1 recorded the vault-read sabotage failure.
- AC-5: The 260-test suite passed vault key/state/coexistence tests, the under-50-ms entry-point test and the no-boto3 unused-command test.
- AC-6/C6: `FUNCTUALIZE_REQUIRE_EMULATOR=1 AWS_ENDPOINT_URL=http://127.0.0.1:4566 uv run pytest plugins/credentials/functualize-secrets-aws/examples -v` exited 0: 4 passed, zero skipped. The 260-test suite includes the uninstall sabotage test.
- AC-7/C7: The 260-test suite passed `test_scenarios.py` (clean package copy, isolated home/XDG), README Python-block parsing, and command ownership. `rg -n '^(password|replica|api_url|token) *= *"aws-' plugins/credentials/functualize-secrets-aws` exited 1 with no matches, as expected. A package/export scan found 15 public names, all with example callers, plus an example caller for `clear_credential_cache()`.
- AC-7a: `uv run python -c "import functualize_secrets_aws as m; print(hasattr(m, 'clear_credential_cache'), m.SecretsManagerProvider().clear_credential_cache() is None)"` exited 0 and printed `False True`. The 260-test suite passed the AST mutable-state scan and `test_clearing_one_provider_leaves_another_alone`.
- AC-7b: The 260-test suite passed every B8 `vault sync` refusal case and the exact README failure-table comparison.
- AC-8: `stat -c %s plugins/credentials/functualize-secrets-aws/src/functualize_secrets_aws/py.typed` exited 0 (0 bytes); `wc -l plugins/credentials/functualize-secrets-aws/README.md` exited 0 (184 lines); 17 functional test files and 260 green tests exceed the checklist minimum. `pyproject.toml` has core plus boto3 dependencies, required classifiers and SPDX licence without a legacy licence classifier. The clean-clone wheel check passed build, entries and metadata; the four examples passed. The Tier 1 row and corrected prose are in `plugins/PUBLISHING.md`; `CHANGELOG.md` has an `[Unreleased]` entry.
- AC-9/C8: `gh run view 47331157446 --json jobs` exited 0: the 3.11, 3.12 and 3.13 AWS plugin rows each passed emulator start, plugin tests, examples, mypy and wheel check. The job carries `TRANSITIONAL(plugin-suites matrix)` and requires the emulator.
- AC-11: `uv run ruff check src/ tests/ plugins/ examples/`, `uv run ruff format --check src/ tests/ plugins/ examples/`, `uv run mypy src/`, `uv run mypy plugins/credentials/functualize-secrets-aws/src`, `uv run lint-imports`, `uv lock --check`, and `git diff --exit-code origin/master -- pyproject.toml .github/scripts/bake.sh` all exited 0. The step-tier mapper selected the plugin suite plus 33 root test files. Its combined launcher exited 4 on duplicate `tests.conftest` collection; `--import-mode=importlib` also exited 1 on that collision. Running the same selected sets separately passed: plugin 260/260 (above) and root `uv run pytest -n 6 -q --no-header <33 mapped root files>` exited 0 (963 passed, 21 skipped). No `[all]` or binary diff.
- Hygiene note: `git diff --check origin/master` exited 2 on a pre-existing extra EOF blank line in `docs/api/testing.md`; no file in that finding is edited in this wave. The AC-13 content scan found no tracker keys, wiki links, home paths or internal hosts in added mergeable lines or PR text. Numeric IDs in test fixtures and examples are synthetic placeholders.

P6 evidence: PR #155's saved body was reread after revision. AC-10: `uv lock --check` exited 0; the head keeps `"functualize>=0.1.0,<1.0.0"`, and the body gives the release operator the exact `"functualize>=0.5.0,<0.6.0"` replacement beside the core 0.5.0 bump. AC-12: live AWS was **not run** in this verification and is separately authorized and optional. AC-13: scans of the PR title/body and added mergeable lines found no tracker keys, wiki links, home paths or internal hosts (each `rg` exited 1 with no matches); synthetic account numbers in tests/examples are placeholders. `git diff --exit-code origin/master -- pyproject.toml .github/scripts/bake.sh` exited 0: no `[all]` or binary expansion. The PR body preserves the DEBUG sync logging exception and identifies later deletion-only spec cleanup; no merge or tag was made.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["P1", "P2", "P0"] },
    { "id": 1, "tasks": ["P3", "P4"] },
    { "id": 2, "tasks": ["P5", "P6"] }
  ]
}
```
