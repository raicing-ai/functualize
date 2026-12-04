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

- [ ] **P5. Verify the approved surface.** [F] none, evidence only. Depends on P0, P3, P4. Inputs: AC-1–AC-9, AC-11, C3–C8. Run the required emulator suite with `FUNCTUALIZE_REQUIRE_EMULATOR=1` and zero skips, examples, scenario manifest, wheel/sdist isolated-install check, plugin mypy, ruff, root mypy, `lint-imports`, and the repository step tier for the diff. Confirm public `clear_credential_cache()` isolation remains green. Gate: each criterion's command and observed result recorded; regressions remain open tasks, not `[x]` claims.

- [ ] **P6. Deliver review and release handoff.** [F] PR #155 body only. Depends on P5. Inputs: B14–B16, AC-10/AC-12/AC-13, C3/C8. Keep live AWS as separately authorized, developer-run and optional; report `not run` if it is not run. Give the release operator the exact later `functualize>=0.5.0,<0.6.0` requirement beside the 0.5.0 core version bump; this branch keeps `>=0.1.0,<1.0.0`. No `[all]` or binary expansion. Gate: PR body and head diff agree with spec; hygiene scan passes. Spec artifacts are cleared only in the repository's later pre-merge cleanup sequence, never to make Plan CI green.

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
