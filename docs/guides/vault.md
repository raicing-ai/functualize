# Team Vault & Secret Push

Functualize keeps an encrypted local vault per project and environment so jobs
read secrets offline without spawning a credential CLI or touching the network.
`func builtin vault push` makes that flow two-way: a teammate can publish a
local secret back to a team backend, declare its canonical ID-based source, and
let everyone else pull the update with `func builtin vault sync`.

> **Upgrade note (`functualize-secrets-bitwarden`):** Upgrading the Bitwarden
> plugin changes the lock, so parked workflows refuse to resume until handled.

## Publishing secrets with `func builtin vault push`

```bash
# Single secret (default)
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --field token

# Batch preview, list, and confirmation
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --all

# Non-interactive batch (CI or scripts)
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --all --yes --json

# Overwrite a differing remote value after rotation
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --field token --replace

# Publish to an explicit address (creates remote item or selects one chain entry)
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --field token \
  --to 'bwpm://deploy-token/password?collection=Ops'
```

| Flag | Purpose |
|---|---|
| `--group G [--job J]` | Target scope (shares the targeting rules of `vault put`). |
| `--field F` | Publish exactly one stored entry in the active environment. |
| `--all` | List every entry in scope with destination and state (`new`, `same`, `differs`, `no destination`), then ask before writing. Without a TTY and without `--yes`, reports `confirmation_required` and writes nothing. |
| `--yes` | Approve an `--all` batch without prompting. |
| `--replace` | Overwrite a remote destination whose current value differs from the local value. |
| `--to <address>` | Name a destination when no block exists (creation) or pick one address from a fallback chain. |
| `--json` | Emit one metadata-only record per entry (`outcome`, `remote_outcome`, `adopted`, `destination`, `environment`, `declaration_*`); never prints secret values. |

There is no `--in` flag and no other provider-specific flag in core: placement
lives inside the provider's address passed to `--to`.

### Active-environment scope and overlay safety

Every vault command acts strictly on the active environment selected by
`FUNCTUALIZE_ENV` (for example `dev`, `prod`, or `base`). With
`FUNCTUALIZE_ENV=dev`, `--all` never lists or writes `prod` or `base` entries.

If a secret is declared only in another environment's overlay file (such as
`config.prod.toml` while `FUNCTUALIZE_ENV=dev`), push stops with the distinct
outcome **`declared for another environment`**, separate from `missing` and
`conflict`.

### Outcomes and failure distinctions

| Outcome | Meaning |
|---|---|
| `pushed` | Created or wrote the local value to a previously empty destination. |
| `unchanged` | Remote destination already held the same value; zero remote writes performed. |
| `replaced` | Overwrote a differing destination because `--replace` was supplied. |
| `differs` | Remote destination holds a different value and `--replace` was not supplied; exits 1 with zero writes. With `--all`, **if any single entry differs, nothing in the batch is written**. |
| `refused` | Backend denied the write; remote and local state stay unchanged, and push never retries under another identity or address. |
| `conflict` | Backend reported a write conflict, multiple entries target the same destination with differing values, or the local vault changed before confirmation. |
| `missing` | Declared destination does not exist; nothing is created implicitly. |
| `invalid destination` | Malformed address or missing creation placement query (`?collection=` or `?vault=personal`). |
| `declared for another environment` | Matching `[[vault_secret]]` block exists only in another environment's overlay file. |
| `not writable` | Provider is read-only (for example `bws://`). |
| `no declaration` | Single-entry push has no matching block and no `--to` address. |
| `no destination` | Direct entry with no block shown by `--all`; never pushed and never touched by `vault sync`. |
| `chain: name one address with --to` | Declaration holds a fallback chain; push stops and lists the addresses until you select one with `--to`. |
| `confirmation_required` | `--all` was invoked non-interactively without `--yes`; nothing written. |

### Post-confirm local adoption

Once the backend confirms a write — or confirms the exact same value is already
stored — core transitions the local entry from `direct` to `provider` in a
single SQLite transaction, recording its canonical destination, provider,
`synced_at`, and an `audit_log` row with `action = "push"`. The next
`func builtin vault sync` refreshes it cleanly. `func builtin vault put`
continues to refuse changing an entry's origin.

Local confirmation is version-bound: if another local write edits or inserts the
entry while the remote call is in flight, the newer local row is preserved and
push reports `conflict` with `local_conflict: true` and the confirmed
`remote_outcome`.

### Creating a remote item and declaration write-back

When no `[[vault_secret]]` block exists, push refuses unless you supply `--to`.
For `bwpm://`, creation requires either `?collection=<name or ID>` or
`?vault=personal`; an address with neither is refused with
`invalid destination` and creates nothing.

1. Core creates the remote item first (or reuses an exact same-name match in
   the same scope on retry without duplicating it).
