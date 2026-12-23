# Spec-driven workflow

This repository specifies non-trivial work before building it. This file is the
single source of that contract; `CLAUDE.md`, the phase commands, and the hook
payloads reference it rather than restating it.

For project commands, architecture, and constraints see [AGENTS.md](../../AGENTS.md).
For the non-negotiables see [.spec/CONSTITUTION.md](../../.spec/CONSTITUTION.md).

## The contract

A feature lives in `.spec/features/<name>/`:

| File | Holds |
|---|---|
| `spec.md` | Behavior — what, not how. Acceptance criteria |
| `contracts.md` | External interfaces: signatures, payloads, declared surfaces |
| `plan.md` | BEFORE/AFTER architecture diagrams, the design skills consulted, a required `## Surviving smells` section, then technical approach, files to change, risks |
| `schema.md` | Internal types, tables (optional) |
| `research.md` | Findings (optional; never a gate) |
| `tasks.md` | Atomized tasks, ending in a `## Task Dependency Graph` JSON wave list |

Those are produced by `/agentic-specify` and `/agentic-plan`, and executed by
`/agentic-execute` against a fixed context anchor: six workflow files plus the feature's own
`spec.md`, `plan.md`, `schema.md`, `contracts.md` and `matrix/**`, and never another feature's specs. `/agentic-verify`
closes the feature.

Planning or executing non-trivial work here means producing those artifacts and
running the phases — not ad-hoc edits.

## What is mechanically enforced

**Modifying `src/functualize/**` or `plugins/**/src/**` requires an existing
`.spec/features/*/tasks.md` carrying a parseable `## Task Dependency Graph`.**
A `PreToolUse` hook denies the write otherwise, and the
`contract-diff-carries-task-graph` check refuses the pull request otherwise.

Two checks carry one rule, one at each end of a change, because neither end can
see the other:

| Where | What it decides | What it cannot see |
|---|---|---|
| `.claude/hooks/spec_gate.py`, write time | Denies an `Edit`, `Write` or `NotebookEdit` to a gated path when the worktree holds no wave graph | Every other harness, and every shell write (§ *The shell boundary* below) |
| `contract-diff-carries-task-graph` — `.github/scripts/verify_spec_task_graph.py`, pull request | Refuses a PR whose range touches a gated path and carries no `.spec/features/*/tasks.md` with a parseable graph. Any commit of the range may hold the graph, because the two-push sequence clears it again before merge; only commits count, never the checkout it runs in | Whether the pull request is on the required list, until that context is registered in the ruleset |

The second reads `is_gated` and `has_wave_graph` from the hook rather than
restating them, so one contract keeps one definition and "parseable graph" means
the same thing in both places. It reports on every pull request and is **not yet
a required context** — see [AGENTS.md § *Git discipline*](../../AGENTS.md) and
[CONTRIBUTING.md § *Spec-driven PR validation and
cleanup*](../../CONTRIBUTING.md). Nothing is exempt: the write-time gate's
`.spec/EXEMPT` token and its `Spec-exempt:` line were removed on 2026-09-16, and
this check adds no replacement — a change small enough to need an exemption is a
member decision that arrives as a `.spec/features/**` artifact.

Not gated, so the Specify and Plan phases work normally: `.spec/`, `tests/`,
`plugins/**/tests/`, `plugins/conftest.py`, every `pyproject.toml`, `docs/`,
`contributor/`, `.claude/`.

The write-time gate fails open. If the validator cannot decide — malformed
input, missing interpreter, unreadable `.spec/` — the write proceeds. A broken
validator degrades to unenforced; it never bricks the repository.

The pull-request check fails closed, and for the opposite reason: it exists
because the write-time half was silent, so *its* silence must not read as a pass.
No base or head sha, an unresolvable commit, a failed `git` — it refuses the pull
request and says what it could not read.

### The shell boundary

