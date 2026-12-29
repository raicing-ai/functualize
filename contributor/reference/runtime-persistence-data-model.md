# Runtime Persistence Data Model Reference

**Audience:** contributors working on runtime storage, the persistence ports, or workflow resumption.
**Status:** the state machines are the rule and the stored writers enforce them; the normalized
tables and the SQL that carry them **landed** in the relational provider (`sqlite-runtime-provider`,
revision `0001`), and the `sqlite` store remains an opt-in selection (`runtime_store.url`) beside the
built-in document backend.

Migrated from the data-model chapter of the `runtime-persistence-engine-owned` research study
(`06-data-model.md`, written 2026-09-24 at commit `93ecd18`). That research tree does not reach
`master` under the standing merge rule (`.spec/CONSTITUTION.md` § *VCS*; the 2026-09-22
`research-artifacts-cleared` decision), so the study's durable half lives here.

**How to read the tenses.** §1's machines are **landed**: the four tables with their absorbing and
evictable sets are data (`_types/lifecycle.py`, no logic), `_primitives/transitions.py` refuses a
pair no table carries, and every stored writer calls it — `ScopeStore.set_scope_status` (`SCOPE`),
`RunStore.open_run` for the run's creation edge, and `RunStore.close_run` (`RUN`) for its moves. §2's
tables are no longer a target: the shipped revisions create them name for name — `0001` the tables,
`0002` the step record metadata, `0003` the step attempt record, `0004` the interaction
provenance, the decision pair and the delivery claim — and §5's fence is the predicate the
relational writer actually runs
(`_transaction.py`'s `fence_sql`). What runtime-persistence-ports landed is the vocabulary and the ports that
carry them (`_types/persistence.py`), the honest `StoreProfile` of the document backend
(`_primitives/document_store.py`), and the first transition that went
through the port — the walk's claim, which since sqlite-runtime-provider is one of the walk's own commands rather than
the only one (`contributor/adr/033-the-walks-scope-io-goes-through-the-selected-store.md`). runtime-schema-migrations landed the machines, the check and the retention policy;
sqlite-runtime-provider landed the tables, the migration runner and the relational retention statement (§7, §6).
Anything below that reads as present tense has been re-read against the tree at `71b423a7`; a
still-forward-looking item says so.

## 1. State machines, before any table

Tables first and transactions second is the wrong order for this codebase: there was no agreed answer
to *which transitions are legal*. Measured at the ports merge (`03fbb64`), scope status was assigned
at **thirteen production call sites across five modules** and validated in none — four of the
thirteen through `DocumentRuntimeStore`, nine by reaching `ScopeStore.set_scope_status` directly —
in **five** vocabularies (`WalkState`, `TERMINAL_SCOPE_STATUSES`, `LIVE_STATUSES`/`TERMINAL_STATES`,
`_SCOPE_STATUS_FOR`, and the status literals in `_primitives/document_store.py`). A schema built on
top of that would have encoded the confusion in DDL.

It is answered now, and answered once. The four machines below are data in `_types/lifecycle.py`;
`_primitives/transitions.py` holds the refusal that reads them; the writers that store a scope status
and a run status call it — the run's creation edge included — and the SQL in §5 restates the tables
rather than deciding them.
`tests/types/test_lifecycle_tables.py` keeps a table from naming a state its own vocabulary does not
have, and `tests/primitives/test_transitions.py` sweeps the whole product ``(states ∪ {None}) ×
states`` per machine rather than a hand-written list of moves.

### 1.1 Attempt

One execution of one job body. `Attempt` is new — there is no attempt record today, and a retry
overwrites in place.

```
                  ┌──────────┐
                  │ RUNNING  │◄── start_attempt
                  └────┬─────┘
          ┌────────────┼────────────┬──────────────┐
          ▼            ▼            ▼              ▼
     ┌─────────┐  ┌────────┐  ┌──────────┐  ┌───────────┐
     │SUCCEEDED│  │ FAILED │  │ SKIPPED  │  │ CANCELLED │
     └─────────┘  └───┬────┘  └──────────┘  └───────────┘
                      │ retryable, attempts remain
                      └──► a NEW attempt row, same run_id
```

Terminal in every case. A retry never mutates a terminal attempt; it inserts the next one. That is
what makes "how many times did this fail before it worked" answerable, which it is not today.

**Landed:** `StartAttempt` / `FinishAttempt` as commands and `Attempt` as an outcome
(`_types/persistence.py`), with a retry inserting the next attempt and never mutating a terminal
one. **Forward-looking:** nothing renders an attempt sequence yet — `Attempt` is vocabulary, and
what a twice-failed-then-succeeded run shows a user is D-6, which needs its own ADR.

**Δ from this chapter's own tables: the document backend stores no attempt row.** `Attempt` is a
port value and `FinishAttempt` a command, but the document backend's `finish_attempt`
(`_primitives/document_store.py:464-465`) appends the command and writes no attempt row, and no run
record carries an independent one. The nested `attempts[].status` such a run log does hold
(`_primitives/document_store.py:932`, `:959-970`) is not that row: `FinishAttempt.status` speaks the
run-outcome vocabulary (`running`, `success`) while `ATTEMPT` is `succeeded`, so the nested value
records what the run ended as, and `_finish_attempt` never transitions the attempt machine.
`ATTEMPT` is enforced by the relational writer — `_run_sql.py` calls
`require_transition(ATTEMPT, …)` on the opening edge (`:84`) and again when an attempt settles
(`:138`, `:151`) — while the document backend writes no attempt row at all, so there the machine is
exercised directly by `tests/primitives/test_transitions.py`.

### 1.2 Run

The logical unit a user asked for. Holds one or more attempts.

**Δ — the vocabulary is adopted, not invented.** The four-state line this chapter used to carry
(`RUNNING → SUCCEEDED | FAILED | CANCELLED`) is a *projection* of the stored set, not the set. The
run machine is `RunStatus` (`_types/enums.py`), adopted as-is; only its state set is derived from
that enum rather than declared here, lower-cased, because the lower-cased text is what the store
writes.

| From | To | Trigger |
|---|---|---|
| absent | `running` | start run — `RunStore.open_run` |
| `running`, `blocked`, `skipped`, `unknown` | any state | whatever ends the run — `RunStore.close_run` |
| terminal — `success`, `failure`, `cancelled`, `timeout`, `refused` | — | refused: `IllegalTransition` |

A run opens at `running`, and every state that has not finished may move to **any** state: a run is
reported by what ends it, and the set it may end as is the whole vocabulary. `RunStatus.terminal` is
the absorbing set — one definition, because two copies of that set had already drifted apart once.

The run's status is derived from its last attempt plus its cancellation flag. It is stored anyway,
because deriving it on every history query means joining every attempt.

**Landed.** The machine has two call sites. Creation is `RunStore.open_run`
(`_primitives/run_store.py:237`), which accepts an absent status or an explicit `running` and refuses
every other value — `success` included, because opening a run is not closing one — before it writes,
so a run cannot be stored in a state the table never named and a refused open leaves the file as it
was. The producers that reach creation are the two opens — `_engine/executor.py:973` and
`_primitives/document_store.py:923` — and neither passes a run-level status, so creation takes the
table's default `running` edge.

The closes are the other half of the census: `RunStore.close_run` (`_primitives/run_store.py:265`)
reads the current value inside the batch it is already writing — so the check audits the write rather
than a stale pre-read — and the three producers that close a run — `_engine/executor.py`'s failed path
(`:1096`), its finished path (`:1108`) and `_primitives/document_store.py`'s close (`:980-982`) — each
supply the status they are moving to, which is why none of them takes the creation edge. A run the
store never opened is ignored rather than refused (the log is an observation, and a writer that
crashed between opening and closing has already said so), which is why the absent-record edge is not
what saves that path.

### 1.3 Workflow scope

The aggregate every other row hangs off, and the status an operator reads to answer "what is this
run doing?". The machine is **landed** — `SCOPE` in `_types/lifecycle.py`, transcribed from this
section — and its one stored writer now refuses a pair the table does not carry.

```
   (absent) ──claim──► RUNNING ──suspend (gate)──► BLOCKED ──resume (gate)──► RUNNING
                         │  │
                         │  ├── complete_step reaching END ──────► COMPLETED
                         │  ├── complete_step, terminal failure ─► FAILED
                         │  ├── complete_step mid-walk ──────────► RUNNING   (self-edge)
                         │  └── cancel ──────────────────────────► CANCELLED
                         │
                         └── resume, from COMPLETED or FAILED: a retry, stamped RUNNING

   CANCELLED is absorbing — nothing leaves it.
   A completed scope's end-of-walk stamp fires twice, so COMPLETED ──► COMPLETED is a legal pair.
```

Legal transitions, exhaustively — the table `IllegalTransition` is raised against:

| From | To | Trigger | Guard |
|---|---|---|---|
| absent | RUNNING | `claim` writing a blank record, then the entry stamp | none |
| RUNNING | RUNNING | every entry's stamp (a resumed walk included), and `complete_step` mid-walk | holds current generation |
| RUNNING | BLOCKED | `suspend` at a gate the walk cannot resolve inline | holds current generation |
| RUNNING | COMPLETED | `complete_step` reaching END | holds current generation |
| RUNNING | FAILED | `complete_step` with a terminal failure | holds current generation |
| RUNNING \| BLOCKED | CANCELLED | `cancel` | holds current generation **or** explicit force |
| FAILED \| COMPLETED | RUNNING | `resume` — a retry re-enters the scope | `resume` refuses only `cancelled` |
| BLOCKED | RUNNING | `resume` | an ACCEPTED input request exists |
| COMPLETED | COMPLETED | the end-of-walk stamp, which fires twice | — |

Everything else is refused, and it is worth knowing exactly what "everything else" is, because four of
them used to be produced: every pair out of `CANCELLED` (5), the two unlisted self-edges
(`BLOCKED → BLOCKED`, `FAILED → FAILED`), the two from a closed scope into `CANCELLED` — `cancel`
refuses a non-live scope (`app/_workflow_control.py:401-405`), so `cancel` reaches only `RUNNING` and
`BLOCKED` — the two out of `COMPLETED` into `BLOCKED` and `FAILED`, and the four in the next
paragraph. A self-edge is legal only where the table lists one. The **Guard** column is the caller's,
not the store's: `set_scope_status` checks the pair and nothing else, and holding the generation is
what makes the lease arm true (§5).

**Four transitional edges were removed, not declared legal.** `blocked → completed`,
`blocked → failed`, `failed → completed` and `failed → blocked` each had a producer at `03fbb64`,
and each producer was a defect rather than a transition. The resumed branch of `FrontierWalk.start`
left the old status in place, so a walk that resumed and then finished wrote `COMPLETED` over a
record that still said `blocked` — and every removed pair was a trace of that one gap. Two more
producers went with them: `blocked → blocked`'s only observation was a direct test setup, because the
port-side scope-status writers in `_primitives/document_store.py` have no production caller at all and
the one production transaction call in that backend (`claim`) writes no status; and the
inline-resolved gate's write-ahead parked a live walk by stamping `BLOCKED` on its way to resolving
the gate. Decision **D2 = 1** is the fix — *every entry into a walk stamps `running`*, first entry or
resume — and the gate slot now goes through `record_gate`, which writes the gate without the
`BLOCKED` stamp.

**Two transitional edges remain, and they are marked as such.** `failed → running` and
`completed → running` carry `# TRANSITIONAL(workflow-persistence-atomic)` beside them in
`_types/lifecycle.py`: when that step lands, a retry may mint a fresh attempt instead of re-entering
the scope, and both edges go with it.

**Absorbing and evictable are different questions, and the old four-state diagram conflated them.**

| Set | Members | The question it answers |
|---|---|---|
| absorbing | `{cancelled}` | what `IllegalTransition` protects — nothing leaves it |
| evictable | `{completed, failed, cancelled}` — the document backend's `TERMINAL_SCOPE_STATUSES` | what a retention cap may drop (§6) |

They coincided under the four-state diagram, and D1 = A separated them: `completed → running` is
reachable through a plain `resume`, so a completed scope is evictable and is no longer absorbing.
`TERMINAL_SCOPE_STATUSES` is now *derived* from `SCOPE.evictable` rather than written out beside it,
and its comment says what the set means now — a cap may drop these, not "a scope can never leave
this" — because the second question is `SCOPE.absorbing`'s and only `cancelled` answers it. The name
is kept for its callers. "Terminal" is deliberately not used as a scope's word — it names the run
machine's absorbing set (§1.2), which is a different claim about a different row.

Two things that table settles which the code used to leave open, and where each stands:

- **A pair outside the table is refused at the write.** **Landed:** `ScopeStore.set_scope_status`
  (`_primitives/scope_store.py:415-421`) reads the current value inside the batch it is writing and
  assigns `require_transition(SCOPE, scope["status"], status)`, so a `completed` scope can only go to
  `completed` or back to `running` (the retry edge) — not to `failed`, `blocked` or `cancelled`.
  What the pair rule does not check is the *generation*: that arm is structural in the relational
  store, where every `scope_state` statement carries the fence (`_transaction.py`'s `fence_sql`
  sub-selects the parent `workflow_scopes.lease_generation`).
- **Cancel requires the generation or an explicit force.** **Landed in behaviour (runtime-persistence-ports/T16):** the
  cancel takes its claim with `force=True` and the claim is deliberately uncaught
  (`app/_workflow_control.py:421-437`), so a claim that fails propagates and the cancel is
  **refused** instead of writing a status the running walk's own `COMPLETED` then overwrites.
  `force` is what skips the hold (`_primitives/lease.py:222-226`), and cancelling is one of the two
  verbs allowed to use it — the other is an explicit `reclaim`.

`stalled`, `waiting`, `ready` and `abandoned` remain **derived for display only**
(`app/_workflow_view.py`) and are never stored. Keeping that split matters: they are functions of the
lease clock, and storing a clock-derived value is how the lease bug described in `_primitives/lease.py`
gets reintroduced.

### 1.4 Input request (gates)

```
   OPEN ──► ACCEPTED ──► CONSUMED
     │
     ├──► CANCELLED
     └──► EXPIRED
```

**Δ — this status is derived, never stored.** In the document backend there is no request row: the
gate→`InputRequest` projection reads `consumed_at` for `consumed`, an accepted
candidate or legacy deposited payload for `accepted`, and `open` otherwise —
`cancelled` and `expired` have no document shape yet. So `INPUT_REQUEST` is not yet
enforced by a stored writer — the relational writer guards the request's `status` directly rather
than calling `require_transition(INPUT_REQUEST, …)` — and the machine is exercised directly by
`tests/primitives/test_transitions.py`. What the `(None, "open")` edge means for a legacy record is
deliberate: absent is a state, so an unstatused gate record cannot jump to `consumed` without passing
through `open`.

**Landed at the port on the document backend:** `InputRecorder` mints a `request_id` when the walk
opens a gate; the same identity survives answer and resume. Ladder and submitted answers append
candidates with their source, ordinal and evaluation (`accepted`, `invalid`, `failed`, `unavailable`,
or `not_reached`). The walk alone moves an accepted request to `consumed` through the input port;
replaying that consumption is idempotent. Reopening archives the accepted request and opens a new
one with a new ID. `deposit_gate_input` refuses a second accepted answer with
`gate_already_answered`. **Still transitional:** the document backend stores these records inside
`scopes.json`, so candidates and evaluations are not yet independently durable. The legacy
`ScopeStore.deposit_gate_payload` helper remains for old callers; it does not use the new candidate
guard. The durable interaction slice replaces this nested representation on the relational store
(revision `0004`, §2.4); the document backend keeps it until its own store catches up.

## 2. Schema

These are the shipped names, column for column. Revision `0001` creates every table below except the
decision pair; `0002` adds `workflow_steps.result_kind`, `result_type` and `effecting`; `0003`
adds `workflow_steps.attempt`; `0004` adds the interaction provenance and decision columns,
`input_decisions` / `input_decision_observations`, the evidence reference and the outbox claim
token. `runtime_cutover` also ships in `0001`, but its shape
belongs to the marker that records which store owns a file's runtime data
(`plugins/substrates/functualize-substrate-sqlite/README.md` § *The marker*), not to this model.
**Constraints and ownership are the contract.**

### 2.1 Runtime identity

| Table | Essential fields | Invariants |
|---|---|---|
| `schema_migrations` | `version INTEGER`, `name`, `checksum`, `applied_at` | PK `version`, append-only: one row per applied migration, its `checksum` = `sha256(sql)`; a mismatch **refuses boot** |
| `namespaces` | `id`, `project_key`, `created_at` | unique `project_key`; every runtime row references it |

`schema_migrations` is the direct answer to a substrate whose schema is never versioned. The repository
already has this pattern — `_SCHEMA_VERSION` at `_config/vault.py:132` and `_upgrade` at `:727-783` —
and the substrate plugin never got one. `_primitives/document_store.py` declares
`versioned_migrations=False` accordingly, and says so in `DOCUMENT_PROFILE` rather than leaving it to
be discovered.

### 2.2 Runs and attempts

| Table | Essential fields | Invariants / indexes |
|---|---|---|
| `runs` | namespace, id, scope_id, parent_run_id, job, surface, status, args_hash, invoke_depth, started_at, ended_at | PK (namespace, id); indexes on (namespace, started_at desc), job, scope_id, parent_run_id |
| `run_attempts` | id, run_id, attempt_no, status, started_at, ended_at, failure_code, failure_detail JSON | unique (run_id, attempt_no); index (run_id, attempt_no) |
| `run_events` | run_id, seq, type, payload JSON, occurred_at | unique (run_id, seq); **append only** |

`args_hash` only — never argument values. The run record already stores `compute_args_hash` and that
is correct: arguments carry secrets, and capturing them is a separate redaction and retention
decision. `RunView`, `RunTree` and `RunQuery` (`_types/persistence.py`) are the reader side of this
group.

**Tags.** A record in the run log also holds `group`, the job's group, and `tags`, a list of
`{name, value, from, text}` with every tag of the job (`from: "job"`) and of the start
(`from: "start"`). While the run works, `RunStore.set_live_tags` appends the tags that the job adds
with `rc.tag` (`from: "live"`, with `at`, the time in UTC); nothing else in `tags` changes after the
run opens. `run_tags` stays the start tags that have a value, and the relational `run_tags`
table (revision 5) holds the same. A tag query reads the run log on both stores, so neither the
schema nor `RunQuery` knows about it. A record without `tags` is from an older version: its job tags
are unknown, and its group is the part of the job name before the last dot.

### 2.3 Workflow aggregate

| Table | Essential fields | Invariants / indexes |
|---|---|---|
| `workflow_scopes` | namespace, id, workflow, graph_digest, status, position, lease_owner, lease_expires_at, **lease_generation** (`INTEGER NOT NULL DEFAULT 0`), created_at, updated_at, terminal_at | PK (namespace, id); index (status) for resumable; index (lease_expires_at). `terminal_at` is set when the scope enters an **evictable** status (D1) and cleared when a retry re-enters `running` — it is the only column that records when a scope stopped, so an age-based retention query has to use it |
| `workflow_steps` | scope_id, step_key, iteration, status, inputs JSON, result JSON, result_kind, result_type, **effecting** (`INTEGER NOT NULL DEFAULT 0`, `CHECK (effecting IN (0, 1))`), reusable, started_at, completed_at, **attempt** (`INTEGER NOT NULL DEFAULT 0`, `CHECK (attempt >= 0)`) | unique (scope_id, step_key, iteration); the three columns between `result` and `reusable` arrive in revision `0002`, where a pre-existing row reads back with neither `result_kind` nor `result_type` set and `effecting = 0`; `attempt` arrives in revision `0003` and counts an effecting step's in-flight tries |
| `workflow_branches` | scope_id, decision_key, chosen_target, chosen_at | unique (scope_id, decision_key); **immutable once written** |
| `scope_state` | scope_id, key, value JSON, version, updated_at | unique (scope_id, key); **every write carries the fence** |
| `scope_events` | scope_id, seq, type, payload JSON, occurred_at, run_id | unique (scope_id, seq); append only |

**`scope_state` is where a fenced write becomes structural.** In the document backend it is still a
separate JSON document with no generation column and no predicate; in the relational store it is the
table above, and every statement against it carries the held generation
(`_workflow_sql.py:294-315`), so the stale writer's write matches zero rows and cannot be forgotten
by a future contributor. That
is the same reasoning the document backend already uses at its single fencing point — one
`_mutate` seam, and `write(..., expect=revision)` on every write regardless of any local hold
(`_primitives/scope_store.py`).

Lease fields stay **on `workflow_scopes`** rather than in a `leases` table: there is exactly one
current claim per aggregate, and every transition already conditions that row.

### 2.4 Interactions and effects

| Table | Essential fields | Invariants |
|---|---|---|
| `input_requests` | id, scope_id, run_id, gate_key, generation, position, status, schema JSON, prompt JSON, created_at, resolved_at | PK `id`; partial unique (scope_id, gate_key, generation) `WHERE status = 'open'` — one OPEN request per gate per generation; the `status` column is `CHECK (status IN (…))` generated from §1.4; `run_id` and `position` (revision `0004`) are the request's causal identity — the run that opened the gate and where in the graph — so a request is attributable without reading the scope document |
| `input_candidates` | id, request_id, ordinal, source, outcome, detail, errors JSON, payload JSON, evidence JSON, created_at, resolver_class, channel, schema_id, schema_version, payload_hash, supersedes_candidate_id | append only; evaluation recorded at submission; `evidence` is nullable — a strategy rung's own record (the decision rung's `decision-evidence/1`), written only by the gate and opaque to storage, hence JSON per §3; the six columns after `created_at` land in revision `0004` and answer who answered through which channel, against which schema identity and version, the digest of the payload, and which candidate this one supersedes |
| `input_decisions` | request_id, accepted_id, policy_id, policy_version, decided_at | revision `0004`; PK `request_id` — one decision per request, refused for an already decided one; `accepted_id` references the accepted candidate; `policy_id` / `policy_version` name the policy that decided, so a policy change is visible after the fact; **append only** — a trigger aborts an `UPDATE` |
| `input_decision_observations` | request_id, position, candidate_id | revision `0004`; PK (request_id, position) — the candidate ids the decision observed, in order; index `input_decision_observations_candidate` (candidate_id); **append only**; rows cascade with the decision |
| `outbox` | id, namespace, aggregate_type, aggregate_id, topic, payload JSON, idempotency_key, status, available_at, claimed_at, claim_token, published_at, attempts, last_error | unique idempotency_key where present; index (status, available_at); `claim_token` (revision `0004`) is stamped by the claiming `UPDATE` and is the predicate `published` and `failed` are conditioned on, so a second dispatcher's acknowledgement cannot settle a row it never took — it is cleared only when a failure returns the row to `pending` |
| `artifact_refs` | id, run_id, scope_id, step_key, kind, uri, digest, size, media_type, created_at, candidate_id | metadata only — bytes live in a workspace provider; `candidate_id` (revision `0004`) links the reference to the candidate it evidences, with index `artifact_refs_candidate` and a cascade from the candidate |

