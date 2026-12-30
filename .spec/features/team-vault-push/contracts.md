# Contracts: team-vault-push

External interfaces, payload shapes, and address grammars introduced or changed
by this feature. Line anchors verified at `33849f454d823e2bbc2e663307b2fd5d57016669`
(0.6.0rc1).

## C1 — `WritableProvider`

Defined in `src/functualize/_config/protocols.py` beside `RemoteProvider` (`:60`).
It is an optional `@runtime_checkable Protocol`: existing read-only providers
continue to work unchanged.

```python
@runtime_checkable
class WritableProvider(Protocol):
    def current(self, reference: str) -> str | None:
        """Return the current remote value, or None when absent."""
        ...

    def store(self, reference: str, value: str) -> None:
        """Update only the addressed field of an existing remote item."""
        ...

    def create(self, reference: str, value: str) -> str:
        """Create the item named by reference and return its canonical ID-based reference."""
        ...
```

- `create` takes no `container` parameter: destination placement lives inside
  `reference` in the provider's own grammar.
- Core inspects providers structurally and treats providers that do not satisfy
  `WritableProvider` as read-only (`not writable`).

## C2 — Provider write outcome marker

A provider exception class may define a class or instance attribute
`vault_write_outcome` set to one of:

- `"refused"` — the backend denied the write;
- `"conflict"` — the backend reported a write conflict;
- `"missing"` — the addressed destination does not exist;
- `"invalid_destination"` — the address cannot be used for this operation
  (for example, missing placement option on create, or malformed query).

Any other exception maps to `"failed"`. Core echoes the provider identifier,
outcome, and exception class name only — never provider exception message text
(matching `src/functualize/app/utils.py:2400-2406`). A structural attribute
marker is used instead of shared base exception classes because credential
plugins do not import from core.

## C3 — `SecretsVault.adopt_provider`

Signature on `SecretsVault` in `src/functualize/_config/vault.py`:

```python
def adopt_provider(
    self,
    key: str,
    *,
    provider: str,
    source: str,
    synced_at: str,
) -> None: ...
```

- Runs in a single SQLite transaction, called **only after** the backend
  confirms a write or confirms the same value is already stored.
- Transitions the entry origin from `DIRECT` to `PROVIDER` with the encrypted
  value unchanged, recording `provider`, `source` (annotation), and `synced_at`.
- Writes an `audit_log` row with `action = "push"` (`src/functualize/_config/vault.py:193,631-643`).
- Mirrors `SecretsVault.supersede` (`src/functualize/_config/vault.py:742`).
- `SecretsVault.put` continues to raise `VaultOriginConflictError` on any origin
  change in either direction (`src/functualize/_config/vault.py:321-330`).
- Recorded as an amendment to ADR-023 in
  `contributor/adr/052-push-adopts-the-entry.md`.

## C4 — CLI (`func builtin vault push`)

```text
func builtin vault push --group G [--job J] (--field F | --all) [--replace] [--yes] [--json] [--to <address>]
```

- Shares the `@_scoped` targeting decorator with `vault put`
  (`src/functualize/_cli/vault_cmd.py:832`).
- Registered under `vault` in `src/functualize/_cli/builtins/__init__.py:244-261`.
- No `--in` flag and no other provider-specific flag exists in core.
- Diagnostic outcome strings:
  - `pushed`
  - `unchanged`
  - `replaced`
  - `differs`
  - `refused`
  - `conflict`
  - `missing`
  - `invalid destination`
  - `declared for another environment`
  - `not writable`
  - `no declaration`
  - `chain: name one address with --to`
  - `confirmation_required`
- `--json` emits one record per entry containing identity, destination,
  outcome, and environment metadata — never secret values.

## C5 — Job capability `Vault.push` and `vault_publish_destinations`

On the `Vault` protocol in `src/functualize/_types/protocols.py:506` (beside
`read` at `:527`):

```python
def push(
    self,
    group: str,
    field: str,
    value: Secret[str],  # or str per protocol typing convention
    *,
    replace: bool = False,
) -> ...: ...
```

- Destination comes solely from the matching `[[vault_secret]]` block in the
  active environment; without one, `push` refuses. A job never creates a remote
  item.
- The write implementation is injected at boot through the composition root so
  `_app/` never imports `app/` and the job never holds a provider client.
- Public lookup function in `src/functualize/app/vault.py`:

  ```python
  def vault_publish_destinations(app: Any, address: str) -> ...: ...
  ```

  Returns the active environment's `[[vault_secret]]` blocks matching that group
  or subject address. Hosts with a pre-run plan (such as `rise up`) render these
  as "may publish to". Core adds no separate CLI listing command.

## C6 — `bwpm://` address grammar, revision 2 (breaking)

```text
bwpm://<item name or ID>/<field>[?collection=<name or ID>][&organization=<name or ID>]
bwpm://<item name or ID>/<field>?vault=personal
```

- `<field>` is one of `password`, `username`, `totp`, `notes`, `uri`, or
  `field:<custom name>`. Any other query key is refused.
- **Item ID:** passing any query option with an item UUID is refused because the
  ID is already exact.
- **Read by name:** query options narrow the lookup. Because `bw list items`
  combines its collection and organization filters with logical OR, **the plugin
  applies both filters itself as logical AND** over the returned items
  (`collectionIds`, `organizationId`). `vault=personal` retains only items with
  no `organizationId`.
- **Create:** requires either `collection=<name or ID>` or `vault=personal`.
  Without one, push refuses with outcome `invalid_destination` and creates
  nothing.
  - Item type: `password`, `username`, `totp`, or `uri` creates a login item;
    `notes` or `field:` creates a secure note, with custom fields marked hidden.
  - The declaration written to `config.<env>.toml` uses the canonical ID form:
    `bwpm://<item ID>/<field>`.
- **Secure notes:** `bwpm://my-note/notes` addresses the whole note body, and
  `bwpm://my-note/field:API_KEY` addresses one custom field. Individual lines
  inside a note cannot be addressed.
- **Percent-decoding:** path and query values are percent-decoded (for example
  `Team%2FDev`). Breaking change: a literal `%` must be written `%25`. This
  replaces the previous "No percent-decoding" rule
  (`plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_pm_reference.py:40-46`).
- **Write operations:**
  - `current` runs `bw get item`.
  - `store` fetches the item, modifies only the addressed field, pipes through
    `bw encode`, and runs `bw edit item <id>`.
  - `create` runs `bw create item` with `organizationId` and `collectionIds`
    populated from the resolved collection (or omitted for `vault=personal`).
  - `BW_SESSION` travels strictly through the subprocess environment, never in
    `argv`.

## C7 — `bws://` address grammar, revision 2 (breaking, read-only)

```text
bws://<secret id or name>[?project=<name or ID>][&organization=<ID>]
```

- `?project=` accepts a project name as well as a project UUID. A name matching
  multiple projects is an error. This replaces the UUID-only rule
  (`plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/_reference.py:33-34`).
- The secret name is percent-decoded with the same `%25` rule for literal `%`.
- **Read-only:** writing to `bws://` is out of scope. Because `bws` authenticates
  as a machine account, Bitwarden cannot attribute writes to an individual
  person. `SecretsManagerProvider`
  (`plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/__init__.py:142-171`)
  does not implement `WritableProvider`, so push reports `not writable`.