The gate sees `Edit`, `Write`, and `NotebookEdit`. A write issued through the
shell — `echo >`, `sed -i`, `tee`, a heredoc — raises none of those and is **not
blocked**. Shell writes therefore remain outside this gate and must be reviewed
and tested through the normal Git and CI process.

This is deliberate. Reliably blocking arbitrary shell would mean parsing it,
which is fragile and easy to fool. The gate stops ad-hoc tool editing; it does
not claim to control arbitrary shell commands.

What the shell boundary cannot do is hide the *change*. The pull-request check
reads the commits of the branch's range — not the worktree, not an untracked or
uncommitted file, and not the tool that wrote it — so a gated blob that arrived
by `sed -i` fails that check on the pull request unless a commit of the range
carries the task graph. The failure is reported, not yet enforced: the context
is not required in the `master` ruleset, so a red run does not block the merge
until it is registered there. Bypassing the editor hook is still possible;
bypassing the contract is visible on every pull request.

## Version control lifecycle

`.spec/features/` is **tracked on the branch** and **absent from master**.

The artifacts travel with the branch, so a reviewer sees the wave graph and the
acceptance gates the diff claims to satisfy, and they move across worktrees.
Before merge they are cleared: migrate the durable half to `.spec/STATUS.md` or
`contributor/adr/`, then `git rm -r .spec/features/<name>`. The required
`spec-artifacts-cleared` check blocks the merge until that lands.

`contributor/architecture/research/**` is the other tree a merge must not carry
(the 2026-09-22 member rule). It is never cleared-and-kept: `master` tracks none
of it, and a durable half migrates to `contributor/reference/` or
`contributor/adr/`. `research-artifacts-cleared` reports it on every PR and fails
while the tree is tracked; it is not yet a required context, so it is watched
rather than enforced.

The third thing a merge publishes is what the commit *says*. A squash merge takes
the PR title as the subject and the PR body as the body, so the title, the body
and every commit message on the branch become the permanent, public record. Keep
the tracker key, the tracker URL, the internal task/run id and the tooling that
produced the change out of all three, and let a `Co-authored-by:` trailer name a
person whose address is on the maintainer allow-list — an agent, model or harness
is never an author of a change. `message-hygiene` reports this on every PR and is
not yet a required context.

Use two pushes for the pre-merge sequence. Push the feature-bearing branch and
wait for its validation jobs, including all three full-test matrix jobs, to
pass. The artifact checks are expected to fail while the artifacts remain.
Archive the feature files and migrate durable knowledge, then make the **last**
commit deletion-only under `.spec/features/`, `contributor/architecture/research/`
or both, and push it. CI checks that this
commit's parent passed validation before skipping the redundant jobs; it still
runs the artifact checks and reports the required matrix check names. If
another source, workflow, or documentation change is needed, make it before
the final cleanup commit so it receives full validation. A mixed cleanup commit
or a missing prior green run receives full validation as well.

### Recovering artifacts after merge

Master carries no trace, but squash commits carry `(#N)` and pull-request refs
are retained:

```
git log --oneline master --grep='<feature>'   # -> abc1234 ... (#N)
git fetch origin refs/pull/N/head
git show FETCH_HEAD:.spec/features/<name>/tasks.md
git log --oneline master..FETCH_HEAD          # the branch's real commits
```

Caveats: PR refs are not fetched by default, do not survive a repository mirror
or migration, and are long-standing GitHub behavior rather than a documented
guarantee. Treat this as archaeology, not an archive of record — that is what
the `STATUS.md` migration step is for.

## Plan mode

`permissions.defaultMode: "plan"` is set in project settings, but **the VS Code
extension ignores it**: conversations it starts do not read project settings for
the starting permission mode. VS Code users must set

```
claudeCode.initialPermissionMode: "plan"
```

in their own **VS Code user settings**. No file in this repository can do it for
them.

Plan mode is a convenience, not part of the enforcement. Nothing above depends
on it. Note that plan mode is read-only, so `/agentic-specify` and
`/agentic-plan` — which write `spec.md` and `tasks.md` — cannot run inside it.

