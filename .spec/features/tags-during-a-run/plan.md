# Plan: tags-during-a-run

Spec confirmed by the maintainer on 2026-12-28. All facts are at `c4242a40`.

## Retrieval

- **Tools.** `rg`, reading, and graphify (graph `fresh`, fingerprint
  `fae5735b5c9d`). zvec-grep and serena are not installed on this machine
  (`command -v zg serena`: nothing), so prose was read directly and references were
  taken with `rg`.
- **Codemaps read:** `overview.md`, `modules.md`, `data-flow.md`. None contradicts
  the diagrams below.
- **Skills consulted:** `python-design-patterns` (this repository). No refactoring
  catalogue was available in the session. The smell names are the common catalogue
  names.
- **Trial.** The AFTER shape was built in a throwaway copy, about 45 lines, and
  thrown away. It gave the tags of AC-6 and AC-7 with `rc.invoke`,
  `rc.invoke_parallel` and an injected `Invoke`. The existing
  tests for the engine, hooks, workflows, the app and the SQLite store ran on it: one
  failed, and it is meant to (F6). The integration and surface suites did not finish in
  the time given. They showed no failure up to there.

Findings that shaped the approach:

| # | Finding | Effect |
|---|---|---|
| F1 | A run has one map of its own objects, `context.capabilities`. Both places that build a `RunContext`, `RunContext._derive` and the injected `Invoke` already share that map | The tags of a run live in it. No constructor gets a new parameter |
| F2 | `_run_id` had to be added in several constructors, and was missed twice. The comments in `runcontext.py:_derive` and `executor.py:_resolve_di_parameters` say so | The same mistake is avoided by F1 |
| F3 | `_resolve_di_parameters` starts that map as an empty `{}` and replaces the one on the context | It starts from the map on the context instead. One line |
| F4 | Children get their request in two places: `WiredInvoke.__call__` and `_ParallelBatch`. Dependencies and workflow steps use two others | Only the first two change, which is what B4 asks for |
| F5 | The rules for one start tag are in `_config/run_tags.py`, and `split_tag` in `_types/tags.py` has a second copy of the split | The rules for one tag move to `_types/tags.py`. The split is then written once |
| F6 | `tests/engine/test_run_record_run_tags.py::test_no_tag_reaches_the_job` says that no public name of `RunContext` contains `tag` | It must change. The new test says: `tag` is there, returns `None`, and nothing on the context gives a tag back |
| F7 | The run log keeps the newest 500 runs. A parent can be dropped while it still runs, if its children are that many | Saving then reports that the run is not there. It counts as a failed save: one warning |
| F8 | `run show`, `run list --where`, JSON and MCP pass the entries of `tags` through | No product change there, only tests |
| F9 | `TestRunContext` avoids doubles that accept everything (`testing/builder.py:_temp_state`) | It gets the real object over a real run log in a temporary folder |
| F10 | The budget for `RunContext` is 500 executable lines and it has 312. `WiredInvoke` has 356 | Both have room. `tests/test_facade_loc_limits.py` measures this |

## BEFORE

```text
PUBLIC   app/_run_view.py        app/config.py (RunTagError)      testing/builder.py
         reads tags of a run          |                           TestRunContext
            |                         |                                |
PEERS       |      _config/run_tags.py            _engine/executor.py  |
            |      rules for one tag,             _open_run_record ----+--> saves job and
            |      layers, limits                 _execute_lifecycle        start tags once
            |         |                               | builds, in 2 places
            |         |                               v
            |         |                           _engine/capabilities/runcontext.py
            |         |                               | builds WiredInvoke
            |         |                               v
            |         |                           _engine/capabilities/invoke.py
            |         |                           child request = copy of the parent's
            v         v                               v
FLOOR    _primitives/tag_query.py   _types/tags.py   _primitives/run_store.py
         origins: job, start        Tag, split_tag   open_run, close_run
```

No boundary is crossed illegally. `uv run lint-imports`: 7 kept, 0 broken.

Smells it carries:

- **Duplicated code**: the split of a tag, in `_config/run_tags.py:_split` and
  `_types/tags.py:split_tag`.
- **Shotgun surgery**: a new fact about a run has to be passed to two `RunContext`
  constructions, to `_derive` and to two constructions of `WiredInvoke`.
- **Large class**: `JobExecutionEngine`, 1,747 executable lines.

## AFTER

```text
PUBLIC   app/_run_view.py        app/config.py, types/            testing/builder.py
         (unchanged)             RunTagError                      TestRunContext.tags(rc)
            |                         |                                |
PEERS       |      _config/run_tags.py            _engine/executor.py  |
            |      sources and layers only        makes one LiveTags   |
            |         |                           per run, puts it in  |
            |         |                           the run's map, ends it
            |         |                               |                |
            |         |        runcontext.py          v                |
            |         |        rc.tag() ------> _engine/recording/live_tags.py (new)
            |         |        invoke.py              LiveTags: add, passed_on, finish
            |         |        child tags ----------> ^     |
            v         v                               |     |
FLOOR    _primitives/tag_query.py   _types/tags.py <--+     +--> _primitives/run_store.py
         origins: + live            Tag, split_tag,              + set_live_tags
                                    read_tag, RunTagError,
                                    limits
```