`input_candidates` being append-only matters more than it looks: the public deposit path now
refuses a second accepted answer instead of replacing the first, and an invalid submission remains
readable as its own candidate. The legacy direct payload helper is the remaining exception.

**Landed at the port:** `InputRequest` carries request identity, `InputWriter` appends candidates
with recorded evaluations, and the walk is the single writer of consumption. The relational store
writes the rows above through `_run_sql.py` — `input_requests` and `input_candidates` since
revision `0001`, their provenance columns, the decision pair and the evidence reference since
revision `0004` — so on SQLite the interaction record no longer depends on the scope document. On the
document backend those same records are still nested under each gate in `scopes.json`; that store
catching up is what remains, not the schema. `EffectWriter` carries the intended effect shape, and
`EffectWriter` says plainly that recording the intent is all that happens inside the transaction —
claiming a row, calling the provider and acknowledging the result run outside it. The document
backend declares `durable_outbox=False`, so its `EffectWriter.append` **refuses with**
`NotImplementedError` (`_primitives/document_store.py:786`) rather than dropping an intent: a store
that declares no outbox does not get selected by a feature that needs one, and an unrecorded intent
is a side effect nobody can replay.

## 3. The JSON boundary

**Columns** — anything used for identity, joins, ordering, filtering, retention, ownership or a
predicate: `status`, `position`, `parent_run_id`, every timestamp, `seq`, `lease_generation`,
`lease_owner`, `lease_expires_at`, job and workflow names, `args_hash`, artifact
`digest` / `uri` / `size`, and every outbox claim field.

