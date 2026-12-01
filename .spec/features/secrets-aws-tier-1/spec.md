## Spec — `functualize-secrets-aws` becomes a Tier 1 (Published) credential plugin

**Phase:** Specify, revision 1, awaiting the member's confirmation. This spec
states behaviour and acceptance only; `plan.md` decides the mechanism and may
send work back here (`.claude/rules/spec-workflow.md` → *The architecture gate*).
Requirement IDs (P*, L*, B*, S*, D*, N*, K-C*) are those of the plugin test
standard the release gate cites.

### Alignment

**In scope:**

- the package `plugins/credentials/functualize-secrets-aws/`: source fixes that
  wave 1 proves necessary (member decision D2), tests, examples, README,
  metadata;
- this plugin's row and its own sentence in `plugins/PUBLISHING.md`, and its own
  `[Unreleased]` entry in `CHANGELOG.md`;
- one matrix row in a shared interim CI job (D1);
- this plugin's scenario manifest;
- core's `RemoteProvider` protocol **docstring**, and the two texts that quote
  it (D8). Nothing else in `src/functualize/` changes.

**Out of scope:**

- the bitwarden plugin, which runs as a parallel feature on its own branch;
- core vault behaviour, including how `vault sync` renders a provider error
  (research R1). The member chose to leave it unchanged (D7); a core change, if
  ever made, is filed and done separately, not in this feature;
- the generated all-plugin CI matrix and its spec test;
- `[all]` membership and the standalone binary (the plugin stays opt-in);
- package renames;
- any real AWS account in PR CI.

**Shared files, coordinated with the bitwarden feature:** `plugins/PUBLISHING.md`
and `CHANGELOG.md` are edited only at this plugin's own row and entry, with no
reflow of shared text. `.github/workflows/ci.yml` gains one shared job whose
shape both features agreed (B14). Whichever branch merges first creates it with
its own row; the second adds a row.

**Merge order and one dependency (member-confirmed 2026-12-01).** The bitwarden
feature merges first. It makes core's fake Secret Service public test API
(`functualize.testing.FakeKeyring`, with its own ADR) and creates the
`plugin-credentials` job and the shared wheel-check script
`.github/scripts/check_plugin_wheel.py`. This feature's keyring cells (B5, B7)
use `FakeKeyring` and therefore run only after that merge and a rebase; every
other part of this feature is independent of it. This feature never imports the
fake keyring's old private location under `tests/`.

### 1. Problem

The plugin works and is carefully reasoned, but nothing proves it works for a
user, and nothing runs its tests:

- **No CI of any kind.** `rg -c "secrets-aws|secrets_aws" .github/workflows/` →
  no match. The plugin is outside `[all]` and the dev group, so root CI never
  installs it.
- **Every test is against fakes.** 72 pass, and the 1 emulator module skips
  without `AWS_ENDPOINT_URL` (R6). No test boots an app, runs `func builtin
  vault sync`, or has a job read a synced value.
- **The README teaches a form core refuses** (R4) and is not on the Tier 1
  template (43 lines; no install, quick start, feature list or API reference).
- **No `examples/`** (`ls plugins/credentials/functualize-secrets-aws/examples`
  → no such directory).
- **Suspected defects** visible from the code, to be measured before any fix:
  boto3 imported on every boot against the 50 ms plugin import rule (R2);
  `is_ready()` judging a per-value identity by the ambient chain (R3); and the
  plugin's refusal messages not reaching the user through `vault sync` (R1).

### 2. Premises, verified

