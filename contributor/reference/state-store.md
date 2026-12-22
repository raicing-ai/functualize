# Runtime State Store Reference

**Audience:** contributors working on state persistence, fingerprints, or workflow resumption.
**Status:** shipped.

## 1. Purpose

Runtime persistence is **five files**, and the difference between them is the discard
rule. Two hold records and refuse when unreadable; three hold derived or convenience data
and degrade to empty.

| file | holds | on unreadable |
|---|---|---|
| `fresh.json` | fingerprints, session precondition cache | degrades to empty |
| `scopes.json` | scope records: steps, branches, gate payloads, position, epilogue | **refuses** |
| `scope-state/<id>.json` | one run's `rc.state` (`scope-record-lifecycle`/T3) | **refuses** |
| `runs.json` | the run log: every execution, its origin, parentage and outcome | degrades to empty |
| `shell-history.json` | commands typed in the TUI's shell mode (`durable-run-layer`/T3b) | degrades to empty |

The two-file table below is kept for the pair the discard rule was first drawn between:

| | `fresh.json` | `scopes.json` |
|---|---|---|
| Holds | fingerprints, session precondition cache | workflow scope records: steps, branch choices, gate payloads, position, epilogue |
| Is | **derived** — recomputable from the source tree | a **record** — recomputable from nothing |
| Unreadable or wrong version | degrades to empty; worst case is one extra run | **refuses**, leaving the file in place |
| Module | `_primitives/fresh_format.py` | `_primitives/scope_format.py` |
| Cleared by | `func builtin data clear` | `func builtin data clear --scopes` |

Scopes lived in `fresh.json` until 2026-09-09. They should not have: a `STATE_VERSION`
bump — an ordinary release action — silently erased every in-flight run, gate payloads and
all, because the envelope's discard rule was written for fingerprints. A blocked run
holding a human's approval is not derived state.

**When adding a section, pick the file first.** If losing it would upset someone, it is not
derived and does not belong in `fresh.json`.

