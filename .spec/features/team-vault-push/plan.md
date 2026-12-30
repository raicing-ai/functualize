# Plan: team-vault-push

Approved shape and plan revision 2 (2026-12-30). Analysis baseline:
`8164e71863d1e513a9e7349faba9fb726215bd92` (0.5.1), re-verified against
`33849f454d823e2bbc2e663307b2fd5d57016669` (0.6.0rc1) with all line anchors and
premises unchanged. Next free ADR number at `33849f454d823e2bbc2e663307b2fd5d57016669`:
`052` (`051-the-changelog-is-collated-from-fragments.md` is the latest).

## Alignment

- **Approvals:** shape approved (`Approved`) and plan revision 2 approved with
  wave 1 (T1.1–T1.4) authorized on 2026-12-30. The ordinary-job publish-list
  question is resolved as lookup plus documentation (`vault_publish_destinations`
  only; no new core listing command).
- **In scope:**
  - Optional write direction on the remote-provider port (`WritableProvider` and
    exception outcome marker).
  - Explicit `vault push` CLI and `Vault.push` job capability, plus the
    `vault_publish_destinations` lookup.
  - Bitwarden `bwpm://` address grammar revision 2 (reads with AND filtering,
    writes, create, percent-decoding) and `bws://` address grammar revision 2
    (project by name or ID, percent-decoding; read-only).
  - Post-confirm atomic adoption of a direct local entry into a provider entry,
    audited as `push`, amending ADR-023 via ADR-052.
  - Unshared secrets (direct entries without blocks, and `vault=personal`),
    issuer-side rotation with `push --replace` and `synced_at` visibility,
    offboarding rotation checklist docs, and command-scoped `BW_SESSION` docs.
  - Rise `rise up` token publish using `Vault.push` and printing "may publish
    to", delivered in a separate pull request in the Rise repository.
- **Out of scope:**
  - Approver identity (GitHub App per-person approval is unchanged).
  - Hosted team-vault backend implementation (such as FuncCloud team sync).
  - Writing to `bws://` or `aws-sm`.
  - Clone-to-run orchestration beyond vault sync and push.
  - Distributed locks, version compare-and-swap, merge screens, and a
    `pushed_at` column.

## Retrieval and design skills

- **Codemaps read:** `contributor/architecture/codemaps/overview.md` (layer
  order and audience-separated package layout).
- **Skills consulted:**
  - `design-patterns-refactoring` (smell catalogue; Extract Method, Move Method).
  - `python-design-patterns` (in-repo; KISS, SRP, composition over inheritance,
    Interface Segregation — to be loaded by executors as well).
- **Pattern choices:**
  - `PushPlan` is a Command-style plan object: list, compare, and confirm before
    anything runs; the job path executes the same plan.
  - `WritableProvider` is an optional structural Protocol (Interface
    Segregation); read-only providers remain valid.
  - Address parsing remains a Value Object per provider (`PmReference`).

## BEFORE

Layers per `contributor/architecture/codemaps/overview.md`; arrows show import
direction:

```text
public  _cli/vault_cmd.py ──► app/vault.py  put / remove / inspect / supersede      (local only)
                           └► app/utils.py  vault_sync (≈200 lines, :2138-2333) ──► _fetch_first (:2377)
peer    _config/vault.py SecretsVault  origin DIRECT|PROVIDER, origin change refused (:321); audit_log (:193)
        _config/vault_declarations.py  parse [[vault_secret]]
        _config/protocols.py:60 RemoteProvider ◄─ registry.py      (duplicate: _config/sources.py:62)
app     _app/vault_reader.py  Vault.read ── local vault only
plugin  bitwarden bwpm: fetch ──► `bw status|get|list`   grammar: no query, no decoding
        bitwarden bws:  fetch ──► SDK                      ?project=<uuid only>
```

Smells already present in BEFORE:

- Duplicate Code: `RemoteProvider` defined twice
  (`src/functualize/_config/protocols.py:60` and
  `src/functualize/_config/sources.py:62`).
