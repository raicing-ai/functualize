# Contracts: tags-during-a-run

External interfaces only. Behavior is in `spec.md`. Every addition is optional.

## Jobs

```python
class RunContext:
    def tag(self, *tags: str, children: bool = False) -> None:
        """Add tags to this run.

        Raises:
            RunTagError: A tag is not valid, gives another value to a name that
                this run added, is one too many, or the run has ended.
        """
```

`RunTagError` is also exported from `functualize.types`. It stays the same class
as `functualize.app.config.RunTagError`, and a `ValueError`.

## Tests

```python
class TestRunContext:
    @staticmethod
    def tags(rc: RunContext) -> list[str]:
        """The tags that the job added, as `name` or `name=value`, in order."""
```

## Run rows

An entry in `tags`, in `run list --format json`, `run show --format json` and the
MCP tools `list_runs` and `get_run`:

```json
{"name": "quality", "value": "suspect", "from": "live", "at": "2026-12-28T14:02:11+00:00"}
```

- `from` can now be `live`. Live entries come last, in the order they were added.
- `at` is there for live tags only: when the tag was added, in UTC.
- A tag that a parent passed on has `"from": "start"` in the child, without `at`.
- `run_tags` holds start tags that have a value, those from a parent included.

## Query

```text
origin   = "job" | "start" | "live"
```

| Query | Message |
|---|---|
| unknown origin | `unknown origin 'x'; use 'job/', 'start/' or 'live/'` |
| `live/` in a job query | `jobs have no live tags; only runs do` |

## Messages of `RunTagError`

| Case | Message |
|---|---|
| Another value | `this run already added quality=suspect; a tag's value cannot change` |
| Two values in one call | `rc.tag gives 'quality' two values: suspect and good` |
| Too many | `a running job may add at most 32 tags` |
| Run ended | `this run has ended; a tag cannot be added any more` |
| No tag | `rc.tag needs at least one tag` |
| Not a valid tag | the message that `--run-tag` gives today, with `rc.tag` as the place |

A `RunContext` that was built by hand, without an engine, raises the `RuntimeError`
that `rc.invoke` raises there: `Cannot add tags: RunContext was not created by
JobExecutionEngine`.

## The warning when a tag is not saved

Logged once for each run, on `functualize.job.<name>`:

`could not save the tags of this run yet; trying again with the next tag and at its end`