**JSON** — genuinely opaque payloads whose shape belongs to someone else: step inputs and return
values, gate schemas, candidate payloads, event detail not used in a predicate, provider metadata
documented as opaque.

The test, stated as a rule a reviewer can apply: **if you would ever want an index on it, it is a
column.**

## 4. Transaction catalogue

A transaction surrounds a **transition**, never a job body. Everything in the right column runs with
no transaction open.

| Transition | Commits atomically | Runs outside |
|---|---|---|
| start run | claim/ensure scope at a generation, insert run, insert attempt #1, start events | the job body |
| state batch | verify fence, upsert/delete state keys, optional state event | the caller's computation |
| complete step | step outcome, branch, position, scope status, scope events, outbox intents | notification and network delivery |
| finish attempt | attempt outcome, run outcome when terminal, final events, outbox intents | rendering, EventBus notification |
| open gate request | input request, position, scope → BLOCKED when waiting or scope → RUNNING when the ladder answers inline | collecting input or running a strategy |
| resume claim | claim at a **new** generation, scope → RUNNING | the resumed body |
| consume gate answer | accepted request → CONSUMED, issued by the walk as it feeds the payload forward | advancing the graph |
| cancel | scope → CANCELLED, terminal_at, event | anything observing it |
| lease renewal | conditional generation/owner update | — |
| dispatch effect | claim one outbox row | the provider call |
| acknowledge effect | published_at / last_error / next attempt | — |

