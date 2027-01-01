# Configuration Ownership and Vault Architecture

Permanent subsystem design reference consolidating Functualize's configuration
resolution, single-owner naming rules, scoped vault storage, and team-vault
push/sync boundaries.

## Design State Legend

- **As-built (`0.6.0`)** — Verified in the shipped codebase at `0.6.0`.
- **Approved target** — Owner-decided architecture not yet implemented in
  `0.6.0`.
- **Proposed evolution** — Open research not approved for implementation.

## Scope and Ownership

Functualize owns:

- Typed configuration schemas, discovery-time owner admission, precedence, and
  per-run resolution.
- Scoped local vault storage, `[[vault_secret]]` declarations, explicit
  `vault sync` / `vault push` orchestration, and redaction.

External vault providers own authentication, authorization, secret storage,
and remote conflict reporting. Functualize surfaces denials and never silently
substitutes a more privileged identity.

## Design State Matrix

| Capability | State | Reference |
|---|---|---|
| TOML-only config formats and declared-once settings | As-built | `ADR-007`, `ADR-041`, `ADR-042` |
| Local vault access and origin rules | As-built | `ADR-023` |
| Public group vault read (`Vault.read(group, field)`) | As-built | `ADR-044` |
| Vault-share real identities checked before burn | As-built | `ADR-045` |
| Remote source activation refusing silent fallback | As-built | `ADR-016` |
| `[[vault_secret]]` declaration parser, `vault sync`, run-time read | As-built | `src/functualize/_config/vault_declarations.py`, `vault_source.py` |
| Three owner kinds (`group:<path>`, `job:<name>`, `plugin:<section>`) and single admission point | Approved target | Decided, not yet built |
| `__` environment naming across all owners + adjacent `_`/`-` refusal | Approved target | Decided, not yet built |
| `config.toml` as shared base + `.functualize-user.toml` user-wide file | Approved target | Decided, not yet built |
| Refusing pydantic aliases on config fields and `@job(config_section=...)` | Approved target | Decided, not yet built |
| One in-memory source read per root run (children resolve from copy) | Approved target | Decided, not yet built |
| Coordinated plugin and Rise rollout for single-owner naming | Approved target | Decided, not yet built |
| `vault push` / `Vault.push` with matching declaration and conflict refusal | Approved target | Decided, not yet built |
| Plugin secrets (`plugin = "<section>"`, `vault put --plugin`) | Approved target | Decided, not yet built |
| `vault sync --prune` for undeclared synced entries | Approved target | Decided, not yet built |
| Durable config-snapshot provenance across resumed workflows | Proposed evolution | Not approved |

## Single-Owner Configuration Model (Approved Target)

Every configurable value is a field of exactly one typed model, and every model
has exactly one owner:

| Owner kind | Example declaration | TOML key | Env variable (approved target) | Vault identity |
|---|---|---|---|---|
| `group:<path>` | Group option `region` on `deploy` | `[deploy] region` | `DEPLOY__REGION` | `group, deploy, region` |
| `group:<path>` | Field `host` on `@job(group="pg") class Pg` | `[pg] host` | `PG__HOST` | `group, pg, host` |
| `job:<name>` | Field `image` on job `deploy.app.web` | `[deploy.app.web] image` | `DEPLOY__APP__WEB__IMAGE` | `job, deploy.app.web, image` |
| `plugin:<section>` | Field `api_key` on plugin `jev` | `[jev] api_key` | `JEV__API_KEY` | `plugin, jev, api_key` |

Core rules:

1. **Unique derivations:** Environment variable, TOML key, and vault identity
   are unique project-wide; flags are unique along the selected job's effective
   path.
2. **Class fields belong to the class group:** Method-scoped vault blocks for
   class fields are refused before contacting any provider and point to the
   class group. A class method's own config model is refused at discovery for
   now.
3. **Unambiguous environment spelling:** Join path levels and field names with
   `__`; normalize `-` to `_`; refuse `__` inside a name, dots in leaves, and
   any two adjacent `_` or `-` characters within one component on the final
   environment spelling.
4. **Refuse clashes immediately:** Group/job path collisions on the same field,
   field names colliding with child tables, plugin/job name collisions, and
   class-field/group-option collisions are refused on every entry path.
5. **Project and user config files:** `config.toml` serves as shared base
   (refusing `config.toml` beside `config.base.toml`); the user-wide file moves
   to `~/.config/functualize/.functualize-user.toml` (`root` refused there),
   with a one-release warning window for the previous path and old env names.
6. **One read per root run:** Environment, config files, and vault are read
   once when the root run starts. The snapshot stays in memory only (never in
   caches, manifests, or run records). Resumed workflows in a new process read
   their sources again.

## Scoped Vault and Team-Vault Rules

- **Config in Git, secrets in the vault:** Commit schemas, non-secret defaults,
  overlays, and `[[vault_secret]]` declarations. Never commit secret values.
- **Explicit sync and push:**
  - `vault sync` fetches allowed entries from the provider; `vault sync --prune`
    (approved target) removes only undeclared *synced* entries in the active
    environment and shared scope — never typed or redeemed entries.
  - `vault push` (CLI) and `Vault.push` (in-job) are explicit writes. Setting a
    value never publishes it. In-job `Vault.push` requires a matching
    `[[vault_secret]]` declaration.
  - One secret per push by default; a different remote destination value stops
    the push unless `--replace` is given.
  - Fallback-chain pushes require `--to` to pick the destination; overlay blocks
    push only in their active environment.
  - Promoting a direct entry to a provider entry updates destination, provider,
    and sync time atomically after backend confirmation (`ADR-023` amendment
    target).
- **Local-first enterprise boundary:** Core Functualize must never implicitly
  transmit secrets to hosted services. Optional team/enterprise vault backends
  implement the vault port as explicitly configured plugins.
- **Redaction:** History redaction defaults to `auto` (redact when the selected
  store is not local). Logs, events, manifests, operator payloads, and run
  records must never disclose secret values.

## Failure and Refusal Semantics

- Leaf-only `job` blocks or `vault put --job` for grouped jobs refuse before
  contacting providers and list matching groups.
- Unsupported URL schemes (for example `https://`) report missing providers and
  return exit code `3` without aborting other blocks.
- Missing providers under `remote_first()` refuse rather than falling back
  silently (`ADR-016`).
- Revoked members cannot refresh remote access; already-synced local values
  remain readable locally until rotated at their issuer.

## Traceability

- ADRs: [`ADR-007`](../adr/007-toml-only-config-formats.md),
  [`ADR-008`](../adr/008-secret-discoverability.md),
  [`ADR-012`](../adr/012-resolved-sources.md),
  [`ADR-016`](../adr/016-remote-source-activation.md),
  [`ADR-023`](../adr/023-local-vault-access.md),
  [`ADR-041`](../adr/041-a-setting-is-declared-once.md),
  [`ADR-042`](../adr/042-an-unknown-settings-key-is-reported-never-fatal.md),
  [`ADR-044`](../adr/044-group-vault-read.md),
  [`ADR-045`](../adr/045-a-vault-share-carries-real-identities-checked-before-the-burn.md).
- User guides: `docs/guides/configuration.md`, `docs/guides/job-config.md`.
- Overview map: [`overview.md`](overview.md).
