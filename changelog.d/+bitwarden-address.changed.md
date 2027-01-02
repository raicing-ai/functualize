**`functualize-secrets-bitwarden` updates both `bwpm://` and `bws://` address grammars (breaking) and adds two-way `bwpm://` writes.** Upgrading the plugin changes the lock, so parked workflows refuse to resume until handled.

- **Percent-decoding (breaking):** both `bwpm://` and `bws://` now percent-decode path and query values. Write a literal `%` as `%25`.
- **`bwpm://` revision 2:** accepts `?collection=<name or ID>`, `?organization=<name or ID>`, and `?vault=personal` on name-based references; refuses any query option on an item UUID; applies collection and organization filters as logical AND over `bw list items`; and supports `current`, `store`, and `create` (login items for login fields, secure notes with hidden custom fields for `notes` and `field:<name>`).
- **`bws://` revision 2 (read-only):** `?project=` now accepts a project name or UUID (refusing duplicate project names). `bws://` remains read-only and reports `not writable` on `vault push`.
- **Command-scoped session:** pass `BW_SESSION="$(bw unlock --raw)"` only to the individual `vault sync` or `vault push` command rather than exporting it; jobs run offline without it.