**The walk's transitions are landed.** A workflow walk issues every one of its writes as a port
command on the selected store (`workflow-persistence-atomic`; the reasoning is ADR-033): `StartWalk` on entry, `CompleteStep`
for a node (with its first-time branch as `RecordBranch` in the same unit), `RecordStep` for a
step record that moves nothing (a step timed out on takeover, a failure routed onward, the body's
return value under `EPILOGUE_STEP_KEY`), `MoveScope` for a status and position with no step,
`RenewLease` / `ReleaseLease` for the lease, `StateBatch` for `State` inside a step, and
`EventWriter.append(type, payload, scope_id=…, generation=…)` for the walk log. The walker
emits its held generation with each event; the subscriber passes that fence to the selected
store and omits both routing fields from the stored payload. No state write is needed to route
the append. A stale event lands nothing, including when a takeover occurs before commit.
It reads back through `WorkflowReader` (`workflow`,
`step`, `steps`, `branch`, `state`) and `InputReader` (`for_gate`, and the `TRANSITIONAL(durable-interaction)`
`deposited_answer`). No module under `_engine/` reaches the legacy `ScopeStore` outside the four
allowlisted non-walk sites, which `tests/spec/test_the_walk_writes_only_through_the_port.py`
holds. Effect dispatch and acknowledgement are delivered — the delivery
contract is the subsection below.

