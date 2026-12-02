# ADR-050: The Host That Owns the Terminal Answers the Prompt

**Status**: accepted
**Date**: 2026-12-02
**Deciders**: maintainer (shape approval 2026-11-30; plan review answers Q1 → a, Q2 → a, Q3 → a, 2026-12-02)
**Builds on**: [ADR-001](001-surface-architecture-collapse.md), [ADR-048](048-a-run-owns-its-prompts.md)
**Renumbered**: drafted as ADR-046 on 2026-12-02; renumbered and reconciled with ADR-048 on 2026-12-23, when this work was rebased onto it.

## Context

Who answers `rc.prompts.*` depended on which plugins were installed, not on which
host owned the terminal. `_engine/surface_routing.active_collector` already ranks
"the window that pushed itself" above "a registered collector" above "the TTY-gated
stdin fallback", but the hosts never stood on that ladder:

- the direct CLI pushed nothing unless a `StdoutSurface` live zone was wanted, so a
  prompt fell to the only registered collector in production — the separately
  distributed `functualize-inline` plugin, whose widgets never rendered
  (`App.__init__(inline=True)`; Textual takes `inline` on `run()`) and whose
  fallback called `input()`;
- the inline TUI had no collector at all, so a PANEL job's prompt either started a
  second Textual app from a worker thread inside the running TUI or read stdin while
  Textual owned the screen;
- the TUI's STDOUT handoff used a narrower predicate than the direct CLI's two
  dispatch paths, so one job got two different collectors depending on the door.

Five classes carried their own meaning of each `PromptIntent`, and they disagreed.

## Decision

