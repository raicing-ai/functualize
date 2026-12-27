# Feature: tags-define-and-query

One kind of tag for jobs and runs, one new way to define tags (a whole job
file), and one query language that finds jobs and runs by them.

**Status:** confirmed by the maintainer, 2026-12-27. The points marked
*(settled in the plan)* were added while planning.

This is the first of two features. The second lets a running job add tags to
its own run. Nothing here depends on it.

## Problem

A job's tags and a run's tags are separate today, so a plain question has no
answer:

```console
$ func --run-tag env:prod load           # load is @job(tags=["team=data"])
$ func builtin run list --tag env:prod --tag team:data
No matching runs.
```

1. A run does not remember its job's tags.
2. `run list --tag` can only say "this exact pair, and that exact pair".
3. Jobs cannot be searched by tag, and neither jobs nor runs by group.
4. A tag that a plugin adds to a job in the project's own job folder is missing
   from every listing.
5. Tagging all jobs of a file means repeating the tag on each job.

## Premises, checked at `cc409821` (release 0.5.1)

| # | Fact | How it was checked |
|---|---|---|
| P1 | The run record has `run_tags` and the job's full name. It has neither the job's tags nor its group | `_engine/executor.py:1165-1184` |
| P2 | `run list` and the MCP `list_runs` tool share one function, which reads the run log document. This is also true on a SQLite project | `app/_run_view.py:list_runs`; `_cli/builtins/_run.py:_run_store` |
| P3 | The SQLite `run_tags` table is a second, best-effort copy that no command reads. ADR-040 says it "has no production writer"; it has one now | `_engine/executor.py:1188-1213`; `rg "\.recent\("` finds only tests and the conformance suite |
| P4 | That table needs a value for every tag and one row per key | `_schema/0005_run_tags.sql` |
| P5 | The run log keeps the newest 500 runs by default | 520 runs written, 500 kept |
| P6 | A module-level `JOB_TAGS` is ignored without a message | trial: a job in such a file shows only its own tags |
| P7 | A plugin's job transform that adds a tag to a job in a job folder: `app.get_job()` has the tag, `app.get_jobs()` does not. For an installed job both have it | trial |
| P8 | An installed plain-function job is listed without importing its module, so the listing has no tags and no group for it: `get_jobs()` gave neither, `get_job()` gave `team=ops` and the group `ops` | trial; the limitation is documented in `_discovery/providers.py:843-852` |
| P9 | One installed job that cannot be imported does not break the listing. Asking for it logs a warning | trial |
| P10 | `--run-tag env=prod` and `FUNCTUALIZE_RUN_TAGS="env:prod,slow"` are refused, exit 2 | trial |
| P11 | `--run-tag 'q:"x"'` is accepted, and the quotes are kept as part of the value | trial |
| P12 | `run list --tag` with no match prints `No matching runs.`, exit 0 | trial |

**Prior art.** [ADR-040](../../../contributor/adr/040-run-tags-are-an-observation-fixed-when-the-run-opens.md)
is the current contract. This feature changes four of its decisions, listed
under *Changes to ADR-040*, and keeps the rest. `docs/guides/job-classes.md`
fixes how class tags merge, and that is kept.

## User stories

- As a developer, I ask for the data team's jobs, and then for their failed
  production runs, with the same words.
- As an operator, I find everything in the `infra` group without asking anybody
  to tag their jobs.
- As a team lead, I find the jobs that have no `team` tag.
- As a job author, I write `team=data` once at the top of a file.
- As a plugin author, the tags I add are found wherever a user searches.
- As a coding agent, I use the same query through MCP and get the same runs.

## Behavior

### B1. What a tag is

A tag is a name, or a name and a value: `slow`, `team=data`. It splits at the
first `=` or `:`, whichever comes first. So `note:a=b` stays `note` with the
value `a=b`, and `deploy:op:up` stays `deploy` with the value `op:up`.

- A name uses `[a-z0-9][a-z0-9._-]*`, as a run tag's key does today.
- A name alone is allowed everywhere, also at the start: `--run-tag nightly`.
- `nightly=` and `nightly:`, with nothing after them, are refused at the start.
- A job tag that does not fit this form, such as `Data Team`, is kept as a
  **label**. It is shown as written and found by its exact text. No job stops
  loading because of it.
- Names that start with `func.` belong to Functualize (B5). A job tag, file tag
  or start tag with such a name is refused, and the message says where it was
  written. If a plugin adds one, that tag is dropped with
  a warning that names the tag and the job, and the job stays *(settled in the
  plan)*.

### B2. Commas and quotes

- **Text that a person types is split at commas**: `FUNCTUALIZE_RUN_TAGS`,
  `--run-tag` and `in (...)`. Double quotes around a value keep a comma or a
  space in it.