### 4.1 The outbox's delivery contract

The two catalogue rows above — *dispatch effect* and *acknowledge effect* —
carry a contract, and it is **at-least-once with consumer dedup** (ADR-034;
`_primitives/outbox.py`, composed by `_app/effects.py`):

- **The claim is a lease, not a take.** `claim` writes a fresh
  `claim_token` and a `claimed_at` under a lease measured in seconds. A second
  dispatcher cannot see a live claim; once the lease expires, an
  unacknowledged claim is presumed dead and the intent is claimable again —
  which is how a process killed between the receiver and its acknowledgement
  gets its intent redelivered by the next drain.
- **A lost acknowledgement redelivers.** `receive` returning acknowledges
  (`published`, `published_at` set); `receive` raising reschedules
  (`pending`, `last_error`, `available_at` now plus the backoff — 5 s doubling,
  capped at 15 min). A crash after the receiver acted but before the
  acknowledgement lands leaves the claim to expire, and the intent is
  delivered **again** — the receiver must apply each `idempotency_key` once,
  which is the consumer's half of the contract and the only source of
  exactly-once anywhere in the design.
- **`attempts` and `last_error` are the diagnosis.** Each failed delivery
  increments `attempts` and overwrites `last_error` (bounded); they answer
  "why has this intent not landed?" without reading any log.
