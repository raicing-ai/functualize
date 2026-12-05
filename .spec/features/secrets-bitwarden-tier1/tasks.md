# Tasks — secrets-bitwarden-tier1

`B` = `plugins/credentials/functualize-secrets-bitwarden`. Every pytest command
runs from the repository root. "VW env" = a running Vaultwarden from
`B/tests/_harness/backends.py` plus `FUNCTUALIZE_REQUIRE_EMULATOR=1`.
Hit counts were taken on `6699d442` while authoring.

Each task closes only when its gates are green **and** its production call path
is named and sabotage-checked (commit first, then break, then restore —
`contributor/guides/wiring-discipline.md` §3).

---

## Wave 0 — the backends become real

### [x] 0.1 `functualize.testing.FakeKeyring` (DEC-6)
- **AC:** 36, 38 (surface pin)
- **[F]** `src/functualize/testing/fake_keyring.py`, `src/functualize/testing/_secretstorage.py` (new),
  `src/functualize/testing/__init__.py`, `tests/test_public_api_surface.py`,
  `tests/test_testing_fake_keyring.py` (new)
- **Do:** move the stand-in `secretstorage` logic from
  `tests/integration/_fake_keyring.py` into `_secretstorage.py`, reading
  `FUNCTUALIZE_FAKE_KEYRING_*`; `FakeKeyring` per contracts C-12 writes the
  two-line shim package into its scratch dir, returns the child env, and
  provides `activate()` for the current process. Refuses construction off Linux.
- **Gates:** `uv run pytest tests/test_testing_fake_keyring.py tests/test_public_api_surface.py -q`
  green (each state × child process and in-process; calls log; unlock accept/cancel
  persists across processes); `uv run mypy src/` and `uv run lint-imports` clean.
- **Call path:** a test's `subprocess.run([... "func" ...], env={**os.environ, **fake.env()})`
  → child imports `secretstorage` → shim → `functualize.testing._secretstorage`
  → core's Secret Service adapter (`_config/vault_keyring_secretservice.py`).

### [x] 1.1 One env-isolation rule; the Vaultwarden module can run
- **AC:** 23 (part), 20 (gate)
- **[F]** `B/tests/conftest.py`, `B/tests/test_integration_vaultwarden.py`, `B/tests/test_live_bws.py`
  (authoring gate `rg -c "no_ambient_session|no_ambient_bitwarden|monkeypatch.setenv\(\"BW" B/tests`
  → conftest 7, test_live_bws 6, test_provider 2; test_provider's two are ordinary
  `setenv`s of its own and stay as they are)
- **Do:** fold the two autouse strip fixtures into one that strips `BWS_*` and
  `BW_SESSION`, skipped for modules marked `@pytest.mark.real_backend`
  (registered in `pytest_configure`). Mark both opt-in modules; delete
  `test_live_bws.py`'s put-back fixture. Under `FUNCTUALIZE_REQUIRE_EMULATOR=1`
  the Vaultwarden module fails instead of skipping. Fix its docstring setup
  (HTTPS, `NODE_EXTRA_CA_CERTS`, isolated app-data).
- **Gates:** default run `uv run pytest B/tests -q` → 125 passed, 2 skipped (unchanged);
  `FUNCTUALIZE_REQUIRE_EMULATOR=1` with no backend → the Vaultwarden module fails with a
  message naming what is missing; with a live session → 6 passed.

### [x] 1.3 Fake SDK at the library boundary
- **AC:** 21 (enabler), 17 (enabler)
- **[F]** `B/tests/_harness/__init__.py`, `B/tests/_harness/fake_sdk/bitwarden_sdk/__init__.py` (new)
  — *as built:* plus `B/tests/_harness/fake_bws.py` (seeding/env/activate helper, the FakeKeyring
  shape) and `B/tests/test_harness_fake_bws.py` (the gate as a test). Disclosed, not hidden.
- **Do:** a stand-in `bitwarden_sdk` package (`BitwardenClient`, `DeviceType`,
  `client_settings_from_dict`) reading its secrets, auth outcome and recorded
  settings from a JSON state file named by an env var, and appending every call
  to a log. Same response shapes as the in-process fakes in `conftest.py`
  (success-in-return-value, plural `project_ids`).
- **Gates:** a `python -c` in a subprocess with the package first on `PYTHONPATH`
  fetches a seeded secret through the real `SecretsManagerProvider`; the call log
  records the settings `apiUrl`/`identityUrl`.