| # | Claim | Command | Result |
|---|---|---|---|
| P1 | Baseline suite | `uv run pytest plugins/credentials/functualize-secrets-aws/tests -q -rs` | `72 passed, 1 skipped` (the emulator module, "No AWS emulator reachable") |
| P2 | No CI references the plugin | `rg -c "secrets-aws\|secrets_aws" .github/workflows/` | no match |
| P3 | No shared plugin CI job exists | `rg -n "plugin-credentials\|plugin-suites" .github/workflows/` | no match. Only `plugin-mcp` and `plugin-substrate-sqlite` (`ci.yml:277`, `:312`) |
| P4 | `py.typed` is in the source tree | `ls plugins/credentials/functualize-secrets-aws/src/functualize_secrets_aws/py.typed` | present. The built wheel is checked by AC-3 |
| P5 | Public surface | `__init__.py` `__all__` | 9 names: `HONOURED_KEYS`, `AccountMismatchError`, `AwsReference`, `InvalidReferenceError`, `ParameterStoreProvider`, `SecretNotFoundError`, `SecretsManagerProvider`, `clear_credential_cache`, `parse_reference` |
| P6 | Two entry points | `pyproject.toml` `[project.entry-points."functualize.remote_providers"]` | `aws-sm`, `aws-ssm` |
| P7 | Declared ranges | `pyproject.toml` | `functualize>=0.1.0,<1.0.0`, `boto3>=1.34.0`. Core on master is `0.4.0` (`grep -m1 ^version pyproject.toml`) |
| P8 | Classifiers and licence | `pyproject.toml` | Python 3/3.11/3.12/3.13, `Typing :: Typed`, `Development Status :: 3 - Alpha` (as all 13 plugins), SPDX `Apache-2.0`, no `License ::` |
| P9 | No property tests | `rg -c hypothesis plugins/credentials/functualize-secrets-aws` | no match |
| P10 | The README's TOML uses the inline form | `rg -n '^(password\|replica\|api_url\|token) *=' plugins/credentials/functualize-secrets-aws/README.md` | lines 8-11 |
| P11 | Sync renders only the class name of a provider exception | `rg -n "during fetch" src/functualize` | `src/functualize/app/utils.py:2121`, pinned by `tests/cli/test_vault_commands.py:1027-1028` |
| P12 | Boot loads every remote provider entry point | `rg -n "discover_entry_points\(\)" src/functualize` | `_app/boot.py:1057` (step 5), unconditional |
| P13 | The plugin imports boto3 at module level | `rg -n "^import boto3" plugins/credentials/functualize-secrets-aws/src` | `_session.py:34` |
| P14 | Emulator references are unpinned | `rg -n "floci/floci" -g '!graphify-out/**' .` | every hit is `floci/floci:latest`; floci `2.1.0` is the measured version (`contributor/reference/substrate-capability-matrix.md:433`) |

### 3. Prior art

- **ADR-016** (`contributor/adr/016-remote-source-activation.md`): jobs read the
  encrypted local vault and never the network; `vault sync` is the only remote
  operation. The network-blocked second run (B6) is this ADR's claim, tested.
- **Plugin import budget** (`contributor/reference/performance.md` § *Plugin
  Import Budget*; `contributor/guides/plugin-development.md:289-293`): under
  50 ms, no heavy SDK import at module level. The current plugin contradicts it
  (R2). This spec follows the rule rather than arguing with it.
- **Sync hides provider error text** (`app/utils.py:2113-2122`): a deliberate
  security decision, pinned by a test. This spec does **not** contradict it;
  the plugin communicates within it through exception class names (D7, B8).
- **Wiring discipline** (`contributor/guides/wiring-discipline.md`): every
  production path cold and warm, each broken once to prove a test notices.
- **Pitfalls** (`contributor/reference/pitfalls.md`): #2 (blanket
  `except` turns typos into silent no-ops: the shape of R3's `is_ready`), #12
  (lazy boot import assumptions), #15 (assert the right answer, not the absence
  of one wrong answer: applies to every leak assertion).
- **Public API example coverage** (`contributor/reference/public-api-example-coverage.md`):
  every public name has a caller in `examples/`.

### 4. User stories

- **US-1.** As a developer, I `pip install functualize-secrets-aws`, add one
  `[[vault_secret]]` block naming `aws-sm://…` or `aws-ssm://…`, run
  `func builtin vault sync`, and my job reads the value. The README's quick start
  is exactly these steps, and they work as written.
- **US-2.** As a developer working offline or on a plane, my jobs keep running
  from the vault with no network, and nothing tries to reach AWS.
- **US-3.** As a developer with several AWS identities, I pick one per value with
  `profile`, `role` and `region`, and assert the account with `account`. A wrong
  account is refused before anything is stored.
