## Tasks — secrets-aws-tier-1

Paths are relative to `plugins/credentials/functualize-secrets-aws/` unless they
start with a repository directory (`.github/`, `plugins/PUBLISHING.md`,
`CHANGELOG.md`, `.spec/`). `[F]` is the task's file set; it equals the hit set of
the task's gate where the gate is a search. The local emulator is
`functualize-secrets-aws-floci` on host port 4576 (`AWS_ENDPOINT_URL=http://localhost:4576`).

Wiring rule for every task that adds a capability (`contributor/guides/wiring-discipline.md`):
name the production path, commit, break it once, watch a test fail, restore.

**Transitional state, disclosed:** on this branch the plugin's core range stays
`functualize>=0.1.0,<1.0.0`. The released 0.5.0 carries
`functualize>=0.5.0,<0.6.0`, set in the release PR beside the version bump
(spec B15, member decisions D3, D3c).

---

### Wave 0: harness

- [x] **1.1 Emulator helper and require mode.**
[F] `tests/_emulator.py` (new), `tests/test_integration_floci.py`, `tests/conftest.py` (widened at execution: ruff F811 forbids importing fixtures into a test module, so `conftest.py` re-exports them).
Reachable endpoint → use it; unreachable with `FUNCTUALIZE_REQUIRE_EMULATOR=1` →
fail naming the variable and the `docker run` line; otherwise skip. Unique
per-session prefix for seeded secrets and parameters, deleted at session end.
Pin floci by digest: pull the image, record `floci/floci@sha256:…` and its
version tag in `research.md` R7 (written in 3.1). Probe and record whether floci
answers STS `GetCallerIdentity` and `AssumeRole`, and its readiness URL.
Gate: `FUNCTUALIZE_REQUIRE_EMULATOR=1 AWS_ENDPOINT_URL= uv run pytest tests/test_integration_floci.py`
exits non-zero with that message; with the emulator up, the same command at
`AWS_ENDPOINT_URL=http://localhost:4576` passes with **0 skipped**.
**Done:** required + no endpoint → `10 errors`, each naming the variable and the
`docker run` line; not required → `10 skipped`; emulator up → `10 passed`, 0
skipped; whole plugin suite with the emulator → `82 passed`. Pinned floci 2.5.0
(`sha256:a0fbf944…e19`), readiness URL `/_localstack/health`; STS
`GetCallerIdentity` (account `000000000000`) and `AssumeRole` both work; 2.5.0
encrypts `SecureString`, so the decryption test now proves rather than skips.

- [x] **1.2 Journey harness.**
[F] `tests/_journey.py` (new), `tests/test_harness.py` (new).
Project writer, `func` runner with fresh `HOME` + four `XDG_*` roots, network
guard (`sitecustomize` recording and refusing `AF_INET`/`AF_INET6` connects;
in-process context manager for the App door), leak scanner (`plan.md` §2.2).
Gate: `test_harness.py` proves the guard records and refuses one deliberate
connect in a child and in-process, lets an `AF_UNIX` socket through, and that
the scanner reports a planted sentinel in each surface it scans.

### Wave 1: measure (red-first; no `src/` change)

- [x] **2.1 Boot cost and inertness, measured.** [F] `tests/test_loading.py` (new).
Fresh-interpreter import and instantiation of both entry points under 50 ms;
`boto3` absent from `sys.modules` after that, and after a `func` command in a
project with no `[[vault_secret]]` naming the plugin. Expected **red** (R2).

- [x] **2.2 Readiness, measured.** [F] `tests/test_readiness.py` (new).
Against the emulator: `?profile=<p>` with an empty ambient chain and `<p>`
defined in an isolated `AWS_CONFIG_FILE` with static keys; and an SSO profile
with an expired token cache built offline in the isolated `HOME`. Asserts B4.
Expected **red** (R3), with the actual `vault sync` text captured.

- [x] **2.3 Refusals through `vault sync`, measured.** [F] `tests/test_refusals_e2e.py` (new).
One `func builtin vault sync` per spec B8 row, asserting B8's class name, exit
`REFUSED`, no traceback, other entries synced, and the leak scanner. Expected
**red** for the seven new classes; green for the three existing ones.