## Retrieval discipline

Retrieval is **four named passes across three phases** — never a conditional "if
exploration is needed". Each asks a different question, so a finding that arrives
in the wrong phase arrives too late to act on. Plan carries two, in order: the
architecture gate runs *before* any approach exists to blast-radius.

| Phase | Question | Reach for |
|---|---|---|
| Specify | Has this been decided, or gotten wrong, here before? Are my claims true? | **zvec-grep** for prose (ADRs, guides, `pitfalls.md`); **rg** for every count and negative |
| Plan · 3a — architecture | What shape is the system now, what is wrong with that shape, and what shape should it be after? | **all three**: zvec-grep for a module's prose, serena `get_symbols_overview` for its real surface, graphify `get_neighbors` for dependency direction; plus `contributor/architecture/codemaps/` and the refactoring skills for smell names |
| Plan · 3b — approach | What references this, and what breaks if I change it? | **serena** `find_referencing_symbols`; **graphify** `get_neighbors` |
| Verify | Is anything unreachable? | **serena** — the orphan scan *is* a reference query |

- **Every count, "the only", and "nothing does X" in a spec artifact is verified
  by running the command that would falsify it**, before it is written. A
  negative is a claim about the whole repository; reading a file cannot establish
  one. This is the acceptance-gate rule applied to premises
  (`.spec/CONSTITUTION.md` → *Retrieval Before Assertion*).
- **A task's file list is the hit set of the query that found it**, not a list
  composed from memory.
- **Prior art outranks a fresh argument.** Contradicting an ADR, a guide, or a
  recorded pitfall is allowed; doing it silently is not.
- **Address every tool by absolute path.** Both fail silently, in different
  ways: zvec-grep walks up and adopts the parent checkout's index, and serena's
  registry is path-keyed while every checkout of this repo shares the name
  `functualize` — so a bare name either errors as ambiguous or binds to whichever
  checkout happens to be registered. Either way a branch gets told about master.
- **A tool you cannot reach is not a tool that is absent.** `zg` is installed
  but not on the default PATH, and the zvec-grep MCP server is frequently
  refused; an agent that reads "command not found" as "unavailable" silently
  drops a required pass. Locate the binary before concluding anything — the
  Plan command carries the paths.
- **A missing index is built, not worked around.** A fresh checkout or worktree
  has no zvec-grep index, and the MCP tool says so with `[INDEX_MISSING] …
  requires explicit user authorization`. That authorization is **standing**
  (maintainer, 2026-09-16): build the index and carry on, in any checkout of
  this repo, without asking. Falling back to `rg` is not an equivalent — `rg`
  cannot find an argument, and the prose pass exists to find arguments. The
  scoped build command and its measured cost (~1-2 min, ~81 MB, gitignored) are
  in [`.claude/skills/code-intel/SKILL.md`](../skills/code-intel/SKILL.md) →
  *zvec-grep*. Start it in the background and run the `rg` half of the same pass
  while it builds.
- **A committed index is verified, not assumed.** `graphify-out/graph.json` is
  tracked and goes stale between rebuilds, and a stale one cites structures
  that no longer exist. Before trusting it — and before handing a branch off —
  run `python3 scripts/index-preflight.py . --checks graph --mode gate`: it
  exits non-zero unless the artifact's recorded `source_fingerprint` matches
  the live source (falling back to a names-only comparison against
  `built_at_commit` for artifacts finalized before that contract). Rebuild and
  publish with `python3 scripts/index-finalize.py . --targets graph --commit`,
  which stamps the fingerprint and commits exactly `graph.json` and
  `GRAPH_REPORT.md` — the only two portable artifacts; the zvec and serena
  caches are machine-local and never travel. CI runs the same gate on every
  PR (`index-freshness` in `.github/workflows/ci.yml`).
