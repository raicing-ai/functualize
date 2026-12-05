# Spec — secrets-bitwarden-tier1

**Goal:** promote `functualize-secrets-bitwarden` from Tier 2 — Bundled to
Tier 1 — Published before the 0.5.0 tag, by meeting the plugin test standard
(§4.8: all R rows, all K-C rows, S1–S4, D1–D4) with evidence, and saying so in
`plugins/PUBLISHING.md` only once the evidence exists.

**Baseline:** `master` @ `6699d442`. Package suite: 125 passed, 2 skipped (the
two skips are the Vaultwarden and live-`bws` modules). Built wheel carries
`py.typed`, `LICENSE`, `NOTICE` and both entry points; `twine check --strict`
passes; a fresh venv with only the two built wheels imports the package, loads
`bws` and `bwpm`, and `pip check` is clean. `bitwarden-sdk` has no musl wheel
(`uv pip compile --python-platform x86_64-unknown-linux-musl` → unsatisfiable).
No CI job runs any of this package's tests. See `research.md` for what the
spike found.

## Decisions already taken (maintainer, 2026-12-01)

| # | Decision |
|---|---|
| DEC-1 | CI is one shared job, `plugin-credentials`, a matrix with one row per credential plugin (this one and `functualize-secrets-aws`), Python 3.11/3.12/3.13 legs. Each row starts its own emulator in a row-gated step; every row sets `FUNCTUALIZE_REQUIRE_EMULATOR=1`, which turns an emulator skip into a failure. Whichever PR merges first creates the job with its own row only. No one-off per-plugin job. Folds into the generated `plugin-suites` job when that exists. |
| DEC-2 | The plugin's core dependency is narrowed to **its own minor version**: `functualize>=X.Y.0,<X.(Y+1).0` where `X.Y` is the plugin's version. On this branch that is `>=0.4.0,<0.5.0`; a test makes release PR #99 move it to `>=0.5.0,<0.6.0` when it bumps the version. |
| DEC-3 | `bws://` is tested in CI against a fake SDK boundary only, under a written waiver. One operator-only live run against real Secrets Manager happens once, at the end, on the final commit; the PR records the commit and pass count only. |
| DEC-4 | Do not rename the package, change its dependencies beyond DEC-2, add it to `[all]`, or bake it into the standalone binary. |
| DEC-5 | Remove `clear_client_cache` with the module singleton (AC-35); no shim. |
| DEC-6 | Core's fake Secret Service (`tests/integration/_fake_keyring.py`) becomes **public test API** in `functualize.testing`, so this plugin — and any project testing its own keyring states — uses it through a supported door instead of reaching into core's test tree. Core's own keyring E2E moves onto it; the private copy is deleted. (Raised by the Plan gate's surviving-smell review.) |

## Problem

The package is shipped and documented but nothing proves it works through the
doors a user uses:

1. No CI job runs its tests, so a regression lands green.
2. Its Vaultwarden integration module **cannot pass** (research R-2), and its
   setup instructions no longer work against current `bw` (R-1.2). A real
   `bwpm://` path has never been exercised.
3. There is no test of the journey the package exists for — declare a source,
   `func builtin vault sync`, a job reads the value, a later run never touches
   the provider (ADR-016).
4. There are no property tests of either reference grammar, no leak
   assertions, no example, no scenario manifest, and the README is not on the
   Tier-1 template.
5. A `vault sync` user sees only an exception class name when a fetch fails
   (R-3); the remedy the plugin wrote is not reachable from the report.

## User stories

- **US-1.** As a developer on a self-hosted Vaultwarden, I declare
  `source = "bwpm://deploy-token/password"`, run `bw unlock`, run
  `func builtin vault sync`, and my job receives the password — and runs with
  no network after that.
- **US-2.** As an operator using Bitwarden Secrets Manager, I export a
  machine-account token, declare `bws://<uuid>` or `bws://<KEY>`, sync, and my
  job receives the value.
- **US-3.** When sync fails, the report tells me which secret failed and a
  class name I can look up in the README to find the one thing to do.
- **US-4.** As a maintainer, a PR that breaks any of this goes red in CI
  without anyone holding a Bitwarden account.
- **US-5.** As a user on Alpine, I am told up front that this plugin does not
  install there, and why.

## Behaviour that must hold (the acceptance criteria)

