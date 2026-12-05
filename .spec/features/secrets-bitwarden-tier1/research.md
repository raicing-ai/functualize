# Research — secrets-bitwarden-tier1

Findings that shape the feature. Each was produced by running something on
`6699d442` (2026-12-01); the command or observation is named beside it.

## R-1. A hermetic Vaultwarden + real `bw` leg is feasible, with three conditions

Spike, run locally against `vaultwarden/server:1.37.5` (released 2026-11-01) and
`@bitwarden/cli` 2026.10.1:

1. **Account creation has no `bw` command.** `bw --help` lists `login`, `unlock`,
   `config`, `serve` and no `register`. Vaultwarden 1.37 also **removed** the
   one-shot `POST /identity/accounts/register` and `/api/accounts/register`
   (both 404). The working path is the current two-step API:
   `POST /identity/accounts/register/send-verification-email` (with
   `SIGNUPS_VERIFY=false` it returns the verification token in the body), then
   `POST /identity/accounts/register/finish` with the client-side key material:
   PBKDF2-SHA256 master key (600 000 iterations, salt = lower-cased email),
   master-password hash, HKDF-stretched enc/mac keys, a 64-byte user key
   wrapped as a type-2 EncString (AES-256-CBC + HMAC-SHA256), and an RSA-2048
   keypair with the private half wrapped by the user key. ~90 lines of Python on
   `cryptography`, which `uv.lock` already carries (49.0.0). Both calls → 200.
2. **`bw` 2026.10.1 refuses plain HTTP**: `InsecureUrlNotAllowedError: Insecure
   URL not allowed. All URLs must use HTTPS.` Vaultwarden must serve TLS
   (`ROCKET_TLS` with a throwaway self-signed cert carrying
   `subjectAltName=DNS:localhost,IP:127.0.0.1` and `CA:TRUE`), and `bw` trusts
   it through `NODE_EXTRA_CA_CERTS` for its own process only.
3. **`bw` state must be isolated**: `BITWARDENCLI_APPDATA_DIR=<tmp>` keeps the
   test's server config and login out of the operator's real `bw` profile.

With those, `bw login --passwordenv … --raw` returned a session and `bw status`
reported `unlocked` against `https://localhost:8322`.

**Cost:** the six existing integration tests took **70.5 s** — `bw` is a Node
process per call, several seconds each. The journey cross-product must budget
for that (R-6).

## R-2. Defect: the Vaultwarden integration module can never pass

`tests/conftest.py` carries an autouse `no_ambient_session` fixture that
deletes `BW_SESSION` for **every** test. `test_integration_vaultwarden.py`
checks for an unlocked session at import (when the variable is still present)
and then runs its tests with it stripped. Against the real server above:
**4 failed, 2 passed** (`BwSessionLockedError` — the two passes are the two
tests that never spawn `bw`). Re-run with `--noconftest`: **6 passed**. The
module has existed since `660a4088` (#98) and has never been green.
`test_live_bws.py` solves the same problem for `BWS_*` with an explicit
put-back fixture; this module needs the equivalent.

Its docstring's setup is also wrong today: `bw config server
http://localhost:8222` fails on current `bw` (R-1.2), and `bw login` is
described as a human step, which CI cannot do (R-1.1).

## R-3. A sync failure reaches the user as an exception **class name**, not a remedy

`functualize/app/utils.py:2116-2121`: a provider exception becomes
`"<provider>: <ExceptionClass> during fetch"`, deliberately, because provider
text can carry credentials. So the plugin's carefully worded messages (each
names the state and the remedy) never reach a `vault sync` user; they see
`bwpm: BwSessionLockedError during fetch`. A `bws` provider with no token is
caught earlier as `bws: not ready — its credentials are not present in the
environment` (`is_ready()` is false).

Consequence for B2 ("every refusal names the input and the remedy"): the
**input** is named by the report (scope/field label + provider); the **remedy**
has to come from the plugin's documentation, keyed by class name. This is a
core decision (ADR-016's leak boundary) and stays; the spec answers it with a
README class→remedy table guarded by a test, not with a core change.

## R-4. A failing entry point is skipped with a named warning

`_config/registry.py:206-220`: `ep.load()` raising logs
`Failed to load remote provider entry point '<name>': <exc>` and the loop
continues; the other entry point still registers. `vault sync` then reports a
declaration whose provider is absent as `MISSING … — no plugin registers <id>`
and exits `REFUSED`. This is the L5 behaviour to assert; nothing to build.

## R-5. Installed-but-unconfigured: the SDK is imported lazily

`_client.py` imports `bitwarden_sdk` only inside functions (lines 99, 129); the
package's top level imports none of it. Entry points are loaded at boot
(`_app/boot.py:1057`, `discover_entry_points`), so installing the plugin costs
one import of `functualize_secrets_bitwarden` and no SDK import. N1 can be a
deterministic "no `bitwarden_sdk` in `sys.modules` after `func --help`"
assertion rather than a timing budget.

## R-6. Budget for the cross-product

Each `bwpm` cell spends at least: `bw status`, `bw get item` (or `list items`
then `get item` for a name) per declared secret — ~3–6 s per `bw` call measured
in R-1. Sixteen core cells, half `bwpm`, with one declaration each: roughly
1–2 min on Vaultwarden. The same cells against the fake `bw` run in seconds.
Keeping the Vaultwarden cells to the `bwpm` half and one secret per cell keeps
the leg inside the 600 s per-command cap with margin.

## R-7. Where the shared helpers live

- The fake keyring used by core's E2E (`tests/integration/_fake_keyring.py`)
  is a stand-in `secretstorage` package installed via `PYTHONPATH` into a `func`
  subprocess (`tests/integration/test_vault_keyring_unlock_e2e.py`). Plugin
  tests can reuse it only with the repository root on `sys.path`.
- The doc-scenario runner (`.agents/skills/doc-verify/scripts/run-scenario`)
  knows engines `shell|docker|pty` and maps each to a tier; it has no
  per-scenario "credential-live" tier and no plugin directory convention. The
  `doc-verify` CI job runs `examples/docs/scenarios/` only, with no Vaultwarden.

## R-8. Tooling note (this worktree)

The worktree's `mise.toml` is untrusted, so mise shims (`bw`, `node`, `zg`)
fail when the cwd is inside the worktree. Tests that spawn `bw` must resolve
an explicit binary path rather than rely on the shim; local runs here prepend
the real install dirs to `PATH`.

## Prior art consulted (zvec-grep, contributor/ + docs/)

- ADR-016 §3 and §8: the vault in core, providers as plugins; `source` names a
  location, never a value. Nothing here contradicts it.
- `docs/guides/configuration.md` §Remote Configuration: the `[[vault_secret]]`
  grammar (`group`/`job`/`field`/`source`, environment from the file overlay)
  the journey tests declare.
- `contributor/reference/pitfalls.md` #15 (assert the right answer, not the
  absence of a wrong one — every leak assertion pairs with a positive one), #17
  (`ast.parse` proves syntax only — D2 must import), #20 (alphabetical order is
  not isolation — L3 forces both orders explicitly).
- `contributor/reference/public-api-example-coverage.md`: every `__all__` symbol
  needs a caller in `examples/` (P7) — 26 symbols here.
