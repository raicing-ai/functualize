# ADR-016: Activating the Remote Config Layer, via an Encrypted Local Vault

**Status**: accepted
**Date**: 2026-09-05
**Deciders**: Hakim, with the spec-driven workflow. Specification artifacts live in
`.spec/features/remote-source-activation/` and are cleared at merge, as that workflow
requires; recover them from the pull request ref if needed.

**Amended 2026-10-17 — address and environment-qualified vault entries.**
The offline read and explicit sync decisions stand. A group declaration names
a subject address; a job declaration may pair `group` with a leaf `job`.
Entries written for a selected environment use
`(scope, target, field, environment)`; base declarations and existing
three-part keys are shared. Sync reads only base and selected-overlay
declarations, and remains the only path that contacts providers. The 2026-10-04
three-part identity and exactly-one-target wording below records its earlier
revision and is superseded by this amendment.

**Amended 2026-10-04 — scoped vault declarations.** The activation and offline
read decision stands. Provider references now live only in explicit
`[[vault_secret]]` blocks with exactly one `group` or `job` target, a secret
`field`, and a `source`. The vault key is an encoded `(scope, target, field)`
identity. Inline provider references in secret config fields are refused with
replacement guidance. The old flat identity format is not migrated; the
operator clears the local store and reprovisions it. Historical observations
below describe the original implementation, not the current declaration syntax.

## Context

Functualize ships a complete remote configuration layer that resolves nothing.

`RemoteSource` (`_config/sources.py:246`), `ProviderRegistry` with
`register_remote_provider` / `get_remote_provider` / `list_remote_providers`
(`_config/registry.py:69,117,147`), the `functualize.remote_providers`
entry-point group (`:193`), and `manifest.parse_annotation` for
`provider://reference` (`_config/manifest.py:37`) are all built, exported and
unit-tested.

None of it is reachable. `grep -c remote src/functualize/_app/boot.py` returns
**0**, and `parse_annotation` has **zero** production callers.

The user-visible consequence is `remote_first()`. It is a public preset —
exported at `app/__init__.py:29,57`, documented, and pinned by
`tests/test_public_api_surface.py:49`. Its own docstring says it leaves
`config_resolution_chain=None` *"so that the boot path can wire up RemoteSource
and FileSource"*. The boot path never does, so `None` falls through to the
classic chain builder.

**Someone selecting `remote_first()` for AWS Secrets Manager or Vault gets
local files and environment variables, silently.** Not an error, not a warning
— the wrong source, confidently.

This went unnoticed because `test_app_presets_properties.py:124` asserts that
`remote_first()` returns `config_resolution_chain=None`. It tests the stub, and
it tests it faithfully. Shipped, unit-tested, unreachable: the failure class
`AGENTS.md:82` names, and STATUS follow-up #16.

That follow-up states the resolution needs an ADR, because the preset is public
API. This is that ADR.

### What the audit established first

Before deciding, the layer was proven correct rather than assumed broken. Two
~10-line providers were written against real AWS services in a local emulator —
nothing written into `src/` — and resolved:

```
db_password  -> 's3cret-from-secrets-manager'    # Secrets Manager
api_url      -> 'https://api.internal'           # SSM Parameter Store
api_token    -> 'tok-abc123'                     # SSM SecureString, decrypted
fallback     -> 'https://api.internal'           # aws-sm://missing | aws-ssm://... fell through
```

Annotations parse, fallback chains fall back, `SecureString` decrypts, and the
`RemoteProvider` protocol needs no widening. **The gap is boot wiring and
nothing else.**

## Decision

Wire it. And make the read path a local encrypted vault rather than a live
fetch.

### 1. `remote_first()` is activated, not removed

The alternative was deleting the preset and the machinery behind it. Rejected:
the machinery is correct and proven, the pieces are individually sound, and the
demand is real — the whole point of a job runner reaching production is that
its credentials do not live in the repository.

`remote_first()` resolves to `CLI → Vault → Env → Files → Defaults`.