- **In a list of strings, each string is one tag**: `[run] tags`,
  `@job(tags=...)`, `JOB_TAGS`, and the names and values of
  `RunRequest.run_tags`. Commas, spaces and quotes there are ordinary text.

| Written | Result |
|---|---|
| `--run-tag env=prod,nightly` | `env` = `prod`, and `nightly` |
| `--run-tag note=a,b` | `note` = `a`, and `b` |
| `--run-tag 'note="a,b"'` | `note` = `a,b` |
| `FUNCTUALIZE_RUN_TAGS='note="a,b",env=prod'` | `note` = `a,b`, and `env` = `prod` |
| `tags = ["note=a,b", "env=prod"]` in a settings file | `note` = `a,b`, and `env` = `prod` |
| `--run-tag 'note=two words'` | refused: a value with a space needs double quotes |
| `--run-tag 'note="a,b'` | refused: the quote is not closed |

Inside quotes, `\"` is a quote and `\\` is a backslash. Nothing else is
special. `run list --tag` reads its text exactly as it does today and does not
split.

### B3. Tags for a whole job file

```python
# jobs/warehouse.py
JOB_GROUP = "warehouse"             # exists today
JOB_TAGS = ["team=data"]            # new

@job
def load(): ...                     # team=data

@job(tags=["team=finance"])
def invoices(): ...                 # team=finance only
```

- It applies to every job the file defines: with `@job`, without it, and the
  methods of job classes defined there. A job imported from another file keeps
  that file's tags.
- It applies in the same way to job folders, single-file runs, statically wired
  jobs, jobs from installed packages, and jobs registered from code *(settled in
  the plan)*.
- A file tag is a default. If the job or its class has a tag with the same name,
  the file's tag is left out. File tags come after the job's and class's tags.
- It must be a list or tuple of strings. Otherwise the file fails to load, in the
  same way as any other broken job file, and the message names the file and
  `JOB_TAGS`.
- After an upgrade, tags in files that have not changed are found without
  clearing any cache.
- How a class's own `JOB_TAGS` merges does not change.

### B4. Tags added by a plugin

A tag that a job transform adds is part of the job. Every job query, every
listing that shows tags, and the run's copy see the same tags, wherever the job
comes from. This fixes P7.

### B5. Tags that Functualize provides

These are read from what is already known about the job or run. They are never
stored as tags, never count towards a limit, and nobody can write them.

| Tag | Jobs | Runs |
|---|---|---|
| `func.job=infra.db.backup` | yes | yes |
| `func.group=infra` and `func.group=infra.db`: every enclosing group | yes | yes |
| `func.surface=mcp.tool`: how the run was started | no | yes |
| `func.status=failure`: the state that `run list` shows, `abandoned` included | no | yes |

`func.group=infra` finds subgroups but not a group called `infrared`. A job
without a group has no `func.group`.

### B6. What a run remembers

- When a run opens, it saves a copy of the tags of the job that it runs,
  including file tags and plugin tags. Later changes to the code do not change
  old runs.
- Each tag keeps its **origin**: `job` or `start`. If the job says `team=data`
  and the start says `team=ops`, the run has both.
- The sources and order for start tags do not change: global file, project files,
  environment, command line. The later one wins, also between `nightly` and
  `nightly=1`. A name given twice in one source is an error.
- A child run gets the same start tags as its parent, and the tags of its own job.
- The run also saves its job's group.
- `run_tags` stays as it is and holds the start tags that have a value. The new
  field `tags` holds all of them, with origins (see `contracts.md`).
- **Old runs.** Their start tags, `func.*` tags and `--tag` keep working. For
  them, the group is the part of the job name before the last dot. They have no
  job tags, and a search does not borrow them from today's code. So `team=data`
  does not find them and `not team=data` does.
- Tags are still not part of the cache key, a job cannot read them, and they do
  not change its result or exit code. If saving them fails, the job still runs.

### B7. The query language

```text
team=data                       name and value
team!=data                      the same as: not team=data
quality                         the name, with any value or none
env in (prod, staging)          one of these values
env not in (prod, staging)      none of these values
team=data and env=prod          both
team=data or team=web           at least one
not slow                        the tag is not there
(team=data or team=web) and slow
start/env=prod                  only tags given at the start; job/ also works
note="two words"                quotes, for a space, comma or parenthesis
"Data Team"                     a label, by its exact text
func.group=infra                a tag that Functualize provides
```

1. `not` binds first, then `and`, then `or`. Parentheses group.
2. `not` and `!=` also match when the tag is missing. `team!=data` finds jobs
   without a `team` tag. `team and team!=data` finds only other teams.