- **US-4.** As a developer whose sync fails (no credentials, expired SSO login,
  missing region, wrong account, a typo in an override, a missing secret), I can
  tell which entry failed, why, and what to do, without the secret or my
  credentials appearing anywhere.
- **US-5.** As a developer who installs the plugin and never configures it, my
  `func` commands behave and start as they did before.
- **US-6.** As a contributor or CI, I run the plugin's tests and examples against
  a pinned local emulator, with no AWS account, and a missing emulator fails the
  run instead of skipping it.
- **US-7.** As a maintainer releasing 0.5.0, the built wheel installs alone next
  to core, loads both entry points, and its metadata is true.

### 5. Behaviour

**B1: reference grammar (K-C1, B3).** `parse_reference` accepts
`<name>[?<key>=<value>[&…]]` with keys `profile`, `role`, `region`, `account`,
and refuses, before any AWS call: an empty name; an unknown key (with a
did-you-mean suggestion when one is close); a repeated key; a key without `=`, an
empty value or an empty entry; an `account` that is not 12 digits; a `region`
that does not have a region's shape; a `role` that is not a full IAM role ARN.
Rendering a parsed reference back and parsing it again yields an equal
reference; `+` is never read as a space; percent-encoding decodes; names keep
their slashes, colons and ARNs.

**B2: both sources resolve (K-C2).** `aws-sm://` returns a Secrets Manager
secret's string; a binary secret is refused, not guessed. `aws-ssm://` returns a
`String` or a decrypted `SecureString`; decryption is always requested.

**B3: identity per value (K-C4).** With no override, the ambient boto3 chain is
used unchanged. `profile` selects a named profile; `role` is assumed from the
profile (or the ambient chain); `region` reaches the client, including after an
assumption; `account` is checked against the identity that actually resulted,
after any assumption, and a mismatch refuses that entry with nothing stored.
Assumed-role credentials live only in process memory: never on disk, never in
the vault. They are cached **per provider object** (member decision D4b), so
one role under one provider is assumed once per sync and re-assumed shortly
before it expires; two apps in one process never share a cache; and clearing
one provider's cache leaves every other provider's alone. No module-level
mutable state remains in the package (`.spec/CONSTITUTION.md` → *Forbidden
Patterns*).

**B4: readiness is truthful (R3).** A reference whose own `profile` supplies
credentials syncs even when the ambient chain has none. A provider is reported
"not ready" only when it truly cannot obtain credentials, and an expired SSO
login is reported as expired, not as absent. (Mechanism follows wave 1's
measurement and member decision D2.)

**B5: the full journey, every door (K-C3, S4, L6, L7).** From an empty vault:
`func builtin vault sync` fetches each declared value once and stores it, then
the job reads the expected value. This holds for `func` run from the project
directory, `func` in single-file mode, and a `FunctualizeApp`; on a cold and on
a warm discovery cache; with the vault key from `FUNCTUALIZE_VAULT_KEY` and from
the OS keyring.

**B6: runs never touch the network (K-C3, ADR-016).** After a sync, a job run
with every outbound connection blocked succeeds with the same value and makes
zero connection attempts. The same holds for `vault status`, `vault list` and
`func --help`.

**B7: vault-key and vault-state paths (journey edges).** With no key, a wrong
key, a locked keyring, or the keyring extra not installed, `vault sync` refuses
with core's documented message **and contacts no AWS endpoint**. Group-, job- and
environment-scoped declarations (`config.base.toml` vs a `config.prod.toml`
overlay) sync to their own identities. A fallback chain
`aws-sm://… | aws-ssm://…` falls through to the entry that answers. A stale vault
warns and the run continues.

**B8: refusals are identifiable by class name (B2, S5, R1; member decision
D7).** Core prints only `<provider>: <ExceptionClass> during fetch` for a
failed entry, and this feature does not change that. So the plugin raises one
distinctly named exception per failure, the name alone says what went wrong, and
the README's failure table maps each name to its cause and remedy. For every row
below, `vault sync` prints that class name for the failed entry, exits
`ExitCode.REFUSED`, raises no traceback of its own (records botocore itself
logs pass through unchanged, D9), and still syncs the other entries:

