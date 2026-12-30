# ADR-052: Explicit push adopts a direct vault entry into a provider entry

**Status**: accepted
**Date**: 2026-12-30
**Deciders**: maintainer
**Amends**: [ADR-023](023-local-vault-access.md)

## Context

[ADR-023](023-local-vault-access.md) requires that `SecretsVault.put` refuse
any origin transition between `DIRECT` and `PROVIDER` as a side effect of
writing (`VaultOriginConflictError`), even when `replace=True`. The later
`supersede` operation added an explicit, single-transaction `PROVIDER` to
`DIRECT` transition for replacing a synced value locally.

When a developer writes a secret locally with `vault put` (creating a `DIRECT`
entry) and then explicitly pushes it to a team secret backend with
`vault push`, the value now lives in the remote backend too. Leaving the local
row marked `DIRECT` causes the developer's very next `vault sync` to refuse
that key as a direct-entry conflict, even though the remote copy holds the
value they just published.

## Decision

Add `SecretsVault.adopt_provider(key, *, provider, source, synced_at)` to
`src/functualize/_config/vault.py`:

- It runs in a single SQLite transaction and transitions one row from `DIRECT`
  to `PROVIDER` (`WHERE key = ? AND origin = 'direct'`).
- It is called **only after** the remote backend confirms a write, or confirms
  that the exact same value is already stored at the destination.
- It leaves `nonce`, `ciphertext`, and `created_at` unchanged, so no encryption
  key is required for the metadata transition.
- Callers confirming a push pass the read row's version (`expected_version`)
  so a concurrent local write during the remote call is preserved and never
  falsely marked `provider`.
- It sets `origin = 'provider'`, `provider`, `annotation` (from `source`),
  `synced_at`, and `updated_at`, and appends an `audit_log` row with
  `action = "push"` and `outcome = "ok"`.
- A missing entry or an entry that is already `PROVIDER` raises `VaultError`
  without mutating the row or writing an audit record.
- Confirming a push against an entry that is already `PROVIDER` (for example,
  rotating with `--replace`) uses a sibling `record_push` method that updates
  the same metadata columns and logs `action = "push"` without changing
  `nonce`, `ciphertext`, `origin`, or `created_at`.

`SecretsVault.put` is unchanged and continues to raise
`VaultOriginConflictError` on any origin change in either direction. No
`pushed_at` column is added: `synced_at` together with the `audit_log` row
(`action = "push"`) records the push.

## Consequences

### Positive

- After a confirmed push, the author's next `vault sync` refreshes the entry
  cleanly instead of stopping on a direct-entry conflict.
- A failed, refused, conflicting, missing, or differing push never calls
  `adopt_provider`, so the local row stays `DIRECT`.
- The transition touches no plaintext and writes no secret value into
  `audit_log`.
- `put` keeps its invariant against accidental provenance changes.

### Negative

- The vault now has explicit transition methods in both directions
  (`supersede` for `PROVIDER -> DIRECT` and `adopt_provider` for
  `DIRECT -> PROVIDER`), which reviewers and callers must distinguish from
  ordinary `put` writes.

### Neutral

- Existing stores need no schema migration: `origin`, `annotation`, `provider`,
  `synced_at`, and `audit_log.action` already exist.
- `provider -> direct` continues to go through `supersede` only; `put` and
  `adopt_provider` never perform it.

## Alternatives Considered

**Relax `SecretsVault.put` to allow origin changes when `replace=True`.**
Rejected because `vault sync` passes `replace=True` on every write; allowing
origin changes there would let sync silently overwrite a direct local entry.

**Add a `pushed_at` column to `secrets`.** Rejected because `synced_at`
already records when local and remote copies were confirmed equal, and
`audit_log` with `action = "push"` distinguishes a push from a sync.
