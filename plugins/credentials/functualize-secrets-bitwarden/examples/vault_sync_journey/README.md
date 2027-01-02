# Vault sync journey

A `bwpm://` declaration, synced once, read by a job, and read again with
Bitwarden out of reach. This is the whole point of the plugin in three commands.

```
vault_sync_journey/
├── config.base.toml   # one [[vault_secret]]: job deploy, field token, bwpm://deploy-token/password
├── jobs/deploy.py     # a job taking `token: Secret[str]`; prints a fingerprint, never the value
└── pyproject.toml
```

## Before you start

- `pip install functualize functualize-secrets-bitwarden` (or `uv add …`).
- The Bitwarden CLI, `bw`, signed in to your server (bitwarden.com or a
  self-hosted Vaultwarden; `bw config server <url>` picks it).
- A login item named **`deploy-token`** whose password is the credential.
- A vault key. With the keyring extra installed the OS keyring holds it;
  otherwise export one, 64 hex characters:
  `export FUNCTUALIZE_VAULT_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")`.

Run everything from this directory.

## 1. Sync with a command-scoped `BW_SESSION`

```bash
BW_SESSION="$(bw unlock --raw)" func builtin vault sync
```

The plugin never logs in and never unlocks: it reads the state you put `bw`
in. Scope `BW_SESSION` to the single command rather than exporting it into your
shell; `BW_SESSION` reaches `bw` through the environment only, never a command
line.

The value is fetched once and written, encrypted, to `.functualize/` here.
If `bw` is locked, signed out or missing, sync refuses by name — for example
`bwpm: BwSessionLockedError during fetch` — and exits non-zero. The
[refusal guide](../refusal_guide/) maps every such name to its fix.

## 2. Run

```bash
func deploy
```

```console
deploy: token received, fingerprint 3a7bd3e2360a      # yours differs
```

Compare with `bw get password deploy-token | sha256sum | cut -c1-12`
(on macOS, `shasum -a 256`). They match.

## 3. Run again with Bitwarden out of reach

```bash
bw lock
func deploy
```

Same fingerprint. A run reads the local vault and never the network; only
`func builtin vault sync` talks to Bitwarden.

## What the test proves

`test_vault_sync_journey.py` runs these same files through `func` in a child
process with `HOME` and every `XDG_*` directory isolated, against a fake `bw`
and — when one is configured — a real Vaultwarden. It asserts that the
fingerprint is the item's; that the second run spawns no `bw` and opens no
connection; and that the value appears in no output and no file the runs leave
behind. With the plugin uninstalled the sync cannot resolve `bwpm://`, and the
test fails.