| Failure | Class the user sees | Status |
|---|---|---|
| unknown override key | `UnknownOverrideError` (an `InvalidReferenceError`) | new |
| other malformed reference (empty name, repeated key, missing `=`, empty value, bad `account`/`region`/`role` shape) | `InvalidReferenceError` | exists |
| account mismatch | `AccountMismatchError` | exists |
| secret or parameter not found | `SecretNotFoundError` | exists |
| binary secret | `BinarySecretError` | new (today mis-named `InvalidReferenceError`) |
| no credentials anywhere | `CredentialsNotFoundError` | new |
| expired SSO login | `SsoSessionExpiredError` | new |
| no region set | `RegionNotSetError` | new |
| endpoint unreachable | `EndpointUnreachableError` | new |
| access denied | `AccessDeniedError` | new |
| plugin not installed | core's `<provider>: not installed` | core, unchanged |

Any other AWS failure keeps botocore's own class. Each plugin exception's
message still names the entry and the remedy for callers that read it (the
`check_references` example, direct API use), and contains no value and no
credential. Class names are provisional until Plan; the one-name-per-failure
rule is not.

**B9: secrets never leak (K-C5, B4).** In every journey and every refusal, the
secret value and every credential (access key, secret key, session token,
assumed-role credentials) are absent from stdout, stderr, log records,
`vault status`, `vault list`, `vault inspect`, `--json` output, exception text
and `repr`, at the default log level and at `INFO`. Assertions check for the
known sentinel values, not for the absence of one guessed wrong string
(pitfall #15). **At `--log-level DEBUG`, botocore's own wire logging (request
headers, response bodies) passes through unchanged and does carry the value and
the access key id** (member decision D9); the README says so where it documents
debugging, and nothing in this plugin writes a value to a log.

**B10: installed but unconfigured is inert and cheap (L2, N1).** With the plugin
installed and no `[[vault_secret]]` naming it, every `func` command behaves as
without it, and importing and instantiating the plugin's entry points stays
within the 50 ms plugin import budget (boto3 is imported only when a value is
fetched).

**B11: loading and coexistence (L1, L3, L5, L8).** Core's real entry-point loader
loads both providers; `vault status` lists `aws-sm, aws-ssm`. With every `[all]`
plugin installed beside it, under two different load orders, the journey's
result is unchanged. If the plugin cannot load (for example boto3 fails to
import), unrelated commands still work and the failure is observable.

**B12: the artifact, not the workspace (P1–P5).** The built wheel and sdist pass
`twine check --strict`; the wheel contains `py.typed`, `LICENSE`, `NOTICE` and
the package files; in a fresh virtual environment with only the core wheel and
this wheel, the package imports, both entry points load, and `pip check` is
clean. The suite passes at boto3's lowest allowed version. Every runtime import
of another distribution is declared, and nothing imports `functualize._*`.

**B13: documentation and examples (D1–D4, S1–S3, P7).**

- README on the Tier 1 template, `Published` banner, ≥30 lines: install, quick
  start using `[[vault_secret]]`, ≥3 features, both URI schemes, the four
  overrides, setup, the failure table, the local-vault boundary, the API
  reference, and development/test instructions. No retired inline form.
- `examples/README.md` names every example and its command.
- `examples/vault_sync_journey/`: a self-contained project that registers the
  plugin for real, syncs from the emulator, and has a job read the value.
- `examples/check_references/`: an offline checker that reports every malformed
  `aws-sm`/`aws-ssm` source in a config file without contacting AWS.
- Together the examples call all 15 public names (the 8 kept from today, the 7
  exception classes B8 adds) and both providers' `clear_credential_cache()`
  method.
- Every example test fails when the plugin's entry points are removed.
- A scenario manifest lists every command the README, examples and docs publish
  for this plugin, with expected output, each marked `ci` or with its owning
  manual tier. Every `ci` scenario passes from a clean clone with `HOME` and
  `XDG_*` isolated.
- Every Python block in the README and examples parses and imports only public
  names that exist.