3. If a name has several values, `=` is true when one of them matches.
4. Values compare exactly. `Prod` is not `prod`.
5. `team:data` means the same as `team=data`, in the query and in the tag.
6. `and`, `or`, `not` and `in` are lowercase words. A tag with one of these
   names needs quotes: `"in"=4`.
7. A value needs double quotes if it holds a space, `(`, `)`, `,` or `"`, or
   starts with `=`. Other characters do not: `path=start/x`, `u=p=q`.
8. Spaces around `=`, `!=` and inside parentheses are allowed.

**Errors.** A wrong query shows the query, a mark under the place, and what to
write. On the command line the exit code is 2.

```console
$ func builtin run list --where "team=data env=prod"
Error: --where: expected 'and', 'or' or the end
  team=data env=prod
            ^
```

These are errors:

- an empty query, and `in ()`;
- `==`, `&&`, `||`, `!slow` and a comma between tags. The message gives the right
  word;
- quotes around a whole tag, `"team=data"`;
- an unknown `func.` name, and an origin before a `func.` name, such as
  `start/func.job` *(settled in the plan)*;
- a value of `func.status` or `func.surface` that does not exist. The message
  lists the valid ones;
- in a job search, anything that only runs have: `func.status`, `func.surface`
  and `start/`.

`live/` is reserved for the next feature and is an unknown origin until then.

### B8. Where a query works

| Search | Surface |
|---|---|
| Jobs | `func builtin info jobs --where "..."`, `app.get_jobs(where="...")`, the MCP tool `discover_jobs` with `where` |
| Runs | `func builtin run list --where "..."`, `list_runs(..., where="...")`, the MCP tool `list_runs` with `where` |

- The same query gives the same jobs, or the same runs, on each of them.
- `where` combines with the other filters: a row must pass all of them.
  `--limit` applies after filtering, as today.
- MCP visibility settings apply first. A query never shows a job that is hidden
  from MCP. Those settings still compare the exact text of a job's tags. File
  tags and plugin tags are now part of that text, so `JOB_TAGS = ["mcp"]`
  publishes every job of that file when `job_tools="tagged"`.
- `info jobs NAME --where ...` is refused with exit 2: give a name or a query.
- A name that two definitions claim, and that is therefore not a job, is not in
  the result of a job query.
- No match is not an error: `No matching jobs.` or `No matching runs.`, exit 0.

**Installed jobs.** A plain-function job from an installed package is listed
today without importing it (P8), so its tags and its group are unknown. A job
query imports those modules first, so that `not team` gives a true answer. A
listing without a query stays as fast as today, and so does a query that uses
only `func.job`. If a module cannot be imported, its
job is left out of the result and a message names it. The other jobs are still
answered. MCP does not name a job that is hidden from it *(settled in the plan)*.

### B9. What is shown

- Without `--where`, `info jobs` prints what it prints today, and so does
  `run list`, except that a start tag without a value, which could not exist
  before, is also printed.
- With `--where`, both also print all tags of each row: job tags exactly as they
  were written, then start tags as `name=value`.
- `run show` keeps its `run_tags:` line and adds the tags with their origins, and
  apart from them the `func.*` tags.

```console
$ func builtin run show run-01MA...XH3S
job: load
state: success
run_tags: env:prod
tags:
  job    team=data
  start  env=prod
provided:
  func.job=load
  func.surface=func.job
  func.status=success
```

### B10. Limits

- Start tags: 32 on a run and 256 characters for a value, as today. A name alone
  counts as one.
- Job tags: no limit. 0.5.1 accepts any number, so a limit would stop jobs that
  load today. They are written in code, so they do not grow with each run.

### B11. Both stores

- File and SQLite projects give the same answers.
- The SQLite database schema does not change in this feature. Its separate
  `run_tags` table (P3) keeps start tags that have a value, as today. All tags
  are in the run log, which is what every command reads. So an older version can
  still open the database.
- The importer from files to SQLite does not change. It does not copy tags today.
- Functualize 0.5.1 can still read runs written by this version. It ignores the
  new fields.

## Compatibility

Three things that worked in 0.5.1 change. The release notes name each of them.

1. A tag whose name starts with `func.` is refused. 0.5.1 accepted
   `--run-tag func.job:x`.
2. A typed value that begins with a double quote loses its quotes, and is refused
   if the quote is not closed. 0.5.1 kept them.
3. Tags that plugins add now appear in listings, and MCP visibility settings see
   them.

Two typing mistakes that were errors are now accepted: `--run-tag envprod` is the
tag `envprod`, and `--run-tag note=a,b` is two tags. If a settings file or the
environment uses a new form, 0.5.1 refuses to start on it.

## Changes to ADR-040