An app selecting `remote_first()` with **no** registered remote provider is an
error at construction, naming the entry-point group. It must not degrade to
`classic()`. That degradation is the defect; a quieter version of it is not a
fix.

### 2. The read path is a local vault, not a live fetch

The obvious wiring resolves annotations against the remote at
config-resolution time. Rejected on two measured facts:

- `FunctualizeApp()` construction is **73.3 ms** (STATUS #9, after the
  entry-points snapshot work). A live AWS round trip is 10–40× that, on every
  invocation.
- `RemoteSource` carries a **30-second timeout**. On a live path that timeout
  sits between the operator and every job run — including runs of jobs that
  use no secret at all.

So remote values are **synced into an encrypted local store**, and jobs resolve
against the store. The network is touched when an operator asks for it, never
because a job ran. A developer offline keeps working with what they last
synced.

The design is Turso's secrets vault: an encrypted local database opened with a
key supplied at connect time, with queryable metadata, an unreadable value, and
an append-only audit log.

### 3. The vault is in core; the providers are plugins

`cryptography` becomes a core dependency. This was weighed against shipping the
vault as a plugin, and core won: `remote_first()` is core public API, and a
public preset whose behaviour depends on whether an optional package happens to
be installed is the same class of surprise this ADR exists to remove.

The cost is real and accepted: the standalone binary across seven build targets
grows. It is measured at the feature's checkpoint rather than estimated.

Provider implementations are **not** in core. They arrive through
`functualize.remote_providers`, the group that already exists and is currently
empty. Two ship with this work — `functualize-secrets-aws` (Secrets Manager and SSM
Parameter Store) and `functualize-secrets-bitwarden` (Bitwarden Secrets Manager). Core
must not import either; `grep -rn "boto3" src/functualize/` stays **0**.

### 4. Storage: stdlib SQLite, per-value AES-256-GCM, one vault per project

`sqlite3` is stdlib, handles concurrent readers in WAL mode — which is the real
access pattern, since `builtin parallel` runs several jobs at once — and
matches the migration shape `functualize-state-sqlite` already established.

Each **value** is encrypted under a fresh per-entry nonce. `key`, `annotation`,
`provider` and `synced_at` stay cleartext **on purpose**, so `vault list`
reports what is stored and how fresh it is without the key being present. None
of them is the secret. This is Turso's split between queryable metadata and an
unreadable value.

One vault per project, at
`$XDG_DATA_HOME/functualize/vaults/<project_id>/vault.db`, reusing
`compute_project_id` (`_primitives/locator.py:527`) — the same identity the
discovery cache already keys on. A single machine-wide vault was rejected: a
repository you cloned to look at would otherwise run with access to every
secret you have ever synced.

### 5. The encryption key comes from a seam, not a source

Where the key comes from is a `VaultKeyProvider` protocol in `plugin/`, with
its own entry-point group. Two implementations ship:

- **Environment** (`FUNCTUALIZE_VAULT_KEY`) — non-interactive, and the only
  thing that works in CI, Lambda and containers. Consistent with
  `RemoteProvider`'s existing mandate that *"Credentials MUST be resolved from
  environment variables only."*
- **Keychain** — the first *interactive* implementation.

> **Note (later): the `RemoteProvider` mandate quoted above no longer exists.**
> The protocol's docstring (`src/functualize/_config/protocols.py`) now leaves
> where a provider's credentials come from to the provider (environment, a
> per-value override such as `?profile=`, or a CLI session), and defines
> `is_ready()` as "can this provider attempt a fetch at all". Both shipped
> credential plugins needed that: the AWS one resolves a different identity per
> value, and Bitwarden's Password Manager provider reads a CLI session. The
> environment key provider described here is unaffected.

> **Amended by [ADR-023](023-local-vault-access.md) §4.** The keychain provider
> was project-scoped here and the environment provider user-scoped, so which
> scope applied depended on whether `$FUNCTUALIZE_VAULT_KEY` happened to be
> exported. Both shipped providers are now user-scoped. `project_id` stays in
> the signature — key scope remains a *provider's* choice, and the seam below is
> unchanged.