- **`idempotency_key` is unique where present.** The column's uniqueness makes
  recording the same acceptance twice one row — a gate's key is
  `gate.accepted:<request_id>`, so a reopened and re-answered gate is two
  intents under two keys, and a replayed acceptance is none.
- **A store whose profile says `durable_outbox=False` runs none of this.** It
  is never asked to record an intent, no dispatcher is built over it, and
  registering a receiver against it refuses boot at step 6.5 — the capability
  check and the profile/type agreement check keep the declaration to one
  meaning (`_app/store_selection.py`).

The drains that run delivery are in-process and synchronous: one at the end of
boot (which delivers what a dead process left committed), one after each
answer-surface commit, one after `resume`. The recovery end of this — a real
`os._exit` between commit and dispatch, redelivered and applied once — is
`tests/workflow/test_gate_outbox_recovery.py`.


**Consumption is a write on the live path.** `GateService.service` calls
`FrontierWalk.consume`, which issues `tx.inputs.consume(ConsumeInput(...))`;
the document backend records `consumed_at` under the same scope transaction
path that opens requests and appends candidates. The walk is its one writer.
The deposit, claim, and later consumption remain separate transaction units;
the claim stamps the resumed scope `running`, and consumption occurs only when
the walk feeds the accepted payload forward. `ResumeWorkflow` is a port
command with no production caller yet. Its document implementation claims and
stamps `running` without consuming; wiring the combined resume command remains
forward-looking.

