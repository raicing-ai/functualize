# Tasks

- [ ] T1 Predicate and messages in `_primitives/async_functions.py`.
- [ ] T2 Engine refuses async jobs, bodies and steps (AC-1 to AC-4, AC-6).
- [ ] T3 Registries refuse async hooks, subscribers and middleware (AC-5).
- [ ] T4 MCP tools execute on a worker thread (AC-7).
- [ ] T5 Guides and changelog fragment.

## Task Dependency Graph

```json
{"waves": [{"id": 0, "tasks": ["T1"]}, {"id": 1, "tasks": ["T2", "T3", "T4"]}, {"id": 2, "tasks": ["T5"]}]}
```