## Wave 1

### [x] 0.2 Core's keyring E2E moves onto the public fake
- **AC:** 37
- **[F]** `tests/integration/test_vault_keyring_unlock_e2e.py`, `tests/integration/_fake_keyring.py` (delete)
  (authoring gate `rg -l "_fake_keyring" tests src plugins` → 1 file, the E2E itself)
- **Gates:** same pass count as before the move (record it first);
  `rg -l "_fake_keyring|FAKE_KEYRING_" tests src plugins examples` → no hits.

### [x] 0.3 ADR, docs and the example caller for `FakeKeyring`
- **AC:** 38
- **[F]** `contributor/adr/047-a-fake-keyring-is-public-test-api.md` (new), `docs/api/testing.md`,
  `docs/api/index.md`, `contributor/reference/code-map.md`,
  `examples/standalone/secrets_lab/tests/test_keyring_states.py` (new), `examples/standalone/secrets_lab/README.md`
- **Do:** ADR from the template (context: the plugin test standard's keyring
  dimension; decision; Linux-only consequence). The example is user-shaped:
  "how do I test that my project refuses a run when the keyring is locked?" —
  exercises every public member.
- **Gates:** `uv run pytest examples/standalone/secrets_lab -q` green;
  `uv run mkdocs build --strict` (docs group) clean.

### [x] 1.2 `bw` backends in one place
- **AC:** 20, 23
- **[F]** `B/tests/_harness/backends.py` (new), `B/tests/conftest.py`, `B/tests/test_integration_vaultwarden.py`
- **Do:** move `BwShim` + `bw_shim` source out of `conftest.py` (the fixture
  stays, importing from `_harness`). Add the Vaultwarden backend: explicit `bw`
  path resolution (not the mise shim — research R-8), isolated
  `BITWARDENCLI_APPDATA_DIR`, two-step sign-up (R-1.1), login, session; started
  from `FUNCTUALIZE_BWPM_VAULTWARDEN_URL` + `FUNCTUALIZE_BWPM_VAULTWARDEN_CA`.
  One fixture `bwpm_backend` parametrised `fake` / `vaultwarden`; the latter
  skips without the URL, fails under `FUNCTUALIZE_REQUIRE_EMULATOR=1`. The
  integration module uses it instead of the operator's own session.
- **Gates:** `uv run pytest B/tests -q` unchanged count; VW env →
  integration module 6 passed with no operator session exported.

## Wave 2

### [x] 2.1 Remove the module singleton (AC-35)
- **AC:** 35, 7 (25 names), 16
- **[F]** `B/src/functualize_secrets_bitwarden/_client.py`, `B/src/functualize_secrets_bitwarden/__init__.py`,
  `B/tests/conftest.py`, `B/tests/test_provider.py`, `B/tests/test_live_bws.py`
  (authoring gate `rg -c "_CLIENT\b|_LOCK\b|clear_client_cache" B` → `_client.py` 13,
  `__init__.py` 2, conftest 3, test_provider 1, test_live_bws 3 — 5 files, equal to [F])
- **Do:** `build_client(settings)` builds and authenticates, holds nothing;
  `SecretsManagerProvider` keeps `{identity → client}` per instance, identity =
  (token, API URL, identity URL), with an instance lock. Delete
  `clear_client_cache` from module and `__all__`. Tests construct a fresh
  provider instead of clearing.
- **Gates:** `rg -c "_CLIENT\b|_LOCK\b|clear_client_cache" B` → no hits; new tests:
  two fetches one identity → one `login_access_token`; token changed between
  fetches → second login and the second account's value; `uv run mypy B/src --strict`
  clean; suite green.
- **Call path:** `vault_sync` → `registry.list_remote_providers()["bws"].fetch` →
  `SecretsManagerProvider._client_for` → `build_client`.

### [x] 2.2 Grammar property tests (K-C1)
- **AC:** 18
- **[F]** `B/tests/test_grammar_properties.py` (new)
- **Do:** Hypothesis strategies for valid `bwpm`/`bws` references; parse →
  rebuild → parse round-trip; every refusal class over generated inputs. `slow` marker.
- **Gates:** `HYPOTHESIS_PROFILE=ci uv run pytest B/tests/test_grammar_properties.py --run-slow -q` green;
  sabotage: making `parse_pm_reference` accept a `?query` turns a property red.

