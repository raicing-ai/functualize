# functualize-secrets-bitwarden

> **Status: Published** — Independently installable from PyPI. Opt-in: outside
> `functualize[all]` and the standalone binary.

Bitwarden as a source (and, for `bwpm://`, a write target) for functualize's
encrypted local vault — two Bitwarden products, one package:

| Entry point | Scheme | Product | Access | Speaks through |
|---|---|---|---|---|
| `bws` | `bws://` | **Secrets Manager** (machine accounts) | Read-only | Bitwarden's own SDK |
| `bwpm` | `bwpm://` | **Password Manager** (the personal & shared vault) | Read and write | your `bw` CLI, as a subprocess |

Both are consulted only by `func builtin vault sync` and `func builtin vault push`
(`bwpm://` only). Running a job reads the local vault and never spawns `bw` or
opens a connection to Bitwarden (ADR-016). Use this plugin when your
credentials live in Bitwarden — a self-hosted Vaultwarden included, through
`bwpm://`.

> **Upgrade note:** Upgrading `functualize-secrets-bitwarden` changes the lock,
> so parked workflows refuse to resume until handled.

## Installation

```bash
pip install functualize-secrets-bitwarden
```

The plugin requires the functualize minor it is released with. `bwpm://`
additionally needs the Bitwarden CLI, `bw`, where sync/push runs
(`npm i -g @bitwarden/cli`); `bws://` needs nothing else. Glibc Linux, macOS
and Windows only — see [Limitations](#limitations).

## Quick Start

Declare where a job's secret comes from, in `config.base.toml` (or an
environment overlay such as `config.dev.toml`):

```toml
[[vault_secret]]
job = "deploy"
field = "token"
source = "bwpm://deploy-token/password?collection=Ops"
```

Scope `BW_SESSION` to the single `sync` or `push` command — never export it
into your shell. Jobs run offline with no `BW_SESSION` set:

```bash
BW_SESSION="$(bw unlock --raw)" func builtin vault sync
func deploy
```

To publish a local secret back to Bitwarden (or create a new item and write its
canonical ID declaration into `config.dev.toml`):

```bash
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --field token \
  --to 'bwpm://deploy-token/password?collection=Ops'
```

The same read lookup from Python:

```python
from functualize_secrets_bitwarden import PasswordManagerProvider, parse_pm_reference

ref = parse_pm_reference("deploy-token/password?collection=Ops")
print(ref.item_name, ref.field, ref.collection)  # deploy-token password Ops

provider = PasswordManagerProvider()
token = provider.fetch("deploy-token/password?collection=Ops")  # needs `bw` unlocked
```

[`examples/`](examples/) has the plugin's sync journey and refusal guide.

## Features

- **Two products, two schemes.** `bws://` for Secrets Manager machine accounts
  (read-only), `bwpm://` for the Password Manager vault (read and write) —
  bitwarden.com or Vaultwarden.
- **Sync once, run offline.** Values land in the local encrypted vault; no run
  ever spawns `bw` or opens a connection to Bitwarden.
- **Explicit two-way push (`bwpm://`).** Update existing items field-by-field,
  or create new login / secure-note items with canonical UUID write-back.
- **No silent picks.** A name matching two items, a key matching two secrets,
  a duplicate project name, or an unknown field/query option is refused by name.
- **Nothing persisted, nothing echoed.** No session, token or value reaches a
  command line, a log, an error message or the report.