- [x] **2.4 The env-key journeys.** [F] `tests/test_journey.py` (new).
The 9 cells with `FUNCTUALIZE_VAULT_KEY`: {SM, SSM `String`, SSM `SecureString`}
× {`func` CWD, `func` single-file, App}, each sync → cold run → warm run with
the network blocked, zero connection attempts, leak scan at each step. Expected
green against unchanged source (core's path), unless the single-file door finds
a project-identity mismatch (plan §4 risk); if so, it is reported, not patched.

**Added during wave 1:** `tests/test_debug_logging.py` (R11, found while
measuring 2.3) and `_journey.py` widened in 2.3 (a second secret job and
`declare_jobs`) and 2.4 (the App door moved to `.door/` so discovery never
imports it).

### Wave 2: checkpoint

- [x] **3.1 Record the measurements.** [F] `.spec/features/secrets-aws-tier-1/research.md`.
R7 floci (digest, version, STS support, readiness URL); R8 boot cost (number);
R9 readiness (what sync printed); R10 single-file identity. Each wave-1 red is
red **for the reason its task states**, or the plan is revised. If a finding
changes scope (for example a core defect), stop and ask the member.

### Wave 3: source, part 1

- [x] **4.1 One home for the failure vocabulary.**
[F] `src/functualize_secrets_aws/_errors.py` (new), `src/functualize_secrets_aws/_reference.py`,
`src/functualize_secrets_aws/_session.py`, `src/functualize_secrets_aws/__init__.py`, `tests/test_errors.py` (new).
Move the 3 existing exception classes into `_errors.py` (G2 at authoring: 3
`class …Error(` definitions in 3 files); add the 7 from spec B8 and
`translate(exc, ref)` with botocore imported inside it; `_reference.py` raises
`UnknownOverrideError` for an unknown key. Public import paths unchanged.
Gate: `rg -n "^class \w+Error\(" src` lists 10 classes, all in `_errors.py`;
`test_errors.py` maps a real botocore instance of every B8 AWS-side failure to
its class, checks bases, and checks each message holds no value or credential.
**Done:** 10 classes in `_errors.py`; `test_errors.py` 28 tests. Wired now:
`vault_sync → _fetch_first → fetch → parse_reference → UnknownOverrideError`
(the `unknown-override` refusal xfail turned XPASS(strict) and its marker was
removed; widened [F]: `tests/test_refusals_e2e.py`). **Not wired yet:**
`translate()` has no production caller until 5.1 wraps `fetch` in it.

- [x] **4.2 Reword the provider protocol's docstring (D8).**
[F] `src/functualize/_config/protocols.py`, `src/functualize/_config/vault_keys.py`, `contributor/adr/016-remote-source-activation.md`.
Hit set at authoring: `rg -n "environment variables only|12-Factor App principles" --glob '!graphify-out/**' --glob '!.spec/**' .`
→ 5 lines in 4 files: these 3 plus the plugin's own `__init__.py:18`, which 5.1
rewrites. Docstrings and one ADR amendment note only; no code line changes.
Gate: the same `rg` returns nothing outside the ADR's quoted decision text; the
protocols diff contains docstring lines only; `uv run mypy src/` and
`uv run lint-imports` pass; `uv run pytest tests/config -q` passes.
**Done:** an AST comparison with docstrings blanked shows both Python files
unchanged as code; `mypy src/` clean (422 files); `lint-imports` 7 kept;
`tests/config` 1019 passed, 119 skipped. The `rg` leaves the ADR's quoted
decision text (with the new note beside it) and the plugin's `__init__.py:18`,
which 5.1 rewrites.

**Wave 3 complete.**

### Wave 4: source, part 2

- [x] **5.1 Per-provider resolver, lazy boto3, translated fetch, truthful readiness.**
[F] `src/functualize_secrets_aws/_session.py`, `src/functualize_secrets_aws/__init__.py`,
`tests/conftest.py`, `tests/test_providers.py`.
`_SessionResolver` with instance-held cache and lock; one `_boto3()` accessor;
delete `_ASSUMED`, `_LOCK` and the module `clear_credential_cache` (G1 at
authoring: 19 hits in exactly these 4 files); provider method
`clear_credential_cache()`; `fetch` wraps the call in `_errors.translate`;
binary secret → `BinarySecretError` (G4: 1 site, `__init__.py:171`); `is_ready`
per the rule 3.1 settled.
Gate: 2.1, 2.2 and 2.3 turn green; `uv run mypy plugins/credentials/functualize-secrets-aws/src`
is clean (6 errors pre-date this feature: untyped `boto3` imports and the
`_ready` attribute; found in 4.1); spec AC-7a; G1 re-run returns only the
method's definition and its callers; the existing 72 tests pass after their
updates. Sabotage: restore the module-level `import boto3` → 2.1 fails; drop the
`translate` call → 2.3 fails.
**Done:** all 11 strict xfails turned XPASS and their markers were removed;
suite 151 passed, 0 skipped; plugin `mypy` clean (was 6 errors); entry-point
load 10-11 ms with no boto3 (was 173-249 ms); `is_ready` = "boto3 is
installed" (`find_spec`, no import); AC-7a prints `False True` and an AST scan
finds no module-level mutable container or lock. Widened [F]:
`tests/test_loading.py`, `tests/test_readiness.py`, `tests/test_refusals_e2e.py`
(markers removed).

**Wave 4 complete.**

### Wave 5: coverage

- [x] **6.1 Grammar properties (K-C1).** [F] `tests/test_reference_properties.py` (new); `tests/test_readiness.py` (one test renamed after D9). **Narrowed at execution:** the plugin's `pyproject.toml` is not changed. `hypothesis` already comes from the root `dev` dependency group that every workspace sync installs, and adding it to the plugin's extra re-resolved `uv.lock` with unrelated marker churn across many packages.
Round-trip over names × every override subset; one property per B1 refusal.
Gate: spec AC-2. **Done:** 11 properties, 150 examples each, all pass;
`-k property` selects one per refusal (unknown key, repeated, empty value,
missing `=`, empty entry, empty name, bad account, region, role) plus
round-trip and literal `+`.

- [x] **6.2 Identity on the emulator (K-C4).** [F] `tests/test_identity_emulator.py` (new).
None, `profile`, `region`, `account` match and mismatch, each × {SM, SSM};
`role` where floci supports `AssumeRole` (R7), fakes otherwise; nothing written
under the isolated `HOME` except what the test put there.
**Done:** 16 tests, all on floci's real STS (no fakes needed: R7).

- [x] **6.3 Journey edges, env key.** [F] `tests/test_journey_edges.py` (new); `tests/_journey.py` (widened: the `ops` group module, and every child now drops `DBUS_SESSION_BUS_ADDRESS` and uses keyring's `fail` backend so no test can reach a real keyring).
No key, wrong key (no AWS contact, asserted with the network guard); group / job
/ `prod` overlay identities; fallback chain `aws-sm | aws-ssm`; stale vault warns.
**Done:** 6 tests. No key and wrong key both refuse sync with zero connections
(the wrong key is refused before any fetch, by core's key check row); the
wrong-key run refuses too. The `func` door gives a non-`remote_first()` app no
staleness threshold by design (core `_build_dormant_vault_source`), so the
stale case runs through the App door.

- [x] **6.4 The artifact.** [F] `tests/test_package.py` (new); `src/functualize_secrets_aws/_errors.py` (widened: P5 found 4.1's `botocore` import undeclared, so `translate` now matches botocore classes by qualified name along the MRO and imports nothing).
`__all__` snapshot (15 names); AST: no `functualize._*` import, every runtime
import declared, no module-level mutable container or lock; `py.typed` and
classifiers read from a built wheel; the unit suite in a fresh venv with
`boto3==1.34.0`.
**Done:** 7 tests; the floor venv reports boto3 `1.34.0` and runs the unit suite green.

- [x] **6.5 Loading and coexistence.** [F] `tests/test_loading.py`; `tests/_journey.py` (widened: test-only `sitecustomize` switches to reverse or drop entry points and to break a module, also used by 8.1).
L1 real loader, `vault status` lists `aws-sm, aws-ssm`; L3 every workspace
plugin installed, entry points iterated forward and reversed, same journey
result; L5 `boto3` made unimportable in the child: unrelated commands work and
sync names the failure.
**Done:** 3 tests. L5 is driven by making the plugin module itself unimportable
(with boto3 imported lazily, a missing boto3 can no longer break registration):
core prints `Failed to load remote provider entry point 'aws-sm': …`, `greet`
still runs, and sync reports `no plugin registers aws-sm`.

**Wave 5 complete.**

### Wave 6: documentation and examples

- [x] **7.1 README on the Tier 1 template.** [F] `README.md`, `tests/test_readme.py` (new).
Includes a debugging note (D9): `--log-level DEBUG` passes botocore's wire
log through, and that log prints secret values and the access key id.
Gate: spec AC-7's inline-form search returns nothing (P10 at authoring: 4 lines,
8-11); Python blocks parse; failure table == `_errors.py` classes.
**Done:** 184 lines; `test_readme.py` 10 tests; the inline-form search returns nothing.

- [x] **7.2 The journey example.** [F] `examples/README.md` (new), `examples/conftest.py` (new), `examples/vault_sync_journey/**` (new); `tests/_journey.py` (widened: `Project.from_directory`, and `FUNCTUALIZE_TEST_*` switches pass through to children for 8.1).
Registers the plugin for real, seeds the emulator, syncs, runs, asserts the
hash; calls both providers' `fetch` and `clear_credential_cache()` and each
refusal class.
**Done:** `seed.py` (refuses without an emulator endpoint), `preflight.py`
(fetches each declared source through the providers, prints fingerprints or the
named failure with its remedy, then clears both providers' caches), `jobs.py`,
`config.base.toml`; 3 tests. `examples/conftest.py` loads `tests/_emulator.py`
and `tests/_journey.py` by file path, so the duplicate-code smell planned in
`plan.md` did not arise.

- [x] **7.3 The reference checker example.** [F] `examples/check_references/**` (new).
Offline; uses `parse_reference`, `AwsReference`, `HONOURED_KEYS`,
`InvalidReferenceError`, `UnknownOverrideError`. Also checks that a provider for each scheme is installed
(entry points), which is what makes its test fail when the plugin is
uninstalled (8.1). **Done:** 2 tests. Every public name has an example caller.

- [x] **7.4 Changelog.** [F] `CHANGELOG.md` (this plugin's `[Unreleased]` entry only). **Done:** one new block after the plugin's existing `py.typed` entry; no shared text reflowed.

**Wave 6 complete.**

### Wave 7: published commands

- [x] **8.1 Scenario manifest and uninstall sabotage.** [F] `scenarios.toml` (new), `tests/test_scenarios.py` (new), `tests/test_uninstall_sabotage.py` (new).
Gate: spec AC-6 and AC-7 (scenarios part).
**Done:** 7 CI steps run by the repository's `run-scenario` from a clean copy
with an isolated home; 11 `[[manual]]` entries with owning tiers (the runner
has no per-step tier field, so these sit in a table it ignores); every command
in the README, the example READMEs and docs pages naming the plugin has an
owner. With `aws-sm`/`aws-ssm` dropped from the entry points every example test
fails (4 of 4). Widened [F]: `examples/vault_sync_journey/preflight.py` now
checks functualize's registration first, and its `seed.py`-only test folded
into the journey test, because both passed without the plugin.

**Wave 7 complete.**

### Wave 8: shared pieces (stacked, not waited for)

- [x] **9.1 Rebase and read the shared pieces.** [F] none (git only). **Changed at execution (member decision, option b):** instead of waiting for the bitwarden merge, its shared core commits were cherry-picked unchanged (patch-ids verified identical): the three `FakeKeyring` commits and the wheel-check script. Whichever PR merges first, the other's rebase drops them as duplicates; the bitwarden session reports any change to them. Both read before use: `FakeKeyring` API as sketched; `check_plugin_wheel.py functualize-secrets-aws` passes all 7 steps.
`git fetch && git rebase origin/master`; read `functualize.testing.FakeKeyring`
and `.github/scripts/check_plugin_wheel.py` before relying on them; confirm the
`plugin-credentials` job's shape.

### Wave 9: keyring cells and CI row

- [x] **10.1 Keyring journeys and edges.** [F] `tests/test_journey.py`, `tests/test_journey_edges.py`; `tests/_journey.py` (widened: a caller's `PYTHONPATH`, such as FakeKeyring's shim, no longer drops the network guard).
The 9 keyring cells (`FakeKeyring.env()` for `func`, `.activate()` for the App);
locked keyring, keyring extra absent: refusal and no AWS contact.
**Done:** 18 journeys (9 env, 9 keyring; each keyring cell asserts `get_secret`
was called and `unlock` was not); keyring locked / absent / library not
installed each refuse sync with zero connections and no unlock request.

- [x] **10.2 The CI row.** [F] `.github/workflows/ci.yml` (one `plugin:` entry, one `include:` row).
Gate: spec AC-9 on the pushed PR.
The job is created here with only this plugin's row (the agreed shape: whichever
PR lands first creates it); `actionlint` clean; inserted before `plugin-mcp`.
**Gate met on head beb6bb0f:** all three rows green with
`FUNCTUALIZE_REQUIRE_EMULATOR=1` and the emulator up: 240 tests and 4 examples
passed with nothing skipped, mypy clean, every wheel check passed, on 3.11,
3.12 and 3.13. The first run's 3.11 row was red: the test-only entry-point
wrapper mishandled 3.11's no-argument `entry_points()` mapping and crashed the
load-order journey. Fixed in the harness, with the uninstall check tightened so
a crash in that wrapper cannot count as a sabotaged failure.

### Wave 10: verify

- [x] **11.1 Wiring sabotage and evidence.** [F] none committed; evidence collected for the PR body.
Per production path (sync fetch, run read, each door, cold and warm): commit,
break, watch a named test fail, restore. Full plugin suite and examples with
`FUNCTUALIZE_REQUIRE_EMULATOR=1`; step tier for the diff; `ruff`, `mypy src/`,
`mypy` over the plugin `src`, `lint-imports`.
**Done at 8c81835e**, tree clean before and after every sabotage, each restored
with `git checkout --`. Journey `test_sync_then_read_cold_then_warm_offline`,
`-k aws-sm`:
- sync fetch (`_AwsProvider.fetch` returns a constant): fails at
  `assert sha(value) in cold.output`.
- run read (`VaultSource.get` returns None): all six cells fail (cwd,
  single-file, app × env, keyring).
- wiring (`remote_source=build_vault_source(app)` → `None` in
  `_app/impl.py`): all six cells fail.
- warm only (`VaultSource.get` fails in the second reading process): fails at
  `assert warm.returncode == 0` with the cold run passing.
Plugin tests + examples, emulator required: 244 passed. Step tier: the mapper
selects the plugin tests and 33 root files; together they collide on
`tests/conftest.py` (a mapper limitation), so they ran apart: root 962 passed,
22 skipped. `ruff` clean, `mypy src/` 424 files clean, plugin `mypy` clean,
`lint-imports` 7 kept. Orphan scan: no new plugin symbol without a caller
(`clear_credential_cache` is public, used by the README and the example).

### Wave 11: operator-only

- [x] **12.1 Real-AWS check (spec B16).** [F] none.
Show the member every command first; create one secret and one `SecureString`
under a throwaway prefix; sync, run, `account` match and mismatch; delete both
and confirm deletion. Nothing account-specific is written to a file.
  - **Passed on 2026-12-02** (operator-only; not reproducible by QA). Commands
    shown to and approved by the member first. SSO profile, region pinned with
    `?region=`. Matching `account`: `2 synced, 0 failed`, and the job read both
    values (fingerprints matched; no raw value in its output). Different
    `account`: `0 synced, 2 failed`, `AccountMismatchError during fetch` for both
    doors, non-zero exit. Both resources deleted and confirmed absent, including
    secrets pending deletion. Nothing account-specific written to a file.
  - Observed, not changed: with an SSO profile, botocore's own INFO line
    `Loading cached SSO token for <sso-session>` reaches the sync output. It names
    the SSO session, never a token or value. Left as is, in line with the
    member's decision that boto's own behaviour stays boto's.

### Wave 12: close-out

- [x] **13.1 Tier 1 row and the release-operator handoff.** [F] `plugins/PUBLISHING.md` (this plugin's row and sentence).
Row says Tier 1 only once AC-1 to AC-9 are green. Write the PR body's
release-operator section with the exact floor line (spec AC-10); the plugin's
`pyproject.toml` core range is **not** changed on this branch (D3c).
Gate: `uv lock --check` passes at the head.
  - Checklist walked (each command run at this head): `py.typed` 0 bytes;
    README 184 lines, Published status, every template section, `pip install`
    name matches; 17 test files; boto3 the only non-core dependency;
    classifiers 3/3.11/3.12/3.13 and `Typing :: Typed`; SPDX `Apache-2.0` and
    `grep -c 'License ::'` = 0; `examples/` with a README and two runnable
    examples; build, isolated install and entry points by the CI wheel check.
  - Row now `1 — Ready` with its waivers; only the aws clause of the shared
    sentence changed. CHANGELOG `[Unreleased]` gains "`functualize-secrets-aws`
    is Tier 1". Plugin `pyproject.toml` still `functualize>=0.1.0,<1.0.0`.
  - Gates: `uv lock --check` passes; `tests/cli/test_plugin_catalog.py`,
    `tests/vault_remote/test_handoff.py`, `tests/spec/test_message_hygiene_check.py`:
    168 passed.

---

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["2.1", "2.2", "2.3", "2.4"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["4.1", "4.2"] },
    { "id": 4, "tasks": ["5.1"] },
    { "id": 5, "tasks": ["6.1", "6.2", "6.3", "6.4", "6.5"] },
    { "id": 6, "tasks": ["7.1", "7.2", "7.3", "7.4"] },
    { "id": 7, "tasks": ["8.1"] },
    { "id": 8, "tasks": ["9.1"] },
    { "id": 9, "tasks": ["10.1", "10.2"] },
    { "id": 10, "tasks": ["11.1"] },
    { "id": 11, "tasks": ["12.1"] },
    { "id": 12, "tasks": ["13.1"] }
  ]
}
```