### [x] 4.3 Core range = the plugin's own minor (DEC-2) + packaging tests
- **AC:** 1, 2, 3, 4, 5, 6, 7 (snapshot), 8
- **[F]** `B/pyproject.toml`, `uv.lock`, `B/tests/test_packaging.py` (new),
  `.github/scripts/check_plugin_wheel.py` (new, shared with the AWS row)
- **Do:** `functualize>=0.4.0,<0.5.0`; `uv lock`. One reusable script,
  `check_plugin_wheel.py <dist-name>`: build core + the plugin → `twine check
  --strict` → SPDX/no-`License ::` → fresh venv with only the two wheels → every
  declared entry point loads through core's loader → `pip check`; exit non-zero
  naming the failed step. CI calls it per row; the AWS branch reuses it as-is.
  Tests under a `packaging` marker call the same script (one implementation),
  plus: `py.typed` ⇔
  classifier; classifiers ⇔ {3.11, 3.12, 3.13}; range invariant; AST scan: no
  `functualize._*`, every imported distribution declared; no hard-coded version;
  `__all__` snapshot (25). `network` marker: compile for glibc/macOS/Windows
  succeeds and musl fails; root `[all]` and the bake recipe exclude the package.
- *As built:* `uv.lock` did not change (the lock records the workspace source for
  `functualize`, not the range; `uv lock --check` passes). The built-wheel checks run as the
  script, once per CI row, not again from `test_packaging.py`, which holds the static checks;
  network checks are gated on `FUNCTUALIZE_NETWORK_TESTS=1` rather than a marker.
- **Gates:** `uv run pytest B/tests/test_packaging.py -m "packaging and not network" -q` green;
  with network the compile checks green; sabotage: setting the range to `>=0.1.0`
  turns the range test red.

## Wave 3

### [x] 2.3 Journey harness
- **AC:** 21 (enabler), 19 (enabler), 15
- **[F]** `B/tests/_harness/project.py`, `B/tests/_harness/netblock/sitecustomize.py` (new)
- **Do:** temp project builder (a jobs file with a `Secret[str]` config field,
  `config.base.toml` with `[[vault_secret]]`, optional environment overlay);
  isolated `HOME`/`XDG_*`; runners for `func` (CWD and single-file) and an
  in-process `FunctualizeApp` (`vault_sync` + run); key sources `env` and
  `keyring` (`functualize.testing.FakeKeyring`: `env()` for `func`, `activate()` for the app);
  the blocked second run (tripwire `bw` + socket-refusing `sitecustomize`,
  both recording); a leak scanner over stdout, stderr, log files and every file
  under the isolated roots except the encrypted vault payload.
- **Gates:** one smoke cell (bwpm/fake/env/func/cold) passes; sabotage: letting the
  second run's `bw` through makes the tripwire assertion fail.

## Wave 4

### [x] 3.1 Core cross-product
- **AC:** 21, 14, 15, 19, 9
- **[F]** `B/tests/test_journey.py` (new)
- **Do:** 16 cells: source × key × door × cache, each sync → read → blocked
  second read → leak scan + positive value. `bwpm` cells take `bwpm_backend`
  (both params on the VW leg).
- **Gates:** `uv run pytest B/tests/test_journey.py -q` → 16 passed (fake);
  VW env → 24 passed (16 + 8 Vaultwarden), 0 skipped; sabotage: removing the
  `bwpm` entry point fails every `bwpm` cell. AC-19's remaining surfaces
  (`vault status`, `vault status --json`, `vault list`, `vault list --json`,
  `vault sync --json`, a job under `--emit-format json`) are leak-scanned with
  the value, session and token sentinels, each paired with the digest the job
  received (`test_{bwpm,bws}_surfaces_never_show_*`).

### [x] 3.2 Pairwise matrix
- **AC:** 15 (single-file), 21, AC-12
- **[F]** `B/tests/test_journey_pairs.py` (new)
- **Do:** every `bwpm` field and item-by-name; group/job/environment-scoped
  declarations; stale vault (`max_age`); `func` single-file door; keyring locked
  (timeout → `LOCKED`), keyring extra absent, wrong key; `BWS_*` URLs reach the
  SDK settings; `BW_SESSION` never in a `bw` argv.
- **Gates:** green on fake; VW env green with the field cases on Vaultwarden.

