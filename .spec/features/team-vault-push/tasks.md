# Tasks: team-vault-push

Execute strictly in wave order: never start wave N+1 while any task in wave N
is unchecked. Functualize work runs on the heavy implementation tier.

**Done for every wave:** `uv run ruff check src/ tests/ plugins/ examples/`,
`uv run ruff format --check src/ tests/ plugins/ examples/`,
`uv run mypy src/`, `uv run lint-imports`, and the step test tier (or the
explicit task gates below). Name the production call path for every new symbol,
commit before sabotaging, and disclose any transitional state with
`# TRANSITIONAL(<step>): ...`.

## Wave 1

- [x] **T1.1 Remove the `RemoteProvider` duplicate.**
  - Files: `src/functualize/_config/sources.py`,
    `src/functualize/_config/protocols.py`.
  - Gate: existing vault and remote-first tests, plugin `isinstance` tests, and
    `uv run lint-imports` green.
  - Depends on: —

- [x] **T1.2 Extract `declarations_for(files)` from `vault_sync` (no behavior change).**
  - Files: `src/functualize/app/utils.py`,
    `src/functualize/_config/vault_declarations.py`.
  - Gate: existing vault sync tests green and unchanged.
  - Depends on: —

- [x] **T1.3 `bwpm://` grammar revision 2 for reads.**
  - Scope: `collection`, `organization`, and `vault=personal` query options; an
    item UUID refuses any query; percent-decoding (`%25` for literal `%`);
    extract shared `_split_pairs` with decoding; plugin-side AND filtering over
    `bw list items` (`collectionIds`, `organizationId`). Covers C6 read rules
    and the read half of AC-17.
  - Files:
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_pm_reference.py`,
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_pm_client.py`,
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_reference.py`.
  - Gate: `tests/test_pm_reference.py`, `tests/test_grammar_properties.py`
    (round trip and `%25`), and `tests/test_pm_provider.py` with a fake
    `bw list items` returning items in two collections plus one personal item
    (proving AND vs OR filtering).
  - Depends on: —

- [x] **T1.4 `bws://` grammar revision 2 (read-only).**
  - Scope: `?project=` accepts project name or ID; duplicate project name is an
    error; percent-decoding (`%25`). Remains read-only (C7).
  - Files:
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_reference.py`,
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/__init__.py`.
  - Gate: `tests/test_reference.py` and `tests/test_provider.py` against the
    fake SDK (`tests/_harness/fake_sdk`).
  - Depends on: —

## Wave 2

- [x] **T2.1 `WritableProvider` and write outcome marker (C1, C2).**
  - Scope: define optional `WritableProvider` with `current`, `store`, and
    `create(reference, value) -> str` (no `container` parameter), plus the
    `vault_write_outcome` marker contract.
  - Files: `src/functualize/_config/protocols.py`.
  - Gate: `tests/config/test_writable_provider.py`.
  - Depends on: wave 1.

- [x] **T2.2 `SecretsVault.adopt_provider` and ADR-052 (C3).**
  - Scope: single-transaction transition from `DIRECT` to `PROVIDER` preserving
    value, recording destination, provider, sync time, and `audit_log` action
    `"push"`. Amend ADR-023 in `contributor/adr/052-push-adopts-the-entry.md`.
    `put` continues to refuse origin changes.
  - Files: `src/functualize/_config/vault.py`,
    `contributor/adr/052-push-adopts-the-entry.md`.
  - Gate: `tests/config/test_vault_adopt.py` (direct → provider with value
    unchanged and audit row present; provider → direct still refused; `put`
    still refuses origin change).
  - Depends on: wave 1.

- [x] **T2.3 `_config/vault_push.py` core orchestration (AC-5 to AC-11, AC-13, AC-14, AC-19, AC-20).**
  - Scope: `plan_push` → `PushPlan` → `execute_push`: compare, `--replace`,
    outcome classification, post-confirm adoption, fallback-chain stop + list
    with `--to` selection, `undeclared` destinations, and overlay environment
    check with distinct "declared for another environment" diagnostic.
  - Files: `src/functualize/_config/vault_push.py` (new),
    `src/functualize/app/vault.py`.
  - Gate: `tests/app/test_vault_push.py` using an in-process fake writable
    provider registered at the port.
  - Depends on: T2.1, T2.2.