- Long Method: `vault_sync` is ≈200 lines
  (`src/functualize/app/utils.py:2138-2333`).
- Large Module: `src/functualize/app/utils.py` (2,664 lines) and
  `src/functualize/app/vault.py` (1,293 lines).
- Documentation collision: two ADRs numbered `044`
  (`044-group-vault-read.md` and
  `044-the-repository-says-what-the-cloner-decides-how.md`).

## AFTER

```text
public  _cli/vault_cmd.py  push ──► app/vault.py  vault_push(), vault_publish_destinations()   (thin wrappers)
                                         │
peer    _config/vault_push.py  NEW  plan_push() → PushPlan → execute_push()
            ├─► _config/vault_declarations.py  declarations_for(files)   (moved out of vault_sync; sync reuses it)
            ├─► _config/vault.py  SecretsVault.adopt_provider()          NEW (ADR-052 amends ADR-023)
            └─► _config/protocols.py  RemoteProvider + WritableProvider   NEW (duplicate in sources.py removed)
app     _app/vault_reader.py  Vault.push ──► publisher injected at boot   (_app never imports app/)
plugin  bwpm: grammar r2 (query options, decoding, AND filters) + current/store/create ──► `bw get|list|encode|edit|create`
        bws:  grammar r2 (project by name, decoding)  — read only
rise    `rise up` plan prints "may publish to" from vault_publish_destinations(); its job calls Vault.push  (rise repository)
```

Boundary invariants:

- Push orchestration lives in `_config/vault_push.py` because `_app/` may not
  import `app/` (internal never imports public) and `_cli/` may import only the
  public API. All seven `import-linter` contracts in `pyproject.toml` remain
  satisfied.
- Core gains zero provider vocabulary: provider-specific placement lives inside
  the provider address grammar, and core sees only opaque references plus the
  outcome marker (C2).
- Plugins continue to import nothing from core.

## Surviving smells

No forbidden patterns from `.spec/CONSTITUTION.md` are introduced.

| Smell | Where | Outcome / why accepted | Maintainer review |
|---|---|---|---|
| Duplicate Code | `RemoteProvider` (`src/functualize/_config/protocols.py:60`, `src/functualize/_config/sources.py:62`) | Removed in wave 1 (T1.1). | Approved with plan r2; resolved. |
| Long Method | `vault_sync` (`src/functualize/app/utils.py:2138-2333`, ≈200 lines) | Reduced: declaration walk extracted to `declarations_for` in wave 1 (T1.2). Remainder left untouched to avoid widening scope. | Approved with plan r2; accepted. |
| Large Module | `src/functualize/app/utils.py` (2,664 lines), `src/functualize/app/vault.py` (1,293 lines) | Not worsened: push logic lives in a new module `_config/vault_push.py`, with thin public wrappers in `app/vault.py`. | Approved with plan r2; accepted. |
| Duplicate Code (avoided / bounded) | Query-pair splitter in `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_reference.py:128` vs `_pm_reference.py` | T1.3 extracts one shared `_split_pairs` with percent-decoding because both grammars decode identically. Only key-set validation remains separate. | Approved with plan r2; resolved in T1.3. |
| Shotgun Surgery (mild, introduced) | Targeting options shared by `vault put` and `vault push` (`src/functualize/_cli/vault_cmd.py:832`) | Accepted: both commands share the `@_scoped` decorator so future targeting-option updates change both together in one place. | Approved with plan r2; accepted. |
| Documentation collision | Two ADRs numbered `044` in `contributor/adr/` | Pre-existing and left unchanged. The new ADR takes the next free number: `contributor/adr/052-push-adopts-the-entry.md`. | Approved with plan r2; accepted. |

## Technical approach and files to change