### [x] 3.3 Refusals end to end + identity
- **AC:** 17, 22, 35 (journey half)
- **[F]** `B/tests/test_refusals.py` (new)
- **Do:** each state in AC-17 → class → `vault sync` report line → exit `REFUSED`,
  no traceback; nothing under the isolated roots contains the session or token
  after any sync; wrong organization and server-pointed-elsewhere refuse with
  their own classes; token change in one `FunctualizeApp` process answers from
  the second account.
- **Gates:** green on fake; the `bwpm` states that need a real server
  (locked, wrong server) green on VW env.

### [x] 4.2 Loading and coexistence
- **AC:** 9, 10, 11, 12, 13, 32
- **[F]** `B/tests/test_loading.py` (new)
- **Do:** real-loader registration; inert-when-unconfigured diff (no `bw`
  spawned, no `bitwarden_sdk` import); `[all]` + `functualize-secrets-aws`
  installed, entry points loaded forward and reversed; a failing entry point →
  named warning, other provider works, `MISSING` + `REFUSED`; `func --help`
  imports no `bitwarden_sdk` and stays within the budget it records.
- **Gates:** green; sabotage: importing `bitwarden_sdk` at `_client.py` top level
  turns the N1 test red.
- **Late fix (disclosed):** the "stays within the budget it records" half was missed when 4.2 was
  checked; found while writing the hand-off and added in a4b2c42f (50 ms budget, ~8 ms measured;
  the same sabotage turns it red).

## Wave 5

### [x] 5.1 Examples
- **AC:** 30, 31, 7 (coverage), 26 (enabler)
- **[F]** `B/examples/README.md`, `B/examples/conftest.py`, `B/examples/vault_sync_journey/{README.md,pyproject.toml,jobs/deploy.py,config.base.toml,test_vault_sync_journey.py}` (a project layout, as `secrets_lab`; was `jobs.py`),
  `B/examples/refusal_guide/{README.md,refusal_guide.py,test_refusal_guide.py}` (new)
- **Do:** journey example runnable by a user with a real `bw`, tested through
  `func` against `bwpm_backend`; refusal guide maps every exception class to its
  remedy and exercises the parsers and constants, so every `__all__` name has an
  example caller.
- **Gates:** `uv run pytest B/examples -q` green; VW env green.

### [x] 5.2 Tier-1 README with the remedy table
- **AC:** 27 (banner still "Bundled — Tier 1 candidate"), 17 (table), 28
- **[F]** `B/README.md`
- **Gates:** ≥30 lines; template headings present (checked in 6.1).

### [x] 5.3 Scenario manifests
- **AC:** 24, 25
- **[F]** `B/scenarios/bitwarden.toml`, `B/scenarios/bitwarden-live.toml` (new)
- **Do:** every README/example/docs command for this plugin, expected output,
  `tier` key (`ci` | `credential-live` | `manual`).
- **Gates:** `run-scenario B/scenarios/bitwarden.toml --engine shell` green on VW env
  with `HOME`/`XDG_*` isolated.

## Wave 6

### [x] 6.1 Documentation contract tests
- **AC:** 28, 29, 17 (table completeness), 7 (example coverage), 24 (every command listed), 27 (template)
- **[F]** `B/tests/test_docs.py` (new)
- **Do:** README/example Python blocks parse and import existing public names;
  `docs/guides/configuration.md` facts vs code; remedy table ⊇ raisable classes;
  every `__all__` name referenced under `examples/`; every fenced shell command in
  README/examples appears in a scenario; README template headings.
- **Gates:** green; sabotage: deleting one table row turns it red.

### [x] 6.2a (found by 6.2's floor probe) Name the real SDK's raised failures
- **AC:** 17, 4, 22
- **[F]** `B/src/.../_client.py`, `B/src/.../__init__.py`, `B/tests/_harness/fake_sdk/bitwarden_sdk/__init__.py`,
  `B/tests/_harness/fake_bws.py`, `B/tests/test_refusals.py`, `B/tests/test_real_sdk.py` (new),
  `B/tests/test_packaging.py`, `B/examples/refusal_guide/refusal_guide.py`, `B/README.md`, `B/tests/test_live_bws.py` (comments)
- **Why:** `bitwarden-sdk` 2.x (2.0.0 and 2.1.0, verified) raises a bare `Exception` for a malformed token,
  an unreachable server and refused requests; the fakes modelled only `success=False`, so sync reported
  `bws: Exception during fetch`. Every SDK call now goes through `request()`/`build_client`, token
  scrubbed, SDK exception not chained. Fake SDK fails by raising by default; bws refusals run both shapes.
