# Plan — secrets-bitwarden-tier1

## Architecture gate

### How the region was mapped

| Question | Tool | Result |
|---|---|---|
| What does the prose say this is for? | zvec-grep (index built for this worktree, `fresh`) | ADR-016 §3/§8: vault in core, providers are plugins, `source` is a location never a value. Config guide §Remote Configuration: the `[[vault_secret]]` grammar. Pitfalls #15, #17, #20 apply. Nothing contradicts the spec. |
| What is actually in these modules? | serena `get_symbols_overview`, activated by absolute path | `_client.py`: constants, 3 errors, **`_CLIENT`, `_LOCK`** module state, `clear_client_cache`, `_settings`, `build_client`, `organization_for`, `unwrap`. `_pm_client.py`: 8 errors, `_run`, `session_state`, `fetch_item`, `extract_field` + helpers; no module state beyond constants. `_reference.py` / `_pm_reference.py`: grammar + parsers. `__init__.py`: facade, `SecretsManagerProvider`, `PasswordManagerProvider`, 2 errors. |
| Which way do dependencies point? | graphify `query_graph` + an import scan | **The committed graph is stale for this region**: it predates the rename (#91) and holds `functualize-aws`, no Bitwarden node, and its `built_at_commit` is not in this history. Used for core shape only; direction verified with `rg '^from functualize\|^import functualize'` over the plugin: **zero imports of core**. Core reaches the plugin only through the `functualize.remote_providers` entry points (`_app/boot.py:1057` → `_config/registry.py:206`). |
| What do the codemaps say? | `contributor/architecture/codemaps/` | `entry-points.md:34`: `functualize.remote_providers` is "reserved, empty in core; populated by plugins". `data-flow.md:15`: boot step 5 discovers them. Consistent with the map below. |

### BEFORE

```
 CORE  (dist: functualize)                                 PLUGIN  (dist: functualize-secrets-bitwarden)
 audience │ layer                                          imports NO core module — satisfies RemoteProvider structurally
 ─────────┼──────────────────────────────────              ──────────────────────────────────────────────────────────────
 internal │ _app/boot.py         [composition root]
          │   │ step 5: discover_entry_points()
          │   ▼
 internal │ _config/registry.py  [peer layer]  ── ep.load() ──────────────▶ __init__.py   (facade + SecretsManagerProvider
          │   list_remote_providers()                                     │               + PasswordManagerProvider + 2 errors)
          │                                                               ├─▶ _client.py ── lazy ──▶ bitwarden_sdk (3rd-party, Rust,
 public   │ app/utils.py  vault_sync() ── provider.fetch(ref) ──────────▶ │     _CLIENT, _LOCK  ✗ module singleton      no musl wheel)
          │   report: "<id>: <Class> during fetch"  (R-3)                 │     clear_client_cache()  (public)
          │   │ store                                                     ├─▶ _pm_client.py ── subprocess ──▶ `bw` CLI ──HTTPS──▶ server
          │   ▼                                                           ├─▶ _reference.py      (bws grammar, InvalidReferenceError)
 internal │ _config/vault.py  SecretsVault  (encrypted, per project)     └─▶ _pm_reference.py ──▶ _reference.py
          │   ▲
 internal │ _config/vault_source.py  VaultSource ◀── a job run reads here, never a provider (ADR-016)
 internal │ _cli/vault_cmd.py  renders the sync report, exit REFUSED on any failure

 PLUGIN TESTS  (package-local; not collected by root pytest; run by NO CI job)
   conftest.py ── autouse no_ambient_bitwarden (strips BWS_*) ── autouse no_ambient_session (strips BW_SESSION) ✗
               ── `bitwarden` fixture: fake BitwardenClient patched in at bitwarden_sdk.BitwardenClient (in-process only)
               ── `bw_shim`: fake `bw` executable on PATH
   test_provider / test_pm_provider / test_reference / test_pm_reference      unit, in-process
   test_integration_vaultwarden  opt-in ── stripped by no_ambient_session ✗ never passes (R-2)
   test_live_bws                 opt-in ── its own put-back fixture undoes no_ambient_bitwarden
 examples/: none     scenarios: none     README: off-template     CI: none
```

**Smells the BEFORE carries** (catalogue names from the skills below):

| Smell | Where | Note |
|---|---|---|
| **Singleton** (global mutable state) | `_client.py:71-72` `_CLIENT`, `_LOCK`; `clear_client_cache` | On the constitution's *Forbidden Patterns* list. Also a latent identity defect: the cache ignores which token built it, so a second token in the same process gets the first account's client (K-C4). Every test that touches `bws` must call `clear_client_cache` — the testability cost the constitution names. |
| **Duplicate Code** (two env-isolation mechanisms) | `tests/conftest.py` autouse strip fixtures vs `test_live_bws.py` put-back fixture | The Vaultwarden module needed the second mechanism and did not get it — R-2 is this smell's bug. |
| **Divergent Change** | `__init__.py` | Changes for two reasons: the public surface, and the Secrets Manager key-lookup algorithm (`_resolve_key`, `_matching`) that lives there while the Password Manager logic lives in `_pm_client.py`. |
| **Inappropriate Intimacy** (tests ↔ private module) | `test_provider.py` reaches `client_mod.clear_client_cache()` on a private module | Goes away with the singleton. |

### Candidate AFTERs considered

1. **Tests and CI only, leave `_client.py` alone.** Rejected: the AFTER would still
   carry a forbidden pattern, which the gate does not allow, and K-C4's identity
   tests would have to work around the cache instead of asserting the right answer.
2. **Key the module cache by token.** Rejected: still module-level mutable state
   (still forbidden); fixes the identity defect only.
3. **Client owned by the provider instance, keyed by identity** — chosen. The
   entry point already builds one provider per registry, so "authenticate once
   per sync" holds unchanged; nothing global remains; tests construct a provider
   instead of clearing a cache. Checked for what it introduces: no new module,
   no new parameter on the entry-point constructor, `__init__.py` grows by a few
   lines (well under the ~500-LOC god-object line; it is 280 today).
4. **Also move `SecretsManagerProvider` out of `__init__.py`** to cure the
   Divergent Change. Not taken: it is churn the tier does not need, the Password
   Manager provider sits in the same file the same way, and moving both is a
   refactor with no behaviour attached. Declared below instead.

The test harness had its own candidates: one `tests/_harness.py` module
(rejected — four unrelated concerns in one file is a **Large Class** in waiting)
versus a small `tests/_harness/` package with one module per concern (chosen).

### AFTER

```
 CORE — unchanged.  Same boot → registry → vault_sync → SecretsVault ← VaultSource path as BEFORE.

 PLUGIN  (still imports no core module)
   __init__.py ── SecretsManagerProvider ── owns ──▶ _session: {(token, api_url, identity_url) → client}   per instance
               │                                     └─ built by _client.build_client(settings) ─ lazy ─▶ bitwarden_sdk
               ├─▶ _client.py        build_client(): pure, no module state; clear_client_cache: deleted
               ├─▶ _pm_client.py     unchanged ── subprocess ──▶ `bw`
               ├─▶ _reference.py     unchanged
               └─▶ _pm_reference.py  unchanged
   pyproject.toml   functualize>=0.4.0,<0.5.0   (DEC-2)

 PLUGIN TESTS
   conftest.py ── ONE env-isolation fixture; @pytest.mark.real_backend opts a module out of it
   _harness/                                  test-only, one concern per module
     backends.py     `bw` resolution · fake-`bw` shim (moved from conftest) · Vaultwarden backend
                     (two-step sign-up, isolated BITWARDENCLI_APPDATA_DIR, TLS CA) · FUNCTUALIZE_REQUIRE_EMULATOR gate
     fake_sdk/bitwarden_sdk/   fake SDK at the library boundary, state from a JSON file → works in a `func` subprocess
     netblock/sitecustomize.py refuses and records socket connects; paired with a `bw` tripwire on PATH
     project.py      temp project (jobs + [[vault_secret]]), isolated HOME/XDG_*, `func` runner, FunctualizeApp runner,
                     leak scanner over stdout/stderr/log/vault files
       └─ imports (public API) ──▶ functualize.testing.FakeKeyring   (DEC-6, below)
   test_journey.py            16-cell cross-product (K-C3, L6, L7, B4)
   test_journey_pairs.py      fields, scopes, stale, single-file door, key states
   test_refusals.py           end-to-end refusal matrix + identity/persistence (B2, K-C4, AC-35)
   test_grammar_properties.py Hypothesis, `slow` (K-C1)
   test_packaging.py          P1–P7, P9 against built wheels (`packaging` marker)
   test_loading.py            L1–L5, N1
   test_docs.py               D2, D3, README remedy table, P7 example coverage
   test_integration_vaultwarden.py   fixed: @real_backend, uses _harness.backends
   test_live_bws.py           uses @real_backend instead of its own put-back
   test_provider.py …         existing unit tests, adapted to instance-owned client
 examples/   README.md · vault_sync_journey/ (journey through func) · refusal_guide/ (every public name, class → remedy)
 scenarios/  bitwarden.toml (tier ci) · bitwarden-live.toml (tier credential-live)   — not under examples/docs/,
             so the shared doc-verify job (no Vaultwarden) never picks them up

 CORE ADDITION (DEC-6) — public audience, no internal imports
   src/functualize/testing/fake_keyring.py         FakeKeyring  (public; re-exported from testing/__init__.py)
   src/functualize/testing/_secretstorage.py  the stand-in `secretstorage` module (moved from tests/integration/_fake_keyring.py)
       ▲ written as a 2-line shim package into the scratch dir; a child `func` imports it via PYTHONPATH
   used by: core tests/integration/test_vault_keyring_unlock_e2e.py · plugin _harness/project.py
            · examples/standalone/secrets_lab/tests/ (the public-API example caller)
   tests/integration/_fake_keyring.py         deleted

 REPO
   .github/workflows/ci.yml   plugin-credentials job, bitwarden row (DEC-1); Vaultwarden 1.37.5 + bw 2026.10.1 pinned
   plugins/PUBLISHING.md · CHANGELOG.md   this plugin's row / entry only
```

**Layers and boundaries.** The plugin sits outside core's layers and imports
none of it; core's import-linter contracts (`root_package = "functualize"`) do
not see plugin code. Plugin tests import only public core API
(`functualize.app`, `functualize.job`, `functualize.types`,
`functualize.app.utils`, `functualize.testing`). The core addition lives in the
public `testing/` audience folder and imports nothing from any `_`-prefixed
layer (the fake is a stand-in for a *third-party* module, so it has no internal
logic to delegate to — the same shape as `testing/shell.py`'s `FakeShell`);
`lint-imports` is a gate on task 0.1. Nothing crosses a core boundary that did
not before.

### Skills consulted

- `python-design-patterns` (in-repo): KISS, SRP, dependency injection,
  composition over inheritance, rule of three — used to reject candidate 4 and
  the single-file harness.
- `coding__design-patterns-refactoring` (user-level; Refactoring.Guru catalogue):
  the smell vocabulary above — Singleton's costs, Duplicate Code, Divergent
  Change, Inappropriate Intimacy, Large Class, Shotgun Surgery.

## Surviving smells

| Smell | Where | Why accepted | Maintainer review? |
|---|---|---|---|
| **Divergent Change** | `__init__.py` holds both providers and the Secrets Manager lookup | Moving it is a behaviour-free refactor the tier does not need; both providers sit there symmetrically. A later cleanup can extract `_sm_provider.py` / `_pm_provider.py` together. | No |
| **Shotgun Surgery** (documented facts) | scheme names, env-var names and the install line are stated in code, README, `docs/guides/configuration.md` and the scenarios | Docs must state them; `test_docs.py` (D3) asserts each place against the code, so a rename that misses one goes red rather than drifting. | No |

No *Forbidden Patterns* entry survives: the only one in the region
(`_client.py`'s module singleton) is removed by AC-35.

**Resolved at review (2026-12-01):** the third candidate entry — *Inappropriate
Intimacy*, plugin tests importing `tests/integration/_fake_keyring.py` from
core's test tree — was put to the maintainer, who chose to publish the fake as
`functualize.testing.FakeKeyring` (DEC-6). The smell is removed, not accepted.
Checked for what that introduces: a public type whose module ships in the wheel
(as `FakeShell` already does), and one more public name to keep covered by an
example — both handled by AC-38.

## Technical approach

1. **Make the backends real first** (wave 0). One env-isolation fixture with a
   `real_backend` opt-out fixes R-2 and replaces `test_live_bws.py`'s private
   put-back. `_harness/backends.py` owns everything about reaching `bw`: the
   fake shim, the Vaultwarden backend (spike code from `research.md` R-1, moved
   in), and the `FUNCTUALIZE_REQUIRE_EMULATOR` gate. The fake SDK becomes a
   package on `PYTHONPATH` so it also stands in inside a `func` subprocess.
2. **Remove the singleton** (wave 1) before any journey test asserts identity.
3. **Journeys** (wave 2) drive real `func` processes and an in-process
   `FunctualizeApp`, from a temp project with isolated `HOME`/`XDG_*`. The second
   run puts a tripwire `bw` first on `PATH` and a `sitecustomize` that refuses
   and records socket connects; it must succeed with the same value and record
   nothing. Every cell runs the leak scanner and asserts the positive value.
4. **Packaging and loading** (wave 3) run against built wheels in throwaway venvs
   under a `packaging` marker; compile-only platform checks need PyPI and run on
   the CI row.
5. **Docs and examples** (wave 4): Tier-1 README with the remedy table;
   examples whose tests reuse `_harness/backends.py` through an `examples/conftest.py`
   (so they run against the fake `bw` locally and Vaultwarden on the CI row);
   scenario manifests with a `tier` key the runner ignores and this plugin's
   test reads.
6. **CI and evidence** (wave 5): the shared `plugin-credentials` job, uninstall
   sabotage evidence, PUBLISHING/CHANGELOG, Tier-1 banner last, then the
   operator's live `bws` run.

## Risks

| Risk | Mitigation |
|---|---|
| `bw` is slow (~3–6 s per call) | Vaultwarden only on the `bwpm` half of the core product, one secret per cell; everything else on the fake shim. Measured budget in R-6. |
| Vaultwarden's sign-up API moves again | Pinned image (1.37.5); the backend fails loudly naming the endpoint, and `FUNCTUALIZE_REQUIRE_EMULATOR` turns that into a red leg, never a silent skip. |
| The AWS session lands `plugin-credentials` first, or with a different body | Agreed shape (DEC-1); this branch rebases and adds its row. Re-read their row before writing ours. |
| Removing `clear_client_cache` breaks a user | Pre-1.0, documented in CHANGELOG; nothing in core or other plugins calls it (`rg` over `src/`, `plugins/`, `tests/`, `examples/`, `docs/`: only this plugin's own tests). |
| `FakeKeyring` becomes public, so its behaviour is now a promise | Carried over unchanged from the fake core already trusts (C-12); pinned by its own unit tests plus core's keyring E2E and the plugin journey; Linux-only stated in the constructor, not discovered later. |
| A core change rides a plugin PR | It lands as its own commits in wave 0–1 (core double, core test migration, ADR/docs/example), so a reviewer can read it apart from the plugin work. |
| A CI-only check (compile against PyPI) cannot run offline locally | Marked `network`; run on the CI row; local runs skip it by name. |
