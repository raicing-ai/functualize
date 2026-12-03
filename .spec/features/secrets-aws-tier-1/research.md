## Research — secrets-aws-tier-1

Findings that change the shape of the feature. Findings that are simply true
are in `spec.md` §2. Each row names the command or file that established it.

### R1 — `vault sync` never shows a provider's error message, by design

`_fetch_first` (`src/functualize/app/utils.py:2113-2122`) catches every
exception a provider raises and records only
`f"{annotation.provider}: {type(exc).__name__} during fetch"`. The comment
gives the reason: "Provider exceptions can include credentials or response
bodies." The rule is pinned by
`tests/cli/test_vault_commands.py:1021-1028`, which asserts that the message
text (`"access denied"`) is **absent** from the sync output. The behaviour
arrived with `ba36b859` (`feat(vault): resolve scoped group and job secrets
(#88)`).

**Consequence.** Every message this plugin writes so it can name the input and
the remedy never reaches a `vault sync` user:

| Plugin raises | What `vault sync` prints today |
|---|---|
| `InvalidReferenceError("Unknown override 'porfile'. Did you mean 'profile'? …")` | `aws-sm: InvalidReferenceError during fetch` |
| `AccountMismatchError("Reference asserts account A, but … account B …")` | `aws-sm: AccountMismatchError during fetch` |
| `SecretNotFoundError("No secret named 'prod/db' in AWS.")` | `aws-sm: SecretNotFoundError during fetch` |
| botocore `NoRegionError`, `EndpointConnectionError`, `ClientError` (AccessDenied), SSO token errors | `aws-sm: NoRegionError during fetch`, `…: ClientError during fetch`, … |

So the standard's B2 row ("message names the input and the remedy") cannot be
met through the user's door by plugin text alone. **Only the exception's class
name crosses the boundary.** Two ways forward, put to the member as a decision
(spec §7, decided as D7: plugin-only):

- **Plugin-only.** Make the class name carry the meaning: one plugin exception
  class per failure (`UnknownOverrideError`, `SsoSessionExpiredError`,
  `RegionNotSetError`, …), each documented in the README with cause and remedy.
  No core change. A user reads `aws-sm: SsoSessionExpiredError during fetch` and
  looks it up.
- **Core seam.** A public exception base whose message core *does* render,
  because the provider promises it carries no value and no credential. That
  reverses a pinned security decision, needs an ADR (new public API surface), is
  shared with the bitwarden plugin, and sits outside this feature's "no core
  vault redesign" boundary.

### R2 — The plugin imports boto3 on every boot, against a written rule

- `src/functualize/_app/boot.py:1057` calls
  `app.config_registry.discover_entry_points()` unconditionally (boot step 5).
- `_discover_remote_entry_points` (`src/functualize/_config/registry.py:194-217`)
  calls `ep.load()` on every `functualize.remote_providers` entry point and
  instantiates the class.
- `ep.load()` imports `functualize_secrets_aws`, whose `__init__` imports
  `_session`, whose line 34 is `import boto3`
  (`rg -n "^import boto3" plugins/credentials/functualize-secrets-aws/src`).
- `contributor/architecture/developer-modes.md:164-171`: entry-point extensions
  load at boot regardless of `lazy`.
- **The written rule:** `contributor/reference/performance.md` § *Plugin Import
  Budget*, "Plugin import + instantiation must complete in <50ms … plugin
  loading happens on every boot. A single slow plugin kills interactivity for
  all users who have it installed — even if they never use it." Also
  `contributor/guides/plugin-development.md:289-293`.
- **Why nothing caught it:** `tests/perf/test_startup_budget.py:40` budgets
  `discover_entry_points()` at 50 ms, but root CI's environment does not install
  this plugin (it is outside `[all]` and the dev group).

Not yet measured: whether `func --help` reaches boot step 5, and the actual cost
added. That is wave 1 of the plan. A runtime probe was not run in Specify.

### R3 — `is_ready()` asks the wrong question for a per-value identity

`_AwsProvider.is_ready` (`src/functualize_secrets_aws/__init__.py:79-92`) answers
`boto3.Session().get_credentials() is not None`, which is the **ambient** chain
only. `vault_sync` calls it before every fetch (`app/utils.py:2109`) and, on
`False`, records `"<provider>: not ready — its credentials are not present in
the environment"` without calling `fetch`. Two suspected wrong answers, to be
measured in wave 1:

1. A reference with `?profile=<p>` on a machine whose ambient chain is empty
   (no `AWS_PROFILE`, no default profile) may be skipped as "not ready" although
   the named profile has credentials.
2. An SSO profile with an expired token may raise inside `get_credentials()`;
   the broad `except` turns that into `False`, and the user is told credentials
   are "not present" when they are present and expired.

The plugin's module docstring already records that `is_ready` departs from the
protocol's "environment variables only" clause on purpose, so the per-value
override is an accepted design, and `is_ready` is what lags behind it.

### R4 — The README publishes the retired inline form

`plugins/credentials/functualize-secrets-aws/README.md:7-12` shows
`password = "aws-sm://prod/db-password"` inside `[database]`. Core refuses this
on secret fields ("uses legacy inline provider syntax; move it to
[[vault_secret]]", `src/functualize/app/utils.py:2084`), and
`docs/guides/configuration.md:636-639` documents the refusal. The README is the
only place in `plugins/` that still teaches it
(`rg -n '^(password|replica|api_url|token) *= *"aws-' plugins` → 4 lines, all
in this README).

### R5 — Reusable test infrastructure already exists in core's tests

- `tests/integration/_fake_keyring.py`: a fake `secretstorage` placed on a
  `func` subprocess's `PYTHONPATH`, driving the **real** keyring backend through
  `PYTHON_KEYRING_BACKEND=keyring.backends.SecretService.Keyring`, with
  `FAKE_KEYRING_MODE` = `unlocked | locked | empty | absent | raises` and a
  cross-process state file. That covers the keyring rows of the matrix without
  touching any real keyring daemon.
- `examples/docs/scenarios/p-remote-vault.toml` and
  `.agents/skills/doc-verify/scripts/run-scenario` (run in CI by `doc-verify`,
  `.github/workflows/ci.yml:457`): the scenario format the S1 manifest can reuse.
- `contributor/reference/substrate-capability-matrix.md:433` records floci
  `2.1.0` as the measured emulator version for the AWS substrate probes.

### R6 — The plugin's 72 passing tests are all against fakes

`rg -c "def test_" plugins/credentials/functualize-secrets-aws/tests/` → 30
(`test_reference.py`), 31 (`test_providers.py`), 10
(`test_integration_floci.py`). The last module skips without
`AWS_ENDPOINT_URL`, and `rg -c hypothesis plugins/credentials/functualize-secrets-aws`
finds nothing. No test boots an app, runs `func`, or reads the vault.

---

## Wave 1 measurements (2026-12-01, floci 2.5.0, Python 3.13)

### R7 — The emulator

- Pinned `floci/floci@sha256:a0fbf944d7f338cc0856f1ef83831ea749ff2be71956eb7a7fce08fc21458e19`
  (tag `2.5.0`, released 2026-11-15; `2.6.0` was one day old and not taken).
  Readiness URL `http://<host>/_localstack/health` answers within 2 s of start.
- STS works: `GetCallerIdentity` → account `000000000000`; `AssumeRole` returns
  credentials and the assumed identity
  `arn:aws:sts::000000000000:assumed-role/<role>/<session>`. So identity tests
  (K-C4: `account` match and mismatch, `role`) run against the emulator, not
  fakes. `test_refusals_e2e.py[account-mismatch]` already does.
- 2.5.0 **encrypts** `SecureString`: the existing "decryption is proven wherever
  the endpoint encrypts" test passed instead of skipping. The old note
  "Floci does not actually encrypt" described an older release.
- IAM is **not enforced**: a role carrying an explicit `Deny *` still read a
  secret. Access-denied stays a unit test against a real botocore
  `ClientError` (task 4.1).

### R8 — Boot cost (confirms R2)

- `ep.load()` + instantiate of both entry points, fresh interpreter: 173-249 ms
  (budget 50 ms), with `boto3` and `botocore` imported.
- `func greet` and `func --help` in a project with no `[[vault_secret]]` both
  import `boto3` (`PYTHONPROFILEIMPORTTIME`: 150-175 ms cumulative).
- Pinned by `tests/test_loading.py` (4 strict xfails, 1 plain pass for
  behavioural inertness).

### R9 — Readiness and refusals (confirms R1, R3)

What `func builtin vault sync` prints today:

| Case | Output |
|---|---|
| `?profile=` with static keys, empty ambient chain | `aws-sm: not ready — its credentials are not present in the environment` (value never fetched) |
| ambient SSO profile, token expired | `aws-sm: UnauthorizedSSOTokenError during fetch`, after a botocore warning and a 10-line traceback on stderr (see R11) |
| `?profile=<sso>`, token expired, empty ambient | `not ready — … not present in the environment` |
| unknown override / binary secret | `InvalidReferenceError during fetch` (both) |
| no credentials anywhere | `not ready — … not present in the environment` |
| no region | `NoRegionError during fetch` |
| endpoint unreachable | `EndpointConnectionError during fetch` |
| malformed `account`, account mismatch, missing secret, missing parameter | already the intended class |

The cached SSO token never appears in any output. Pinned by
`tests/test_readiness.py` (3 strict xfails + 1 pass) and
`tests/test_refusals_e2e.py` (5 strict xfails + 4 passes).

### R10 — The single-file door

The plan's risk (single-file `func` and `vault sync` computing different
project identities) **did not occur**: all 9 env-key journeys pass, including
the 3 single-file ones, with zero network connections on the warm run.
`tests/test_journey.py`; a deliberate network call in the job made the warm-run
assertion fail (sabotage recorded at `732b4d03`).