**B14: CI (C1–C4, K-C2; member decision D1).** A shared interim job
`plugin-credentials` in `.github/workflows/ci.yml` runs one matrix row per
credential plugin across Python 3.11, 3.12 and 3.13. This plugin's row:
starts a pinned floci container in a row-gated step and waits until it is
ready; sets `FUNCTUALIZE_REQUIRE_EMULATOR=1`, under which a missing emulator
**fails** instead of skipping; runs the plugin's tests and examples, `mypy` over
its `src`, and B12's build and isolated-install checks. The job is marked
`TRANSITIONAL`, naming the generated all-plugin matrix as its replacement. No
real AWS credential or secret is used in PR CI.

**B15: version floor (P4; member decisions D3, D3c).** The plugin's core
requirement in the 0.5.0 release is `functualize>=0.5.0,<0.6.0`. It cannot land
on this branch: `uv lock` resolves the workspace as one, and with core still at
`0.4.0` no lock satisfies it, so every CI job of this PR would fail. The line
therefore rides the release PR, next to the version bump that makes it
resolvable; this PR's body hands the release operator the exact one-line
change. On this branch the range stays `functualize>=0.1.0,<1.0.0`, disclosed
as transitional in `tasks.md`.

**B16: real AWS, operator-only (member decision D5).** Once, before the PR is
marked ready, on the operator's machine and never in CI: with the operator's SSO
profile, create one Secrets Manager secret and one SSM `SecureString` under a
throwaway prefix, run the journey and the `account` match and mismatch, then
delete both. Every command is shown to the member before it runs. No file and no
PR text names the profile, the account or the resources; the PR states only that
a manual live check passed on an operator machine.

### 6. Required coverage

The core cross-product runs every cell in full. Factors outside it are covered
in pairs.

**Core cross-product: 18 journeys.** Source {`aws-sm`, `aws-ssm` `String`,
`aws-ssm` `SecureString`} × vault key {`FUNCTUALIZE_VAULT_KEY`, keyring} × door
{`func` CWD, `func` single-file, `FunctualizeApp`}. Each journey:

1. empty vault → `vault sync` against the emulator: one fetch per value, exit 0;
2. job run, **cold** cache: expected value;
3. job run, **warm** cache, network blocked: expected value, zero connection
   attempts;
4. at every step: B9's leak assertions over stdout, stderr, logs,
   `vault status`, `vault list` and `--json` output.

**Pairs:**

| Factor | Cells |
|---|---|
| Grammar (B1) | property tests over names × every subset of overrides; every refusal class |
| Identity (B3, B4) | none / `profile` / `role` / `region` / `account` match / `account` mismatch, each × {SM, SSM}; static env keys vs SSO profile vs expired SSO token; `?profile=` with an empty ambient chain |
| Vault key (B7) | no key / wrong key / locked keyring / keyring extra absent, each × {`func`, App}, each asserting no AWS contact |
| Vault state (B7) | group / job / environment overlay; fallback chain; stale vault |
| Refusals (B8, B9) | every row of B8 × leak assertions |
| Loading (B10, B11) | inert-when-unconfigured; import budget; `[all]` coexistence × two load orders; boto3 import failure |
| Install (B12) | workspace vs built wheel in a fresh venv; boto3 lowest-direct |
| Python | 3.11, 3.12, 3.13 (CI matrix) |
| Platform | Linux glibc in CI. musl: a statement (pure-Python plugin, opt-in, outside `[all]`). macOS, Windows: later manual pass |
| Real AWS (B16) | operator-only, once |

### 7. Decisions and open items

**Member decisions (2026-12-01):**

- **D1.** CI is one row in the shared interim `plugin-credentials` matrix job,
  agreed with the bitwarden feature: `FUNCTUALIZE_REQUIRE_EMULATOR=1` on every
  row; each row starts its own emulator in a row-gated step. No separate
  one-off job for this plugin.
- **D2.** Plugin source may change, inside this package only, for defects that
  wave 1 proves with a failing test first.
- **D3.** The core floor becomes `functualize>=0.5.0,<0.6.0` for 0.5.0. This is
  the member's approval of a dependency-policy change for this plugin.