- **Every refusal has a fix.** The report names the exception class; the
  [table below](#when-sync-refuses) says what to do about it.

## Two products, not one

The APIs do not overlap. The `bws` endpoints are exactly the ones
Vaultwarden does not implement; the Password Manager API is exactly what
Vaultwarden does. So:

- a self-hosted **Vaultwarden** cannot serve `bws://` at all, however its URL
  is configured — the endpoints are not there;
- `bwpm://` works against Vaultwarden **and** bitwarden.com, because server
  selection belongs to the `bw` CLI's own configuration (`bw config server`).
  This provider invents no `BW_*` variables of its own.

`BWS_API_URL` and `BWS_IDENTITY_URL` point the SDK at a self-hosted
*Bitwarden* server — a different thing from Vaultwarden.

## `bwpm://` — grammar revision 2 (breaking)

```text
bwpm://<item name or ID>/<field>[?collection=<name or ID>][&organization=<name or ID>]
bwpm://<item name or ID>/<field>?vault=personal
```

**Breaking change — percent-decoding:** path and query values are now
percent-decoded (for example `Team%2FDev` decodes to `Team/Dev`). A literal `%`
must be written **`%25`**.

```toml
[[vault_secret]]
group = "deploy"
field = "token"
source = "bwpm://deploy-token/password?collection=Ops&organization=Acme"

[[vault_secret]]
job = "data-sync"
field = "seed"
source = "bwpm://3f2b9c81-5d4e-4a77-8b21-9c0d2e4f6a88/totp"

[[vault_secret]]
group = "deploy"
field = "api_key"
source = "bwpm://my-note/field:API_KEY?vault=personal"
```

| Field | Reads / Writes |
|---|---|
| `password`, `username`, `totp`, `uri` | Built-in login fields (creates a **login** item on push). |
| `notes` | Whole secure-note body (creates a **secure note** on push; individual lines cannot be addressed). |
| `field:<name>` | One custom field by exact name (creates a **secure note** with hidden custom field on push). |

`totp` stores the **seed**, never a generated code. `uri` uses the first URI.

### Query rules and AND filtering

- **Item UUIDs refuse query options** because the ID is already exact.
- **Logical AND filtering:** `bw list items` combines collection and
  organization filters with OR; this plugin filters the returned items itself
  using logical **AND** over `collectionIds` and `organizationId`.
- **`?vault=personal`:** Keeps only items with no `organizationId`. Each
  teammate syncs from and pushes to their *own* personal vault.
- Any unknown query key is refused.

### Write operations (`vault push`)

- **`current`:** Runs `bw sync --raw` and `bw get item` to compare against the
  live remote value (masked organization values refuse comparison rather than
  risking an accidental overwrite).
- **`store`:** Fetches the item, modifies only the addressed field, pipes the
  JSON through `bw encode`, and runs `bw edit item <id>`.
- **`create`:** Requires `?collection=<name or ID>` or `?vault=personal`; an
  address with neither is refused (`invalid_destination`). Reuses an exact
  same-name match in scope on retry without creating a duplicate, and returns
  the canonical ID reference `bwpm://<item-uuid>/<field>` so core writes it to
  `config.<env>.toml`.
- Invalid write or create addresses (for example missing `?collection=` or
  `?vault=personal` on create, or a query on a UUID) raise
  `InvalidWriteReferenceError`.

## `bwpm://` — command-scoped `BW_SESSION`

The provider consumes the state you have already put the `bw` CLI in and
invents nothing:

- **It never logs in.** `bw login` (credentials, 2FA) is yours.
- **It never unlocks.** A locked vault refuses with `BwSessionLockedError`.
- **Never export `BW_SESSION` in your shell.** Pass it only to the single
  `sync` or `push` command:
  ```bash
  BW_SESSION="$(bw unlock --raw)" func builtin vault sync
  BW_SESSION="$(bw unlock --raw)" func builtin vault push --group deploy --field token
  ```
- **It never persists a session.** The key travels strictly through the child
  environment — never as a `--session` argv flag, never in logs, errors, JSON,
  or the vault. Jobs run offline with no `BW_SESSION` set.

## `bws://` — grammar revision 2 (breaking, read-only)

```text
bws://<secret id or name>[?project=<name or ID>][&organization=<ID>]
```

| Form | Resolves | Needs an organization |
|---|---|---|
| `bws://<uuid>` | one call | no |
| `bws://<KEY_NAME>` | lists, then fetches | yes |

- **`?project=` accepts a project name or UUID** (replacing the UUID-only
  rule). A project name matching multiple projects fails with
  `AmbiguousKeyError`.
- **Percent-decoding:** secret names and query values decode `%` sequences;
  write a literal `%` as **`%25`**.
- **Read-only:** writing to `bws://` is intentionally out of scope because
  machine-account auth cannot attribute writes to an individual person.
  `SecretsManagerProvider` does not implement `WritableProvider`, so
  `func builtin vault push` reports `not writable`.

| Variable | Purpose |
|---|---|
| `BWS_ACCESS_TOKEN` | Machine-account access token. Same name the `bws` CLI reads. |
| `BWS_ORGANIZATION_ID` | Organization to search for key-name lookups. |
| `BWS_API_URL` | Self-hosted Bitwarden API. **This plugin's own name**. |
| `BWS_IDENTITY_URL` | Self-hosted Bitwarden identity endpoint. Likewise. |

## When sync refuses

`func builtin vault sync` keeps going past a value it cannot fetch, then
exits non-zero. Each failure is reported as `<provider>: <ExceptionClass>
during fetch` — the class, never the provider's message, which could carry a
credential:

```console
bwpm: BwSessionLockedError during fetch
```

Write failures from `vault push` carry structural `vault_write_outcome` markers
(`refused`, `conflict`, `missing`, `invalid_destination`) alongside the
exception class name; exception text is never echoed.

| Report names | Provider | Fix |
|---|---|---|
| `InvalidReferenceError` | either | The `source` is malformed. Check it with the refusal guide (`python refusal_guide.py "<source>"`): it names the part that is wrong and the closest valid spelling. |
| `BwBinaryMissingError` | bwpm | No `bw` on PATH. Install the Bitwarden CLI (`npm i -g @bitwarden/cli`) where sync runs. |
| `BwNotLoggedInError` | bwpm | `bw` is not signed in to the server it is configured for. Run `bw login` (check `bw config server` first). |
| `BwSessionLockedError` | bwpm | The vault is locked. Pass `BW_SESSION` to the single command: `BW_SESSION="$(bw unlock --raw)" func builtin vault sync` (or `push`). The plugin never unlocks for you. |
| `BwCommandError` | bwpm | `bw` failed or timed out. Run `bw sync`, then `bw status`, by hand to see what it says. |
| `ItemNotFoundError` | bwpm | No item with that uuid or exact name. Check with `bw list items --search "<name>"`; names are matched exactly. |
| `AmbiguousItemError` | bwpm | More than one item has that name. Address the one you mean by its uuid: `bwpm://<uuid>/<field>`. |
| `FieldNotFoundError` | bwpm | The item stores no value in that field. Built-in fields: notes, password, totp, uri, username; a custom field is `field:<exact name>`. |
| `AmbiguousFieldError` | bwpm | The item has two custom fields with that name. Rename one in Bitwarden. |
| `BitwardenAuthError` | bws | Bitwarden did not accept the token in `$BWS_ACCESS_TOKEN`: rejected, malformed, or the identity server unreachable. Check the token (issue a new one if needed) and, for a self-hosted server, `BWS_IDENTITY_URL`. |
| `MissingOrganizationError` | bws | A key name needs an organization to search. Export `$BWS_ORGANIZATION_ID`, or add `?organization=<uuid>` to the reference. |
| `AmbiguousKeyError` | bws | More than one secret has that key. Address it by uuid, or narrow it with `?project=<uuid>`. |
| `SecretNotFoundError` | bws | No secret with that key in the organization (and project). Check the key's spelling and that the machine account can see the project. |
| `BitwardenRequestError` | bws | Bitwarden refused or could not answer the request: usually a secret id or organization the machine account cannot read. Check its project access and, for a self-hosted server, `BWS_API_URL`. |
| `not ready` | bws | `bws` has no credentials: export `$BWS_ACCESS_TOKEN` with a machine-account access token before syncing. |

[`examples/refusal_guide/`](examples/refusal_guide/) turns a report line into
its row, and checks a reference before you sync.

## Security boundary

- **What leaves Bitwarden** is only the values your `[[vault_secret]]`
  declarations name, during explicit `sync` or `push`. They are stored
  encrypted with the local vault key.
- **What never does:** the `bw` session key, the Secrets Manager access token,
  and the SDK's auth state.
- **What a revocation does:** nothing to a vault already synced. A value
  revoked or rotated in Bitwarden stays readable locally until the next
  `sync` replaces it (compare `synced_at` in `func builtin vault list`),
  `func builtin vault remove` drops it, or `func builtin vault clear` drops
  them all.

## Limitations

- `bws` depends on `bitwarden-sdk`, a Rust extension published as binary
  wheels with no source fallback: Windows, Linux (glibc) and macOS, on x86-64
  and ARM64. A **musl (Alpine)** or unusual-arch host cannot install the plugin.
- `bwpm` adds no Python dependency; it needs whatever platform your `bw` CLI
  runs on, and a locked vault refuses until a human unlocks it.
- Vaultwarden cannot serve `bws://`; the Secrets Manager endpoints are not
  there.
- `bws://` is read-only (`func builtin vault push` reports `not writable`).
- Boot cost: core loads the plugin on every `func` start (~8 ms) and never
  imports the SDK until a `bws://` value is fetched.

## API Reference

- `SecretsManagerProvider` — the read-only `bws` provider (`fetch`).
- `PasswordManagerProvider` — the read/write `bwpm` provider (`fetch`,
  `current`, `store`, `create`, `create_destination`, `current_destination`,
  `commit_destination`).
- `parse_reference()` / `BwsReference` — parse and hold a `bws://` reference.
- `parse_pm_reference()` / `PmReference` — parse and hold a `bwpm://` reference.
- `ACCESS_TOKEN_VAR`, `ORGANIZATION_VAR` — `BWS_ACCESS_TOKEN`, `BWS_ORGANIZATION_ID`.
- `HONOURED_KEYS` — the `bws://` overrides (`organization`, `project`).
- `PM_FIELDS`, `CUSTOM_FIELD_PREFIX` — the `bwpm://` fields and `field:`.
- `InvalidReferenceError` — malformed reference errors.
- `BitwardenAuthError`, `BitwardenRequestError`, `MissingOrganizationError`,
  `AmbiguousKeyError`, `SecretNotFoundError` — `bws` refusals.
- `BwBinaryMissingError`, `BwNotLoggedInError`, `BwSessionLockedError`,
  `BwCommandError`, `ItemNotFoundError`, `AmbiguousItemError`,
  `FieldNotFoundError`, `AmbiguousFieldError` — `bwpm` refusals.

## Development

Run the plugin's tests and examples:

```bash
uv run pytest plugins/credentials/functualize-secrets-bitwarden/tests/ -v
uv run pytest plugins/credentials/functualize-secrets-bitwarden/examples/ -v
```

`bwpm` is tested against a fake `bw` and, when
`FUNCTUALIZE_BWPM_VAULTWARDEN_URL` and `FUNCTUALIZE_BWPM_VAULTWARDEN_CA` name a
Vaultwarden served over TLS, against the real `bw` CLI and that server; set
`FUNCTUALIZE_REQUIRE_EMULATOR=1` to fail rather than skip without one. `bws` is
tested against a fake SDK only — Secrets Manager has no self-hostable server.
