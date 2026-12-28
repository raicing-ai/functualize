# Tags

A tag describes a job or a run, so that you can find it again. It is a name with
an optional value: `team=data`, or only `nightly`. Jobs and runs use the same
tags and the same query.

```bash
func builtin info jobs --where 'team=data and not slow'
func --run-tag env=prod load
func builtin run list --where 'team=data and env=prod'
```

The last command finds a run by a tag from the job's code and a tag from the
start of the run.

!!! warning "Tags are plain text"
    They are saved with every run and shown by `run list`, `run show`, JSON and
    MCP. Never put a secret or personal data in a tag, and watch what the code of
    a job writes into one. A tag is also never a permission.

`examples/standalone/tags_lab` is a small project with every query below.

## Tag a job

```python title="jobs/warehouse.py"
from functualize.job import job

JOB_TAGS = ["team=data"]  # (1)!


def load() -> None: ...  # team=data


@job(tags=["slow", "area=billing"])
def export() -> None: ...  # slow, area=billing, team=data


@job(tags=["team=finance"])
def invoices() -> None: ...  # team=finance
```

1. For every job that this file defines, with or without `@job`, and for the
   methods of its [job classes](job-classes.md). It must be a list or tuple of
   strings.

`JOB_TAGS` is a default: a job that has a tag with the same name keeps its own.
A job imported from another file keeps the tags of that file. A tag that a
plugin's job transform adds counts like any other, in listings, in queries and
in the runs of the job.

A name uses lowercase letters, digits, `.`, `_` and `-`, and starts with a letter
or a digit. The first `=` or `:` separates it from the value, so `team:data` and
`team=data` are the same tag. A job tag that does not fit, such as `Data Team`,
is a **label**: it has no value and is found by its exact text.

## Tag a run

```bash
func --run-tag env=prod,nightly load
func --run-tag 'note="see ticket, then ask"' load
```

Text that you type is split at commas. Double quotes around a value keep a comma
or a space in it, and inside them `\"` is a quote and `\\` a backslash. In a list
of strings, such as `[run] tags` in a settings file, each string is one tag and
needs no quotes.

Settings files and `FUNCTUALIZE_RUN_TAGS` can give every run the same tags. The
sources, their order and their limits are in
[Run commands](../cli/run.md#filtering-by-tag).

When a run starts, it saves a copy of its job's tags. Changing the code later
does not change old runs. A run that a job starts has the start tags of its
parent and the tags of its own job. A job cannot read tags, and they do not
change its result or what the cache reuses.

## Tag a run from its job

The most useful facts about a run are often known only while it works. The job
adds them itself:

```python
from functualize.job import RunContext


def check(rc: RunContext) -> None:
    if looks_wrong():
        rc.tag("quality=suspect", "source=backup")
```

```bash
func builtin run list --where 'live/quality=suspect'
```

The tags are saved before `rc.tag` returns. So the run is found while it still
works, and also if its process dies. Each argument is one tag, and commas, spaces
and quotes in it are ordinary text.

- **A value never changes.** The same tag again does nothing. Another value for a
  name that this run added raises `RunTagError` from `functualize.types`, and the
  job fails if it does not catch it.
- **The job's tags and start tags stay.** A run that was started with `env=prod`
  can add `env=test` and then has both. `start/env` and `live/env` tell them apart.
- **A retry keeps the tags** of the attempt that failed. It can add the same tag
  again, but not another value for it.
- **At most 32 tags** can be added to a run, with values of up to 256 characters.
- **Add several tags in one call.** Each call writes to the run log, which can take
  a tenth of a second when the log is full.
- If a tag cannot be saved, the job goes on and logs one warning. The next tag and
  the end of the run try again.
- **Hooks can add tags too**, with `rc.tag`, or `context.tag` in a
  [`PRE_EXECUTE` hook](hooks.md#what-a-pre_execute-hook-receives).
- A job that is skipped does not run, so it adds nothing. In a workflow, a step
  marks its own run and the body marks the run of the workflow.

### Pass a tag to the jobs that a job starts

```python
rc.tag("harness=codex", children=True)
rc.invoke("summarize")  # starts with harness=codex
```

`children=True` also gives the tag to every job that this run starts **later**
with `rc.invoke`, `rc.invoke_parallel` or the `Invoke` capability. There it is a
start tag, replaces one with the same name, and goes on to their children. The
job's dependencies and the other steps of a workflow do not get it, and neither
does another `func` process.

### Test a job that adds tags

```python
from functualize.testing import TestRunContext


def test_a_wrong_amount_marks_the_run() -> None:
    rc = TestRunContext.create()
    check(rc)
    assert TestRunContext.tags(rc) == ["quality=suspect", "source=backup"]
```

## Write a query

| Query | Finds |
|---|---|
| `team=data` | this name with this value |
| `team!=data` | everything else, also without a `team`. The same as `not team=data` |
| `team and team!=data` | another team |
| `nightly` | the name, with any value or none |
| `env in (prod, staging)` | one of these values |
| `env not in (prod, staging)` | none of these values, also without an `env` |
| `team=data and env=prod` | both |
| `team=data or team=web` | at least one |
| `not slow` | no such tag |
| `(team=data or team=web) and slow` | parentheses group |
| `note="two words"` | a value with a space, a comma, a parenthesis or a quote |
| `"Data Team"` | a label, by its exact text |
| `start/env=prod` | a tag given at the start. `job/` looks only at the job's tags, and `live/` at those that the job added while it ran |

`not` binds first, then `and`, then `or`. Values compare exactly, so `Prod` is
not `prod`. `and`, `or`, `not` and `in` are lowercase, and a tag with one of these
names needs quotes: `"in"=4`.

Put the whole query in single quotes, because the shell gives `!`, `(` and `"`
another meaning.

Functualize provides some tags. Nobody can write them, and other names that
start with `func.` are refused.

| Tag | Jobs | Runs |
|---|---|---|
| `func.job=infra.db.backup` | yes | yes |
| `func.group=infra`, subgroups such as `infra.db` included | yes | yes |
| `func.surface=http`, [how the run started](../cli/run.md) | | yes |
| `func.status=failure`, the state that `run list` shows | | yes |

A mistake is marked, and the exit code is `2`:

```console
$ func builtin run list --where 'team=data env=prod'
Error: --where: expected 'and', 'or' or the end
  team=data env=prod
            ^
```

## Where a query works

| | Jobs | Runs |
|---|---|---|
| Command line | `func builtin info jobs --where '...'` | `func builtin run list --where '...'` |
| Python | `app.get_jobs(where="...")` | `list_runs(store, where="...")` from `functualize.app.utils` |
| [MCP](mcp.md) | `discover_jobs(where="...")` | `list_runs(where="...")` |

All of them give the same answer. With `--where`, each row on the command line
also shows its tags. Without it, `info jobs` prints what it always printed.

In Python, a mistake raises `TagQueryError` from `functualize.types`, with
`reason`, `query` and `position`. `quote_tag` puts a text that you did not write
yourself safely into a query:

```python
from functualize.types import quote_tag

jobs = app.get_jobs(where=f"team={quote_tag(team)}")
```

### Jobs from installed packages

A function from an installed package is listed without importing its module, so
its tags and its group are not known yet. A query imports it to answer, unless
the query uses only `func.job`. If that fails, the other jobs are still found and
a message names the one that could not be read.

### Runs from older versions

Versions up to 0.5.1 did not save job tags. `team=data` does not find their
runs, and `not team=data` does. Their start tags and `func.*` tags are found.