The keychain is one implementation of the seam, **not** the seam itself. KMS,
1Password and a future FuncCloud provider are the same protocol with no core
change. Hardcoding "keychain, with an env fallback" would have made the common
case a special case.

**Ordering is part of the contract**: non-interactive providers first, and
interactive ones only when no key was found and a TTY exists. Reversed, an
unattended Lambda run hangs on a keychain prompt.

> **Amended by the vault-keyring-unlock decision (2026-10-02).** The reason
> above stands — an unattended run must not hang on a prompt — and the
> mechanism changes twice over. First, "interactive" conflated two things: a
> provider that needs *a person at this process's terminal*, and one that is
> backed by a keyring which may show its own dialog elsewhere on the desktop.
> Gating the keychain on `isatty()` blocked the common case — a silent read of
> a keyring the developer had already unlocked — for every piped run, agent
> shell tool and stdio MCP job. Second, a run must not create an unlock prompt
> at all: on gnome-keyring 50, a client that ends an active prompt from its own
> side (a deadline followed by exit, Ctrl-C, an agent killing its child)
> crashed the daemon and re-locked every keyring.
>
> Now: `$FUNCTUALIZE_VAULT_KEY` first, and when it holds a key nothing else is
> touched. The keychain is read **regardless of terminal** and **silently**:
> an unlocked keyring answers, a locked one refuses the run at once. The only
> thing that asks a keyring to unlock is `func builtin vault unlock`, run by a
> person, which waits for the prompt's own outcome and never cancels it —
> `vault init` included, which reads and stores silently and refuses a locked
> keyring rather than unlocking it.
> `VaultKeyProvider.get_key` must never prompt; unlocking is the separate
> `VaultKeyUnlocker` capability. The key is resolved **lazily** — only when a
> run opens a stored entry. `[vault] keyring_timeout` bounds only a keyring that
> does not answer at all. The keyring is reached through one adapter per
> platform, and a `keyring` backend not proven silent is not read by a run.
> `interactive()` now means "needs a person at a terminal", and a provider that
> says so is still consulted only on a real TTY, after every provider that
> cannot prompt. functualize keeps no key cache and no timer; the keyring
> decides how long it stays unlocked.

With no key, the vault does not open. There is no plaintext fallback.

### 6. Sync is explicit; staleness is loud

`func builtin vault sync` is the only thing that contacts the network. The
vault records `synced_at`; a vault older than `[vault] max_age` (default `24h`)
makes every run warn, and **still run**.

Auto-syncing when stale was rejected: it puts the network back on the run path
exactly when nobody planned for it, and turns a flight or an expired AWS
session into a failed job. Warning-only was chosen over failing because
offline work is a feature, not an edge case.

Silence was rejected outright. The rotated-password case — sync on Monday,
someone rotates on Tuesday — otherwise surfaces as an authentication error from
*your database*, four layers away from its cause.

### 7. A vault miss falls through, loudly

When a scoped `[[vault_secret]]` declaration has no vault entry, resolution
continues to the next source — and warns, every run, naming the identity,
**which source actually answered**, and the command that fixes it. The warning
does not print the provider reference or the value that won.

Hard-failing was considered and rejected: it makes a first run after adding a
declaration impossible, and it removes the escape hatch that lets someone work
while a provider is down.

The distinction that matters: **falling through is fine, falling through
silently is the original bug**. A warning that only says "not in vault" is not
enough — the operator's question is *what am I running with instead*, so the
answering source is named.

The value is never printed. `is_secret_field` (`_types/redaction.py`) stays the
single answer to "is this a secret" and `MASK = "•••"` stays canonical, per
ADR-008. This feature adds no second opinion; ADR-008's own docstring explains
why two would be a leak.

> **Amended by [ADR-023](023-local-vault-access.md) §1.** What is written above
> is about a **miss** — a declared identity with nothing stored for it — and
> stands unchanged: an absent entry still falls through, and still warns.
>
> ADR-023 separates out a case this section did not: an entry that **is** stored
> but cannot be opened. That now refuses rather than falling through, because
> falling past a stored value to a lower-priority source hands the job a
> different secret than the operator intended — the substitution this ADR exists
> to prevent, arriving through the one door it left open.