## Wave 3

- [x] **T3.1 `vault push` CLI command (AC-1 to AC-4).**
  - Scope: one secret by default, `--all` list and prompt, `--yes`, `--replace`,
    `--to`, `--json` (value-free). No `--in` or provider-specific flags.
  - Files: `src/functualize/_cli/vault_cmd.py`,
    `src/functualize/_cli/builtins/__init__.py`.
  - Gate: `tests/cli/test_vault_push_cmd.py`, tested both with and without a
    terminal.
  - Evidence: both CLI entry points reach the registered command, which plans
    and executes through `app.vault`. The pseudo-terminal lists the active
    entries before prompting, and non-interactive batches require `--yes`.
    Removing command registration makes both single-entry tests fail.
  - Depends on: wave 2.

- [x] **T3.2 `bwpm` `current` and `store` (C6 writes).**
  - Scope: `bw get item` for `current`; fetch + single-field edit + `bw encode`
    + `bw edit item <id>` for `store`; `BW_SESSION` via environment only.
  - Files:
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_pm_client.py`,
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/__init__.py`.
  - Gate: `tests/test_pm_push.py` with fake `bw` on `PATH` supporting `edit`.
  - Evidence: the registered provider refreshes comparisons via `bw sync`
    before `bw get item`; fake subprocess tests prove preserving other fields
    and keeping the payload and session out of argv. Item creation refuses
    until T4.1.
  - Depends on: wave 2.

- [x] **T3.3 Fake `bw` error modes and Vaultwarden write round trip (AC-8 to AC-10, AC-12, AC-14, AC-17 write half).**
  - Scope: add refuse, conflict, and missing modes to the fake `bw` harness
    (do not test Bitwarden ACL rules) and run the Vaultwarden field-only edit
    round trip.
  - Files: `plugins/credentials/functualize-secrets-bitwarden/tests/_harness/*`,
    `plugins/credentials/functualize-secrets-bitwarden/tests/test_integration_vaultwarden.py`.
  - Gate: refusal leaves fake store, local vault, and config file unchanged;
    Vaultwarden run verifies field-only modification under
    `FUNCTUALIZE_REQUIRE_EMULATOR=1`.
  - Evidence: the public CLI reports refusal, conflict, missing, and generic
    failure with byte-identical fake store, local vault, and declaration file.
    Bypassing `bw edit` makes the refusal test fail. The required Vaultwarden
    run changed only the selected custom field and the server revision date.
    A batch with two aliases for one item field refuses differing values before
    edits or local confirmation. Identical values reuse one confirmed write.
    Both CLI entry points refuse edit and confirmation when a batch item moves
    outside its declared personal scope after comparison. The sibling still pushes.
  - Depends on: T3.2.

## Wave 4