- **Freshness is content-defined, and one entrypoint owns it.** Run
  `python3 scripts/index-session.py . --mode report` to see all three indexes
  (it writes nothing), or `--mode ensure` to repair what is not fresh. The
  session hook runs the first and spawns the second; neither calls a model.
  The hook's report leaves serena `unproven` rather than pay a 10–20 s
  language-server start, so ask `--mode report` directly — or `--mode ensure`,
  which is the pass that probes and repairs — when serena's verdict matters.
  `ensure` takes the checkout's lease, so parallel sessions coalesce into one
  rebuild and the loser prints `queued`. zvec is judged by the
  `.zvec-grep/freshness.json` content stamp finalize writes (absent ⇒ `stale`
  on the legacy mtime signal), serena by an LSP probe of the symbol declared in
  `index-contract.json` (absent ⇒ `unproven`, never `fresh`), and a graph whose
  rebuild was interrupted by an in-progress marker reads `corrupt` rather than
  passing for fresh. Building an index by hand with `zg index` or
  `serena project index` leaves no proof and will be reported stale — build
  through `ensure` or finalize.
- **A count about syntax is an AST question, not a regex question.** Annotation,
  signature and arity censuses taken with `rg` silently count docstrings and
  comments: the `app: Any` census for `plugin-host-protocol` read 42 from `rg`
  and 40 of 44 from an `ast` walk, because Google-style `app: The FunctualizeApp
  instance` matches the same pattern. If the number would change a decision,
  walk the tree.

Routing (which tool for which question) is
[`.claude/skills/code-intel/SKILL.md`](../skills/code-intel/SKILL.md); timing and
rationale are in `.claude/agents/spec-driven-developer.md` → *Retrieval Passes*.

## The architecture gate

**Plan opens with architecture, not with an approach.** Before `plan.md` names a
file to change, the phase produces a **BEFORE and an AFTER system diagram** of
the region the feature touches, and iterates against `spec.md` until the AFTER
shape is defensible. Only then does 3b (call sites, blast radius, tasks) begin.

This exists because a diagram is the cheapest instrument that finds a
*simplification*. Tracing call sites tells you where a change lands; drawing the
two shapes side by side tells you whether the change is the right one.

### What the gate requires

1. **Map the region with all three retrieval tools** — zvec-grep, serena,
   graphify. Not "if needed": each answers a shape of question the others
   cannot, and the routing table is
   [`.claude/skills/code-intel/SKILL.md`](../skills/code-intel/SKILL.md).
   **Name the smells the BEFORE already carries** while mapping it — by their
   catalogue names, never by invented adjectives (below).
2. **Read the existing codemaps** in `contributor/architecture/codemaps/` —
   `overview.md`, `modules.md`, `dependencies.md`, `data-flow.md`,
   `entry-points.md`. They are the repo's own account of its shape; a diagram
   that contradicts one of them is a finding, not a drawing error.
3. **Draw BEFORE and AFTER.** ASCII, in `plan.md` — it survives in markdown and
   shows up in a diff. A diagram that does not carry all four of the following
   is decoration:
   - every module involved, named by its real path;
   - the **direction** of each dependency between them;
   - which **layer** each module sits in (`_types/`, `_primitives/`, `_events/`
     and the peer layers — `overview.md` → *Audience-Separated Package
     Structure*);
   - what **crosses a boundary**, since seven import-linter contracts in
     `pyproject.toml` decide whether the AFTER shape is even legal.
4. **Iterate between Specify and Plan.** Where the architecture work shows
   `spec.md` was wrong, revise `spec.md` — do not plan around it. Consult design
   pattern and refactoring skills while doing so (below) and name in `plan.md`
   which ones were consulted. **Check each candidate AFTER for the smells it
   *introduces*, not only the ones it removes** — that check is the reason this
   is a loop rather than one drawing.
5. **Declare the surviving smells in `plan.md`**, under their own heading. A
   hard requirement of the phase, on the same footing as the diagrams.
