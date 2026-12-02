# Tasks

- [x] 1.1 Specify the switch, configuration contract, boot boundary, and acceptance gates in this feature record.
- [x] 2.1 Move switch resolution and ambient registration to APP_READY; add the plugin-local model. Scope: `plugins/adapters/functualize-flow-viz/src/functualize_flow_viz/`. Gate: real boot test with installed entry point shows disabled and enabled behavior.
- [x] 2.2 Replace fake switch tests with standard-boot tests using a child-invoking workflow and isolated project/environment. Scope: `plugins/adapters/functualize-flow-viz/tests/test_flow_viz_plugin.py`. Gate: `uv run pytest plugins/adapters/functualize-flow-viz/tests/test_flow_viz_plugin.py`.
- [x] 2.3 Correct user-facing switch documentation. Scope: plugin module docstring and `plugins/adapters/functualize-flow-viz/README.md`. Gate: inspect both against the observed file and env behavior.
- [x] 3.1 Run plugin suite and static gates; commit; sabotage the three config regressions and the ready-hook wire, capture red output, and restore. Scope: verification only. Gate: each sabotage made a relevant test red and the tree was clean after restoration.
- [ ] 3.2 Migrate durable contract and evidence to `.spec/STATUS.md`, then clear this feature tree in a deletion-only commit after feature validation. Scope: `.spec/STATUS.md`, `.spec/features/flow-viz-enabled-switch/`. Gate: final commit deletes only feature files.

## Task Dependency Graph

```json
{"waves":[{"id":1,"tasks":["1.1"]},{"id":2,"tasks":["2.1","2.2","2.3"]},{"id":3,"tasks":["3.1","3.2"]}]}
```