- **D8 (plan review).** `is_ready()` may answer "can attempt a fetch" (B4), and
  core's `RemoteProvider` protocol docstring is reworded **in this feature** to
  say so, instead of mandating environment-only credentials. Docstring only: no
  signature, no behaviour, no rendering change in core. The two places that
  quote the old mandate (`src/functualize/_config/vault_keys.py:20-21`,
  `contributor/adr/016-remote-source-activation.md:160-161`) are kept truthful:
  the module docstring is reworded, and the ADR gains an amendment note rather
  than an edit to its decision text. Prior art: the bitwarden plugin's `bwpm`
  provider already returns `True` from `is_ready()` for the same reason.
- **D9 (wave-2 checkpoint).** What reaches the user through a library's own
  logging is the library's documented behaviour, and each plugin decides what
  it sanitizes. This plugin does not filter, re-level or silence botocore's
  loggers: its INFO lines, its warning and traceback on a failed SSO refresh,
  and its DEBUG wire log (which prints secret values and the access key id) pass
  through `func`'s root logger as they are (research R11). The plugin's own
  messages and refusals still carry no value or credential, and the README
  warns about `--log-level DEBUG`.
- **D3c (replaces the earlier b′ placement, found at plan review).** The floor
  line rides the release PR with the version bump, not this branch, because
  `uv lock` cannot resolve it while workspace core is `0.4.0` and the PR's CI
  would go red.
- **D4.** The public names stay, except as D4b changes one; two examples
  (`vault_sync_journey`, `check_references`) cover them.
