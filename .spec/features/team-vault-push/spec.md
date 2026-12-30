# Spec: team-vault-push

Explicit, two-way push from a developer's local vault to a team secret backend,
with provider-neutral core ports and Bitwarden Password Manager as the first
writable backend.

**Status:** approved on 2026-12-30 (shape and plan revision 2, wave 1
authorized). Pinned analysis baseline: `8164e71863d1e513a9e7349faba9fb726215bd92`
(0.5.1). Every path, line anchor, and premise below was re-verified against
`33849f454d823e2bbc2e663307b2fd5d57016669` (0.6.0rc1) on 2026-12-30 and holds
unchanged.

## Problem

`func builtin vault sync` moves secrets in one direction only: from a configured
remote provider into the local vault. There is no command or job capability that
writes a local secret back to a team backend, so a teammate cannot publish a
new or rotated credential through Functualize without leaving the tool.

This feature adds an explicit write direction to the existing remote-provider
port, a `vault push` CLI command, and a `Vault.push` job capability. The local
vault remains the only store a job reads at runtime (ADR-016); only explicit
`vault sync` and `vault push` operations contact a provider.

## Settled design decisions

- **Push size and confirmation:** a push sends one secret by default. `--all`
  lists every entry in scope with its destination and state, then asks before
  writing. Both modes operate on the active environment only.
- **Differing destination values:** if the remote destination already holds a
  different value, push stops with exit code 1 and changes nothing locally or
  remotely. Only `--replace` overwrites a differing value. If the remote
  destination already holds the same value, push succeeds with zero writes. Two
  pushes running at the same moment can still overwrite each other; no lock or
  merge screen is promised.
- **Write authority belongs to the backend:** Functualize never enforces its own
  team ACLs and never retries a refused write through another address or
  identity. A backend refusal is surfaced distinctly with exit code 1 and no
  local or remote changes. Tests verify refusal handling against a fake backend.
- **Provider details live in the provider address:** core adds no provider flag
  or argument (no `--in`, no `container` parameter on `create`). Breaking
  changes to the Bitwarden plugin's `bwpm://` and `bws://` address grammars are
  accepted (see `contracts.md` C6 and C7).
- **Job publish destinations:** no new job decorator argument or config key is
  added. A job's publish destination is the `source` of the matching
  `[[vault_secret]]` block, and `Vault.push` refuses without one. A public
  lookup `vault_publish_destinations(app, address)` returns the active
  environment's matching blocks so hosts with a pre-run plan (such as `rise up`)
  can display them as "may publish to", and documentation shows ordinary job
  authors how to inspect matching blocks. Core adds no separate listing command.
- **Unshared secrets:** either a direct local entry (`vault put` with no
  `[[vault_secret]]` block, which `vault sync` never touches and `--all` lists
  as `no destination`), or a block using `bwpm://<name>/<field>?vault=personal`
  so each person reads from and pushes to their own personal vault.
- **Rotation and offboarding:** rotation happens at the issuer; the rotator runs
  `vault push --replace`, teammates receive the new value on their next
  `vault sync`, and `vault list` displays `synced_at` so stale copies are
  visible. Documentation covers the offboarding rotation checklist (listing the
  entries a departing person synced).
- **Session handling (documentation only):** document passing `BW_SESSION` on
  the `vault sync` or `vault push` command invocation rather than exporting it
  in the shell, and running jobs from a shell without `BW_SESSION`.
- **Fallback chains, undeclared blocks, and overlays:** pushing to a
  fallback-chain `source` stops and lists its addresses; `--to` selects one
  address from the chain. An `undeclared` block is a valid destination like any
  other. An overlay-file block is pushed only when that overlay's environment is
  active; otherwise push reports a distinct "declared for another environment"
  diagnostic.
- **Post-confirm local entry adoption:** after the backend confirms a write (or
  confirms the same value is already stored), a new single-transaction store step
  converts the author's direct entry into a provider entry with the value
  unchanged, recording destination, provider, sync time, and an `audit_log` row
  with action `push`. `vault put` continues to refuse changing an entry's
  origin. ADR-052 amends ADR-023 for this explicit transition.
- **Rise token publish:** publishing the bearer token created by `rise up` via
  `Vault.push` remains part of this slice, delivered in a separate pull request
  in the Rise repository after this contract releases.

## Premise checks

Verified originally at `8164e71863d1e513a9e7349faba9fb726215bd92` (0.5.1) and
re-verified at `33849f454d823e2bbc2e663307b2fd5d57016669` (0.6.0rc1):

- No provider and no vault command writes to a team backend
  (`git grep -n -i -E 'def (push|store|write)\b|WritableProvider' -- src/functualize plugins/credentials`
  matches only unrelated writers: `func_settings`, `parallel_output`, `tui`,
  `live`, `stdout`, `substrate`, `_workflow_control`, `testing/stdout`, and
  `ui/stdout_surface` — zero vault providers or vault commands).
- The read port defines `identifier`, `is_ready`, and `fetch`
  (`src/functualize/_config/protocols.py:60`, duplicated at
  `src/functualize/_config/sources.py:62`).
- An entry's origin cannot change via `put`; it is refused in both directions
  (`src/functualize/_config/vault.py:321-330`).
- The store defines an `audit_log` table with an `action` column
  (`src/functualize/_config/vault.py:193,631-643`).
- The `bwpm://` grammar refuses any query string and performs no
  percent-decoding
  (`plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_pm_reference.py:28-46`).
- Name lookup lists every item the session can see and matches exactly
  (`plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_pm_client.py:215-240`).