Requirement IDs in brackets are from the plugin test standard §4. Every AC is
satisfied by a cited test path or a recorded waiver.

### Package and distribution

- **AC-1** [P1] `uv build --package functualize-secrets-bitwarden` produces a
  wheel and an sdist; `twine check --strict` passes both; metadata carries
  SPDX `License-Expression: Apache-2.0` and no `License ::` classifier.
- **AC-2** [P2, L1] In a fresh venv holding only the built core wheel and the
  built plugin wheel (no workspace on `sys.path`), on each of Python 3.11, 3.12
  and 3.13: the package imports, core's own entry-point loader registers both
  `bws` and `bwpm`, and `pip check` is clean.
- **AC-3** [P3] `Typing :: Typed` is declared if and only if `py.typed` is in
  the wheel; the Python classifiers equal the CI matrix (3.11, 3.12, 3.13).
- **AC-4** [P4, DEC-2] The declared core range equals the plugin's own minor
  window, asserted by a test that reads both versions from `pyproject.toml`.
  The package suite passes with `bitwarden-sdk` resolved at its declared floor
  (`uv sync --resolution lowest-direct` or an explicit `==2.0.0` pin).
- **AC-5** [P5] The plugin's source imports no `functualize._*` module, and
  every top-level distribution it imports at runtime is a declared dependency.
- **AC-6** [P6] The package hard-codes no runtime version string; if one is
  exposed it is read from `importlib.metadata`.
- **AC-7** [P7] `__all__` is pinned by a snapshot test (25 names after AC-35
  removes `clear_client_cache`), and every name in it has at least one caller
  under `examples/`.
- **AC-8** [P9, DEC-4] A compile-only check shows the package resolves for
  linux-glibc (x86-64, aarch64), macOS (x86-64, arm64) and Windows x86-64, and
  does **not** resolve for linux-musl; a test asserts the root `[all]` extra and
  the standalone bake exclude it. The README states the exclusion.

### Loading and coexistence

- **AC-9** [L1] Loaded by core's real `functualize.remote_providers` discovery,
  and the effect is observed: a `bwpm://` declaration syncs.
- **AC-10** [L2] Installed but unconfigured is inert: in a project with no
  `bws://`/`bwpm://` declaration, `func --help`, a job run and `vault sync`
  give the same output with and without the plugin, no `bw` process is spawned
  and `bitwarden_sdk` is never imported.
- **AC-11** [L3] With every first-party plugin installed (the `[all]` set plus
  `functualize-secrets-aws`), and with the remote-provider entry points loaded
  in both forward and reverse order, both providers register and the journey
  result (AC-21) is unchanged.
- **AC-12** [L4] The settings the plugin documents are honoured through `func`:
  `BWS_ACCESS_TOKEN`, `BWS_ORGANIZATION_ID`, `BWS_API_URL`, `BWS_IDENTITY_URL`
  reach the SDK boundary; `BW_SESSION` reaches the `bw` child only through the
  inherited environment, never as an argument.
- **AC-13** [L5] If either entry point fails to load, boot logs a warning
  naming it, the other provider and unrelated commands still work, and `vault
  sync` reports the affected declaration as `MISSING … no plugin registers
  <id>` with exit code `REFUSED`.
- **AC-14** [L6] Cold and warm discovery-cache boots give the same result (part
  of the AC-21 cross-product).
- **AC-15** [L7] The journey holds through `func` in CWD mode, `func` in
  single-file mode, and an embedding `FunctualizeApp`.

### Behaviour, grammar, leaks

- **AC-16** [B1] Every public function and method in `__all__` has a test
  asserting its result (value returned, exception class raised and its
  message), not merely that it ran.
- **AC-17** [B2, K-C4] Every documented refusal is tested end to end, for both
  products: the state → the exception class → the `vault sync` report line →
  exit code `REFUSED`, with no traceback on stderr. The README carries a table
  mapping **every** exception class the providers can raise to its remedy, and a
  test fails if a raisable class is missing from that table (R-3).
  `bwpm` states: `bw` absent, not logged in, locked, `BW_SESSION` absent, server
  pointed elsewhere, item not found, item name ambiguous, field absent,
  duplicate custom field, `bw` timeout, `bw` failing otherwise. `bws` states:
  token absent (reported as *not ready*), token rejected, organization absent
  for a key name, key ambiguous, secret not found.