2. Core writes the canonical ID-based declaration (`bwpm://<item-uuid>/<field>`)
   to `config.<env>.toml` atomically via a same-directory temp file, preserving
   existing permissions (and respecting the caller's umask for new files).
3. If the target overlay is YAML/JSON or cannot be written, existing config
   files stay intact, push reports **partial success**, and prints the exact
   `[[vault_secret]]` block to paste manually. Re-running the same `--to`
   command matches the existing item in the same collection (reporting
   `unchanged` with zero writes when values match) and writes the canonical
   declaration.

### Fallback chains and `undeclared` blocks

- **Fallback chains:** When `source = ["bwpm://...", "bws://..."]` lists more
  than one destination, push stops and prints the addresses. Re-run with
  `--to <one of those addresses>`; any address not in the chain is refused.
- **`undeclared` blocks:** A block carrying `undeclared = true` behaves as a
  normal push destination. Creating a remote item from an `undeclared` local
  entry preserves `undeclared = true` in the generated TOML block.

## Address grammars (revision 2, breaking)

Both Bitwarden schemes percent-decode path and query values. **Breaking change:**
a literal `%` must now be written **`%25`** (for example, `Team%2FDev` decodes
to `Team/Dev`, and `100%25` decodes to `100%`).

### `bwpm://` (Bitwarden Password Manager — read and write)

```text
bwpm://<item name or ID>/<field>[?collection=<name or ID>][&organization=<name or ID>]
bwpm://<item name or ID>/<field>?vault=personal
```

- Built-in `<field>` values: `password`, `username`, `totp`, `notes`, `uri`.
- Custom fields: `field:<name>` (for example `field:API_KEY`). Individual lines
  inside a note cannot be addressed.
- Any unknown query key is refused.
- **Item UUIDs refuse query options** because the UUID is already exact.
- **Logical AND filtering:** `bw list items` combines collection and
  organization filters with OR; the plugin applies both filters itself as
  logical **AND** over `collectionIds` and `organizationId`. `?vault=personal`
  retains only items with no `organizationId`.
- **Item types on create:** `password`, `username`, `totp`, and `uri` create a
  login item; `notes` and `field:<name>` create a secure note with hidden custom
  fields.
- **Canonical write-back:** Created declarations are stored as
  `bwpm://<item-uuid>/<field>`.

### `bws://` (Bitwarden Secrets Manager — read-only)

```text
bws://<secret id or name>[?project=<name or ID>][&organization=<ID>]
```

- `?project=` accepts a **project name or project UUID** (replacing the
  UUID-only rule). A project name matching multiple projects is an error.
- Secret names and query values follow the same `%25` percent-decoding rule.
- **Read-only:** `bws` authenticates as a machine account and cannot attribute
  writes to an individual person, so `func builtin vault push` reports
  `not writable` for `bws://` destinations.

## Unshared secrets

- **`?vault=personal`:** Declaring `bwpm://<name>/<field>?vault=personal` means
  each teammate's `vault sync` reads that item from their *own* personal vault,
  and `vault push` writes only to the pusher's personal vault.
- **Direct entries with no block:** Local values stored via `vault put` without
  a matching `[[vault_secret]]` block appear in `--all` as `no destination`, are
  never pushed, and are never touched by `vault sync`.

## Command-scoped `BW_SESSION`

Never `export BW_SESSION` into a persistent shell environment. Scope it to the
single `vault sync` or `vault push` invocation:

```bash
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev func builtin vault sync
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --field token
```

`BW_SESSION` travels strictly in the child process environment — never in
`argv`, logs, JSON output, or error text. Jobs run offline from a shell with no
`BW_SESSION` set.

## Rotation and `synced_at` visibility

Nothing publishes implicitly: `vault put`, `vault sync`, and jobs that only
call `Vault.read` perform zero writes to the remote backend.

When rotating a secret:

1. Rotate the credential at the issuer.
2. Replace the pusher's local value (`vault remove` + `vault put --file ...`,
   or `vault put --replace` for a direct entry).
3. Publish the new value with `func builtin vault push --replace`.
4. Teammates inspect `func builtin vault list` (or `--json`): any copy whose
   `synced_at` is older than the push is visibly stale until they run
   `func builtin vault sync`.

See `examples/vault_sync_journey/` for a complete runnable two-developer
push, sync, and rotation walkthrough.

## Offboarding rotation checklist

A value revoked or rotated in Bitwarden remains readable in any already-synced
local vault until replaced or removed. When someone leaves the team:

1. List the entries in scope (`func builtin vault list --json`) and record
   every secret synced by or accessible to the departing person.
2. Remove the departing person's access to the Bitwarden organization and
   collections before publishing any replacement credential.
3. Rotate each affected secret at its issuing service.
4. Update the local vault with the new value and publish each replacement with
   `BW_SESSION="$(bw unlock --raw)" func builtin vault push --group <g> --field <f> --replace`.
5. Have remaining teammates run `BW_SESSION="$(bw unlock --raw)" func builtin vault sync`
   and confirm via `func builtin vault list` that every `synced_at` timestamp
   is newer than the rotation push.
6. Rotate any personal (`?vault=personal`) or local-only direct entries that
   carried shared credentials.

## Publishing from a job (`Vault.push`)

Jobs can publish through the injected `Vault` capability without ever holding
a provider client or creating remote items:

```python
from functualize.job import Vault, VaultPushError, job
from functualize.types import Secret


@job(group="service")
def rotate_token(vault: Vault, new_value: str) -> str:
    result = vault.push("service", "token", Secret(new_value), replace=True)
    return f"{result.outcome}:{result.destination}"
```

`Vault.push(group, field, value, *, replace=False)` returns a metadata-only
`VaultPushResult` and raises `VaultPushError` on refusal, conflict, missing
declaration, wrong-environment overlay, or fallback chain.

To inspect which active-environment `[[vault_secret]]` blocks a job or group
may publish to, call `vault_publish_destinations(app, address)` (there is no
separate core CLI listing command):

```python
from functualize.app.vault import vault_publish_destinations

for dest in vault_publish_destinations(app, "service"):
    print(dest.group, dest.field, dest.environment, dest.destinations)
```
