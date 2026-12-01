# functualize-secrets-bitwarden

> **Status: Published** — Independently installable from PyPI. Opt-in: outside
> `functualize[all]` and the standalone binary.

Bitwarden as a source for functualize's encrypted local vault — two Bitwarden
products, one package:

| Entry point | Scheme | Product | Speaks through |
|---|---|---|---|
| `bws` | `bws://` | **Secrets Manager** (machine accounts) | Bitwarden's own SDK |
| `bwpm` | `bwpm://` | **Password Manager** (the personal vault) | your `bw` CLI, as a subprocess |

Both are consulted only by `func builtin vault sync`, which writes what they
return into the project's encrypted local vault. Running a job reads that
vault and never the network (ADR-016). Use it when your credentials already
live in Bitwarden — a self-hosted Vaultwarden included, through `bwpm://`.

## Installation

```bash
pip install functualize-secrets-bitwarden
```

The plugin requires the functualize minor it is released with. `bwpm://`
additionally needs the Bitwarden CLI, `bw`, where sync runs
(`npm i -g @bitwarden/cli`); `bws://` needs nothing else. Glibc Linux, macOS
and Windows only — see [Limitations](#limitations).

## Quick Start

Declare where a job's secret comes from, in `config.base.toml`:

```toml
[[vault_secret]]
job = "deploy"
field = "token"
source = "bwpm://deploy-token/password"
```

Unlock `bw` yourself, sync once, then run as often as you like:

```bash
export BW_SESSION="$(bw unlock --raw)"
func builtin vault sync
func deploy
```

The same lookups from Python — what sync does for each declaration:

```python
from functualize_secrets_bitwarden import PasswordManagerProvider, parse_pm_reference

ref = parse_pm_reference("deploy-token/password")  # checked before anything runs
print(ref.item_name, ref.field)  # deploy-token password

provider = PasswordManagerProvider()
token = provider.fetch("deploy-token/password")  # needs `bw` unlocked
```

[`examples/`](examples/) has the whole journey as a runnable project, and a
guide to every refusal.

## Features

- **Two products, two schemes.** `bws://` for Secrets Manager machine accounts,
  `bwpm://` for the Password Manager vault — bitwarden.com or Vaultwarden.
- **Sync once, run offline.** Values land in the local encrypted vault; no run
  ever spawns `bw` or opens a connection to Bitwarden.
- **No silent picks.** A name matching two items, a key matching two secrets,
  an unknown field or override: each is refused by name, never resolved to
  whichever came first.
- **Nothing persisted, nothing echoed.** No session, token or value reaches a
  command line, a log, an error message or the sync report.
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

That makes `bwpm` the project's first self-hosted-friendly secret source.

`BWS_API_URL` and `BWS_IDENTITY_URL` point the SDK at a self-hosted
*Bitwarden* server — a different thing from Vaultwarden.

## `bwpm://` — addressing an item

```toml
[[vault_secret]]
group = "deploy"
field = "token"
source = "bwpm://deploy-token/password"

[[vault_secret]]
job = "data-sync"
field = "seed"
source = "bwpm://3f2b9c81-5d4e-4a77-8b21-9c0d2e4f6a88/totp"

[[vault_secret]]
group = "deploy"
field = "api_key"
source = "bwpm://deploy-token/field:api-key"
```

    bwpm://<item>/<field>

`<item>` is an item uuid or an exact item name. `<field>` is never defaulted:

| Field | Reads |
|---|---|
| `password`, `username`, `totp`, `notes`, `uri` | the built-in slots |
| `field:<name>` | a custom field, by exact name |

`totp` returns the stored **seed**, never a generated code — a code baked
into the vault would silently expire. `uri` returns the first URI, which is
`bw`'s own convention. An item name that holds a `/` is addressed by uuid.

An unknown field is an error, not a no-op; so is any `?query` (this grammar
has nothing to override), a name matching more than one item, or a field
storing no value. Every refusal names what it found — the wrong pick would
otherwise be a working run with the wrong credential.

## `bwpm://` — the session, and what sync will not do

The provider consumes the state you have already put the `bw` CLI in and
invents nothing:

- **It never logs in.** `bw login` (credentials, 2FA) is yours.
- **It never unlocks.** A locked vault is a refusal naming itself; the
  recovery is a human running `bw unlock` and exporting `$BW_SESSION` as it
  instructs.
- **It never persists a session.** The key reaches the child only through
  the inherited environment — never a `--session` argument (`ps` makes argv
  world-readable), never a log, never an error message, never the vault.

The operational consequence: ambient state is less durable than a BWS
token. A sync that worked yesterday can meet a locked vault this morning;
it fails specifically, and a human re-unlocks. This is the same shape as
the vault keyring's own lock.

The `bw` CLI is a **runtime dependency of `bwpm` alone** — the provider
detects its absence and refuses accurately (binary missing, not signed in,
and locked are three different errors).

## `bws://` — addressing a secret

| Form | Resolves | Needs an organization |
|---|---|---|
| `bws://<uuid>` | one call | no |
| `bws://<KEY_NAME>` | lists, then fetches | yes |

Bitwarden does not require key names to be unique across projects. A key
matching more than one secret is an **error** naming every candidate and its
id, not a silent pick.

| Override | Meaning |
|---|---|
| `project` | A project **uuid**, narrowing a key-name match. |
| `organization` | A uuid, overriding `$BWS_ORGANIZATION_ID` for this value. |

Both serve the key form only, and an unknown or inapplicable override is an
error rather than a silent no-op.

| Variable | Purpose |
|---|---|
| `BWS_ACCESS_TOKEN` | Machine-account access token. Same name the `bws` CLI reads. |
| `BWS_ORGANIZATION_ID` | Organization to search for key-name lookups. |
| `BWS_API_URL` | Self-hosted Bitwarden API. **This plugin's own name** — the `bws` CLI has no env var for it. |
| `BWS_IDENTITY_URL` | Self-hosted Bitwarden identity endpoint. Likewise. |

One sync authenticates once per identity — the access token and the two
endpoints. Change the token within one process and the next fetch
authenticates as the new machine account; it never answers from the old
one's client. The SDK's optional auth-state file is left off: nothing this
plugin holds outlives the process, and a state file on disk is a credential
at rest.

## When sync refuses

`func builtin vault sync` keeps going past a value it cannot fetch, then
exits non-zero. Each failure is reported as `<provider>: <ExceptionClass>
during fetch` — the class, never the provider's message, which could carry a
credential:

```console
bwpm: BwSessionLockedError during fetch
```

| Report names | Provider | Fix |
|---|---|---|
| `InvalidReferenceError` | either | The `source` is malformed. Check it with the refusal guide (`python refusal_guide.py "<source>"`): it names the part that is wrong and the closest valid spelling. |
| `BwBinaryMissingError` | bwpm | No `bw` on PATH. Install the Bitwarden CLI (`npm i -g @bitwarden/cli`) where sync runs. |
| `BwNotLoggedInError` | bwpm | `bw` is not signed in to the server it is configured for. Run `bw login` (check `bw config server` first). |
| `BwSessionLockedError` | bwpm | The vault is locked. Run `export BW_SESSION="$(bw unlock --raw)"` in the shell that runs sync. The plugin never unlocks for you. |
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

- **What leaves Bitwarden** is exactly the values your `[[vault_secret]]`
  declarations name, once per sync. They are stored encrypted with the vault
  key; the vault is as secret as that key.
- **What never does:** the `bw` session key, the Secrets Manager access token
  and the SDK's auth state. The session reaches `bw` through the inherited
  environment only; the SDK's state file is left off.
- **What a revocation does:** nothing to a vault already synced. A value
  revoked or rotated in Bitwarden stays readable locally until the next sync
  replaces it, `func builtin vault remove` drops it, or `func builtin vault
  clear` drops them all. Sync on a schedule shorter than your rotation.

## Limitations

- `bws` depends on `bitwarden-sdk`, a Rust extension published as binary
  wheels with no source fallback: Windows, Linux (glibc) and macOS, on x86-64
  and ARM64. A **musl (Alpine)** or unusual-arch host cannot install the plugin
  — which is precisely why it is a plugin and not part of core.
- `bwpm` adds no Python dependency; it needs whatever platform your `bw` CLI
  runs on, and it is only as available as your session: a vault that locked
  overnight refuses until a human unlocks it.
- Vaultwarden cannot serve `bws://`; the Secrets Manager endpoints are not
  there.
- Boot cost: core loads the plugin on every `func` start. It adds about 8 ms
  and never imports the SDK, which loads only when a `bws://` value is fetched.
  A test holds it under 50 ms.

## API Reference

Public classes and functions exported by this plugin:

- `SecretsManagerProvider` — the `bws` provider; `fetch(reference)` returns one value.
- `PasswordManagerProvider` — the `bwpm` provider, through `bw`.
- `parse_reference()` / `BwsReference` — parse and hold a `bws://` reference.
- `parse_pm_reference()` / `PmReference` — parse and hold a `bwpm://` reference.
- `ACCESS_TOKEN_VAR`, `ORGANIZATION_VAR` — `BWS_ACCESS_TOKEN`, `BWS_ORGANIZATION_ID`.
- `HONOURED_KEYS` — the `bws://` overrides (`organization`, `project`).
- `PM_FIELDS`, `CUSTOM_FIELD_PREFIX` — the `bwpm://` fields and `field:`.
- `InvalidReferenceError` — a malformed reference, from either parser.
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