- **AC-18** [B3, K-C1] Hypothesis property tests (`slow` marker) for both
  grammars: every valid reference parses and round-trips through its parsed
  form; every refusal class holds for generated inputs — unknown `bwpm` field,
  any `?query` on `bwpm`, unknown or inapplicable `bws` override, malformed
  uuid-or-key, empty segments.
- **AC-19** [B4, K-C5] With a sentinel secret value, a sentinel `BW_SESSION`
  and a sentinel `BWS_ACCESS_TOKEN`: none appears in `func` stdout, stderr, the
  log file, `vault status`, `vault list`, `vault sync --json`, a job run under
  `--emit-format json`, or the text of any exception the providers raise —
  including the `bw` timeout path. Each absence is paired with a positive
  assertion that the job received exactly the sentinel value.

### Credential-source journeys

- **AC-20** [K-C2] A CI leg runs the `bwpm` tests against a throwaway
  Vaultwarden and a **pinned** `bw` CLI, with an account created inside the
  job and no repository secret. On that leg a skip is a failure
  (`FUNCTUALIZE_REQUIRE_EMULATOR=1`), and the leg asserts a non-zero count of
  Vaultwarden tests executed.
- **AC-21** [K-C3, S4] The vault journey, as one test per cell: declare a
  `[[vault_secret]]` → `func builtin vault sync` → the job reads the expected
  value → a **second run with the provider unreachable** (no `bw` may spawn and
  no socket may open) still reads the same value. Cells are the cross-product
  in *Test matrix*; leak assertions (AC-19) run in every cell.
- **AC-22** [K-C4] Identity and persistence: after any sync, no session key or
  access token exists anywhere the plugin or core writes (vault file, config,
  cache, state dirs); the vault holds only the fetched value. A token for the
  wrong organization and a `bw` pointed at another server each refuse with
  their own class.
- **AC-23** [DEF, R-2] The Vaultwarden integration module runs and passes
  under its opt-in (it currently cannot), and its setup instructions work on
  the pinned `bw`.
- **AC-35** [K-C4, constitution *Forbidden Patterns*; added by the Plan
  architecture gate] The `bws` provider holds no module-level state. Its
  authenticated client belongs to the provider instance and is keyed by the
  identity it was built for (access token, API URL, identity URL): two fetches
  under one identity authenticate once; a fetch after the token or either URL
  changed in the same process authenticates again and never answers from the
  previous account. `clear_client_cache` is removed from the module and from
  `__all__` — with no global there is nothing to clear.

### Core addition: a public fake keyring (DEC-6)

- **AC-36** `functualize.testing` exports `FakeKeyring`: a Secret Service stand-in
  a test configures by state — `unlocked`, `locked`, `empty`, `absent`, `raises`
  — with a stored vault key and an unlock answer (`accept` / `cancel`). It makes
  **a `func` child process** use it (an environment mapping to merge into the
  child's env) and makes **the current process** use it (a context manager that
  restores everything on exit). It reports what was touched (import, bus
  connect, secret read, unlock requested) and the stored key after a run. It
  works from an installed wheel (no repository path). It needs the `keyring`
  extra, and it is Linux/Secret-Service only: on macOS and Windows, core picks
  another adapter, so constructing it there raises an error that says so.
- **AC-37** Core's keyring E2E (`tests/integration/test_vault_keyring_unlock_e2e.py`)
  runs on `FakeKeyring` with the same assertions and the same pass count, and
  `tests/integration/_fake_keyring.py` is deleted — one fake, not two.
- **AC-38** The addition follows `contributor/guides/adding-public-api.md`: an
  ADR records the decision; `tests/test_public_api_surface.py` pins it; every
  public member has a caller under `examples/` (a test in
  `examples/standalone/secrets_lab` exercising a locked and an unlocked
  keyring); `docs/api/testing.md` documents it; `mypy --strict` and
  `lint-imports` pass.

### Scenarios and documentation

- **AC-24** [S1] A scenario manifest lists every command the README, the
  examples and `docs/**` publish for this plugin, with its expected output, each
  marked `ci`, `credential-live` (real Secrets Manager) or `manual`.
- **AC-25** [S2] Every `ci` scenario runs from a clean clone with `HOME` and all
  `XDG_*` roots isolated, on the CI leg.