Both are separate again from the discovery cache (which holds "what jobs exist and their
metadata"). None of the three invalidates another:
- `func cache clear` clears the discovery cache only
- `func builtin data clear` clears derived runtime state only, and keeps scopes
- `func builtin data clear --scopes` also discards scopes, moving the file aside

## 2. File Format

- **Location:** `.functualize/fresh.json` and `.functualize/scopes.json` (same XDG
  fallback rules as `cache.json`, resolved via `locator.py`)
- **Modules:** `_primitives/fresh_format.py`, `_primitives/scope_format.py`
- **Versions:** `STATE_VERSION` and `SCOPES_VERSION`, **independent of each other** —
  bumping one says nothing about the other, which is the point of the split
- **Concurrency:** advisory file lock on write; last-writer-wins per key (two concurrent
  runs touching *different* jobs or scopes don't clobber each other's records)
- **Atomic write:** one implementation, `fresh_format.atomic_write_json`, shared by both.
  A second copy is how one of them loses its `fsync`.
- **Format:** versioned JSON to start. Migrate to sqlite only if history/pruning
  pressure demands it — measured, not assumed. Both files keep every section as a flat
  `{str: record}` mapping, which is the shape `StateBackend`'s KV protocol addresses, so
  that migration needs no record-format change.

`fresh.json`:
```json
{
  "format_version": 1,
  "fingerprints": { ... },
  "session": {"preconditions": { ... }}
}
```

`scopes.json` — two keys, no more:
```json
{
  "format_version": 1,
  "scopes": {
    "<scope_id>": {
      "workflow": "release", "status": "blocked",
      "steps": {}, "branches": {}, "gates": {},
      "position": "approve", "epilogue": null, "tool_calls": []
    }
  }
}
```

**The scope file is always the state file's sibling**, derived via
`resolve_state_location(...).with_name(SCOPES_FILENAME)` rather than a second upward walk.
Two walks can disagree; one cannot. So the pair can never land in different directories or
different modes.

### 2.1 Reading, side by side

| Condition | `fresh.json` | `scopes.json` |
|---|---|---|
| absent | empty envelope | empty — "no scopes" |
| unparseable / not a dict | empty envelope | **`ScopeStoreUnreadableError`** |
| version mismatch | empty envelope | **`ScopeStoreUnreadableError`** |

A refusal **never moves the file**. It has to be a repeatable state: if the read renamed
the file aside, the next run would find nothing, read it as "no scopes", and start the
workflow over — silently, which is the failure the split exists to prevent. The file moves
only at `func builtin data clear --scopes`, and even then it is moved, not deleted.

The error reports a **count, never content**: scope records hold gate payloads and step
return values, which may be secrets.

Every delivery surface turns that error into a refusal — the CLI exits 2 (from both the
cold and warm dispatch paths), and the MCP workflow tools return
`{"error": "scope_store_unreadable", ...}` rather than claiming the workflow was not
found.

## 3. Fingerprint Model

```
fingerprint_key = <job_name>::<args_hash>::<method>
```

- `job_name`: canonical lowercase-hyphenated name
- `args_hash`: SHA-256 of the canonical JSON representation of resolved config + args
- `method`: hash algorithm (`sha256`)
- `sources`: globs from `Fingerprint.sources`; file mtimes + content hash
- `job_version`: declaration hash (function source hash — detect code changes)
- **R4 stat short-circuit:** if mtimes of all sources are unchanged, skip content hashing

A fingerprint record is keyed implicitly by the four-part identity `(scope_id, job_name,
args_hash, method)` plus the optional `job_version` discriminator.

## 4. Guard Pipeline

Precedence order (each stage is checked in sequence; first disqualification or error stops):

```
platforms → preconditions → status → fingerprint
```

Three outcome states:

| State | Meaning |
|-------|---------|
| `SKIP_NEUTRAL` | Guard says "no opinion" — job may still run if fingerprint is stale |
| `SKIP_SATISFIED` | Guard confirms freshness — job is up to date, skipped |
| `BLOCK(failure)` | Guard failed — error, job does not run |
| `BLOCKED(awaiting=Model)` | Gate waiting for input — walk paused, persisted in state store |

**Session precondition cache:** precondition results are cached within a session
(keyed by command string) to avoid re-running the same check multiple times.

**R10a:** truthy guard results AND with staleness (the `satisfied` path still checks
fingerprint freshness before skipping).

## 5. Per-Scope Records

Keyed `(scope_id, job_name, args_hash)`. One record type serves four consumers:

1. **Replay-skip on resume** — a completed step in this scope does NOT re-run
2. **Branch-choice recording** — a chosen `ConditionalEdge` key is recorded on first
   evaluation and *read* on replay (determinism: a non-deterministic condition must
   not change branches between pause and resume)
3. **Persistent `run="once"` / `"when_changed"` dedupe** — scope-/session-keyed,
   mechanically distinct from fingerprints
4. **Epilogue `FromJob[step]` injection** — step return values available to the
   workflow's epilogue body

## 6. History — two sources, one command

The ring buffer in `fresh.json` is **gone** (`durable-run-layer`/T3b). It held two kinds
of record under a `namespace` tag, and they went in opposite directions:

| namespace | now comes from | why |
|---|---|---|
| `job` | **derived** from `runs.json` via `app/_run_view.job_history` | the run log already recorded the same runs, plus the nested ones, plus who invoked them — the ring was a poorer copy of a subset |
| `shell` | `_primitives/shell_history.py`, its own file | a command typed in shell mode was never a run; the log has nowhere to put one |

`func builtin history` reads both and merges them newest-first on `at`. Its `--namespace`
flag is unchanged, and so is the rendering — the split is invisible to the caller.

**The launch rule moved, not changed.** "Only what the user launched" — `invoke_depth == 0`
plus the items of a top-level parallel batch — used to be applied when *writing* the ring.
It is now applied when *reading* the log, in `_run_view._is_a_launch`, which is possible
because both of its inputs (`surface`, `invoke_depth`) are in the run record.

**Argument values are still never stored** — only `args_hash`, so a record identifies a
run without persisting its inputs.

The bound moved with the data: the ring's 200 is gone, and history is now capped by
`RUNS_LIMIT` (500), the one cap that has to hold anyway.

## 7. `func builtin why` / `--explain`

Shared verdict renderer:

```
$ func builtin why build

build
  platforms  ✓ linux · aarch64→✓ · x86_64→✓ · win32→skip
  preconditions  docker: ✓ · venv: ✓
  status  test -f dist/app.whl → exit 1 (not satisfied)
  fingerprint  src/**/*.py: 3 files changed since last run (a.py, b.py, c.py)
  deps  lint ✓ fresh · test ✗ stale → will run first
```

`--explain` on any run prints the same verdict per node as it schedules.

## 8. `func builtin data clear`

- Clears **derived** runtime state: fingerprints, session preconditions. Not history —
  it no longer lives here (§6)
- **Keeps workflow scopes**, and says how many it kept. A scope is a run somebody is
  waiting on, not a cache; discarding one is a separate decision
- `--scopes` also discards scopes, **moving the file aside** rather than deleting it, and
  reports where it went. This is also the escape hatch from a scope file that cannot be
  read, so it never reads the file first
- Does NOT touch the discovery cache; `func cache clear` does NOT touch state
- `func builtin data show` reports both files, their counts, and the scope format
  version. On an unreadable scope store it prints every other statistic, renders the scope
  line as the fault, and exits 2 — it is the command people run to find out what is
  wrong, so it diagnoses rather than stonewalls

## 9. The document store, honestly described

`DocumentRuntimeStore` (`_primitives/document_store.py`) is what the engine's `RuntimeStore`
resolves to when no storage plugin offers anything better: the documents this page describes,
wrapped in the persistence ports. It declares what it can actually promise, as data, in
`DOCUMENT_PROFILE` (`_primitives/document_store.py:135-153`; the comment above it, `:88-133`, is
the field-by-field authority):

```python
DOCUMENT_PROFILE = StoreProfile(
    name="documents",
    cross_aggregate_atomicity=False,
    fencing="cross-process",
    multi_process=False,
    multi_machine=False,
    durable_outbox=False,
    versioned_migrations=False,
    interactive_transaction=True,
    remote=False,
    max_document_bytes=None,
    offline_capable=True,
    description=(
        "JSON documents on the project's StoreSubstrate — the filesystem by "
        "default, and the only store that works with no network. Values are "
        "the matrix's filesystem column; a stronger substrate is "
        "under-declared, never over-declared."
    ),
)
```

Nothing probes this at runtime. Boot reads it and refuses rather than degrades when a feature
needs a capability the selected store does not have (`RuntimeStoreCapabilityError`), which is the
difference between a documented limit and a surprise at hour three.

**Nine of the ten measured values are the *filesystem* column of
[`substrate-capability-matrix.md`](substrate-capability-matrix.md) (`:79-88`), read row by row.**
One is deliberately weaker than that row, and it is the field worth knowing about:

- **`multi_process` is `False` while the matrix reads `yes · real`.** The matrix measured
  `JsonFileSubstrate`, whose compare-and-swap really is cross-process. This profile also covers
  `RunStore`, which does **not** compare-and-swap: its `_mutate` is a locked read-modify-write
  ending in `write(self._key, stamp_runs(envelope))` with no `expect=`
  (`_primitives/run_store.py:189-192`, and `batch` at `:204-208`). Its only protection against a
  second process is the advisory lock, which gives up after ten seconds and is a no-op without
  `fcntl`/`msvcrt`. So a run record *can* be lost — deliberately, because a run record is history
  rather than an in-flight run. One value covers three stores and takes the weakest, and
  `ScopeStore` and `ScopeStateStore` would each support `True` on their own.
- **`fencing` is `"cross-process"`** (matrix `:80`), because both of this store's refusal grounds
  are read off disk rather than held in memory: the generation is checked against the lease in the
  loaded envelope, and every write is `write(..., expect=revision)` regardless of any local hold.
  A stale lease holder **in any process** is refused; a caller with no hold at all is the
  documented intent, not a gap.
- **`durable_outbox=False`** means there is no outbox document here, so an effect writer that is
  reached anyway refuses with `NotImplementedError` (`_primitives/document_store.py:786`) instead
  of dropping the intent. The writer is not supposed to be reachable: a store that declares no
  durable outbox does not run the outbox suite, and does not get selected by a feature that needs
  one.
- **`cross_aggregate_atomicity=False`** means two documents have two locks and cannot roll back
  together, so a unit that spans two aggregates is **refused on commit** with
  `CrossAggregateRefusedError` (`_types/errors.py`), naming both, having written neither. Applying
  it in parts would be the same defect under a new name.
- **`interactive_transaction=True`** is a local lock, not a protocol promise, and
  **`versioned_migrations=False`** is because this backend has no schema version at all: the
  tables and their runner arrive with sqlite-runtime-provider. **`offline_capable=True`** is the reason it is the
  default store — the only one that works with no network.

The port carries the fence as **values**, not exceptions: losing a claim is a `Conflict` the caller
branches on. `ScopeStore.claim_scope` raises `LeaseHeldError`, and
`_DocumentWorkflowWriter.claim` (`_primitives/document_store.py:509-515`) translates it, re-reading
the lease to fill `held_by` and `held_generation`. The translation **drops the expiry the exception
carries** — the produced `Conflict` has no `held_until`, so a refused caller learns who holds the
scope and at which generation, not until when. [`workflow-walker.md`](workflow-walker.md) §10 covers
what that means for someone reading a refused walk, and what they can do instead.

This backend is `# TRANSITIONAL(runtime-persistence-ports/T7)` and says so at its class: a declared middle man over
these three stores, existing so the ports could land before sqlite-runtime-provider's `SqliteRuntimeStore`. It adds
nothing of its own beyond the profile, the buffering transaction and the refusal at the crossing.
sqlite-runtime-provider removes it, and then §8 of this page goes back to describing the only state store there is.
