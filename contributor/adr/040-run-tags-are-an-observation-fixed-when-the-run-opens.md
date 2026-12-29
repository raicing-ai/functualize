# ADR-040: Run Tags Are an Observation, Fixed When the Run Opens

**Status**: accepted
**Date**: 2026-10-29
**Deciders**: maintainer

**Amended 2026-11-12 — selected project files are a source, and every door
applies the defaults.** The observation, exact-copy and fixed-at-open
decisions stand; what a run's tags are made from, and which doors apply them,
changes:

- *The grammar* lives in `_config/run_tags.py`, reached by delivery through
  `functualize.app.config`; `_cli/run_tags.py` is gone. There is still one.
- *Sources, lowest to highest:* the global config's `[run] tags`; the
  `[run] tags` of each selected project settings file, farthest to nearest
  (`[tool.functualize.run] tags` in `pyproject.toml`) — the files the settings
  walk selects, one per directory, stopping at `root = true`;
  `FUNCTUALIZE_RUN_TAGS`; then `--run-tag` on the CLI, or an explicit
  `RunRequest.run_tags` on the app door. Merged per key, the later winning. A
  key repeated inside one file is refused with that file's path and both item
  positions; across sources it is an override; the 32-tag limit applies to the
  merged map. The resolver reads the raw selected layers: `run.tags` stays a
  declared setting, so the unknown-key census still recognises it, but the
  generic settings snapshot neither publishes it nor coerces
  `FUNCTUALIZE_RUN_TAGS` into it. A selected file carrying only `[run] tags`
  still reads `✓ used` on the config-path surface: it supplies a value in
  effect.
- *Every door.* `FunctualizeApp.execute` overlays the request's `run_tags` per
  key on defaults resolved once per app, so runs from HTTP, Lambda, the MCP run
  tools, the TUI and inline TUI, event submission and workflow control carry
  the file and environment tags. None of those wires gains a tag input. `func`
  resolves its own map before discovery, as before, now including the project
  files.
- *When a bad tag is refused.* `func`: exit 2 before any job module imports,
  in every mode, `builtin` included. Standard boot: immediately after loading
  `.env`, before plugins or jobs import, as a `RunTagError`. Static wiring
  stays free of filesystem I/O while it is constructed, so it resolves and
  validates on the first `execute`, which raises before that run opens. The
  defaults are then fixed for the app's lifetime.
- No store or wire schema changes: the overlay is complete before the run
  record is written.

The "three sources", "the project file is not a source", "only the `func` CLI
accepts tags in this version", "runs started from the TUI are untagged" and
`_cli/run_tags.py` wording below records the 2026-10-29 revision and is
superseded by this amendment.

**Amended 2026-12-27 — jobs and runs have one kind of tag, and one query.** The
observation, exact-copy and fixed-at-open decisions stand. What changes:

| Before | Now |
|---|---|
| A run tag is `key:value`, split at the first `:` | A tag is a name with an optional value, split at the first `:` or `=`. Job tags are read the same way. Names that start with `func.` are reserved |
| A value holds no comma and no whitespace, and `--run-tag` holds one tag | Typed text splits at commas, and double quotes keep a comma or a space. In a list of strings, each string is one tag |
| A run knows only the tags of its start | It also saves a copy of its job's tags, each with its origin, and the job's group |
| A filter matches exact pairs only | `--tag` still does. `--where` is a query with `and`, `or`, `not` and `in`, the same for jobs and runs, on the command line, in Python and over MCP |
| Every run row carries `run_tags` | It also carries `tags` and `group`. `run_tags` keeps its meaning: start tags with a value |

- *Why a copy of the job's tags.* The code changes and old runs do not. A run
  from an older version has no job tags, and a query does not borrow today's.
- *Why both values stay.* The job may say `team=data` and the start `team=ops`.
  Both are true, about different things, so neither replaces the other. `job/`
  and `start/` ask for one of them.
- *Why `not` finds a missing tag.* `team!=data` is `not team=data`, so every job
  or run is in exactly one of the two answers.
- *Why a query imports installed jobs.* They are listed without importing them,
  so their tags are unknown, and `not team` would name jobs that have a team.
  The cost falls only on a query that needs tags or groups.
- *What stays out.* `RunQuery` has no query and the database schema does not
  change, so an older version can still open both. The importer still copies no
  tags.

**Amended 2026-12-28 — a running job can add tags to its own run.** Tags stay an
observation: they do not change a result, an exit code or a cache key.

