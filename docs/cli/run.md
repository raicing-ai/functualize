# Run Commands

Read the **run log**: every execution this project has performed, through any
door, with how it ended and what it set off.

```bash
func builtin run list
func builtin run show <run-id>
```

## Runs are not workflow scopes

Both have ids and both can be listed, so it is worth being precise about which
question each answers:

| | a **scope** (`func builtin workflow`) | a **run** (`func builtin run`) |
|---|---|---|
| is | a workflow's *position* | one *execution* |
| records | which steps completed, which gate waits, where the walk stopped | what was asked for, through which door, by which process, how it ended |
| exists to be | **resumed** | **read afterwards** |
| answers | "what is waiting on me?" | "why did last night's build fail?" |

A workflow that blocked and resumed three times is **one scope and four runs**.
Every run records the scope it executed in, so:

```bash
func builtin run list --scope wf-7a91c2e4      # the four runs of that one scope
```

A plain job that is not a workflow still produces a run. That is the point —
the run log covers everything, including jobs that never touch a graph.

## `func builtin run list`

```
func builtin run list [--job NAME] [--surface DOOR] [--state STATE]
                      [--scope SCOPE_ID] [--tag KEY:VALUE ...] [--limit N]
                      [--format table|json]
```

Newest first — the opposite of `workflow list`, and deliberately: a scope list
answers "what is waiting on me", where order is incidental; a run list answers
"what just happened", where it is the whole question.

```bash
func builtin run list                          # the 20 most recent
func builtin run list --job nightly-build      # only that job
func builtin run list --state failure          # only what went wrong
func builtin run list --surface http --limit 5 # only runs that arrived over HTTP
```

`--limit` is applied **after** filtering, so a narrow filter is never starved by
a flood of unrelated recent runs.

### Filtering by door

`--surface` is what makes "the same job behaves differently from the CLI and
from HTTP" an answerable question rather than a hunch. The origin is carried by
the request rather than reconstructed afterwards, so it is recorded exactly:

`app.cli` · `app.execute` · `app.parallel` · `engine.dependency` ·
`engine.step` · `event.job-submit` · `func.builtin` · `func.group` · `func.job` ·
`func.single-file` · `http` · `invoke` · `invoke.parallel` · `lambda` ·
`mcp.async` · `mcp.run-job` · `mcp.tool` · `tui.inline` · `tui.shell`

### Filtering by state

`--state` filters on the **derived** state, not the stored status, because the
question people actually have — *which runs never finished?* — is not expressible
in the stored one.

`blocked` · `cancelled` · `failure` · `refused` · `running` · `skipped` ·
`success` · `timeout` · `unknown` · **`abandoned`**

`abandoned` is the derived one: a run with no recorded end whose runner is not
this process.

> **`abandoned` currently over-reports.** A long-running job on *another*
> machine has no end recorded and is not this process, so it reads as abandoned
> even though it is alive and well. The over-report is deliberate: a misleading
> row is something you re-check, while a dead run reported as `running` is
> hidden for ever. A lease with renewal replaces the inference with a fact; until
> then, treat `abandoned` as "nothing has heard from this", not as "this is
> dead".

### Filtering by tag

A **run tag** describes one run and is given when it starts — which harness
launched it, which session, which bug it reproduces. It is a name with an
optional value: `repro=bug-412`, or only `nightly`. `--where` finds runs with a
query over these tags, the tags of the job, those that the job added while it ran,
and what Functualize knows about the run:

```bash
func builtin run list --where 'team=data and func.status=failure and not nightly'
```