- **Gates:** suite green; real SDK offline tests green on 2.1.0 and at the 2.0.0 floor; sabotage both catch
  sites red.

### [x] 6.2 CI: `plugin-credentials`, bitwarden row
- **Status:** job from the AWS branch cherry-picked unchanged (same patch-id); row + gated steps on top;
  Vaultwarden start in `B/tests/_harness/start_vaultwarden.sh` (also the QA repro). Local run against the
  script-started server: 272 passed. **Gate met:** PR #154 run 46704665955 at fc6a9a0f, bitwarden row green on 3.11/3.12/3.13
  (3.11: 262 passed, the only skip the live module; examples 18 passed; wheel checks ok). Vaultwarden tests cannot
  pass by skipping: `FUNCTUALIZE_REQUIRE_EMULATOR=1` turns a skip into a failure.
- **AC:** 33, 20, 25, 4 (lowest-direct leg)
- **[F]** `.github/workflows/ci.yml`
- **Do:** re-read `master` first — if the AWS branch already created the job, add
  the row only. Otherwise create it per contracts C-8. Row steps: Vaultwarden
  1.37.5 with TLS, `npm i -g @bitwarden/cli@2026.10.1`, tests, examples,
  `mypy B/src`, packaging incl. network checks, scenarios from a clean clone,
  and one 3.11 lowest-direct run.
- **Gates:** the PR run shows the bitwarden row green on 3.11/3.12/3.13 with
  Vaultwarden tests executed (non-zero count asserted in the log).

## Wave 7 — checkpoint

### [x] 7.1 Evidence pass
- **AC:** 26, 25, all
- **[F]** none committed (evidence goes in the PR body)
- **Do:** full plugin suite + examples on VW env locally; clean clone run of the
  `ci` scenarios; uninstall sabotage — for each example test, remove the entry
  points from the installed metadata, run, record the failure; restore.
- **Gates:** every example test fails under sabotage; everything green after restore.
- **Evidence:** 2026-12-05, local, branch `test/secrets-bitwarden-tier1`. Plugin
  tests + examples with the Vaultwarden 1.37.5 emulator and `bw` 2026.10.1:
  `259 passed, 8 skipped, 1 xfailed` (skips: live `bws`, PyPI resolution ×6,
  lowest-direct; the xfail is 3.2's single-file cell, pending the core identity
  fix). Examples alone: `15 passed`. Sabotage — the plugin's distribution hidden
  from the installed metadata and both its entry points raising on load
  (`tests/_harness/registry_shim`): `15 failed`, every collected test; without
  the emulator `14 failed, 1 skipped`, the skip being the backend-parametrized
  cell that fails when one is configured. Restored: green.

## Wave 8 — claim the tier

### [x] 8.1 PUBLISHING, CHANGELOG, banner
- **AC:** 34, 27 (banner)
- **[F]** `plugins/PUBLISHING.md`, `CHANGELOG.md`, `B/README.md`
- **Do:** this plugin's tier row → Tier 1 with its notes (both products, waivers
  W-1..W-3, musl); package-mapping/stale credentials notes for this plugin only;
  `[Unreleased]` entries: the plugin (Tier 1, the `clear_client_cache` removal,
  the core range) and core (`functualize.testing.FakeKeyring`); banner →
  *Published*. Own rows only (shared file with the AWS branch).

## Wave 9 — operator

### [x] 9.1 Live `bws` smoke (DEC-3)
- **Result:** e930c843, 2026-12-01: `test_live_bws.py` 8 passed.
- **AC:** W-1
- **[F]** none
- **Do:** on the final commit, the token loaded for that command only, run
  `test_live_bws.py`; record commit + pass count in the PR body. Nothing else.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["0.1", "1.1", "1.3"] },
    { "id": 1, "tasks": ["0.2", "0.3", "1.2"] },
    { "id": 2, "tasks": ["2.1", "2.2", "4.3"] },
    { "id": 3, "tasks": ["2.3"] },
    { "id": 4, "tasks": ["3.1", "3.2", "3.3", "4.2"] },
    { "id": 5, "tasks": ["5.1", "5.2", "5.3"] },
    { "id": 6, "tasks": ["6.1", "6.2"] },
    { "id": 7, "tasks": ["7.1"] },
    { "id": 8, "tasks": ["8.1"] },
    { "id": 9, "tasks": ["9.1"] }
  ]
}
```
