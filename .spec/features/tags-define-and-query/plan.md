# Plan: tags-define-and-query

Spec confirmed by the maintainer on 2026-12-27. All facts are at `cc409821`.

## Retrieval

- **Tools.** `rg`, reading, and graphify (graph `fresh`, fingerprint
  `4a37e8af8b0f`). zvec-grep and serena are not installed on this machine
  (`command -v zg serena`: nothing), so prose was read directly and references
  were taken with `rg`. Execute should repeat the reference queries of T3 and T6
  with serena where it is available.
- **Codemaps read:** `overview.md`, `data-flow.md`. Neither contradicts the
  diagrams below. `data-flow.md` § 3 names the `get_jobs()` memo, which stays.
- **Skills consulted:** `python-design-patterns` (this repository). No
  refactoring catalogue was available in the session. The smell names below are
  the common catalogue names and are explained where they are used.

Findings that shaped the approach:

| # | Finding | Effect |
|---|---|---|
| F1 | A job folder's jobs are registered from their provider without transforms (`_app/boot.py:_register_jobs_lazy`, `_register_jobs_eager`). The transformed copy is then dropped as `already_registered` | B4 is fixed where jobs are admitted, not in each reader |
| F2 | `CachedDirectoryScanProvider.get_job` checks the file again and may import a changed module | The engine must not ask the pipeline for a folder job's tags. The registry is the admitted snapshot |
| F3 | When an installed job's run opens, the registry still holds the unloaded descriptor: no tags, no group. Traced: `OPEN backup func.job (None, None, '<entry_point>')`. The provider keeps the loaded one, so asking it costs nothing then | One host question, "the admitted job", that answers for both kinds |
| F4 | `EngineHost.get_descriptor` is also used by `invoke` and by the discovery facade, before any run | It keeps its meaning. The new question gets its own name |
| F5 | A transform added at `APP_READY` comes after registration | `add_job_transform` applies its tags to jobs that are already registered |
| F6 | Nothing calls `compute_declaration_hash`, and `fingerprint_key` uses the job's name, arguments and method | Adding tags to a declaration changes no cache key |
| F7 | `FunctualizeApp` has 319 executable lines and its budget is 320 (`tests/test_facade_loc_limits.py`) | `get_jobs`' body moves to `_app/`; the budget is not raised |
| F8 | The test doubles for the host in the plugins define `get_jobs(self)` without arguments | The MCP plugin passes `where` only when it has one |

## BEFORE

```text
PUBLIC   app/core.py            app/_run_view.py          app/config.py
         get_jobs()             list_runs(tags=pairs)     parse_tag, resolve_run_tags
            |                        |                          |
COMPOSE  _app/boot.py                |                    _app/impl.py
         resolve_and_register_jobs   |                    prepare_run_request
            |        |               |                          |
            |        +--> pipeline.resolve_all --(transforms)--> dropped if the
            |             name is registered: folder jobs lose plugin tags
PEERS    _discovery/sync.py, providers.py      _config/run_tags.py    _engine/executor.py
         JOB_GROUP read in 2 helpers           one parser for         _open_run_record
         JOB_TAGS of a class only              --run-tag AND --tag    writes run_tags only
            |                                       |                      |
FLOOR    _types/job_declaration.py             (own grammar)          _primitives/run_store.py
         tags: any strings
```

No boundary is crossed illegally. `uv run lint-imports`: 7 kept, 0 broken.

Smells it carries:

- **Duplicated code**, already drifted: a job is admitted by two paths
  (`_register_jobs_*` and `resolve_all`), and only one applies transforms. That
  is the bug behind B4.
- **Divergent change** in `_config/run_tags.py:parse_tag`: it serves both a source
  (`--run-tag`) and a filter (`--tag`), which now need different rules.
- **Primitive obsession**: a tag is a bare string for jobs and a string pair for
  runs, so nothing can compare the two.
- **Large class**: `JobExecutionEngine` (`_engine/executor.py`, 3,095 lines).

## AFTER

```text
PUBLIC   app/core.py            app/_run_view.py              app/utils.py, types/
         get_jobs(where)        list_runs(where, tags)        list_runs, search_jobs
         admitted_job(name)     run rows: group, tags         quote_tag, TagQueryError
            |                        |
COMPOSE  _app/job_search.py (new)    |            _app/job_tags.py (new)
         search_jobs(app, where)     |            apply_transform_tags(app, descriptors)
          loads installed jobs       |            admitted_job(app, name)
          only for a tag query       |              ^ called by boot.py, impl.py,
            |                        |                extensions_facade.py, core.py
PEERS    _discovery                  |   _config/run_tags.py       _engine/recording/run_tags.py (new)
         module_tags.py (new):       |   parse_typed, parse_item   run_tag_entries(job, start)
          read JOB_TAGS, once        |   parse_tag: --tag only        ^ executor._open_run_record,
         providers: load_job()       |            |                     through EngineHost.admitted_job
            |                        v            v                     |
FLOOR    _primitives/tag_query.py (new)  -->  _types/tags.py (new) <----+
         parse, match, TagQueryError          Tag, split, func.* names, quote
```

Every arrow goes down. Peers do not import each other: `_engine` reaches the
admitted job through its host, as it reaches everything else. `_cli/` and the MCP
plugin use only `functualize.app.*` and `functualize.types`.

**What changed between the drafts of this shape**

