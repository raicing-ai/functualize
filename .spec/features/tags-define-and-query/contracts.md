# Contracts: tags-define-and-query

External interfaces only. Behavior is in `spec.md`. Every addition is optional,
so existing calls keep working.

## Job files

```python
JOB_TAGS: list[str] | tuple[str, ...]     # module level, next to JOB_GROUP
```

## Command line

```text
func --run-tag TAG[,TAG...] ... JOB               TAG is NAME, NAME=VALUE or NAME:VALUE
func builtin info jobs [--where QUERY] [--json]
func builtin run list [--where QUERY] [existing options]
```

| Case | stdout | stderr | Exit |
|---|---|---|---|
| Match | rows | | 0 |
| No match, text | `No matching jobs.` / `No matching runs.` | | 0 |
| No match, JSON | `[]` / `{"runs": []}` | | 0 |
| Wrong query, or `NAME` with `--where` | | the message | 2 |
| An installed job could not be read | the other rows | one line that names the job and the reason | 0 |

A row with `--where` is today's row, then two spaces, then its tags separated by
one space. In `run list` these are all tags of the run, so they take the place of
the start tags that the row shows without `--where`. In JSON, `info jobs --where` rows gain `"tags": ["team=data", "slow"]`.
Without `--where`, those rows do not change.

## Python

```python
# functualize.app
class FunctualizeApp:
    def get_jobs(self, *, where: str | None = None) -> list[JobDescriptor]: ...

# functualize.app.utils
def list_runs(store, *, ..., where: str | None = None) -> list[dict[str, Any]]: ...

# functualize.types
class TagQueryError(ValueError):
    query: str
    position: int          # 0-based, where the mark goes
    reason: str            # one line, without the query

def quote_tag(text: str) -> str:
    """`text` as a double-quoted value or label for a query."""

@dataclass(frozen=True)
class RunRequest:
    run_tags: Mapping[str, str | None]    # was Mapping[str, str]; None is a name alone
```

- The plugin host's `get_jobs` gains the same `where`.
- `JobDescriptor.declaration.tags` from `get_jobs()` holds the job's, class's,
  file's and plugins' tags, as written. For installed plain-function jobs this
  is so only with a `where` that uses more than `func.job`, or from `get_job(name)`.
- `RunTagError` stays the error for start tags. `parse_tag` in
  `functualize.app.config` keeps today's reading, which is the reading of `--tag`.

```python
runs = list_runs(store, where=f"team={quote_tag(name)} and func.status=failure")
```

## Run rows

`run list --format json`, `run show --format json`, and the MCP tools `list_runs`
and `get_run` gain two fields:

```json
{
  "group": "infra.db",
  "run_tags": {"env": "prod"},
  "tags": [
    {"name": "team", "value": "data", "from": "job", "text": "team:data"},
    {"name": null, "value": null, "from": "job", "text": "Data Team"},
    {"name": "env", "value": "prod", "from": "start"},
    {"name": "nightly", "value": null, "from": "start"}
  ]
}
```

- `run_tags` holds the start tags that have a value, as today.
- `from` is `job` or `start`. Readers must accept other values later.
- `text` is there for job tags only: the tag as its author wrote it. A label has
  no name and no value.
- `group` is `null` for a job without a group.
- For a run saved by an older version, `tags` holds its start tags, and `group` is
  the part of the job name before the last dot.

## MCP

| Tool | New argument | Wrong query |
|---|---|---|
| `discover_jobs` | `where: str \| None = None` | `{"error": {"code": "invalid_where", "message": "..."}}` |
| `list_runs` | `where: str \| None = None` | `{"error": "invalid_where", "message": "..."}` |

The two shapes are the ones these tools use today. The message holds the query
and the mark. If installed jobs could not be read, the `discover_jobs` answer
also has `"unreadable": ["name", ...]`. No tool accepts run tags as input.

## Query grammar

```text
query    = or
or       = and { "or" and }
and      = not { "and" not }
not      = "not" not | "(" or ")" | term
term     = [ origin "/" ] name [ test ]
         | [ origin "/" ] quoted                    # a label, or a name that is a word
origin   = "job" | "start"
test     = ( "=" | ":" | "!=" ) value
         | [ "not" ] "in" "(" value { "," value } ")"
name     = [a-z0-9][a-z0-9._-]*  |  quoted name
value    = quoted | text without space ( ) , " that does not start with "="
quoted   = '"' { any character, \" or \\ } '"'
```
