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

Evidence: 2026-12-23, 130 tests over the touched files and the example pass;
mypy, ruff and lint-imports clean.

## Task Dependency Graph

```json
{"waves": [{"id": 0, "tasks": ["T1", "T2"]}, {"id": 1, "tasks": ["T3"]}, {"id": 2, "tasks": ["T4"]}]}
```
