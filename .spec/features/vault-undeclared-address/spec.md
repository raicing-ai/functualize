# vault-undeclared-address

Status: draft for maintainer review. Decided by the maintainer on 2026-12-23:
B1's explicit opt-in, the `--undeclared` flag. Not chosen: accepting any address
with a notice, and listing allowed address roots in the project config.

## Problem

`Vault.read(group, field)` lets a job read a secret at an address it only
learns while it runs, such as `cloudflare_dev.d1.main`. Storing one there does
not work. Checked on 2026-12-23 at `07aa700`, whose `app/vault.py` equals
v0.5.0's:

1. `vault put` and `vault sync` refuse a group that no `GroupOptions` or job
   class declares. A resource address is decided at run time, so nothing can
   declare it. Two databases in one environment therefore share one token.
2. A `GroupOptions` class whose group has an underscore is never found. Its
   path is kept as written while every lookup uses the canonical, hyphenated
   form. This hits more than the vault: `func cloudflare-dev d1 --region us
   holder` answers "No such option: --region".
3. Entries are stored under the canonical address, but `Vault.read` looks up
   the address as given, so `cloudflare_dev.d1` misses the entry stored for it.

## Behavior

- **B1.** `vault put --group ADDRESS --field NAME --undeclared` stores a secret
  at an address or field nothing declares. Without the flag it is refused as
  today, before any value is read, and the refusal names the flag.
- **B2.** `[[vault_secret]]` accepts `undeclared = true` with the same meaning
  for `vault sync`. Any other type for the key is a declaration error.
- **B3.** A field declared **without** the secret marker at the address, or in a
  group below it that has a job, is refused as a likely mistake: it would never
  receive the value. The check imports nothing, and a job that does not load does
  not block the store. That a plain field cannot print the value is guaranteed at
  the read, whatever was known when it was stored.
- **B4.** The opt-in is for groups only. With a job it is refused, because a
  job entry is only ever read through that job's declared config field.
- **B5.** An undeclared address must have no empty segment once it is in its
  stored spelling, and the field name must not be blank. Both are refused before
  the value is read.
- **B6.** `GroupOptions` groups are canonical from class creation, as job
  groups are, so flags, config, environment and vault agree on one spelling.
- **B7.** `Vault.read`, `vault inspect` and `vault remove` accept either
  spelling of an address and field. Storage format, environment rule and
  candidate order do not change.

Not included: `vault share` and `redeem` keep refusing undeclared entries, with
the reason shown. A receiver has no way yet to confirm such an address.

## Acceptance

- AC-1 Two addresses in one environment hold two values; a job reads each.
- AC-2 A typo without the flag is refused before the value is read.
- AC-3 The same through `[[vault_secret]]` and `vault sync`.
- AC-4 A non-secret declared field is refused even with the opt-in.
- AC-5 An underscore group's flags and vault entry both work through `func`,
  cold and with a warm cache.
- AC-6 `read`, `inspect` and `remove` find an entry under both spellings.
- AC-7 A plain field at or below the address never prints the value: added later,
  hidden by a job of the same name, or in a job that did not load when it was stored.