### 8. Scoped declarations make secret locations explicit

ADR-008 recorded that a config file *"gives no sign that a job needs a
credential"*, and noted the good property underneath: a config file has no
vocabulary for naming a secret's location, so it cannot leak one.

`[[vault_secret]]` resolves that tension without overloading an ordinary
config field. Its `source` names a credential's **location**, never its
**value**; its scope and field identify the only secret-marked config target
that may receive it. `vault sync` parses every discovered file separately,
validates and deduplicates identities before fetching, and records partial
provider failures without printing fetched values. Group and job values use
the same ladder: runtime override, explicit CLI value, vault, environment,
config file, model default. Ordinary function parameters are invocation
inputs, not vault targets. `parse_annotation` remains the provider source
parser, while ordinary config values are no longer scanned as declarations.

## Consequences

- `remote_first()` stops being a lie. An operator who selects it gets the
  remote source they named, or an error — never a local file wearing its label.
- The network leaves the run path entirely. Boot stays at ~73 ms and the
  30-second timeout is only reachable from `vault sync`.
- Core gains `cryptography` and the standalone binary grows across seven
  targets. Measured, not estimated, at the feature checkpoint.
- Secrets are isolated per project. A shared credential is stored once per
  project that uses it, which is duplication accepted in exchange for blast
  radius.
- A stale vault is now a visible warning rather than a confusing downstream
  auth failure.
- `functualize.remote_providers`, empty since it was created, finally has
  entries — and the seam FuncCloud is designed to plug into is exercised by two
  real implementations before any commercial work depends on it.

### The commercial boundary is not settled here

The FuncCloud proposal states: *"a closed-source plugin (`functualize-cloud`)
plus a hosted control plane. Nothing in this proposal changes the license of the
core repo; the commercial boundary is the existing entry-point plugin seam."*

The maintainer's direction is that **FuncCloud will later be integrated into
core by default**, which places that boundary inside the open-source repository
instead. That is a licensing decision, not a packaging one, and the two
positions are currently in conflict.

Recorded, deliberately unresolved. Nothing in this ADR depends on the answer:
every seam it adds is registrable from outside core, so either outcome stays
reachable. It is called out so the next person to read both documents does not
have to discover the disagreement themselves.

### A dangling reference, now resolved

The FuncCloud proposal declares a hard dependency on
`oss-remote-source-activation.md`. No such file existed in git or in the wiki.
`.spec/features/remote-source-activation/` is that document; its durable half
should be migrated under that name at merge so the dependency resolves rather
than dangling — the same failure the `func watch` deferral hit when
`persistent-process.md` disappeared (STATUS, *Deferred*).

## Alternatives rejected

| Alternative | Why not |
|---|---|
| Delete `remote_first()` and the machinery | The machinery is correct and proven against real services; the demand is real. Deleting would have been the cheap answer to a defect that is one function call wide. |
| Live remote fetch at resolution time | Puts a 30-second timeout and a network round trip on every run, against a 73 ms boot — including runs that use no secret. |
| libsql/Turso encrypted database | Matches the inspiration most closely and encrypts metadata too, but adds a heavier, less common dependency, and makes `vault list` impossible without the key. |
| Single encrypted file, no database | Simplest, but no audit log and no concurrency story — and `builtin parallel` means concurrent readers are normal. |
| Vault as an optional plugin | A core public preset whose behaviour depends on an optional install is the same surprise this ADR removes. |
| Keychain with an env fallback, hardcoded | Makes the common case (CI, Lambda, containers) the fallback path, and forecloses KMS, 1Password and FuncCloud without a core change. |
| One machine-wide vault | A cloned repository would run with access to every secret ever synced. |
| Hard-fail on a vault miss | Makes the first run after adding an annotation impossible and removes the escape hatch during a provider outage. |
| Silent fall-through on a miss | This is the original defect, relocated one layer down. |
