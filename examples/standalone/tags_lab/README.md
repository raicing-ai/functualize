# tags_lab

Describe jobs and runs with tags, then find them with one query language.

A tag is a name with an optional value: `team=data`, or only `nightly`. A job
has tags in its code. A run has the tags of its job, those you add when you
start it, and those that the job adds while it runs. Tags are plain text and are saved with the run, so never put a secret
in one.

```bash
cd examples/standalone/tags_lab
```

## Layout

| File | Why it looks like this |
|---|---|
| `jobs/ingest.py` | `JOB_TAGS` gives every job of the file `team=data` and `area=ingest`. `invoices` declares its own `area`, which replaces the one of the file. It finds a missing amount, tags its own run, and starts `load`. `check` has no `@job` and still has the tags of the file. It always fails, so there is a failure to look for. |
| `jobs/site.py` | A group with two jobs. Only `publish` has tags, so `preview` shows what a query says about a job without a team. |
| `pyproject.toml` | `[tool.functualize] jobs_directories = ["jobs"]`, so `func` works here without an install. |

## Find jobs

Quote every query, so that the shell leaves `!`, `(` and `"` alone.

| # | Run | Expect |
|---|-----|--------|
| 1 | `func builtin info jobs --where 'team=data'` | `check`, `invoices` and `load`, each with its tags |
| 2 | `func builtin info jobs --where 'team=data and not slow'` | `check` and `invoices` |
| 3 | `func builtin info jobs --where 'area=ingest'` | `check` and `load`. `invoices` has `area=billing` |
| 4 | `func builtin info jobs --where 'team!=data'` | `site.preview` and `site.publish`. A job without a team is not in the data team |
| 5 | `func builtin info jobs --where 'func.group=site and team'` | `site.publish`. Functualize provides `func.job` and `func.group` |
| 6 | `func builtin info jobs --where 'note="two words"'` | `site.publish`. Double quotes hold a value with a space |

## Find runs

Start four runs first:

```bash
func --run-tag env=prod,nightly load
func --run-tag env=prod check
func --run-tag 'env=dev,note="see ticket, then ask"' site publish
func site preview
```

A comma separates tags, and double quotes keep one inside a value.

| # | Run | Expect |
|---|-----|--------|
| 7 | `func builtin run list --where 'team=data and env=prod'` | `check` and `load`: one tag from the code, one from the start |
| 8 | `func builtin run list --where 'team=data and func.status=failure'` | `check` |
| 9 | `func builtin run list --where 'env in (dev, staging)'` | `site.publish` |
| 10 | `func builtin run list --where 'not env'` | `site.preview` |
| 11 | `func builtin run list --where 'start/env'` | Three runs. `start/` looks only at tags given at the start, `job/` only at the job's |
| 12 | `func builtin run list --where 'team=data env=prod'` | Exit code `2`, and a mark under the place where `and` is missing |
| 13 | `func --run-tag func.job=x load` | Exit code `2`: names that start with `func.` belong to Functualize |

`func builtin run show RUN_ID` lists every tag of one run and where it came from.

## Find what a job learned while it ran

`invoices` calls `rc.tag("quality=suspect", children=True)` when an amount is
missing, and then starts `load`:

```bash
func invoices
```

| # | Run | Expect |
|---|-----|--------|
| 14 | `func builtin run list --where 'quality=suspect'` | `load` and `invoices` |
| 15 | `func builtin run list --where 'live/quality=suspect'` | `invoices`, which added the tag itself |
| 16 | `func builtin run list --where 'start/quality=suspect'` | `load`, which was started with it |

A second value, such as `rc.tag("quality=good")` in the same run, would raise
`RunTagError`: what a query found once, it finds always.

## Tests

```bash
uv run pytest examples/standalone/tags_lab -v
```

The test runs the commands of all tables, in the same order, with the real
`func` in a copy of this directory.