ADR-048 made a run own its prompts: a pushed surface answers only runs of the
lineage it was pushed for, `active_collector(app, request)` chooses for the
asking run, and every terminal-dependent selection is arbitrated by the app's
terminal owner. It left the hosts themselves for this decision ("the legacy
inline plugin fallback and the `TextualApp` modal keep their own per-intent
logic until the host-routing work retires them"). This is that work.

1. **A host attaches a collector for its window.** Whatever owns the terminal for a
   run pushes its collector bound to that run's lineage and pops it in `finally`:
   - the direct CLI (cold and warm dispatch, and the TUI's STDOUT handoff) through
     one decision, `functualize.app.adapters.surface_gate.terminal_host`, opened
     from the run's own request — a `StdoutSurface` zone, an inline Textual
     prompt, or nothing when the run may not ask at a terminal;
   - the inline TUI, for a PANEL run, through a `functualize.ui.PromptDock` mounted
     in its own layout;
   - a job-owned `TextualApp`, through `TTY.run`, as before.
   The innermost window answers.
2. **The ladder is ADR-048's.** `active_collector` is not changed: pushed surfaces
   of the run's lineage → registered collectors → the kernel fallback on the run's
   terminal pair → nothing. This decision puts the hosts on that ladder. A
   registered collector answers only when no host attached a collector for the
   run, so an embedder's dialog or a test recorder still works and can never
   pre-empt a host. The inline collector is terminal-dependent and presents on
   stderr, so it is arbitrated by the terminal owner and stays eligible under a
   machine format; the PANEL dock draws inside the TUI, like the panel's live
   zone, and is not.
3. **One meaning per intent.** `_primitives/prompt_answers.py` (ADR-048's table)
   maps every presentation's raw result to a value and source; the plain prompt,
   the inline widget, the dock and the modal all call it. A host showing one
   prompt refuses a second concurrent one as *busy* rather than stacking it.
4. **New public names.** `functualize.ui.PromptDock` (a Textual widget that is a
   `PromptCollector`, rendering prompts inside any layout — `_cli` may only use
   public names, and the TUI needs it), `functualize.ui.inline_prompt_session(app,
   *, request)` (attaches the direct-CLI inline collector for that run, the way
   `stdout_live_session(app, *, request=...)` attaches the zone), and
   `functualize.app.adapters.surface_gate.terminal_host(app, descriptor, request,
   *, uses_live)` (the one door decision). Each has an `examples/` caller.
5. **`functualize.ui` → `_primitives` at runtime.** The inline widget, the dock and
   the modal import `_primitives.prompt_answers` and `_primitives.plain_prompt`, as
   the `StdoutSurface` already does since ADR-048. Public → internal is the
   direction `functualize.plugin` already re-exports through; the reverse stays
   forbidden by the *internal never imports public* contract.
6. **Machine output formats.** Under `--emit-format json` / `ndjson` a prompt draws
   on stderr, never stdout, and terminal ownership is judged on stdin and stderr
   (ADR-048), so `func <job> --emit-format json > out.json` at a terminal still
   asks — inline, because the inline collector shows that it presents on stderr.
7. **`functualize-inline` is retired.** Its prompts are built into
   `functualize[cli]`. The workspace keeps a code-free tombstone directory, marked
   `TRANSITIONAL(retire-after-tag)`, so the next core release publishes one final
   `7 - Inactive` version that depends on `functualize[cli]`; the first commit after
   that tag deletes it. The plugin loader skips the retired distribution's entry
   point and logs once, because an old copy left installed would answer whenever no
   host owns the terminal and its `input()` fallback could block a piped run.

### Answers recorded at plan review (2026-12-02)

- **Q1 → (a).** The retired distribution name stays in core's loader guard
  (`_plugins/loader.RETIRED_DISTRIBUTIONS`) until `1.0.0`; it is deleted in the 1.0
  cleanup, not earlier.
- **Q2 → (a).** `_cli/tui/app.py` `FunctualizeInlineTUI` is not grown by this
  change; the dock is mounted at run time by `_cli/tui/panel_prompt.py`. Splitting
  the class is a separate refactor.
- **Q3 → (a).** The three public names above and the `--emit-format` stderr rule are
  approved as written.

## Consequences

### Positive

- Routing follows terminal ownership; installing or removing a plugin no longer
  changes who answers.
- One table of intent meanings; a disabled choice is never returned by any
  presentation, and a timeout returns the default everywhere.
- A headless run never reaches `input()` and never starts a Textual app.

### Negative

- `functualize.ui` grows two public names.
- The loader carries a hard-coded distribution name until `1.0.0`.

### Neutral

- The gate strategy and the agent step read the same ladder and need no change.

## Alternatives Considered

| Alternative | Pros | Cons | Why rejected |
|-------------|------|------|-------------|
| Rewrite `active_collector` around a terminal-owner registry | One explicit owner object | A second registry in a module three consumers share; more state | The ladder already encodes the rule; the hosts were not standing on it. ADR-048 later added a per-app terminal owner that *arbitrates* the ladder's choice without replacing it |
| Repair the `functualize-inline` plugin in place | No core change | A registered plugin cannot know which host owns the terminal for a run | Routing per host is a core concern |
| Widget embedding — jobs mount their own widgets in the host TUI | Rich UI inside panels | ADR-001 §Alternatives: worker-thread marshaling on job authors; a crashed job takes the host down | Still rejected: the **host** renders a `PromptRequest`; no job code mounts a widget |
| Push the public `PromptModal` on the inline TUI for PANEL prompts | No new widget | Hides the panel the prompt is about; the thread bridge would be copied into `_cli` | `PromptDock` renders in place and shares the bridge |

## References

- `src/functualize/_primitives/prompt_answers.py`, `src/functualize/_primitives/plain_prompt.py`
- `src/functualize/ui/prompt_dock.py`, `src/functualize/ui/_inline_prompt.py`
- `src/functualize/app/adapters/surface_gate.py` (`terminal_host`)
- [ADR-048](048-a-run-owns-its-prompts.md) (lineage, interaction grant, terminal owner)
- `src/functualize/_plugins/loader.py` (`RETIRED_DISTRIBUTIONS`)
- `contributor/architecture/interactivity-model.md`
