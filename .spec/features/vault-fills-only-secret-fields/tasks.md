# Tasks

- [x] T1 The chain skips a secrets-only source for a plain field; callers pass the mark.
- [x] T2 `Secret[str] | None` is secret in the model, the cache and `vault put`.
- [x] T3 `vault inspect` reports a withheld value.
- [x] T3b `vault inspect` says an entry matches no declared secret field, never that it is unused.
- [x] T4 Tests, docs, changelog, ADR-023 amendment.

## Task Dependency Graph

```json
{"waves": [{"id": 0, "tasks": ["T1", "T2"]}, {"id": 1, "tasks": ["T3", "T3b"]}, {"id": 2, "tasks": ["T4"]}]}
```