6. **Settle the architecture, then continue.** 3b and `tasks.md` come after.

### The skills to consult

- **This repo ships one:** `.claude/skills/python-design-patterns` (a symlink to
  `.agents/skills/python-design-patterns`), invoked as the
  `python-design-patterns` skill. It covers KISS, separation of concerns, single
  responsibility, God-class decomposition, and composition over inheritance.
- **Then look wider.** Scan the session's available-skills listing for anything
  matching *design patterns*, *refactoring*, or *architecture* and load those
  too. These are per-user and per-machine — one contributor's environment will
  offer skills another's does not, so the instruction is to consult the listing,
  never to follow a hardcoded path. Record the names you actually loaded in
  `plan.md`; a reader must be able to tell which advice was available.

Those skills are also the **vocabulary** for the smell work below. Use their
catalogue names — *long method*, *feature envy*, *shotgun surgery*, *divergent
change*, *middle man*, *primitive obsession* — rather than describing a problem
in your own adjectives. A named smell is one two readers of the same diagram
agree about; "this feels tangled" is not.

**The catalogue is not in this repository.** Measured: none of those six names
appears anywhere in `.claude/skills/python-design-patterns/`, which covers KISS,
separation of concerns, single responsibility, God-class decomposition and
composition over inheritance — principles, not a smell catalogue. All six come
from a **user-level** skill (here, `coding__design-patterns-refactoring`, which
carries the Refactoring.Guru catalogue).

So if the available-skills listing offers no refactoring catalogue, say so in
`plan.md` and name the smells as precisely as you can from the principles the
in-repo skill does cover. Do **not** silently invent names that look
catalogue-shaped — a fabricated term is worse than a plain description, because
it reads as agreed vocabulary when nobody else uses it.

### Code smells: three points, not one

The gate touches smells at three distinct moments, and skipping any one of them
turns the diagrams back into decoration.

| When | What is required |
|---|---|
| **BEFORE pass** (gate step 1) | Name the smells the current design *already* carries, by catalogue name, with the file or symbol each one lives on. Mapping the architecture means diagnosing it, not just drawing boxes. |
| **Each candidate AFTER** (gate step 4) | Check the smells the proposal *introduces*. A god class dissolved across six modules that all change together has traded *middle man* for *shotgun surgery* and is not an improvement. This check is what the iteration is for. |
| **Settled AFTER** (gate step 5) | Declare every smell that survives, in `plan.md`, under its own heading. |

**A forbidden pattern is a blocker, not an accepted compromise.**
`.spec/CONSTITUTION.md` → *Forbidden Patterns* already names specific smells and
rules them out: god-object growth past ~500 LOC, peer-layer cross-imports
(`_discovery` ↔ `_config` ↔ `_engine` ↔ `_plugins`), global mutable state and
module-level singletons, ABC for ports, implicit `Callable` conventions for
ports, hard-coded config paths, `_cli/` importing internals, and others. If the
AFTER architecture carries one of those, **the AFTER is wrong** — remove it or
the plan does not proceed. Only smells *absent* from that list are eligible for
the accepted-compromise section.

**The `## Surviving smells` section in `plan.md` is required.** For each one:
which smell (catalogue name), where (file or symbol), why it is unavoidable or
accepted, and whether it needs maintainer review. **If there are none, say so
explicitly and say why you believe it** — an omitted section is
indistinguishable from an unexamined one, and the Plan phase is not complete
until the section exists in one of those two forms. Silence is the failure mode
this rule exists for: a clean-looking AFTER diagram that quietly keeps a
compromise is worse than one that names it.

**The review flag is raised with the user, not just recorded.** Every entry
marked *needs maintainer review* is put to them at the same point the task list
is reviewed, by name and with its reason, and answered before Execute begins — a
flag written into a file nobody is shown is not a review. Report an explicit
"none" aloud too, so the user can tell the question was asked rather than
skipped.

### Worked example — `store-substrate`