### Why never around a job body

User code may block, prompt, call a network, or run for hours. Holding a transaction across it holds
locks and connections for that long, makes retries unsafe, and couples database availability to
arbitrary work duration. With `BEGIN IMMEDIATE` on SQLite it would also stop every other writer in
the database — the research measured unrelated scopes blocking each other for 3.7 s under a much
shorter hold. This rule is **landed** as the port's own contract: `RuntimeTransaction`'s docstring
states that a transaction never wraps a job body, a prompt, an agent call or any network effect.

## 5. Fencing

One conditional update, and the returned generation is the only authority:

```sql
UPDATE workflow_scopes
   SET lease_owner        = :runner,
       lease_expires_at   = :expiry,
       lease_generation   = lease_generation + 1
 WHERE namespace_id = :ns
   AND id           = :scope
   AND (:force OR lease_owner IS NULL OR lease_expires_at IS NULL
        OR lease_expires_at <= :now)
RETURNING lease_generation;
```

Zero rows updated → `Conflict`, not an exception. A second walk from the same
process is refused while the first lease is live; the prior owner may claim
again once it expires, while renewal extends a held claim without moving its
generation. Every authoritative write then carries the held
generation in its predicate:

```sql
UPDATE scope_state
   SET value = :value, version = version + 1, updated_at = :now
 WHERE scope_id = :scope AND key = :key
   AND (SELECT lease_generation FROM workflow_scopes
         WHERE namespace_id = :ns AND id = :scope) = :held_generation;
```

Three properties this buys that a best-effort scheme cannot give:

1. **A stale state write is structurally impossible** — state carries the predicate.
2. **Two claimers cannot both emerge at generation N** — the claim is one atomic statement.
3. **The owner is implicitly checked**, because a losing claimer never receives generation N in the
   first place. That is a better fix than adding owner to `check_generation`.

`fencing="cross-process"` in a profile is exactly this property. A store that cannot provide it says
so.

**Where this stands.** The measured rows of
[`substrate-capability-matrix.md`](substrate-capability-matrix.md) are the citation for each profile
value; nothing here re-derives them from vendor documentation. At `93ecd18` the fence is enforced by
`ScopeStore`'s compare-and-swap plus the lease read out of the loaded envelope, and the port carries
it as **values**: `Claimed` returns the generation a caller now holds, every scope-mutating command
carries the held generation, and losing a claim is `Conflict` — a value the caller branches on, never
an exception. `DOCUMENT_PROFILE` states this as `fencing="cross-process"`, `cross_aggregate_atomicity=False`.

One consequence of `Conflict` being a value is worth knowing before you read a refusal:
`Conflict` (`_types/persistence.py:337-346`) carries `scope_id`, `held_by` and `held_generation` and
**no expiry**, so a walk refused at the door names the holder and the generation but not *until
when*. [`workflow-walker.md`](workflow-walker.md) §10 records what that costs an operator and what
they can do instead.

## 6. Retention, including the cap nobody has costed

The scope document carries a **500-record ring cap applied on every write**, evicting only records
whose status is in the machine's *evictable* set (§1.3), and per-scope events carry a second cap of
500. A project whose 500 records are all live stays over cap permanently — the eviction is
deliberately allowed to miss rather than delete a live run, because a workflow parked at a gate is the
one record that must survive any amount of unrelated traffic.

**Δ — the three caps are one value now.** `SCOPES_LIMIT`, `EVENTS_PER_SCOPE_LIMIT`
(`_primitives/scope_format.py`) and `RUNS_LIMIT` (`_primitives/run_format.py`) each spelled `500` in
its own file; all three read one policy value, `_types/retention.py`'s
`RetentionPolicy(max_records=500, evictable_only=True, max_age=None)`, and a caller that wants a
smaller horizon constructs a policy rather than editing a constant. Which field each trim can read is
a property of the document backend, and the module states it: `scope_format._trim` reads
`max_records` and `evictable_only`; `run_format._trim` reads `max_records` only, because a run log
evicts oldest-first by ULID and carries no status clause to filter on; `max_age` is read by neither,
because a scope record has no creation timestamp and the run log orders by id rather than by clock.
`max_age` is in the shape because the relational statement applies it, and one shape for the policy
beats a second type over there.

The per-**run** event depth is the one cap that is not policy-derived: `EVENTS_PER_RUN_LIMIT` stays a
constant `200`, because it is a depth rather than a record count. `max_records` reaches the
scope-record ring and the run-log ring through their trims and the per-scope event ring through
`EVENTS_PER_SCOPE_LIMIT`.

**Landed consequence worth stating: an evicted scope cannot be retried.** `completed` is evictable
and `resume` accepts a completed scope (D1 = A), so a project that evicts one loses the retry with it
— `resume` answers `workflow_not_found`, the same answer a scope that never existed gets. Nothing
marks the difference, and this chapter records it rather than pretending the cap is lossless.

Two more consequences:

- **Migration.** Records already evicted are gone. An import must report what it found rather than
  implying completeness, and a cutover's "verify counts" step must compare against the source's
  *current* contents, not a user's expectation.
