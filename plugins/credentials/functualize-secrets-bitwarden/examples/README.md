# functualize-secrets-bitwarden Examples

Bitwarden as a source for functualize's encrypted local vault: sync once, run
offline, and know exactly what to do when sync refuses.

| Directory | Demonstrates |
|-----------|--------------|
| [`vault_sync_journey/`](vault_sync_journey/) | A `bwpm://` declaration synced through your `bw` CLI, read by a job, and read again with Bitwarden out of reach |
| [`refusal_guide/`](refusal_guide/) | Every refusal either provider raises, mapped to its fix; checking a `bws://` or `bwpm://` reference before syncing |

See each one work:

```bash
uv run pytest plugins/credentials/functualize-secrets-bitwarden/examples/ -v
```

The tests run each example through `func` in an isolated child against a fake
`bw`, and against a real Vaultwarden as well when
`FUNCTUALIZE_BWPM_VAULTWARDEN_URL` and `FUNCTUALIZE_BWPM_VAULTWARDEN_CA` point
at one (the plugin's CI row starts one). Neither example needs a Bitwarden
account to test; `vault_sync_journey/README.md` shows how to run it against
yours.