- The Bitwarden plugin does not read `organizationId` or `collectionIds`
  (`git grep -n -E 'organizationId|collectionIds' -- plugins/credentials/functualize-secrets-bitwarden/src`
  returns empty).
- No TOML writer dependency is installed in core
  (`git grep -n -E 'tomlkit|tomli_w' -- pyproject.toml src/` returns empty).
- No `--plan` or `--dry-run` option exists for ordinary job runs in `_cli/`
  (only `_skills.py`, `preflight_summary.py`, `sync.py`, and a scaffold
  template reference `--dry-run`).

## Surface (provisional spellings)

- CLI: `func builtin vault push --group G [--job J] (--field F | --all) [--replace] [--yes] [--json] [--to <address>]`
- `--to` carries one address in the provider's own grammar; core adds no
  provider-specific flag.
- Job capability: `Vault.push(group, field, value, *, replace=False)`
- Public lookup: `vault_publish_destinations(app, address)`

## Acceptance criteria

| AC | Observable behavior | Wave |
|---|---|---|
| AC-1 | `push --group G --field F` publishes exactly that local entry: one write in the fake backend's log, and the other fields of `G` are untouched. | 3 |
| AC-2 | `push --group G` without `--field` or `--all` is a usage error. Nothing is read or written. | 3 |
| AC-3 | `--all` lists every entry in scope with its destination and state (`new`, `same`, `differs`, `no destination`) before asking. Declining writes nothing. Without a terminal and without `--yes`, it reports `confirmation_required` and writes nothing. | 3 |
| AC-4 | With `FUNCTUALIZE_ENV=dev`, `--all` never lists or writes `prod` or `base` entries. The list shows the environment. | 3 |
| AC-5 | When the destination holds a different value, push exits 1 with a `differs` message and leaves remote and local state unchanged. With `--all`, if any one entry differs, **nothing** is written. | 2 |
| AC-6 | With `--replace`, a differing destination is overwritten and reported as `replaced`. | 2 |
| AC-7 | When the same value is already at the destination, push succeeds, reports `unchanged`, and performs zero writes. | 2 |
| AC-8 | When the backend refuses, push exits 1 with a `refused` message distinct from AC-9, AC-10, and generic failure. Remote and local state are unchanged, and push is never retried through another address or under another identity. | 2 (core), 3 (bwpm) |
| AC-9 | A backend conflict is reported as `conflict` and nothing else changes. No lock and no merge screen. | 2, 3 |
| AC-10 | When the declared destination does not exist, push reports `missing`. Nothing is created. | 2, 3 |
| AC-11 | Once the backend confirms a write, or finds the same value already present, the author's entry becomes a provider entry in one transaction. It records the destination, provider, and sync time, plus an `audit_log` row with action `push`. The next `vault sync` succeeds for it. `vault put` still refuses a change of origin. | 2 |
| AC-12 | Only the target field of the remote item changes; its other fields stay byte-identical. Proven on the fake backend and on the Vaultwarden integration test run. | 3 |
| AC-13 | Nothing publishes implicitly. `vault put`, `vault sync`, and a job that only calls `Vault.read` make zero writes to the fake backend. | 2, 4 |
| AC-14 | No secret value is disclosed. A distinctive marker never appears in stdout, stderr, `--json`, logs, exception text, `argv`, or `audit_log`. | 2, 3 |
| AC-15 | With no matching block and no `--to`, push is refused with "name the destination" and never guesses. With `--to 'bwpm://<name>/<field>?collection=<c>'` or `?vault=personal`, the item is created first, then declared as `bwpm://<item ID>/<field>` in `config.<env>.toml`. A create address with neither query option is refused and nothing is created. If writing the declaration fails, the command reports partial success and prints the block. A retry finds the item by name inside the same collection and creates no second one. | 4 |
| AC-16 | `Vault.push` in a job follows AC-5 to AC-11 and AC-14. Its destination is the `source` of the matching `[[vault_secret]]` block, and without one it refuses; a job never creates an item. `vault_publish_destinations(app, address)` exposes the active environment's matching blocks so hosts with a pre-run plan (such as `rise up`) display them as "may publish to", and documentation shows ordinary job authors how to inspect matching blocks; core adds no separate listing command. The job's code never holds a provider client; core performs the write. | 4 |
| AC-17 | Unshared secrets: (1) a direct entry with no block is listed by `--all` as `no destination`, is never pushed, and is never touched by `vault sync`; (2) a block with `bwpm://<name>/<field>?vault=personal` makes each person's sync read the item of that name from their *own* personal vault, and a push writes only to the pusher's personal vault. | 1, 3 |
| AC-18 | Rotation: after rotating at the issuer, `push --replace` writes the new value. A teammate's next `vault sync` stores it, and `vault list` shows each entry's `synced_at`, so copies older than the push are visible. | 5 |
| AC-19 | A fallback-chain `source` stops the push and lists its addresses. `--to <one of them>` writes that address only; a `--to` that is not in the chain is refused. | 2 |
| AC-20 | An `undeclared` block is a destination like any other. A block in an overlay file is pushed only when that overlay's environment is active; otherwise the message says the block is declared for another environment. That "wrong environment" diagnostic is distinct from `missing` and `conflict`. | 2 |

## Non-goals (left out)

- A `pushed_at` column on vault entries (the post-confirm sync time and
  `audit_log` row with action `push` already record this).
- Writing to `bws://` (deferred: machine-account auth cannot attribute writes to
  an individual person).
- Writing to `aws-sm` (later backend slice).
- A hosted team-vault backend implementation (such as FuncCloud team sync).
- Any distributed lock, compare-and-swap version check, or merge screen.
- Approver identity changes (GitHub App approver identity is unaffected).
- Clone-to-run orchestration beyond vault sync and push.
