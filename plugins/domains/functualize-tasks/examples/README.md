# functualize-tasks Examples

The task-management domain SDK: `Tasks` capability, `TaskStatus`, and the `MockTasks` testing double (a working in-memory provider that also records operations).

| Directory | Demonstrates |
|-----------|--------------|
| [`todo/`](todo/) | A job that declares `tasks: Tasks` and receives it by injection; its test also runs it as a unit with `MockTasks` |

```bash
uv run pytest plugins/domains/functualize-tasks/examples/ -v
```

For a persistent provider, see [`functualize-tasks-local/examples/`](../../functualize-tasks-local/examples/).