The AFTER diagram is what found the simplification. Mapping the stores produced
(`.spec/features/store-substrate/spec.md` §C–D):

```
BEFORE                                 AFTER

StateStore  (36 methods)               StoreSubstrate
  ├ 11 own                              ├── FreshStore   ~8
  └ 25 ─ pass-through ─┐                ├── ScopeStore    32
                       ▼                └── RunStore      13
                 ScopeStore (32)
RunStore (13) ← already a peer,        three peers, one floor
                inconsistently
```

Drawing it made two things visible that a call-site trace does not. First,
`RunStore` was *already* a peer constructed directly by the engine, so the
existing arrangement was not a design but two halves of one. Second, 25 of
`StateStore`'s 36 methods were pure delegation to the `ScopeStore` it held — so
they are **deleted, not moved**, and the feature shrank from a migration to a
type change in five modules. Neither finding is reachable from "what references
`StateStore`".

**Naming the smell is what made the fix obvious.** 25 of 36 methods forwarding
to a wrapped collaborator is textbook **middle man** — and the standard answer
to middle man is *remove the middle man*, i.e. let callers talk to `ScopeStore`
directly. Recorded as "StateStore is doing too much" it would have suggested
splitting the class; recorded by its catalogue name it pointed straight at
deletion.

**And the AFTER keeps one declared compromise**, which is what the required
section is for. The three stores keep their own per-file discard rules
(`scopes.json` refuses, `state.json` discards) rather than pushing them down
into the substrate — duplication on the face of it, deliberate underneath,
because those rules are "decisions about meaning, not about storage, and
flattening them into the substrate would be the drift this feature exists to
prevent" (`.spec/features/store-substrate/plan.md:43-45`). Not on the
*Forbidden Patterns* list, so it is eligible to be accepted — and it is
accepted **in writing**, with the reason, rather than left for a reviewer to
notice.

## Execution discipline

- **Wave ordering is binding.** Never start a task in wave N+1 while wave N has
  unchecked tasks.
- **Acceptance criteria are gates, run at authoring time**, with the task's file
  scope equal to the gate's hit set.
- **Reachability precedes `[x]`.** Name the production call path, verify it by
  breaking the call and watching a test fail. "A test calls it" is not a call
  path.
- **Commit before sabotaging.** `git checkout -- <file>` reverts everything
  uncommitted in that file.
- **Disclose transitional states**, never disguise them.
- **`.spec/STATE.md` is updated after each task.** It is gitignored and may be
  absent; if so, treat as: no work in flight.

## Product alignment before design and specification

Before drafting or materially revising a user-visible design, and again before
approval, Specify, Plan and Verify, retrieve the maintainer-designated product
reference, accepted decisions/shapes, relevant repository specs/ADRs and current
source/evidence in the authorized planning context. Pin the reference edition and
immutable revision, actual sections read, source revisions and affected adjacent
surfaces. A search hit, link or summary is not a read. Where an interaction is
material, record the proposed behavior, authority, evidence, invariant/delta,
valid and invalid combinations, and decision disposition in the alignment record.

Distinguish aligned/necessarily derived behavior, extensions, intent gaps, design
conflicts, documentation drift, implementation gaps, reasoned exclusions, and
unverified authorities. Escalate material extensions/gaps/conflicts for maintainer
review; never infer binding behavior from silence or illustrative examples. Hold
affected approval for unresolved material conflicts or inaccessible required
sources. Preserve earlier accepted decisions, existing approval procedures and
release gates. Recheck alignment when the base changes; Verify covers retained as
well as new interactions, and closeout records the reference update or reasoned
no-impact disposition. Existing accepted shapes remain valid until materially
revised. Context-blind discovery evaluation remains intentionally blind.

Keep confidential source references, internal issue IDs and evidence in an
approved private context/sidecar, not public repository history. This introduces
no runtime dependency on a planning system or other repository. Follow all
existing spec and review gates; no approval or release waiver is implied.