- **D4b (Plan's architecture gate sent this back).** The module-level
  assumed-role cache (`_ASSUMED`, `_LOCK` in `_session.py`) is a forbidden
  pattern, so each provider owns its cache and lock, and
  `clear_credential_cache()` moves from a module function to a method on each
  provider. Nothing outside this package referenced the function or the cache
  (`rg` over the repository: 4 files, all in this plugin). The member asked that
  the bitwarden feature be told, because its `_client.py` holds the same
  pattern; that change is the bitwarden feature's, not this one's.
- **D4c.** `clear_credential_cache()` stays, as a method. The bitwarden feature
  removes its `clear_client_cache` outright, because its cache key includes the
  access token itself, so nothing ever needs clearing. This plugin's key is
  `(profile, role, region)`: re-logging the same profile name as a different
  person leaves the old assumed-role credentials cached until they expire (up
  to about an hour), and the method lets a long-running app drop them without
  a restart. The two plugins differ here on purpose.
- **D5.** One operator-only real-AWS check (B16); the agent creates and deletes
  the throwaway resources after showing the commands.
- **D6.** The emulator is floci, pinned by image digest. Locally the container
  is `functualize-secrets-aws-floci` on host port 4576, distinct from the
  bitwarden feature's emulator.

- **D7 (was open item O1).** Plugin-only: one distinctly named exception class
  per failure, documented in the README's failure table (B8). Core's
  class-name-only rendering stays as it is; changing it is not part of this
  feature.

**Open:** none.

### 8. Acceptance criteria

Each criterion is a command at the implementation head, from a clean clone after
`uv sync --all-packages --all-extras`, with `HOME` and `XDG_*` isolated, no
`AWS_PROFILE`/`AWS_ACCESS_KEY_ID` in the environment, and the pinned floci at
`AWS_ENDPOINT_URL` where stated.

- **AC-1 (B1–B4, B8, B9).** `FUNCTUALIZE_REQUIRE_EMULATOR=1 AWS_ENDPOINT_URL=<floci> uv run pytest plugins/credentials/functualize-secrets-aws/tests -q -rs` exits 0 with **zero skips**. With `AWS_ENDPOINT_URL` unset and `FUNCTUALIZE_REQUIRE_EMULATOR=1`, it exits non-zero naming the missing emulator.
- **AC-2 (B1).** The plugin suite's property tests run as part of AC-1's command (the root `--run-slow` option is defined in `tests/conftest.py:91` and does not reach a plugin suite, so they are not hidden behind it), cover round-trip and every refusal in B1, and `uv run pytest plugins/credentials/functualize-secrets-aws/tests -q -k property` selects at least one test per B1 refusal.
- **AC-3 (B12).** `uv build --package functualize-secrets-aws` exits 0; `twine check --strict` on both artefacts exits 0; the wheel's file list contains `functualize_secrets_aws/py.typed`, `LICENSE` and `NOTICE`; the isolated-install check (fresh venv, only the two wheels) imports the package, loads `aws-sm` and `aws-ssm`, and `pip check` is clean.
- **AC-4 (B5, B6).** All 18 core journeys pass, each step 3 recording zero connection attempts. Breaking the vault read path so a run calls the provider makes step 3 fail (sabotage, recorded).
- **AC-5 (B7, B11, B10).** The pair tests for vault key, vault state, loading and coexistence pass. Importing and instantiating both entry points measures under 50 ms, and `boto3` is absent from `sys.modules` after a `func` command with no `[[vault_secret]]` naming the plugin.
- **AC-6 (B13).** `uv run pytest plugins/credentials/functualize-secrets-aws/examples -v` exits 0 against the emulator. With the plugin's entry points removed from installed metadata, every example test fails (sabotage per example, evidence in the PR).
- **AC-7 (B13).** The scenario manifest's `ci` scenarios pass from a clean clone; every README and example Python block parses; `rg -n '^(password|replica|api_url|token) *= *"aws-' plugins/credentials/functualize-secrets-aws` returns nothing; each of the 15 public names (8 kept, 7 from B8) and the providers' `clear_credential_cache()` method has a caller under `examples/`.
- **AC-7a (B3, D4b).** `uv run python -c "import functualize_secrets_aws as m; print(hasattr(m, 'clear_credential_cache'), m.SecretsManagerProvider().clear_credential_cache() is None)"` prints `False True`; an AST scan of the package finds no module-level assignment of a mutable container or lock; a test assumes one role under two provider objects and shows that clearing one leaves the other's cached assumption in place.
- **AC-7b (B8).** For each B8 row, a test drives `vault sync` through `func` and asserts the output line `<provider>: <ClassName> during fetch` with that row's class name, exit `ExitCode.REFUSED`, no traceback raised by the plugin (botocore's own logged records excepted, D9), and the other entries synced. The README's failure table lists exactly the B8 classes (asserted by a test that compares the table with the package's exception classes).
- **AC-8 (B13).** The Tier 1 checklist in `plugins/PUBLISHING.md` is walked row by row in the PR, each with its command. The plugin's row there says Tier 1 only after AC-1 to AC-7 are green, and the stale "no `py.typed` … no `examples/`" sentence about this plugin is corrected. `CHANGELOG.md` `[Unreleased]` has this plugin's entry.
- **AC-9 (B14).** On the PR, the `plugin-credentials` job's `functualize-secrets-aws` rows (3.11, 3.12, 3.13) run AC-1, AC-3 and AC-6 green, with the emulator test executed, not skipped. The job carries a `TRANSITIONAL` marker.
- **AC-10 (B15).** At the head, the plugin's `pyproject.toml` still declares `functualize>=0.1.0,<1.0.0` and `uv lock --check` passes. The PR body carries a section for the release operator with the exact one-line change (`"functualize>=0.5.0,<0.6.0"` in `plugins/credentials/functualize-secrets-aws/pyproject.toml`) to make in the release PR beside the version bump. The completion summary repeats it.
- **AC-11 (quality gates).** `ruff check`, `ruff format --check`, `mypy src/`, `mypy plugins/credentials/functualize-secrets-aws/src` and `lint-imports` pass, as does the step tier for the diff. No `[all]` or binary change: `git diff origin/master -- pyproject.toml .github/scripts/bake.sh` shows no change to the `[all]` list.
- **AC-12 (B16, operator-only; not a PR gate).** The real-AWS check passes; the throwaway resources are confirmed deleted; the completion summary records that it ran, with no account details.
- **AC-13 (hygiene).** No tracked file this feature merges (the package, `plugins/PUBLISHING.md`, `CHANGELOG.md`, `.github/workflows/ci.yml`) and no PR title, PR body or commit message carries a tracker key, a wiki link or page id, a home-directory path, a profile name or an account id. Checked by a scan of `git diff origin/master` and of the PR text before the PR is marked ready. (`.spec/features/` is removed before merge and is not scanned; it would match its own pattern.)