| Before | Now |
|---|---|
| A run's tags are fixed when it opens | Start tags and job tags are. The running job can add new names with `rc.tag` until the run ends. No value ever changes |
| A child carries an exact copy, and cannot add an entry | It has the parent's start tags, and those that the parent chose to pass on with `children=True` |
| Tags never reach the `RunContext` | `rc.tag` writes. Nothing reads |

- *Why a value never changes.* A run that was found once by `quality=suspect` is
  found by it always, also after a retry.
- *Why an origin of their own.* `live/` says that the job found something out,
  `start/` that somebody said it before. A second value for a start tag is no error,
  so the error cannot tell a job what it was started with.
- *Why passing on is a choice.* Most of what a job learns is about itself.
- *Why every tag is saved at once.* A run that is still working, or that died, is
  the one that people look for. The cost is one write to the run log for each call.
- *What stays out.* The relational `run_tags` table holds only start tags: every
  command reads the run log, and a new schema would shut older versions out.

## Context

People and tools want to find and group runs by facts the job knows nothing
about: which coding harness or session launched it, which model, which bug it
reproduces, which attempt this is. There was no place to say any of that. A
job's own `@job(tags=[...])` describes the job, not one execution of it, and
`args_hash` and the job's arguments cannot carry it without changing what the
job computes and what the cache reuses.

## Decision

- **A run tag is a `key:value` label on one run.** The key matches
  `[a-z0-9][a-z0-9._-]*`, the value is split at the first `:` and may hold
  colons, neither side may contain whitespace, a value holds at most 256
  characters, and a run holds at most 32 tags. `_cli/run_tags.py` is the one
  grammar; every refusal is a `RunTagError`.
- **Three sources, merged before boot.** The user's global config
  (`[run] tags`, a list), `FUNCTUALIZE_RUN_TAGS` (comma-separated, blank items
  skipped) and the repeatable global `--run-tag` flag, lowest to highest,
  merged per key with the later source winning. A key repeated inside one
  source is refused, naming that source. The project file is not a source.
  The merge completes before discovery, so the map exists before the app
  does; a refusal is a usage error, exit 2, before any job module is
  imported. The environment is read for every mode, so a malformed variable
  also stops `builtin` commands — intended. `builtin` commands take no
  `--run-tag`, because they start no run.
- **Only the `func` CLI accepts tags in this version.** HTTP, Lambda and MCP
  take no tag input, and a request rebuilt from a wire payload carries `{}`.
  Runs started from the TUI are untagged.
- **A child carries an exact copy.** `RunRequest.run_tags` is copied unchanged
  by `nested_request` to every workflow step, dependency, `Invoke` and
  parallel child; a child cannot add, change or remove an entry. A separate
  `func` process started by a job inherits the environment variable, not the
  parent run: it is tagged, and it has no `parent_run_id`.
- **Tags are an observation, never an input.** They are not in the request's
  hash, not in `args_hash` (a tagged and an untagged invocation share a cache
  entry), and never reach the job's arguments, its `RunContext`, its return
  value or its exit code.
- **Fixed when the run opens.** The run record is written with its tags and
  never rewritten to change them. A record written before tags existed reads
  as `{}` and is not rewritten to add the key. On the SQLite store (schema
  revision 5) a run's tags are rows of `run_tags`, staged in the run's own
  transaction before its first attempt; triggers refuse an update, a delete
  while the run exists, and an insert once the run has an attempt, and the
  rows leave with their run through the foreign-key cascade.
- **One projection, filtered by every tag.** Every run row — `run list`,
  `run show`, `--format json`, the MCP run tools — carries `run_tags`. A tag
  filter (`run list --tag`, `RunQuery.tags`) matches a run only when it carries
  every requested pair exactly and case-sensitively, and runs before the limit.
- **Tags are stored and shown in plain text.** They must never carry a secret.

## Consequences

### Positive

- A run can be found by who or what launched it without touching the job.
- Tags cannot change a job's behaviour, its result or what the cache reuses.
- Both shipped stores pass the same `run_tags_round_trip` conformance check.

### Negative

- The engine records runs in the run log, not through the runtime store's
  `start_attempt`, so the relational `runs`/`run_tags` pair has no production
  writer until the run recorder is wired. Until then a SQLite project's tags
  are read from the run log, like every other run field.
- `run_tags_lookup` (on `key, value`) does not serve `recent()`'s correlated
  probe, which uses the primary key; it serves only a query that starts from
  tags.
- The document-to-SQLite importer does not copy tags.
- `--run-tag` is a fourth delivery input on the request, which widens the
  handler signatures and the request builders by one keyword each.
