# Feature: tags-during-a-run

A running job can add tags to its own run, and can pass a tag on to the jobs it
starts. The run is then found by what the job learned while it worked.

**Status:** confirmed by the maintainer, 2026-12-28, with all five choices as
recommended. The plan is in `plan.md`, and building
it was approved the same day. Built.

This is the second of two features. The first, `tags-define-and-query`, is merged
(#185): one kind of tag for jobs and runs, saved with its origin, and `--where`.

## Problem

The most useful facts about a run are known only while the job works: the data
looked wrong, a fallback was used, another tool took over. A job can log them,
but nobody can search for them.

```python
@job(tags=["team=data"])
def check(rc: RunContext) -> None:
    if looks_wrong():
        rc.tag("quality=suspect")     # new
    finish_the_slow_part()
```

```console
$ func builtin run list --where "quality=suspect"
run-01MA...EJ6V  check  running  func.job  -  team=data quality=suspect
```

## Premises, checked at `c4242a40`

| # | Fact | How it was checked |
|---|---|---|
| P1 | A run's tags are saved once, when it opens. Closing it changes only its status, its end and extra fields | `_engine/executor.py:_open_run_record`, `_close_run_record`; `_primitives/run_store.py:close_run` |
| P2 | Every command reads tags from the run log. This is also true on a SQLite project, where the `run_tags` table is a second copy that no command reads | `app/_run_view.py`; trial: a live tag written only to the log is listed on a SQLite project |
| P3 | A tag saved at once survives the end of the process | trial with a prototype: `os._exit` right after the write; found on a file project and on a SQLite project |
| P4 | Saving once costs 0.6 ms with a small log, and about 95 ms with a full one: 500 runs with 10 tags and 20 events each, 3.4 MB in a file | trial, 20 writes each. With a full log on SQLite: 43 ms (measured with the finished code) |
| P5 | With `Retry`, both attempts get the same context object | trial |
| P6 | Dependencies, and the steps of a `@workflow`, run before the body of their job | `_engine/executor.py:_execute_lifecycle`; `workflow_orchestrator.py:prelude` |
| P7 | A job that is skipped does not run its body | same function: the pre-flight decision returns first |
| P8 | A child's start tags are copied from the request of its parent, on three ways: `rc.invoke`, `rc.invoke_parallel`, and the engine's own steps and dependencies | `nested_request` and its callers |
| P9 | A write that waits longer than 10 seconds for the run log's lock goes ahead without it, and logs a warning | `_primitives/fresh_format.py:file_lock` |
| P10 | The checks for a start tag are in `_config/run_tags.py`. The engine may not import that layer | `pyproject.toml`, contract "Peer layers are independent" |

**Prior art.** [ADR-040](../../../contributor/adr/040-run-tags-are-an-observation-fixed-when-the-run-opens.md)
says that tags are fixed when the run opens. This feature changes that for new
names only (see *Changes to ADR-040*).
[ADR-021](../../../contributor/adr/021-capability-duality.md) asks that one ability
has one implementation, so `rc.tag` is the only way in.

## User stories

- As an operator, I find the runs where the data looked wrong, also while such a
  run is still going.
- As a job author, I mark a run with one line and without a store of my own.
- As the author of a job that starts others, I give a whole branch of work a tag
  that I learned at runtime.
- As a coding agent, I find those runs through MCP with the same query.

## Behavior

### B1. Adding a tag

`rc.tag("quality=suspect")` adds a tag to the run of the job that calls it. Its
origin is `live`.

- A tag is a name, or a name and a value, as at the start: `degraded`,
  `quality=suspect`. `=` and `:` both separate.
- Each argument is one tag. Commas, spaces and quotes in it are ordinary text, as
  in every list of strings.
- One call can add several tags: `rc.tag("quality=suspect", "source=backup")`.
  They are saved together, or none of them if one is refused.
- It returns nothing. A job still cannot read tags.
- It works from any thread of the job. Two threads never lose each other's tag.

### B2. What is refused

`rc.tag` raises `RunTagError`, and the run keeps the tags it had, for:

- a name that does not fit `[a-z0-9][a-z0-9._-]*`, or starts with `func.`;
- `quality=`, with nothing after the separator;
- a value longer than 256 characters;
- a second value for a name that **this run added itself**;
- a 33rd tag on one run (B7);
- a call after the run has ended, for example from a thread that is still going;
- two values for one name in the same call;
- a call without a tag, or with something that is not a string.

```python
rc.tag("quality=suspect")
rc.tag("quality=suspect")   # nothing happens
rc.tag("quality=good")
# RunTagError: this run already added quality=suspect; a tag's value cannot change
```

If the job does not catch the error, the job fails like with any other error. A
wrong tag is a mistake in the job's code, so it is not hidden.

**Tags of other origins never cause an error.** If the job has `quality=good` in
its code, or the run was started with it, `rc.tag("quality=suspect")` is accepted
and the run has both. So the error can never tell a job what it was started with.

### B3. When it is saved

- The tag is in the run log before `rc.tag` returns. It is found while the job
  still runs, and also if the process dies right after.
- Saving is best effort, like every part of a run's record. If it fails, the job
  goes on, and the log gets one warning for that run. The next `rc.tag`, and the
  end of the run, save the missing tags again.
- With a full run log one call can take about a tenth of a second (P4). A job that
  adds several tags should do it in one call. The guide says so.

### B4. Passing a tag to children

`rc.tag("harness=codex", children=True)` also gives the tag to every job that this
run starts **later** with `rc.invoke`, `rc.invoke_parallel` or the `Invoke`
capability.

- Jobs that were already started do not change.
- In the child it is a `start` tag, because it was given before the child began.
  So `run list --tag harness:codex` finds the children, and their own children get
  it too.
- It replaces a start tag of the same name in those children, as a later source
  does. The run that called `rc.tag` keeps both.
- Adding the same tag again with `children=True` starts passing it on. Without
  `children=True` it does not stop.
- It does not go to:
  - the job's dependencies, and the steps of a workflow for its body: they ran
    before the body (P6);
  - the next steps of a workflow, when a step calls it. A step passes tags only to
    jobs that it starts itself;
  - another `func` process that the job starts.

### B5. Retries, skipped jobs and workflows

- **Retry.** A tag from a failed attempt stays. The next attempt can add the same
  tag again, but not another value for it. A job that wants to mark each attempt
  uses a name for each, or a name alone.
- **Skipped.** A job that is skipped because its result is still fresh does not
  run, so it adds no live tags. Its run has the job's and start tags only.
- **Workflows.** Each step is a run of its own, so `rc.tag` in a step marks the
  step. In the workflow's body it marks the workflow's run. A step that is not run
  again after a resume adds nothing to the new run.
- **Hooks and middleware** get the context of the run, so `rc.tag` works there and
  marks the same run. The rules are the same.

### B6. Finding and showing

- `live/quality=suspect` in a query looks only at live tags. Without an origin a
  query looks at all of them, as today.
- `live/` is an error in a job query: jobs have no live tags.
- `run show`, `run list --where`, their JSON and the MCP run tools show live tags
  after start tags, in the order in which they were added.
- `run list` without `--where` prints what it prints today, so no live tags.
  `run list --tag` and the field `run_tags` keep their meaning: start tags with a
  value.

```console
$ func builtin run show run-01MA...XH3S
...
tags:
  job    team=data
  start  env=prod
  live   quality=suspect
```

### B7. Limits

- 32 live tags on a run, and 256 characters for a value: the numbers of start
  tags. They are written by code that can loop, so a limit is needed.
- Tags that a parent passed on do not count towards a child's 32, and never cause
  an error in the child. Otherwise a tag given by somebody else could fail a job.

### B8. What does not change

- A tag does not change what a job returns, its exit code, or what the cache
  reuses.
- Start tags and the copy of the job's tags stay fixed.
- After the run has ended nobody can add a tag. There is no command, no MCP tool
  and no HTTP field to add one.
- Tags are plain text and are saved with the run. The guide warns that job code can
  now write them, so a secret or personal data must never go into one.

### B9. Stores and versions

- File and SQLite projects give the same answers.
- The SQLite schema does not change. Its `run_tags` table still holds only start
  tags. Older versions can open the database.
- 0.5.1 still lists and shows these runs. It ignores live tags.

### B10. Testing a job that adds tags

`TestRunContext.tags(rc)` returns the tags that the job under test added, in order.
Without it a test could not see them, because a job cannot read tags.

## Changes to ADR-040

| ADR-040 today | After this feature |
|---|---|
| A run's tags are fixed when it opens | Start tags and job tags are. The running job can add new names until the run ends. No value ever changes |
| A child carries an exact copy, and cannot add an entry | It has the parent's start tags, and those that the parent chose to pass on |
| Tags never reach the `RunContext` | `rc.tag` writes. Nothing reads |

## Acceptance criteria

| # | Check | Must hold |
|---|---|---|
| AC-1 | `rc.tag`, then the process is killed | the tag is found, on a file project and on a SQLite project |
| AC-2 | A second process searches while the job still runs | the run is found by its live tag |
| AC-3 | Each case in B2 | `RunTagError`, and the saved tags are as before the call |
| AC-4 | `rc.tag("env=x")` in a run started with `env=prod` | no error, the run has both, and no message contains `prod` |
| AC-5 | 8 threads of one job add 4 different tags each, on both stores | all 32 are saved |
| AC-6 | A parent tags with `children=True` between two children, with `invoke`, `invoke_parallel` and the `Invoke` capability | only the later child has the tag, as `start`; its own child has it too |
| AC-7 | The parent was started with `harness=claude` and passes on `harness=codex` | the child has only `codex`; the parent has `start/harness=claude` and `live/harness=codex` |
| AC-8 | `Retry` with a tag in the first attempt | the tag is on the run. The same tag again is no error |
| AC-9 | The run log cannot be written while `rc.tag` is called, and can at the end | the job succeeds, there is one warning, and the tag is saved at the end |
| AC-10 | One set of `live/` queries on the command line, in Python and through MCP | the same runs everywhere. In a job query, exit 2 with the mark under the right place |
| AC-11 | The same job with and without `rc.tag` | the same result, exit code and cache behavior. A run served from the cache has no live tag |
| AC-12 | `run list` without `--where`, and `run list --tag` | the same text and the same runs as before, for a run with live tags |
| AC-13 | A log with live tags, opened with 0.5.1 | `run list` and `run show` work |
| AC-14 | A child of a run that already has 32 start tags gets 32 more from its parent | the child runs, and has 64 start tags |

## Not in this feature

- Plugins that watch or stop runs because of a tag.
- Changing or removing a tag.
- Tagging another run, or a run that has ended.
- Reading tags in a job.
- Tags on a workflow as a whole, on gates or on events.
- Passing tags to another process.

## Choices made in this spec

The approved design left these open. The maintainer confirmed all five on
2026-12-28.

| # | Choice | Not chosen |
|---|---|---|
| C-1 | No SQLite schema change. The design expected a new revision, but no command reads that table (P2), and a new revision would stop older versions from opening the database | A new revision that also stores live tags in the table |
| C-2 | At most 32 live tags on a run | No limit, or another number |
| C-3 | Several tags in one call, saved together | One tag for each call. With a full log, five tags would then take half a second |
| C-4 | A tag that a retry wants to change is an error, as everywhere else | The last attempt wins. Then a value could change during a run |
| C-5 | If a tag cannot be saved, one warning, and another try at the end of the run | Silence, as for other parts of the record. But here the author asked for something to be saved |