### R11 — Library logs reach the user, and at DEBUG they leak (new)

`func` calls `logging.basicConfig(level=<--log-level>, format="%(message)s")`
on the root logger (`src/functualize/_cli/main.py:277`, `:2210`; default
`INFO`), so **every library's** records print to stderr:

- every sync with an endpoint override prints botocore INFO lines such as
  `Found endpoint for secretsmanager via: environment_global.`;
- a failed SSO refresh prints botocore's WARNING with a full traceback (B8 says
  no traceback reaches the user);
- **at `--log-level DEBUG`, `vault sync` prints the synced secret value and the
  access key id** (botocore logs the raw response body and the signed request).
  At INFO neither appears; a job run at DEBUG leaks nothing because it never
  calls AWS.

Pinned by `tests/test_debug_logging.py` (DEBUG case strict xfail; INFO and the
run case pass). This is a B9/K-C5 violation reachable by a documented flag. The
cause is core's root logging setup; the exposure is this plugin's library.
**Decided (D9, member, at the checkpoint): not fixed.** Library logging is the
library's documented behaviour and each plugin decides what it sanitizes; this
one passes botocore's records through and documents the DEBUG exposure in the
README. The DEBUG case left `tests/test_debug_logging.py`; INFO and the run
case stay as plain tests.

## Confirmed-spec Plan retrieval (2026-12-03, head 4a856a35)

### R12 — Present empty query is currently accepted

`uv run python -c 'from functualize_secrets_aws import parse_reference; print(parse_reference("prod/db?"))'` prints an `AwsReference`. `_reference.py:145-164` partitions on `?` and validates only when `query` is truthy. This contradicts B1/C2's approved empty-query refusal. Serena finds the production caller at `__init__.py:_AwsProvider.fetch`. The Execute wave must prove refusal through that public door before client creation.

### R13 — Shared vault leak helper omits inspect

An AST inspection of `tests/_journey.py:vault_surfaces` for `inspect` returned false; the helper loops over only `status` and `list`. Serena finds the journey caller, and `rg -n 'vault_surfaces\\('` also finds the example caller. B9/C4 require all three commands in plain and JSON forms, plus stdout, stderr, logs and exception text at default/INFO. Execute must add `inspect` to the shared helper and test a planted sentinel in each of six command outputs.

### R14 — PR claim conflicts with the approved DEBUG exception

`gh pr view 155 --json body` at this head contains: “DEBUG and INFO output of sync and run never contains a seeded value.” The README and `tests/test_debug_logging.py` instead document botocore request headers and response bodies in DEBUG `vault sync`. B9/C4 approve that exception. Execute must correct the PR body; the Plan does not alter logging or promise clean DEBUG sync.
