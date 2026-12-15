# ADR-048: A run owns its prompts

**Status**: accepted
**Date**: 2026-12-09
**Deciders**: maintainer

## Context

A `live: Live` job run as `func <job>` asked every prompt through the stdout
surface's own one-line `console.input()` and handed the job the raw text: a
select answered `2` returned `"2"`, a secret was echoed, Ctrl-D returned the
default labelled `cancelled`. The kernel's stdin fallback decided the same
meanings a second, different way, and `Prompt.ask`'s no-owner path a third.

Who could answer was decided from process-wide state: the router probed
`sys.stdin` and `sys.stdout` on every call. That made three things wrong at once.
A run under `--emit-format json` asked on stdout, beside its document. A run that
arrived over HTTP or MCP could be answered by a terminal the server process
happened to own. And a surface pushed for one run's window — the stdout surface,
a job-owned app, the TUI panel's live zone — answered any run, including an
unrelated concurrent one.

## Decision

**One answer table.** `_primitives/prompt_answers.py` is the meaning of every
intent (typed, empty, cancel, timeout, no owner), and `_primitives/plain_prompt.py`
is the plain terminal presentation over it. The stdout surface and the stdin
fallback both delegate to them; `rc.prompts.ask` returns the table's response
unchanged. `validate_request` is the one place an invalid choice default is
refused (`ValueError`, before anything is drawn or read). On a multi-select,
Enter accepts a declared default and an explicit select-none returns `[]`; the
plain presentation spells that `-`, and other presentations provide their own.

**An interaction grant on the request.** `RunRequest.interaction` carries an
`InteractionGrant(terminal, lineage)`: whether this run may ever ask at a
terminal, and an opaque identity shared by the root run and everything nested
under it. `_types/run_request.resolve_interaction` resolves it from the door's
declared `prompt_authority` (`terminal`, `headless`, `inherit`), at the door and
again in `engine.run`. Every rule only lowers: a carried grant and the ambient
grant of a run active in the same context are intersected with the door policy;
nested doors take only the explicit request's grant. The ambient grant is a
`ContextVar` set and reset by token inside `engine.run`, so `asyncio.to_thread`
sees the parent's grant and a thread-pool worker gets its grant from its request.
The grant is outside equality, the hash, `repr` and every wire payload.
`functualize.app.utils.with_interaction` is the public reach for doors that must
bind a surface before the run starts.

**Routing by the run.** `active_collector(app, request)` and
`active_live_zone(app, request)` select with the asking run's request. A pushed
surface answers or hosts `Live` only for runs of the lineage it was pushed for
(`push_surface(surface, *, lineage)`); registered collectors stay app-level. A
terminal-dependent collector is eligible only when the grant is terminal-eligible
and both streams of the run's pair are terminals — stdin with stdout, or stdin
with **stderr** under `json`/`ndjson`, where it must also show through
`prompt_output` that it presents on stderr. The fallback is built per call on the
run's pair. A request of `None` means headless collectors only.

**One terminal owner.** Eligibility is not ownership. Every terminal-dependent
selection is returned wrapped: validate, claim the app's `TerminalOwner`, collect,
release. The owner is an in-app single flight plus, on POSIX, a non-blocking
exclusive `flock` on a fresh open of the terminal device, so two apps — or two
processes — on one terminal exclude each other with no Python-global registry. A
second prompt while one is open resolves at once as *terminal busy with another
prompt*; a terminal that cannot be claimed at all is refused. On Windows there is
no device lock: the supported boundary is one application per process prompting
at a time.

**Machine stdout stays the document.** Under machine formats the stdout surface
draws on stderr, and its Rich `Live` redirects stdout only when it draws there.
A process emitting a machine document must not also run concurrent normal-format
runs that write stdout themselves; event-only concurrency is supported, because
`--emit-format` is per invocation, nested runs inherit it, and every framework
surface of the invocation is on stderr.

## Consequences

- The direct CLI, the TUI handoff and an embedder's `app.execute` answer with the
  same values; the legacy inline plugin keeps its normal-format eligibility and
  is excluded under machine formats by the stream rule alone, never by name.
- `stdout_live_session(app, descriptor, *, request)` takes the run's request;
  doors build the request first, open the surface from it, and run the same
  object.
- A terminal that passes the TTY check but cannot be claimed is refused through
  the no-owner contract. On the missing-config path the user sees the typed
  missing-value error rather than the validation panel; exit status 2 and an
  unread pipe are unchanged.
- The device lock also serializes prompts of separate processes sharing one
  terminal (two background `func` jobs): the second is busy instead of
  interleaving reads.
- `JobExecutionEngine` grew by five lines; `FunctualizeApp` did not grow (the
  push/pop bodies live in `_app/impl.py`).

**Surviving smells, declared.**

- *Duplicate code (transitional):* the legacy inline plugin fallback and the
  `TextualApp` modal keep their own per-intent logic until the host-routing work
  retires them.
- *Divergent change:* event fan-out stays app-wide while prompts, input and
  `Live` are lineage-scoped; events carry no run identity yet.
- *Duplicate code (forced by layering):* the alignment of `_surface_stack` and
  `_surface_lineages` is written in `_app/impl.py` and again in
  `_engine/surface_routing._pushed`, because `_engine` may not import `_app`.
  Each copy names the other; a change to how lineages are stored changes both.

## Alternatives rejected

- *An engine registry keyed by run id* — loses unrecorded runs (`run_id is None`)
  and couples lookup to record creation.
- *A thread-local stack beside the run log* — leaks between asyncio tasks and
  misses `asyncio.to_thread`, where the worker would get a fresh terminal grant.
- *Recomputing authority from `request.surface`* — nested doors cannot see their
  root, so an HTTP job's `rc.invoke` child could read the server's terminal.
- *A per-intent capability declaration or name checks for collectors* — a
  negotiation framework the eligibility decision explicitly excludes.