- **Wave 1 (foundations and address grammars r2):**
  - Deduplicate `RemoteProvider` into `src/functualize/_config/protocols.py`
    (`src/functualize/_config/sources.py`).
  - Extract `declarations_for(files)` from `vault_sync` in
    `src/functualize/app/utils.py` into
    `src/functualize/_config/vault_declarations.py` with no behavior change.
  - Implement `bwpm://` grammar r2 for reads (query options, UUID query refusal,
    percent-decoding, plugin-side AND filters, shared `_split_pairs`) in
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/{_pm_reference.py,_pm_client.py,_reference.py}`.
  - Implement `bws://` grammar r2 (read-only; project by name or ID, duplicate
    name error, percent-decoding) in
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/{_reference.py,__init__.py}`.
- **Wave 2 (core write contracts and orchestration):**
  - Add `WritableProvider` and outcome marker contract in
    `src/functualize/_config/protocols.py`.
  - Add `SecretsVault.adopt_provider` in `src/functualize/_config/vault.py` and
    `contributor/adr/052-push-adopts-the-entry.md`.
  - Add `src/functualize/_config/vault_push.py` (`plan_push`, `PushPlan`,
    `execute_push`) and thin wrappers in `src/functualize/app/vault.py`.
- **Wave 3 (CLI and `bwpm` writes):**
  - Add `vault push` command in `src/functualize/_cli/vault_cmd.py` and
    register it in `src/functualize/_cli/builtins/__init__.py`.
  - Implement `bwpm` `current` and `store` in `_pm_client.py` and `__init__.py`.
  - Extend fake `bw` harness (`tests/_harness/*`) with refuse/conflict/missing
    modes and verify field-only writes against Vaultwarden.
- **Wave 4 (remote create and job capability):**
  - Add address-driven remote creation and TOML declaration write-back across
    `_config/vault_push.py`, `_cli/vault_cmd.py`, and `_pm_client.py`.
  - Add `Vault.push` on `src/functualize/_types/protocols.py:506`, implement it
    in `src/functualize/_app/vault_reader.py` with boot wiring, and export
    `vault_publish_destinations` from `src/functualize/app/vault.py`.
- **Wave 5 (end-to-end journey, docs, and Rise follow-up):**
  - Add `examples/vault_sync_journey/` covering push, sync, rotation with
    `--replace`, stale `synced_at`, and marker leak scanning.
  - Update vault docs, Bitwarden plugin README, `changelog.d/` fragments
    (`+vault-push.added.md`, `+bitwarden-address.changed.md`), and migrate
    durable contract summary into `.spec/STATUS.md` before final cleanup.
  - Deliver `rise up` `Vault.push` and "may publish to" display in a separate
    pull request in the Rise repository after this release ships.

## Risks

- **R-1 (concurrent pushes):** two pushes running at the same moment can still
  overwrite each other. Accepted by the maintainer.
- **R-2 (unobserved real `bw` refusal text):** real Bitwarden CLI refusal
  output has not been observed directly in this environment. Only known markers
  map to `refused`; any other failure maps to `failed`. Both exit 1 and leave
  local and remote state unchanged.
- **R-3 (TOML-only declaration writes):** no TOML writer dependency is installed
  in core (`tomlkit`/`tomli_w` absent). New declarations are appended as text
  and the file is re-parsed. A YAML or JSON environment file follows the
  partial-success path (prints the block without editing the file).
- **R-4 (breaking address changes and lock drift):** a `bwpm://` or `bws://`
  address containing a literal `%` changes meaning (must be `%25`), and a
  `bwpm://` address with a query that was previously refused now parses.
  Upgrading the Bitwarden plugin changes the dependency lock, so parked
  workflows that validate lock parity will refuse to resume until handled.
  Mitigation: changelog fragment, release note, and a grammar error suggesting
  `%25` when a decoded name is not found but the raw string would match.
- **R-5 (unverified live Bitwarden CLI behaviors):** OR-combined `bw list items`
  filters, `organizationId`/`collectionIds` on `bw create item`, and the exact
  secure-note JSON shape were derived from CLI source and docs rather than a
  live Bitwarden cloud account. Tests run against a fake `bw` CLI and
  Vaultwarden (Bitwarden-compatible, not identical to Bitwarden cloud).