- **Landed.** In the relational store the cap is an explicit retention policy — age and
  count, applied to evictable rows by a maintenance pass — not an eviction that runs inside
  every write. Writing a step record cannot delete someone else's run. Concretely:
  `_retention.py`'s `apply_retention` deletes evictable `workflow_scopes` rows and absorbing `runs`
  rows beyond the count or older than `max_age` (the scope's `terminal_at`, the run's `ended_at`),
  cascading children in one batch; it never touches a `running` or `blocked` scope, and no step writer
  calls it. `sqlite-runtime-provider` (D3 = B) landed it as one pass at boot (step 6.5) with the
  default policy — `max_records=500`, `evictable_only=True`, and `max_age=None`, the age arm being the
  reason the policy carries `max_age` before anything reads it.

Deletion rules:

- Live and blocked scopes are never evicted by a cap.
- Deleting a scope cascades state, steps, branches, input requests and scope events in one transaction.
- `artifact_refs` cascade the **reference**; the bytes follow workspace retention. A runtime database
  deletion must not silently delete a shared blob.

## 7. Migration discipline

These are the rules the shipped runner implements — `_migrations.py` in `functualize-substrate-sqlite`,
whose `tests/test_migrations.py` is the evidence for each refusal below:

- Ordered, checksummed, idempotent at the runner level, serialized by a lock. A revision is
  `(version: int, name: str, sql: str)` and its checksum is `sha256(sql)`.
- Each revision applies in its own transaction — or its own batch, on a substrate with no `BEGIN` —
  with its `schema_migrations` row written in the same unit, so a crash leaves either both or neither.
- **Forward-only.** No down migration exists, and the recorded version is `max(version)` in
  `schema_migrations`; a rollback is a new forward revision.
- Run during boot step 6.5, **before any job can execute** — which is possible because selection now
  happens before engine construction (ADR-027, landed).
- A partially applied revision is a **boot refusal with repair steps**, never a silent continue.
- A revision that rebuilds a referenced table declares `-- migration: foreign-keys-off` on its
  first line. The runner requires a driver with the separate foreign-key migration capability:
  it disables enforcement outside the revision batch, checks `PRAGMA foreign_key_check` after the
  batch, and restores enforcement even on failure. Applying such a revision with foreign keys on
  can silently cascade away child rows while both SQLite integrity checks pass.
- Tests start from every supported historical schema, not only an empty database — today that is
  empty → `0006` (six ledger rows), a version-1 file upgraded through `0002` to `0006` with
  defaulted step metadata, a legacy documents-only file, and one **unsupported-by-design**
  historical: a pre-merge database whose revision 3 is the gate-interactions SQL (the branch-only
  spelling before the renumbering that settled step_attempt at 3 and gate_interactions at 4).
  That database is refused at boot with the renumbering named and one remedy — rebuild; the
  identical SQL is not re-ledgered from 3 to 4, because no release carried the branch-only
  numbering and no data migration shipped for it — plus the refusal cases in
  `tests/test_migrations.py`.
- `create_all()` is acceptable only for a brand-new empty database. It is not an upgrade mechanism —
  which is precisely the defect `CREATE TABLE IF NOT EXISTS` produced in the substrate plugin.
- Revision `0001` is the one that creates the schema; every later revision is an ordered upgrade, and
  the runner **refuses** on a checksum mismatch, a gap in the sequence, or a database ahead of the
  code — it never repairs by guessing.

**Landed.** The runner exists in the relational provider (`sqlite-runtime-provider`): revisions
`0001` → `0006` (`_schema/0001_runtime_schema.sql`, `0002_step_record_metadata.sql`,
`0003_step_attempt.sql`, `0004_gate_interactions.sql`, `0005_run_tags.sql`,
`0006_run_status_invalid.sql`, each frozen and checksummed) create and
upgrade the schema, `migrate()`
applies them in order during boot step 6.5 before the store is built or a job can run, and it
refuses on a checksum mismatch, a gap in the sequence, a database ahead of the code, runtime tables
with no ledger, and partial state. The document backend still declares
`versioned_migrations=False` and has no schema version at all, so none of the above runs for it — it
remains the built-in store when no `runtime_store.url` is configured. What §2's tables and the list
above were waiting for is therefore here, and the discipline binds every later revision in the
relational provider.

## See also

- [`state-store.md`](state-store.md) §9 — the document store's honest profile, field by field.
- [`workflow-walker.md`](workflow-walker.md) §4 — a resumed walk says `running` for as long as it
  walks, and what that changes for `list_scopes` and `advanceable_scopes`.
- [`workflow-walker.md`](workflow-walker.md) §10 — what a walk refused at the door reports.
- [`substrate-capability-matrix.md`](substrate-capability-matrix.md) — the measurements the profile
  fields are read from.
- `contributor/adr/025-engine-owns-transition-meaning.md`, `026-persistence-ports-need-no-new-layer.md`,
  `027-engine-construction-moves-after-config.md`, `028-storage-is-pluggable-execution-is-not.md`,
  `033-the-walks-scope-io-goes-through-the-selected-store.md`.
