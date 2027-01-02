# Vault Sync, Push, and Rotation Journey

This example walks two teammates (**Dev B** and **Dev A**) through the full
two-way team vault lifecycle against Bitwarden Password Manager (`bwpm://`):

1. **Dev B publishes a new secret** from their local vault into a shared
   Bitwarden collection and commits the generated canonical ID declaration in
   `config.dev.toml`.
2. **Dev A pulls the declaration, syncs, and runs offline** without `BW_SESSION`.
3. **The issuer rotates the secret.** Dev B updates their local copy and runs
   `func builtin vault push --replace`.
4. **Dev A sees the stale copy in `func builtin vault list`** (its `synced_at`
   is older than Dev B's push timestamp), then runs `func builtin vault sync`
   and executes `func deploy run` with the rotated value.

## Commands

Pass `BW_SESSION` scoped to each `vault push` and `vault sync` command — never
`export BW_SESSION` into your shell. Jobs, `vault put`, and `vault list` run
without it.

```bash
# 1. Dev B stores the initial token locally (never on argv) and pushes it
FUNCTUALIZE_ENV=dev func builtin vault put --group deploy --field token --file ./token-v1
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --field token \
  --to 'bwpm://deploy-token/password?collection=Ops'

# Commit config.dev.toml (now holding bwpm://<item-uuid>/password)

# 2. Dev A pulls config.dev.toml, syncs once, and runs offline
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev func builtin vault sync
FUNCTUALIZE_ENV=dev func builtin vault list
FUNCTUALIZE_ENV=dev func deploy run

# 3. After issuer-side rotation, Dev B replaces the local copy and pushes with --replace
FUNCTUALIZE_ENV=dev func builtin vault remove --group deploy --field token
FUNCTUALIZE_ENV=dev func builtin vault put --group deploy --field token --file ./token-v2
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev \
  func builtin vault push --group deploy --field token --replace

# 4. Dev A inspects synced_at (stale until synced), syncs, and runs again
FUNCTUALIZE_ENV=dev func builtin vault list
BW_SESSION="$(bw unlock --raw)" FUNCTUALIZE_ENV=dev func builtin vault sync
FUNCTUALIZE_ENV=dev func deploy run
```

## Running the automated journey

The test drives real `python -m functualize` subprocesses for Dev B and Dev A
with separate `XDG_DATA_HOME` directories, separate vault keys, and one shared
fake `bw` backend, verifying that no secret marker or `BW_SESSION` value leaks
into stdout, stderr, JSON output, `config.dev.toml`, `argv`, or `audit_log`:

```bash
uv run pytest examples/vault_sync_journey/ -v
```