- **AC-26** [S3] Uninstall sabotage: each example test is run once with the
  plugin's entry points removed and fails; the evidence is recorded in the PR.
- **AC-27** [D1] README follows the Tier-1 template (status banner,
  Installation, Quick Start, ≥3 Features, API Reference, Development), ≥30
  lines; explains both products and schemes, product-specific auth/session
  setup, the reference grammar, failure/refusal behaviour (the AC-17 table),
  limitations including musl, and the local-vault security boundary. The banner
  says *Published* only in the final commit, after the evidence exists.
- **AC-28** [D2] Every Python block in the README and examples parses **and**
  imports only public names that exist (pitfall #17).
- **AC-29** [D3] Facts `docs/guides/configuration.md` states about this plugin
  — schemes, environment variable names, the install line, the musl note — are
  asserted against the code.
- **AC-30** [D4] `examples/README.md` exists, names every example, and gives
  the command to see each work.
- **AC-31** At least one runnable, self-contained example demonstrates real
  registration and a `vault sync` → job journey; its test fails when the plugin
  is uninstalled (AC-26).

### Non-functional and CI

- **AC-32** [N1] Installing the plugin imports no `bitwarden_sdk` during
  `func --help`, and adds no more than a stated budget to cold boot.
- **AC-33** [§4.6, DEC-1] The `plugin-credentials` row for this package is
  green on 3.11/3.12/3.13 and runs: package tests, example tests, `mypy` on the
  plugin's `src`, AC-1–AC-3 against freshly built wheels, the `ci` scenarios,
  and the Vaultwarden leg. The PR names the leg.
- **AC-34** `plugins/PUBLISHING.md` (this plugin's tier row, package mapping
  note and the stale credentials notes) and `CHANGELOG.md` `[Unreleased]` are
  updated truthfully; Tier 1 is claimed only in the final commit.

## Test matrix

**Core cross-product — 16 cells, every one with the blocked-network second run
and the leak assertions:**

| Dimension | Values |
|---|---|
| Source | `bwpm` (fake `bw` locally; Vaultwarden + pinned `bw` on the CI leg) · `bws` (fake SDK boundary) |
| Vault key | `FUNCTUALIZE_VAULT_KEY` · keyring (`functualize.testing.FakeKeyring`, AC-36) |
| Door | `func` (CWD discovery) · `FunctualizeApp` |
| Discovery cache | cold · warm |

**Covered pairwise, outside the core product:**

| Dimension | Values |
|---|---|
| `bwpm` fields | `password`, `username`, `uri`, `notes`, `field:<name>`, `totp`; item by uuid and by name |
| `bwpm` session | `BW_SESSION` absent / locked / unlocked / server pointed elsewhere |
| `bws` identity | token absent / rejected; organization absent / wrong; key ambiguous; key not found |
| Vault key | keyring locked (timeout → `LOCKED`) · keyring extra absent · wrong key |
| Door | `func` single-file mode |
| Vault state | empty → sync → read; stale (`max_age` exceeded); group-, job- and environment-scoped declarations |
| Install | workspace · built wheel in a fresh venv · lowest-direct floors |
| Python | 3.11 · 3.12 · 3.13 (CI leg) |
| Platform | linux-glibc (run); musl (compile refusal); macOS, Windows (compile only) |

## Waivers

| # | Requirement | Waived to | Reason | Owner tier |
|---|---|---|---|---|
| W-1 | K-C2 for `bws` | fake SDK boundary in CI + one operator-only live run on the final commit (DEC-3) | Secrets Manager has no self-hostable implementation; Vaultwarden implements only the Password Manager API. No credential may enter CI. | operator live run (`test_live_bws.py`), later a scheduled `plugins-live` workflow if one is created |
| W-2 | Run on macOS and Windows | compile-only resolution (AC-8) | No macOS/Windows leg in this job; Windows `bw` spawning and code-page decoding are unverified hypotheses | manual pass after 0.5.0 |
| W-3 | P8 post-publish smoke | not in this feature | Standard marks it S; it is a release-workflow change | release |

## Out of scope

Core vault redesign (the only core change is the test double, DEC-6); fake
keyrings for macOS and Windows; changing how `vault sync` reports provider failures
(R-3); the generated `plugin-suites` matrix job; any AWS plugin work; renames,
`[all]` or binary changes; tracker status, merging #99, tagging.