Every arrow goes down or stays inside `_engine`. `_engine` does not import
`_config`: both use `_types/tags.py`.

**Drafts that were rejected**

1. *A new field on `ExecutionContext`, `RunContext` and `WiredInvoke`.* Clear to
   read, but it is the shotgun surgery of F2: five places, and a missed one fails
   without an error.
2. *Keep the tags on the `RunRequest`*, which already reaches every place. The
   request says what was asked for and is frozen. A list on it that changes would
   make two runs with the same request share tags.
3. *Save the tags as run events.* Events are written at the end of a run, so B3 fails.
4. *Settled:* one object for each run, in the map that the run's objects share.

**Smells that this shape could bring, checked.** `RunContext.tag` only forwards, but
one forwarding method on a facade is its purpose, not a *middle man*. `LiveTags` has
one reason to change, the rules for adding a tag. The map is used as a lookup by
type, so a missing entry is only seen when the code runs. `rc.tag` then raises, and
T5 tests every way in.

## Approach

**One check (`_types/tags.py`).** `RunTagError`, `MAX_TAGS`, `MAX_VALUE_LEN` and
`read_tag(text, where=...)` move here from `_config/run_tags.py`, with the same
messages. `parse_item` goes away and its caller uses `read_tag`. `LIVE = "live"`
joins `JOB` and `START`.

**The rules (`_engine/recording/live_tags.py`).** `LiveTags(log, run_id)` holds the
entries, the tags for children, and a lock.

- `add(tags, children=...)` checks the whole call first and changes nothing if a tag
  is refused. Then it adds the entries and saves **all** live entries of the run.
  So a later save also repairs an earlier one that failed.
- The save happens while the lock is held. Two threads then cannot save an older
  list over a newer one. The warning is logged after the lock is released.
- Nothing is saved when nothing is new, unless the last save failed.
- `passed_on()` gives the tags for children. `finish()` ends the run for tags and
  saves once more if something is missing.
- `log` is a small `Protocol` with `set_live_tags`. `RunStore` fits it. If the run
  could not be recorded, there is no id, and the first tag logs the warning.

**The run log (`_primitives/run_store.py`).** `set_live_tags(run_id, entries)` replaces
the live entries of one run in one locked change, keeps the others, and returns
whether the run is there. The file format has no new version: 0.5.1 passes unknown
entries through.

**The engine (`executor.py`).** `_execute_registered` makes the object after the record
opens and calls `finish()` before the record closes, also when the run raises. It is
placed in the map when the context is built. `_resolve_di_parameters` starts from
that map (F3).

**Children (`invoke.py`).** `_child_run_tags()` lays the passed-on tags over the
parent's start tags. A single call and a batch each ask once, when they are called,
so all jobs of one batch get the same tags.

**The query (`tag_query.py`).** `live` is a third origin, refused for jobs.

**Tests of jobs (`testing/builder.py`).** `create()` opens a record in a temporary run
log and puts a real `LiveTags` in the map. `tags(rc)` reads it.

## Clarifications to the spec

The architecture work changed no confirmed behavior. It settled four points, now in
`spec.md` and `contracts.md`:

1. Two values for one name in the same call are refused, with their own message.
   "This run already added" would not be true there.
2. The text of the warning for a tag that could not be saved.
3. `rc.tag` on a context that was built by hand raises `RuntimeError`, like
   `rc.invoke`.
4. All jobs of one `rc.invoke_parallel` call get the tags of the moment of the call.

## Surviving smells

| Smell | Where | Why it stays | Maintainer review |
|---|---|---|---|
| Large class | `JobExecutionEngine` | It is there today and is over the 500-line rule already. This feature adds about 10 lines and puts the logic in `_engine/recording/`. Splitting it is its own work | No: accepted in the same form for the first tags feature |
| Data clump: `run_tags` beside `tags` in the record | run record | 0.5.1 and `--tag` need `run_tags`. Live tags are only in `tags` | No |
| Service locator: `LiveTags` is found by type in the run's map | `runcontext.py`, `invoke.py` | It is how every object of a run is found today, and the other way is F2 | No |

None of them is a new forbidden pattern. The large class is on that list, but it is
older than this feature and is not made worse in kind.

## Risks

| Risk | What limits it |
|---|---|
| Another process holds the lock of the run log. `rc.tag`, and the end of the run, can wait up to 10 seconds, as every write to the log does today | Known limit of the log. The guide says to add several tags in one call |
| Tags in a loop make a job slow with a full log (P4 in the spec) | At most 32 tags on a run, and a tag that is there already is not saved again |
| A tag is added from a log handler while another tag is saved | The warning is logged outside the lock. T4 has a test for it |
| The parent's record is dropped from a full log (F7) | One warning, and the job goes on |
| Moving the check changes a message of `--run-tag` | The existing tests of all messages must pass without a change in T1 |
