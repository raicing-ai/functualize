# The vault fills only fields marked secret

Status: approved by the maintainer, 2026-12-24, without exceptions.

A stored secret must end up in something that masks it. When a config value is
looked up, the vault is consulted only if the field being filled is declared
secret. Otherwise it is passed over, the next source answers, and one warning per
address says so.

## Acceptance

1. A plain field gets no stored value: at the address, below it, added later, or in a
   job that was hidden or did not load when the value was stored.
2. The same for class jobs, runtime jobs, group options, plugin config,
   `builtin env`, `builtin info` and the terminal UI, as winner and as alternative.
3. `rc.config.get` never returns a vault value; `get_model` fills secret fields only.
4. `Secret[str] | None` is secret: stored, filled and masked.
5. A passed-over field never asks for the vault key. A secret field with no usable key
   still refuses.
6. `vault inspect` never calls an entry unused: code can name any address.
7. The `Vault` capability, `sudo_password` and sync behave as before.
