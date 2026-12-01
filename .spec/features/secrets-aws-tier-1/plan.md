## Plan — secrets-aws-tier-1 (revision 1)

Spec: `spec.md` (confirmed at `0dff309f`, revised in this phase for D4b and the
merge order, re-confirmation requested with this plan). Contracts:
`contracts.md`. Findings: `research.md`.

### 1. Architecture gate

#### 1.1 How the region was mapped

| Question | Tool | What it returned |
|---|---|---|
| What does the prose say this region is for? | zvec-grep (index built for this worktree) | ADR-016 (runs read the vault, never the network); `contributor/reference/performance.md` § *Plugin Import Budget* (<50 ms, no heavy module-level imports); `contributor/architecture/developer-modes.md:164-171` (entry-point extensions load at boot regardless of `lazy`); `docs/guides/plugins.md` § *Import Failures* (a failed entry point is skipped with a warning) |
| What is actually in these modules? | serena `get_symbols_overview`, `find_referencing_symbols` | `__init__.py`: `SecretNotFoundError`, `_AwsProvider{identifier,is_ready,__init__,fetch,_read}`, two subclasses, `_not_found`, `_guard_missing`. `_session.py`: `AccountMismatchError`, `_Assumed`, constants `_EXPIRY_MARGIN`, `_SESSION_NAME`, **`_ASSUMED`, `_LOCK`**, functions `clear_credential_cache`, `_base_session`, `_assume`, `resolve_session`, `_assert_account`, `client_for`. `client_for` has one caller, `_AwsProvider.fetch`. `is_ready` has no static caller: core reaches it through the protocol |
| Which way do dependencies point? | graphify `get_neighbors` (graph is stale: its `built_at_commit` is not in this branch's history, so used for shape only) | `vault_sync() → _fetch_first()` in `app/utils.py`; no static edge from core into the plugin (entry-point string only) |
| What do the codemaps say? | `codemaps/entry-points.md:34`, `codemaps/data-flow.md:15`, `codemaps/overview.md:73` | `functualize.remote_providers` is reserved and populated by plugins; boot step 5 `config_entry_points` has a 50 ms budget; `credentials/` holds aws and bitwarden. The drawing below agrees with all three |
| Import contracts | `pyproject.toml:330` | `root_package = "functualize"`: the seven import-linter contracts govern core only. The plugin imports nothing from `functualize` (`rg "^\s*(from|import) " src`), so no contract is at stake |

#### 1.2 BEFORE

```
LAYER (audience / internal)        MODULE                                   DEPENDS ON  (→ = imports or calls)
───────────────────────────────────────────────────────────────────────────────────────────────────────────────
public  app/                       app/utils.py  vault_sync()
                                     └─ _fetch_first()  ── protocol call ──▶  provider.is_ready() / .fetch()
                                        (renders failures as "<id>: <ExcClass> during fetch")
internal _app/ (composition root)  _app/boot.py  step 5  ──────────────────▶  _config/registry.py
internal _config/ (peer)           _config/registry.py  ProviderRegistry      (one per app: boot.py:628, :989)
                                     └─ _discover_remote_entry_points()
                                          └─ ep.load() + cls()  ═══ entry-point string ═══╗
internal _config/ (peer)           _config/vault.py        (sync writes)                 ║
internal _config/ (peer)           _config/vault_source.py (job reads; NO provider edge) ║
                                                                                          ║  boundary: core → plugin
plugin  functualize_secrets_aws/                                                          ║  is a string, never an import
  __init__.py  (facade + providers + SecretNotFoundError)  ◀════════════════════════════╝
     ├─▶ _reference.py   (grammar + InvalidReferenceError)
     └─▶ _session.py     (identity + AccountMismatchError)
            ├─▶ boto3 / botocore   ← imported AT MODULE LOAD, i.e. on every boot (R2)
            └─  _ASSUMED: dict  +  _LOCK  ← module-level mutable state;
                clear_credential_cache() empties it
```

**Smells the BEFORE already carries** (catalogue names from the refactoring
skill; the constitution's own names where it has one):

| Smell | Where | Evidence |
|---|---|---|
| **Global mutable state / module-level singleton** (`.spec/CONSTITUTION.md` → *Forbidden Patterns*) | `_session.py` `_ASSUMED`, `_LOCK`, `clear_credential_cache()` | shared by every app in the process; the in-process session concurrency matrix (PR #152) names "reuse process-global state" as the bug its second-app test catches |
| **Shotgun Surgery** (latent) | the failure vocabulary: `InvalidReferenceError` in `_reference.py`, `AccountMismatchError` in `_session.py`, `SecretNotFoundError` + `_not_found` + `_guard_missing` in `__init__.py` | adding B8's seven failures would edit all three modules and the README |
| a class name that misstates the failure (plain description; no catalogue name fits) | `SecretsManagerProvider._read` raises `InvalidReferenceError` for a binary secret | the reference is valid; the stored value is binary. Under core's class-name-only rendering the name is the whole message (R1) |
| violation of a written rule (no catalogue name) | `_session.py:34` `import boto3` | performance.md: "No heavy imports at module level" |

Considered and **not** smells here: the long rationale docstrings (the
*Comments* smell is comments compensating for unclear code; these record *why*,
which is this repository's convention); `_AwsProvider._read` raising
`NotImplementedError` (a private Template Method base, not an ABC used as a
port: the port is core's `RemoteProvider` Protocol).

#### 1.3 AFTER

```
LAYER                              MODULE                                   DEPENDS ON
───────────────────────────────────────────────────────────────────────────────────────────────────
core: unchanged (same boxes and edges as BEFORE; no core file changes in this feature)

plugin  functualize_secrets_aws/
  __init__.py   facade: __all__ (15 names); providers
     │            _AwsProvider owns ONE _SessionResolver per instance (composition, D4b)
     │            .clear_credential_cache() → self._resolver.clear()
     │            .fetch() = parse → resolver.client() → _read → on AWS error: _errors.translate()
     │            .is_ready() → truthful per B4 (wave 1 decides the exact rule)
     ├─▶ _errors.py      NEW. All 10 plugin exceptions + translate(exc, ref) -> Exception | None
     │                     botocore is imported INSIDE translate(), never at module load
     ├─▶ _reference.py   grammar; raises InvalidReferenceError / UnknownOverrideError
     │      └─▶ _errors.py
     └─▶ _session.py     class _SessionResolver: _assumed dict + Lock as INSTANCE state;
            │              resolve(ref) / client(ref, service) / clear()
            ├─▶ _errors.py   (AccountMismatchError)
            └─▶ boto3 / botocore   ← imported on first resolve(), i.e. only during vault sync

module load of the package: stdlib + the three sibling modules only  → within the 50 ms budget
no module-level mutable state anywhere in the package
```

Dependency direction inside the package is a DAG with `_errors.py` at the
bottom (it imports nothing from the package). Core's side is untouched, so no
layer, import contract or boundary moves.

#### 1.4 Iterations, and the smells each candidate introduced

| Candidate | Introduced | Verdict |
|---|---|---|
| A1: keep the module cache, document it | keeps a Forbidden Pattern | rejected: a blocker, not a compromise |
| A2: per-provider cache, keep module `clear_credential_cache()` clearing "all providers" | needs a module-level registry of providers: the same global, renamed | rejected |
| A3: no cache at all (assume per value) | none in code; N× STS calls per sync, throttling risk | rejected by the member (D4b) for its runtime cost |
| **A4: per-provider `_SessionResolver`, method `clear_credential_cache()`** | the same role may be assumed once per provider (≤ 2× STS calls per role per sync) | **chosen** (D4b) |
| B1: translate AWS errors inline in each provider's `_read` | **Duplicate Code** across two providers; **Shotgun Surgery** for each new failure | rejected |
| **B2: one `_errors.translate()` at the `fetch` boundary** | a lookup table over botocore classes and error codes: a *Switch Statements* risk only if it is repeated; it lives in one place | **chosen** |
| C1: keep `boto3` import at module load, measure only | keeps the written-rule violation | rejected if wave 1 measures it over budget (expected) |
| **C2: lazy import inside `_session.py` behind one accessor** | scattered `import boto3` lines (*Duplicate Code*) if done per function | **chosen**, with a single `_boto3()` accessor |

**What changed in `spec.md` because of this gate:** B3 and contracts C1 now say
the cache is per provider and that `clear_credential_cache()` is a method (D4b);
AC-7a was added; the Alignment section records the merge order and the
`FakeKeyring` dependency, both member-confirmed.

#### 1.5 Skills consulted

- `python-design-patterns` (in-repo): KISS, single responsibility, composition
  over inheritance, rule of three.
- `coding__design-patterns-refactoring` (user-level; carries the
  Refactoring.Guru smell catalogue): smell names above, and the routing
  *Shotgun Surgery → Move Method/Field* (here: move the exception classes into
  one module).

### 2. Technical approach

#### 2.1 Source (`plugins/credentials/functualize-secrets-aws/src/`), wave 2

1. **`_errors.py`** (new): move `InvalidReferenceError`, `AccountMismatchError`,
   `SecretNotFoundError` here; add `UnknownOverrideError(InvalidReferenceError)`,
   `BinarySecretError(ValueError)` (not an `InvalidReferenceError`: the reference
   is fine), `CredentialsNotFoundError(RuntimeError)`,
   `SsoSessionExpiredError(RuntimeError)`, `RegionNotSetError(RuntimeError)`,
   `EndpointUnreachableError(ConnectionError)`, `AccessDeniedError(PermissionError)`.
   `translate(exc, ref)` maps, importing botocore lazily:
   `NoCredentialsError` → `CredentialsNotFoundError`;
   `SSOTokenLoadError` / `UnauthorizedSSOTokenError` / `TokenRetrievalError` →
   `SsoSessionExpiredError`; `NoRegionError` → `RegionNotSetError`;
   `EndpointConnectionError` / `ConnectTimeoutError` → `EndpointUnreachableError`;
   `ClientError` with code `AccessDenied*` → `AccessDeniedError`; anything else
   → `None` (re-raise botocore's own). Messages are built from `ref` fields and
   a remedy only, never from the AWS response text.
2. **`_session.py`**: `_SessionResolver` holds `_assumed` and a `Lock` as
   instance state; `resolve`, `client`, `clear`. `_boto3()` is the one lazy
   import. `_ASSUMED`, `_LOCK` and the module `clear_credential_cache` are deleted.
3. **`__init__.py`**: providers construct their resolver in `__init__`; `fetch`
   wraps resolve/read in one `try` that calls `_errors.translate`;
   `clear_credential_cache()` method; `is_ready` per B4 (expected rule if wave 1
   confirms R3: true whenever the provider can attempt a fetch, so credential
   problems surface as B8's named classes at fetch time instead of core's
   "credentials are not present" text).
4. `_reference.py` raises `UnknownOverrideError` for an unknown key.

#### 2.2 Test harness (plugin `tests/`), wave 1

- `_emulator.py`: endpoint from `AWS_ENDPOINT_URL`; reachable → use;
  unreachable and `FUNCTUALIZE_REQUIRE_EMULATOR=1` → **fail** naming the
  variable and the `docker run` line; otherwise skip. Seeds secrets under a
  unique prefix per session and deletes them afterwards.
- `_journey.py`:
  - project writer: `jobs.py` with a job whose secret-marked config field is
    declared by `[[vault_secret]]`; the job logs `sha256:<hex>` of the value,
    never the value; optional `main.py` for the App door; `config.base.toml`
    and an optional `config.prod.toml` overlay;
  - `func` runner: absolute path to the venv's `func`, fresh `HOME` and all
    four `XDG_*` roots, scrubbed `AWS_*` except what the cell sets,
    `FUNCTUALIZE_VAULT_KEY` or a keyring env;
  - network guard: a generated `sitecustomize.py` on the child's `PYTHONPATH`
    that wraps `socket.socket.connect`/`connect_ex` and
    `socket.create_connection`, records every `AF_INET`/`AF_INET6` attempt to a
    file and raises `OSError`; `AF_UNIX` passes. The App door uses the same
    patch in-process as a context manager;
  - leak scanner: given sentinel values (the secret, the emulator's dummy access
    and secret keys, any session token), asserts absence in stdout, stderr,
    captured log records, `vault status`, `vault list`, `vault inspect`, each
    with `--json`.
- Doors: `func <job>` from the project directory; `func jobs.py <job>`;
  `FunctualizeApp(..., config_sources=remote_first())` with
  `functualize.app.utils.vault_sync(app, cwd=…)` and `app.execute(RunRequest(…))`.
  Cold = fresh `XDG_CACHE_HOME`; warm = the same, second run.

#### 2.3 Examples, scenarios, docs, wave 4

- `examples/vault_sync_journey/`: `README.md`, `config.base.toml`, `jobs.py`,
  `main.py`, `test_vault_sync_journey.py` (seeds the emulator, syncs, runs,
  asserts the hash, and drives both providers' `fetch` and
  `clear_credential_cache()` and each refusal class directly).
- `examples/check_references/`: `check_references.py` (reads a TOML file,
  collects `aws-sm`/`aws-ssm` sources from `[[vault_secret]]`, splits `|`
  chains, calls `parse_reference`, prints one line per problem using
  `HONOURED_KEYS` for the hint), a sample config, and its test.
- `examples/README.md`, `examples/conftest.py` (emulator reachability and the
  require rule: about 20 lines duplicating `tests/_emulator.py`; see *Surviving
  smells*).
- `scenarios.toml` at the package root, in the `examples/docs/scenarios` format,
  run by `tests/test_scenarios.py` through `.agents/skills/doc-verify/scripts/run-scenario <file>`
  with an isolated `HOME`/`XDG_*`. CI's checkout is a clean clone, which is
  what S2 asks for.
- Uninstall sabotage as a test (`tests/test_uninstall_sabotage.py`): runs
  `pytest examples` in a child whose `sitecustomize` drops the `aws-sm` and
  `aws-ssm` entry points from `importlib.metadata.entry_points()`, and asserts
  every example test fails. The same shim feeds every `func` child of that run.
- README rewrite on the Tier 1 template; `tests/test_readme.py` asserts blocks
  parse, no inline form, and that the failure table equals the exception classes
  in `_errors.py`.

#### 2.4 CI, wave 5 (after the bitwarden merge)

Add this plugin's `plugin:` entry and `include:` row to `plugin-credentials`:
floci by digest, `docker run -d -p 4566:4566` in the row-gated step, a readiness
loop on `http://localhost:4566/_localstack/health` (or floci's equivalent,
confirmed in wave 1), `AWS_ENDPOINT_URL=http://localhost:4566`. Packaging uses
the shared `.github/scripts/check_plugin_wheel.py functualize-secrets-aws`, which
is read before it is relied on.

### 3. Files to change

Hit sets from `rg`/serena at authoring time (counts in `tasks.md`):

| Path | Change |
|---|---|
| `src/functualize_secrets_aws/__init__.py` | providers own a resolver; `fetch` translation; `is_ready`; method `clear_credential_cache`; `__all__` |
| `src/functualize_secrets_aws/_session.py` | `_SessionResolver`; lazy `boto3`; delete globals |
| `src/functualize_secrets_aws/_reference.py` | import errors from `_errors`; `UnknownOverrideError` |
| `src/functualize_secrets_aws/_errors.py` | new |
| `tests/conftest.py`, `tests/test_providers.py`, `tests/test_reference.py`, `tests/test_integration_floci.py` | follow the moved classes, the per-provider cache and require mode |
| `tests/_emulator.py`, `tests/_journey.py`, `tests/test_*.py` (new files listed per task) | new |
| `examples/**`, `scenarios.toml`, `README.md` | new or rewritten |
| `pyproject.toml` (plugin) | `hypothesis` in the `dev` extra; final commit: `functualize>=0.5.0,<0.6.0` |
| `plugins/PUBLISHING.md` | this plugin's row and its own sentence only |
| `CHANGELOG.md` | one `[Unreleased]` entry |
| `.github/workflows/ci.yml` | one `plugin:` entry and one `include:` row in `plugin-credentials` |

No file under `src/functualize/` changes.

### 4. Risks

| Risk | Mitigation |
|---|---|
| floci lacks STS (`GetCallerIdentity`, `AssumeRole`) | wave 1 probes it; anything floci lacks stays on fakes in CI and is covered by the operator's real-AWS check (B16). Recorded either way in `research.md` |
| botocore SSO errors differ by version between 1.34 and current | `translate` keys on exception classes present in both; the floor test runs the unit suite at `boto3==1.34.0` |
| `func` single-file mode and `vault sync` may compute different project identities | wave 1 probe; if they differ, it is a core finding reported to the member, not patched here |
| `FakeKeyring` API changes before the bitwarden merge | the keyring wave starts only after the merge; the bitwarden session reports API changes |
| a failed plugin load is only a log warning in core (`registry.py:212`) and may not be visible through `func` | wave 1 measures what a user sees; if invisible, reported as a core finding; this feature does not change core |
| pytest name clash: the plugin's `tests` package versus root `tests` | run plugin suites by path in their own session (as CI does); never import root `tests` |
| shared files (`ci.yml`, `PUBLISHING.md`, `CHANGELOG.md`) conflict with the bitwarden branch | edits confined to this plugin's row/entry; bitwarden merges first, this branch rebases |

### Surviving smells

| Smell (catalogue name) | Where | Why accepted | Needs maintainer review? |
|---|---|---|---|
| **Duplicate Code** (about 20 lines) | emulator reachability and the require rule in both `tests/_emulator.py` and `examples/conftest.py` | examples must run as their own pytest root without importing the plugin's `tests` package (name clash with root `tests`); rule of three not reached (two copies) | no |
| **Duplicate work at runtime** (no catalogue name; a cost, not a code smell) | `_SessionResolver` per provider | the same role may be assumed by `aws-sm` and by `aws-ssm` once each per sync. The member accepted this cost when choosing D4b over a shared global | no (decided) |
| **LSP: weakened postcondition** (SOLID, from the same skill) | `_AwsProvider.is_ready` | `RemoteProvider.is_ready` documents "configured with credentials … from environment variables only". The plugin already departs from that clause on purpose (per-value identity, recorded in its module docstring); if wave 1 confirms R3, `is_ready` will further mean "can attempt a fetch", with credential problems reported per entry at fetch time. Core's `_fetch_first` handles both outcomes, so nothing breaks; the protocol's docstring and the plugin disagree in writing | **yes**: the protocol text says one thing and the plugin does another; the member should decide whether the protocol docstring is amended later (a core change outside this feature) or the divergence is simply recorded |

Nothing on the *Forbidden Patterns* list survives: the one present in BEFORE
(module-level mutable state) is removed by D4b.