With `--where`, each row ends with **all** of the run's tags: the job's as they
were written, then those of the start, then those that the job
added while it ran, as `name=value`. The query language is in
[Tags](../guides/tags.md#write-a-query).

`--tag` is the older and simpler filter. It takes one `key:value` pair of the
start and stays as it was:

```bash
func builtin run list --tag repro:bug-412 --tag attempt:3
```

```
run-01M6316CWX94YJYNZZ5E0MG3WQ  nightly-build  success  func.job  16ms  attempt:3 repro:bug-412
```

- **Every `--tag` must match.** Two `--tag` options mean *and*: a run carrying
  only one of them is not listed.
- **Matching is exact and case-sensitive.** `--tag repro:Bug-412` does not match
  `repro:bug-412`; no match prints `No matching runs.` and exits `0`. A
  `--tag` that is not `key:value` is a usage error, exit `2`.
- **`--limit` still comes last**, after `--tag` and `--where`, like every other
  filter. A run must pass every filter that you give.
- In the table, a run's tags come **last**, sorted by key and separated by
  spaces. An untagged run's line is exactly what it was before tags existed.
  `run show` prints the start tags that have a value on a `run_tags:` line. Below
  it, `tags:` lists every tag with where it came from, `job`, `start` or
  `live`, and `provided:` lists the `func.*` tags.

A run gets its tags from these places, merged per key, a later source winning:

1. `[run] tags = ["host:laptop"]` in your global config
   (`~/.config/functualize/config.toml`);
2. `[run] tags` in each selected project settings file, farthest first and
   nearest last — `[tool.functualize.run] tags` in a `pyproject.toml`. These
   are the files the settings walk already selects: one per directory, from
   the working directory upward, stopping at the nearest `root = true`;
3. `FUNCTUALIZE_RUN_TAGS="harness=claude,nightly"` in the environment —
   split at commas, surrounding spaces trimmed, blank items skipped;
4. `--run-tag` before the job name, repeatable, and split at commas too:
   `func --run-tag harness=claude,nightly nightly-build`. `builtin` commands
   start no run and refuse it: `Error: No such option '--run-tag'.`

In the environment and on the command line, double quotes keep a comma or a
space inside a value: `--run-tag 'note="see ticket, then ask"'`. In a settings
file each string of the list is one tag, so it needs no quotes:
`tags = ["note=see ticket, then ask"]`. `team:data` and `team=data` are the same
tag. A name that starts with `func.` is refused.

So a project can tag every run started inside it, a nested project overrides
its parent key by key, and the environment and the command line still win. A
key given twice in one source is refused, naming that source — for a settings
file, its path and the two item positions; the same key in two sources is an
override. A run holds at most 32 start tags after the merge, and a value at most
256 characters.

`func` merges the tags before it discovers anything, so a malformed or
repeated tag stops the command with exit `2` before any job module is imported.
That is true of every `func` command, `builtin` ones included: a bad
`[run] tags` in the project stops `func builtin run list` and
`func builtin serve http` too.

**Runs started outside the command line get the same defaults.** A run that
enters through an application — the HTTP and Lambda adapters, the MCP run
tools, the TUI and the inline TUI, an event-submitted job, workflow control —
carries the tags of the global config, the selected project files and
`FUNCTUALIZE_RUN_TAGS`. None of those wires takes a tag input; only Python code
that builds a `RunRequest` can pass `run_tags`, and those override the defaults
key by key. An application reads its defaults **once**: a normally booted app
right after it loads `.env`, before any plugin or job is imported, so a bad tag
stops the boot; an app built with explicit static wiring, which reads no file
while it is constructed, on its first run, which then fails before it opens.
Editing a settings file or the environment afterwards changes the tags of the
next application, not of one already running.

A run started from inside a job — a workflow step, a dependency, an
`rc.invoke` child — carries its parent's start tags, and an `rc.invoke` child also
those that the parent passed on with
[`rc.tag(..., children=True)`](../guides/tags.md#tag-a-run-from-its-job). A job can
add tags to its own run, but it cannot read any: they are not arguments and not
part of the cache key.

> **Tags are stored in plain text — never put a secret in one.** They are
> written to the run log and shown by `run list`, `run show`, `--format json`
> and the MCP tools.

The tags of the job, from `@job(tags=[...])` or `JOB_TAGS`, describe the job. A
run saves a copy of them, which `--where` searches and `--tag` never matches.
`func builtin info jobs --where` searches the jobs themselves.

## `func builtin run show`

```
func builtin run show <run-id> [--events] [--tree] [--format table|json]
```

```bash
func builtin run show run-01M28FVYHE11SFJAA9BXNZ4HRQ
func builtin run show run-01M28... --tree      # and everything it set off
func builtin run show run-01M28... --events    # and its event log
```

`--tree` nests the runs this run started — a workflow step, a dependency, an
`rc.invoke` child — instead of listing their ids. This is the relationship the
old history ring dropped and the run log keeps.

`--events` appends the run's events in **sequence order**. Ordered by `seq`
rather than by timestamp, so a replay is correct even across processes on
machines whose clocks disagree.

Exits `1` with a message on stderr when there is no such run.

## JSON

`--format json` returns the projection verbatim — the same rows the MCP tools
`list_runs`, `get_run` and `get_run_events` return. That is not a coincidence
and not a promise made in prose: both surfaces render one projection, and a
test asserts the CLI's JSON equals it.

```bash
func builtin run list --format json | jq '.runs[] | select(.duration_ms > 1000)'
```

Every row carries `run_tags`, the start tags that have a value, as an object —
`{}` for a run with none, including runs recorded before tags existed. `tags` is
the list of all tags, each with `name`, `value` and `from` (`job`,
`start` or `live`). A job tag also has `text`, as it was written, and a live tag has
`at`, the time when the job added it. `group` is the group of the
job, or `null`:

```bash
func builtin run list --format json | jq '.runs[] | select(.run_tags.harness == "claude")'
```

## MCP

Verb for verb, for an agent rather than a terminal:

| CLI | MCP tool |
|---|---|
| `run list` | `list_runs` |
| `run show` | `get_run` (`tree=true` for the nested form) |
| `run show --events` | `get_run_events` |

Each run the tools return carries `run_tags`, `tags` and `group`, because they
return the same projection. `list_runs` takes the same query as `--where`, in
`where`. No tool gives a run tags.