- [x] **T4.1 Remote creation through the address (AC-15).**
  - Scope: `--to 'bwpm://<name>/<field>?collection=...'` or `?vault=personal`;
    login vs secure-note item type selection; canonical ID declaration written
    to `config.<env>.toml`; refusal when neither placement query option is
    present; partial-success reporting printing the block when declaration
    write fails; retry finds the existing item by name inside the same
    collection without duplicating it. No `--in` flag.
  - Files: `src/functualize/_config/vault_push.py`,
    `src/functualize/_cli/vault_cmd.py`,
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_pm_client.py`,
    `plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/__init__.py`.
  - Gate: `tests/app/test_vault_push_create.py` with fake `bw create`, including
    refusal without either placement query option.
  - Evidence: login and secure-note creation (with hidden custom fields),
    canonical ID declarations written to `config.<env>.toml`, refusal without
    placement query or with UUID query, partial-success block printing on YAML
    and unwritable TOML files, idempotent retry without duplicate `bw create`,
    undeclared block flag preservation, AC-14 redaction, and no `--in` flag.
  - Depends on: wave 3.

- [x] **T4.2 `Vault.push` job capability and `vault_publish_destinations` lookup (AC-16, AC-13 for jobs).**
  - Scope: add `push` to `Vault` protocol (`src/functualize/_types/protocols.py:506`),
    wire boot-injected publisher in `src/functualize/_app/vault_reader.py` so
    `_app/` never imports `app/`, and expose
    `vault_publish_destinations(app, address)` in `src/functualize/app/vault.py`.
    No new job decorator argument and no new core CLI listing command.
  - Files: `src/functualize/_types/protocols.py`,
    `src/functualize/_app/vault_reader.py`, `src/functualize/_app/boot.py`,
    `src/functualize/_config/vault.py`, `src/functualize/_config/vault_push.py`,
    `src/functualize/app/vault.py`, `src/functualize/job/capabilities.py`,
    `src/functualize/job/__init__.py`.
  - Gate: `tests/job/test_vault_push_job.py`: refuses without a matching block;
    `vault_publish_destinations` returns the active environment's blocks under
    the address; a job calling only `Vault.read` performs zero writes.
  - Evidence: real job execution refuses missing, wrong-environment, and chain
    declarations without calling `create()`; covers AC-5–AC-11 and AC-14;
    `vault_publish_destinations` filters to active-environment group subtrees;
    read-only jobs make zero provider calls; `_app/vault_reader.py` never
    imports `functualize.app`.
  - Depends on: wave 3.

## Wave 5

- [x] **T5.1 End-to-end push, sync, and rotation journey (AC-18).**
  - Scope: fake-backend journey where Dev B pushes, Dev A pulls the declaration
    and syncs, then a rotation runs with `push --replace` and `vault list`
    exposes stale `synced_at`.
  - Files: `examples/vault_sync_journey/` and its test.
  - Gate: distinctive marker values absent from every output, log, and JSON
    payload.
  - Evidence: `examples/vault_sync_journey/test_vault_sync_journey.py` drives
    separate Dev B and Dev A CLI subprocesses against one shared fake `bw`
    backend, proves push -> canonical TOML -> sync -> offline run -> rotate ->
    `differs` refusal -> `--replace` -> stale `synced_at` visibility -> resync
    -> rotated offline run, and checks marker and `BW_SESSION` absence across
    stdout, stderr, JSON, `config.dev.toml`, `argv`, and both `audit_log`s.
  - Depends on: wave 4.

- [x] **T5.2 Documentation, changelog fragments, and pre-merge status migration.**
  - Scope: document `vault push`, both breaking address grammars (including
    `%25`), unshared secrets (`vault=personal` and direct entries), rotation,
    the offboarding rotation checklist, command-scoped `BW_SESSION` usage (never
    exported, jobs run without it), and a release note stating that upgrading
    the plugin changes the lock so parked workflows refuse to resume until
    handled. Add changelog fragments and migrate durable contract into
    `.spec/STATUS.md` before deleting `.spec/features/team-vault-push/`.
  - Files: `docs/guides/vault.md`, `mkdocs.yml`, `docs/guides/index.md`,
    `docs/cli/index.md`,
    `plugins/credentials/functualize-secrets-bitwarden/README.md`,
    `changelog.d/+vault-push.added.md`,
    `changelog.d/+bitwarden-address.changed.md`, `.spec/STATUS.md`.
  - Gate: docs build passes; `spec-artifacts-cleared` passes on the final
    cleanup commit.
  - Evidence: `mkdocs build --strict`, `towncrier build --draft --version next`,
    and `towncrier check --compare-with origin/master` pass; durable contract
    migrated to `.spec/STATUS.md` before the deletion-only cleanup commit.
  - Depends on: T5.1.

## Follow-up outside this repository

- **T5.3 Rise repository (`rise up`).**
  - Scope: `rise up` publishes its bearer token via `Vault.push` and prints
    "may publish to" using `vault_publish_destinations`. Delivered in a
    separate pull request in the Rise repository after this release ships.
  - Gate: Rise repository's own checks, consuming C5 at the released Functualize
    version.
  - Depends on: T4.2 and release.

## Release proof

Wave 5 end-to-end journey plus an independent verification matrix covering AC-1
through AC-20.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 1, "tasks": ["T1.1", "T1.2", "T1.3", "T1.4"]},
    {"id": 2, "tasks": ["T2.1", "T2.2", "T2.3"]},
    {"id": 3, "tasks": ["T3.1", "T3.2", "T3.3"]},
    {"id": 4, "tasks": ["T4.1", "T4.2"]},
    {"id": 5, "tasks": ["T5.1", "T5.2"]}
  ]
}
```
