# Tasks

- [x] T1 Canonical group on `GroupOptions`; cache version bump.
      Files: `_types/group_options.py`, `_primitives/cache_format.py`, tests.
- [x] T2 `VaultIdentity.for_group`; used by the reader and the declaration parser.
      Files: `_primitives/vault_identity.py`, `_app/vault_reader.py`,
      `_config/vault_declarations.py`, tests.
- [x] T3 `undeclared` in `resolve_vault_identity`, `vault_put`, `vault_sync`,
      inspect and remove spelling, `--undeclared`.
      Files: `app/vault.py`, `app/utils.py`, `_cli/vault_cmd.py`, tests.
- [x] T4 End-to-end tests, example, docs, ADR, changelog.

- [x] T5 A plain field at or below an undeclared address, in every place a job can
      hide, tested through `func`.
      Files: `tests/integration/test_vault_fills_only_secret_fields.py`.

## Task Dependency Graph

```json
{"waves": [{"id": 0, "tasks": ["T1", "T2"]}, {"id": 1, "tasks": ["T3"]}, {"id": 2, "tasks": ["T4"]}, {"id": 3, "tasks": ["T5"]}]}
```