1. *First draft:* register folder jobs from `resolve_all` and delete the first
   path. It removes the duplication, but also changes which jobs a hiding or
   renaming plugin leaves in a listing, which the spec excludes. Rejected.
2. *Second draft:* copy tags from the result of `resolve_all`. It misses a
   transform that is added later (F5), and jobs registered while the program
   runs. Rejected.
3. *Settled:* ask each transform about each admitted descriptor and take only its
   tags. One function serves boot, late transforms and jobs registered from code.
4. *Run copy:* the first draft swapped the loaded descriptor into the registry.
   That would change a listing after a run, and make `refresh()` see a changed
   catalog. Rejected for `admitted_job`, which reads and changes nothing.

## Approach

**One tag (`_types/tags.py`).** `Tag(name, value, text)` is frozen.
`split_tag(text)` splits at the first `=` or `:` and gives a label (`name=None`)
when the name does not fit. `is_reserved(text)` is the only test for `func.`.
`provided_job_tags(name, group)` gives `func.job` and one `func.group` per
enclosing group. `quote_tag` lives here.

**One query (`_primitives/tag_query.py`).** `parse_query(text, scope="job"|"run")`
returns a small tree of frozen nodes, with every check done while parsing.
`TagQuery.matches(tags)` takes `(origin, tag)` pairs, and `TagQuery.names` says
which names it uses, so that a search can tell whether it must load installed
jobs. States and surfaces come from `RUN_SURFACES` and `RunStatus` plus
`abandoned`, not from a copied list.

**Start tags (`_config/run_tags.py`).** `parse_typed(text)` handles commas and
quotes for the variable and `--run-tag`. `parse_item(text)` handles one string of a
list. `parse_tag` is kept as it is and used only by `--tag`. A type alias
`RunTags = Mapping[str, str | None]` replaces the annotation in the six modules
that pass start tags along. The keys of `RunRequest.run_tags` stay as free as today, except
that `func.` names are refused in `prepare_run_request`.

**File tags (`_discovery/module_tags.py`).** `with_module_tags(declaration,
module)` is called where a declaration is built: the folder scan, `StaticProvider`,
`EntryPointProvider`, the class helper, the registry's own scan and
`register_dynamic_job` (through `_app`). A job without `@job` gets a declaration
that holds only tags. `CACHE_VERSION` goes to 32.

**Refusing `func.` names.** `@job` and `JOB_TAGS` raise, so the file fails to load
with its usual report. A tag from a plugin is dropped with a warning that names the
tag and the job. The job itself stays: a plugin's mistake should not remove a
user's job.

**Run record.** `_open_run_record` adds `group` and `tags`. `run_tags`, and the
SQLite copy, get only start tags that have a value. No schema revision, and
`RUNS_VERSION` stays 1: 0.5.1 ignores unknown fields, and a new number would make
it discard the log.

**Searches.** `list_runs` checks the cheap filters first, then builds the tags of a
record and asks the query. `search_jobs` returns the jobs and the names it could
not read. `app.get_jobs(where=...)` returns the jobs and logs those names.

## Clarifications to the spec

The architecture work changed no behavior that was confirmed. It settled four
points that the spec left open, now written there:

1. `start/func.job=x` is an error: `func.*` tags have no origin.
2. A reserved tag from a plugin is dropped with a warning. The job stays.
3. "Every job the file defines" includes jobs registered from code.
4. A job hidden from MCP is not named in `unreadable` either.

## Open for the maintainer's review

- **Plugins that hide or rename jobs.** Today such a plugin does not change the
  listing of a project's own job folder: a hidden job is still listed. This plan
  keeps that and leaves it for a separate fix. It is the plan's default, not yet a
  decision of the maintainer. The other choice is to fix it here, which changes the
  spec and the lists that some projects see.

## Surviving smells

| Smell | Where | Why it stays | Maintainer review |
|---|---|---|---|
| Duplicated code: two admission paths | `_app/boot.py`, `resolve_and_register_jobs` | Removing it changes which jobs hiding and renaming plugins leave in listings. The spec excludes that. Tags no longer depend on the path | **Yes, open**: see the section above |
| Large class | `JobExecutionEngine` | It is there today and is over the 500-line rule already. This feature adds about 5 lines and puts the logic in `_engine/recording/`. Splitting it is its own work | No |
| Data clump: `run_tags` beside `tags` in the record | run record and rows | Existing readers and 0.5.1 need `run_tags`. Both are written in one place from one value | No |
| Shotgun surgery: the start-tag type passes through many signatures | `_cli/main.py`, `app/adapters/*` | The alias makes the next change a single edit. Replacing the parameter chain is not needed here | No |

None of them is a new forbidden pattern. The large class is on that list, but it
is older than this feature and is not made worse in kind.

## Risks

| Risk | What limits it |
|---|---|
| A query imports installed packages, which may be slow or print text | Only for a query that uses more than `func.job`. AC-10 checks that plain listings import nothing |
| A plugin's transform raises for one job | The error is caught for that job and logged, and the job keeps its own tags |
| `where` in the MCP plugin needs this version of the core | The plugin's lower bound rises with the release that contains both |
| A plain job now has a declaration when its file has `JOB_TAGS` | The readers of a declaration were listed (`rg "declaration is (not )?None"`): each looks at its own field, and those are empty. T4 tests such a job for the same result and cache behavior |
| A very large log | The search reads what `--tag` reads today. AC-17 measures it |