| ADR-040 today | After this feature |
|---|---|
| A run tag is `key:value`, split at the first `:` | Split at the first `:` or `=`. A name alone is allowed. `func.` is reserved |
| A value holds no comma and no whitespace. `--run-tag` holds one tag | Both are allowed, in double quotes when typed. `--run-tag` splits at commas |
| A filter matches exact pairs only | `--tag` still does. `--where` is new |
| A run row carries `run_tags` | It also carries `tags` and `group` |

Kept: tags are an observation and never an input, they are fixed when the run
opens, a child carries its parent's start tags, no HTTP, Lambda or MCP body
accepts tags, and tags are plain text that must never hold a secret. The
"no production writer" sentence is corrected (P3).

## Acceptance criteria

| # | Check | Must hold |
|---|---|---|
| AC-1 | A job with `team=data`, started with `env=prod`; `--where "team=data and env=prod"` | the run is found, on a file project and on a SQLite project |
| AC-2 | One set of queries on the command line, in Python and through MCP | the same jobs and runs everywhere, with skipped, refused and abandoned runs in the data |
| AC-3 | Every query together with its `not`, generated at random | each run or job is in exactly one of the two results |
| AC-4 | Random texts that 0.5.1 accepts in the environment, in `--run-tag` and in settings files | the same names and values, except for compatibility items 1 and 2 |
| AC-5 | `run list --tag env:prod` on a log written by 0.5.1, and on a new one | the same runs as 0.5.1 finds |
| AC-6 | `func.group=infra` with the groups `infra`, `infra.db` and `infrared` | the first two, for jobs, new runs and runs written by 0.5.1 |
| AC-7 | A log written by 0.5.1, searched with a job tag | `team=data` finds none of those runs, and `not team=data` finds all |
| AC-8 | A plugin adds a tag to a job in a folder and to an installed job | found by `info jobs --where`, `app.get_jobs(where=...)`, MCP and the run |
| AC-9 | `JOB_TAGS` in a file: job with `@job`, without it, a class method, an imported job, a job that replaces the tag | as in B3, with a cold cache, a warm cache and a cache written by 0.5.1 |
| AC-10 | An installed job with `team=ops` in the group `ops`; `--where "not team"` and `--where "func.group=ops"` | not in the first result, and in the second. `info jobs` without a query does not import its module |
| AC-11 | One installed job that cannot be imported | the other jobs are answered, and a message names it |
| AC-12 | Each error in B7 | exit 2, the mark is under the right place, and nothing is printed as a result |
| AC-13 | MCP with `include_tags`, `exclude_tags` and `job_tools_tag` set, no file or plugin tags | the same tools as before. A `where` never shows a hidden job |
| AC-14 | `run list` and `info jobs` without `--where`, table and JSON | the same text as 0.5.1. JSON run rows only gain `tags` and `group` |
| AC-15 | Random values through the quoting helper, then a query | each one finds its own tag |
| AC-16 | A job run twice, with different tags | the second run is served from the cache as today, with the same result and exit code |
| AC-17 | 10,000 runs with 10 tags each, given to the shared search function | `where` takes at most twice the time of `--tag`. The default log holds 500 (P5) |
| AC-17, as built | 500 runs with 10 tags each, in a real log | `where` and `--tag` take the same time (1.7 s each, measured 2026-12-27): reading the log is nearly all of it. Over 10,000 runs already in memory the factor of two is NOT met: about 4 ms for `--tag` and 30 to 90 ms for `where`, because `--tag` is one lookup per run |
| AC-18 | A new run log opened with 0.5.1 | `run list` and `run show` work |

## Not in this feature

- Tags that a running job adds.
- Plugins that watch or stop runs because of a tag.
- Wildcards, greater than, dates and sorting.
- A `where` on the storage interface (`RunQuery`), or running the query in SQL.
- Starting many jobs with a query.
- Changes to the terminal UI, HTTP and Lambda.
- Plugins that hide or rename jobs. Their effect on listings of job folders is
  a separate question. Only tags are made consistent here.

## Choices made in this spec

These were left open by the approved design. C-1 is decided. The others can be
changed before the plan.

| # | Choice | Not chosen |
|---|---|---|
| C-1 | A query on tags or groups imports installed plain-function jobs. **Decided by the maintainer, 2026-12-27** | Answer without them and print a notice. Faster, but `not team` would be wrong or incomplete |
| C-2 | No limit on job tags | 32, as for start tags. It would stop some jobs that load today |
| C-3 | No SQLite schema change until running jobs can add tags | Change it now. Older versions could then no longer open the database |
| C-4 | The importer still does not copy tags | Copy them. No command reads the table they would go to |
| C-5 | `info jobs NAME --where` is an error | Show the job only if it matches |
