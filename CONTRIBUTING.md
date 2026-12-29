# Contributing to Functualize

Thanks for your interest in contributing! This document explains how to get started.

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By taking part
you agree to uphold it.

## Development Setup

```bash
# Clone the repo
git clone https://github.com/raicing-ai/functualize.git
cd functualize

# Install mise (manages python + uv from mise.toml)
# See https://mise.jdx.dev/getting-started.html
mise install

# Install dependencies (creates .venv, installs all workspace packages)
uv sync

# Install pre-commit hooks (BOTH types — the second validates commit messages,
# and `pre-commit install` alone silently skips it)
uv run pre-commit install
uv run pre-commit install --hook-type commit-msg
```

## Project Structure

```
functualize/
├── src/functualize/          ← Core library
│   ├── app/                  ← Public: FunctualizeApp, config, presets
│   ├── job/                  ← Public: RunContext, capabilities, decorators
│   ├── plugin/               ← Public: EventBus, protocols, metadata
│   ├── types/                ← Public: JobResult, JobDescriptor, enums
│   ├── workflow/             ← Public: @workflow, Step, Edge, END
│   ├── testing/              ← Public: test doubles for job unit testing
│   ├── _app/                 ← Internal: boot orchestration, state
│   ├── _cli/                 ← Internal: CLI adapter, scaffold
│   ├── _config/              ← Internal: resolution chain, providers
│   ├── _discovery/           ← Internal: job provider pipeline, cache
│   ├── _engine/              ← Internal: execution engine, middleware
│   ├── _events/              ← Internal: event bus, hooks, tracing
│   ├── _gate/                ← Internal: gate resolution algorithm
│   ├── _plugins/             ← Internal: plugin loader, domain registry
│   ├── _primitives/          ← Internal: DI, lazy, locator, resilient
│   └── _types/               ← Internal: shared type vocabulary
├── plugins/                  ← Workspace plugins, grouped by what they serve
│   ├── adapters/             ← ways to reach jobs: commands, delivery, terminal I/O
│   │   ├── functualize-http/
│   │   ├── functualize-lambda/
│   │   ├── functualize-mcp/
│   │   ├── functualize-flow-viz/
│   │   └── functualize-inline/     ← inactive compatibility tombstone
│   ├── substrates/           ← where a project's documents live
│   │   └── functualize-substrate-sqlite/
│   ├── credentials/          ← where secrets are fetched from
│   │   ├── functualize-secrets-aws/
│   │   └── functualize-secrets-bitwarden/
│   └── domains/              ← a capability protocol, and its implementations beside it
│       ├── functualize-ai/
│       ├── functualize-ai-pydantic/
│       ├── functualize-tasks/
│       └── functualize-tasks-local/
├── tests/                    ← Test suite
├── examples/                 ← Working examples (quickstart, standalone, project, plugins)
├── docs/                     ← MkDocs documentation source
└── scripts/                  ← Maintenance scripts
```

### Architecture rules

The codebase enforces strict import boundaries via [import-linter](https://github.com/seddonym/import-linter):

- **Public packages** (`app`, `job`, `plugin`, `types`, `workflow`, `testing`) are the user-facing API
- **Internal packages** (prefixed with `_`) never import from public packages
- **`_types`** imports nothing internal (leaf layer)
- **`_primitives`** imports only from `_types` (foundational utilities)
- **Peer internal layers** (`_discovery`, `_config`, `_engine`, `_plugins`) are independent of each other
- **`_cli`** uses only the public API (dogfoods the library)

Run `uv run lint-imports` to verify these constraints.

## Running Tests

The test suite is split into **fast** (unit) and **slow** (property-based / Hypothesis) tiers. By default, only fast tests run.

That split says *which* tests exist. How much of them to run for a given change is a
second axis — **Step**, **Wave**, **Tip** — and it starts with the mapper, because a
full-tier run is far past what one tool call may hold. `.agents/skills/test-tiers/SKILL.md`
is the authority for the tiers, their measured costs, the mapper's exit codes, and the
rule that no pytest command may be expected to outrun the 600 s tool-call cap or be
backgrounded.

```bash
# Step tier — the test files that import what you changed; run this after every edit.
# Run the mapper alone first: an empty selection (docs-only change) means nothing to run, and
# with no paths this command falls through to the whole fast tier instead.
uv run pytest -n auto -q --no-header $(.agents/skills/test-tiers/scripts/tests-for-diff)

# Fast tests only (default, skips property-based tests)
uv run pytest

# Include property-based tests (full suite)
uv run pytest --run-slow

# Exactly what CI runs — note the profile, it is not optional
HYPOTHESIS_PROFILE=ci uv run pytest --run-slow --cov=functualize -n auto

# Quick smoke-check of property tests with fewer examples
HYPOTHESIS_PROFILE=dev uv run pytest --run-slow
```

`tests-for-diff` exits `0` with a sorted, existing selection; `3` when shared infrastructure
changed — `tests/conftest.py`, `tests/_support/**`, `pyproject.toml`, `uv.lock` — which
prints nothing and means *run the tip tier*; and `2` on a usage or git error. Only exit `0`
makes the step tier sound.

Run a specific test file:

```bash
uv run pytest tests/core/test_state.py
```

Run tests matching a pattern:

```bash
uv run pytest -k "test_discovery"
```

### Test tiers explained

Two axes decide what actually runs, and the table below is the second one.

**How much of the suite** — Step, Wave, Tip. The step tier is the one to run after every
edit: `uv run pytest -n auto -q --no-header $(.agents/skills/test-tiers/scripts/tests-for-diff)`
selects the test files that import what you changed, and an empty selection — every docs-only
change — means nothing to run. Wave is the test directories you touched, named explicitly, at
`-n auto`. Tip is everything — dispatch it with `gh workflow run CI --ref <branch>` and read
the verdict later; do not wait on it or run it as one local call, because it runs far past the
600 s cap. Costs, the mapper's exit codes and that cap are in
`.agents/skills/test-tiers/SKILL.md`.

**Which tests those tiers include** — the fast/slow split in the table below, where
`--run-slow` turns on the property-based half. It is not optional at the tip: the row that
matches CI carries `HYPOTHESIS_PROFILE=ci`, and the `ci` profile draws 200 examples where
the default draws 100.

| Command | What runs | When to use |
|---------|-----------|-------------|
| `uv run pytest` | Unit tests only | After every change |
| `uv run pytest --run-slow` | All tests including property-based | Before pushing |
| `HYPOTHESIS_PROFILE=dev uv run pytest --run-slow` | All tests, hypothesis uses 10 examples | Quick full check |
| `HYPOTHESIS_PROFILE=ci uv run pytest --run-slow --cov=functualize -n auto` | Full CI equivalent (parallel + coverage) | Replicate CI locally |

Property-based tests (files named `*_properties.py`, `*_props.py`, `*_property.py`) are auto-detected and skipped unless `--run-slow` is passed. You can also mark individual tests with `@pytest.mark.slow`.

**`HYPOTHESIS_PROFILE=ci` is part of what makes the last row CI-equivalent**, not a
detail. The `ci` profile draws 200 examples where the default draws 100, so it reaches
inputs a local `--run-slow` never generates. A tier that is green without it can still be
red on CI — that has already happened.

## Testing Functualize in Other Projects

When developing functualize, you'll often want to test your local changes against a real project that depends on it.

### Option 1: `tool.uv.sources` path dependency (recommended)

In your other project's `pyproject.toml`:

```toml
[project]
dependencies = [
    "functualize>=0.1.0",
]

[tool.uv.sources]
functualize = { path = "/path/to/functualize", editable = true }
```

Then run `uv sync`. Changes to functualize source are reflected immediately.

> **Important:** `tool.uv.sources` must be in `pyproject.toml` — uv does not support `[sources]` in `uv.toml`. Do not mix `pip install -e` with `uv sync`.

### Option 2: Build and install the wheel

```bash
# In the functualize repo
uv build

# In your other project
uv pip install /path/to/functualize/dist/functualize-0.1.0-py3-none-any.whl
```

### Option 3: Scaffold a test project

```bash
uv run func scaffold init /tmp/my-test-app
cd /tmp/my-test-app
# Edit pyproject.toml to add tool.uv.sources pointing to your functualize checkout
uv sync
my-test-app --help
```

## Performance Testing (Non-Editable Install)

Editable installs (`uv sync`) add overhead from import hooks and `.pth` file resolution. To measure true production boot performance, test with a wheel-based install:

```bash
# run from the repository root
uv build && \
rm -rf /tmp/func-test && \
uv venv /tmp/func-test && \
uv pip install --no-cache --reinstall \
  "dist/functualize-0.1.0-py3-none-any.whl[cli]" --python /tmp/func-test/bin/python && \
uv pip install \
  plugins/domains/functualize-ai \
  plugins/domains/functualize-tasks \
  plugins/adapters/functualize-mcp \
  plugins/adapters/functualize-http \
  plugins/adapters/functualize-lambda \
  plugins/adapters/functualize-flow-viz \
  --python /tmp/func-test/bin/python && \
cd examples/quickstart/step1_basic && \
time /tmp/func-test/bin/func --perf-report text forecast
```

**Why this order matters:**
1. The core wheel with `[cli]` extras first — installs click, rich, textual, etc.
2. Remaining plugins second — they depend on `functualize` (already satisfied)

`--no-cache --reinstall` is not optional. The version stays `0.1.0` across rebuilds,
so uv will otherwise serve a stale cached wheel and you will measure the previous
build without noticing.

**What to compare:**
- `time` output = total wall clock (Python startup + uv overhead + framework)
- `--perf-report` Total = framework-tracked time (excludes interpreter startup)
- The gap between them is Python/OS overhead (~100-400ms depending on system)

### Using the perf report

```bash
# Text format (human-readable, sorted by duration)
func --perf-report text <job>

# JSON format (machine-parseable, includes raw timestamps)
func --perf-report json <job>

# Filter to specific phase prefix
func --perf-report text --perf-filter boot.plugins <job>
```

## Code Quality

```bash
# Lint
uv run ruff check src/ tests/

# Auto-fix lint issues
uv run ruff check --fix src/ tests/

# Format
uv run ruff format src/ tests/

# Check formatting without changing files
uv run ruff format --check src/ tests/

# Type check
uv run mypy src/

# Architecture enforcement
uv run lint-imports

# All pre-commit hooks
uv run pre-commit run --all-files
```

## CI Workflows

| Workflow | Trigger | What it does |
|----------|---------|--------------|
| CI | Push to `master`, PRs | Ruff lint, ruff format, mypy, pytest, lint-imports |
| Security | Push to `master`, PRs, weekly cron | Gitleaks secret scan |
| Release | Tag push `v*` | Build → publish to PyPI → create GitHub Release |
| PR Title | PRs (opened, edited) | Lint the PR title as a conventional commit |
| Message Hygiene | PRs (opened, edited, reopened, synchronize) | Refuse tracker keys and URLs, internal identifiers and machine identities in the PR title, the PR body and every commit message in the range |
| Docs | Push to `master` | Build docs (strict) → deploy to GitHub Pages |

### Spec-driven PR validation and cleanup

Feature specifications are tracked on the PR branch so reviewers can inspect
the behavior, contracts, plan, and task graph. They are temporary branch
artifacts: before merge, preserve durable decisions in `.spec/STATUS.md` or
`contributor/`, store the complete feature record in a durable external archive
site, and delete the tracked `.spec/features/` files.

The research half of the 2026-09-22 member rule is the second tree a merge must
not carry: `contributor/architecture/research/**` is never tracked on `master`,
and no runtime-persistence branch was supposed to have it either. It arrives anyway, because
every runtime-persistence branch is cut from `docs/runtime-persistence-research`, so 20 files
of studies ride a branch that merges code. `research-artifacts-cleared` reports
that tree; the durable half belongs in `contributor/reference/` (a citable
reference) or `contributor/adr/` (a decision).

The pre-merge sequence uses two pushes:

```text
Feature-bearing push
        │
        ▼
spec-only-change
        │
        └─ Not cleanup → run all validation jobs
              ├─ lint, lint-imports, typecheck
              ├─ test-fast
              ├─ test-full on Python 3.11, 3.12, 3.13
              ├─ examples, plugin-mcp, clean-clone-examples
              └─ doc-verify, docs-build
        │
        ├─ spec-artifacts-cleared fails while .spec/features/ remains
        └─ research-artifacts-cleared fails while
           contributor/architecture/research/ remains
```

Those artifact checks are expected to fail on the feature-bearing push. The
validation jobs must pass; the failing artifact checks record that cleanup has
not happened yet.

After validation, make the final commit deletion-only under
`.spec/features/`, `contributor/architecture/research/`, or both:

```text
Deletion-only cleanup push
        │
        ▼
spec-only-change
        │
        ├─ Confirm every changed path is a deletion under .spec/features/
        │  or contributor/architecture/research/
        ├─ Find the cleanup commit's parent PR run
        ├─ Verify every parent validation job succeeded
        └─ .github/scripts/verify_cleanup_predecessor.py
              │
              ├─ Evidence valid → skip redundant validation
              │                    └─ both artifact gates still run
              │
              └─ Evidence missing, incomplete, or not green
                                   └─ run the full validation jobs
```

The cleanup optimization is not triggered merely because `.spec/features/`
is empty. A mixed cleanup commit, any source/documentation/workflow change, or
an unavailable or non-green predecessor run causes full validation instead.
`spec-only-change` itself remains a required check, and
`spec-artifacts-cleared` remains required on the cleanup push.
`research-artifacts-cleared` runs on that push too, but is not yet a required
context — see below.

## Branching Strategy

Trunk-based development with release tags:

- `master` is the single source of truth — the repo default branch, and what
  every workflow triggers on
- Short-lived branches for PRs, named `<type>/<kebab-slug>` where `<type>` is
  one of the commit types below: `feat/group-options-panels`,
  `fix/warm-cache-display-discovery`, `docs/plugin-authoring`
- `sdd/<slug>` is also reserved, for spec-driven-development working branches
- Release tags (`v0.1.0`, `v0.2.0`) trigger PyPI publishing
- No `develop` or `release/*` branches

The slug describes the change, not the ticket — `fix/warm-cache-display-discovery`
tells you what broke, `fix/issue-42` makes you go look it up. Reference the
GitHub issue in the commit footer instead (`Refs #123`). A branch name carries no
ticket reference, so nothing outside this repository links the PR back to the
work item that asked for it; make that link by hand in the tracker.

## Making Changes

1. Fork the repo and create a branch from `master`:
   ```bash
   git checkout -b feat/my-feature
   ```

2. Make your changes. Write tests for new functionality.

3. Ensure all checks pass:
   ```bash
   uv run ruff check src/ tests/
   uv run ruff format --check src/ tests/
   uv run mypy src/
   uv run lint-imports
   uv run pytest
   ```

   These are the gates CI enforces. CI additionally runs the property-based tier as
   `HYPOTHESIS_PROFILE=ci uv run pytest --run-slow -n auto`. That tier is green — a
   failure there is a real failure, so run it before pushing anything that touches the
   engine, discovery, or config.

4. Commit with a clear message (see [Commit Message Convention](#commit-message-convention)):
   ```bash
   git commit -m "feat: add support for X"
   ```

5. Push and open a Pull Request against `master`.

## Release Process

```bash
# 1. Bump the version in all SEVENTEEN places it is declared:
#    - pyproject.toml               version = "X.Y.Z"
#    - src/functualize/__init__.py  __version__ = "X.Y.Z"
#    - plugins/*/*/pyproject.toml     version = "X.Y.Z"   (11 packages)
#    - skills/*/SKILL.md            metadata.version    (4 skills)
#
#    Then verify none was missed. This must print exactly one line, "17":
{ grep -h -e '^version = ' -e '^__version__ = ' \
    pyproject.toml src/functualize/__init__.py plugins/*/*/pyproject.toml
  grep -h -m1 '^  version:' skills/*/SKILL.md; } \
  | grep -o '"[^"]*"' | sort | uniq -c

#    Seventeen is the whole list. `tests/test_packaging.py` asserts that
#    `__version__`, the installed dist metadata and `pyproject.toml` all agree,
#    deriving the expected value rather than hardcoding it -- so it catches a
#    missed site without being an eighteenth one. It used to hardcode `0.1.0`,
#    which meant following this checklist exactly still landed a red suite.
#
#    The four skills are checked the same way, by
#    `tests/skills/test_frontmatter.py::test_metadata_version_tracks_the_package`
#    against `__version__`. `metadata.version` is inert to every skills client
#    (there is no `version` field in the spec), but it is what an installed
#    skill self-identifies with, and a stale value is worse than none. Note the
#    `-m1`: `functualize-skill/SKILL.md` also contains an *example* frontmatter
#    block teaching skill authoring, at the same indentation and with its own
#    version. It is not a release site and must not be bumped, so only the
#    first match in each file counts.

# 2. Collate the changelog fragments into CHANGELOG.md (ADR-051)
uv run towncrier build --version X.Y.Z --keep
#    - Writes ## [X.Y.Z] - YYYY-MM-DD and its sections, and KEEPS the
#      fragments in changelog.d/, so a candidate and its final share this
#      commit. The fragments are deleted by a cleanup PR after the final.
#    - Add a one- or two-sentence highlight at the top of the section, and
#      give a fragment to any user-visible change merged without one.
#    - Update comparison links at bottom

# 3. Commit the bump on the branch that carries the cut — normally the feature
#    PR itself. Every change reaches master through a PR; the bump is no
#    exception, and it has no CI cost of its own: it rides the feature PR's run.
#    Only when the cut has no feature PR (e.g. a patch release straight off
#    master) does the bump get its own chore/release-x-y-z PR.
git add -A
git commit -m "chore(release): vX.Y.Z"
git push origin <branch>

# 4. After the PR is merged and CI is green on the merge commit: tag and push
#    the tag only (tag triggers release workflow → PyPI publish).
git checkout master && git pull
git tag vX.Y.Z
git push origin vX.Y.Z
```

The release workflow will not publish until CI is green **on the tagged
commit**. `ci.yml` runs on pushes to `master` and on pull requests, never on
tags, so the run the `verify-ci` job looks for is the one that commit got when
it landed on `master` — the merge that step 3's PR performed. Pushing the tag
straight after the merge is fine: the gate waits for the in-flight run (up to
45 minutes — the `verify-ci` job's own deadline in `release.yml`) rather
than racing it.

Two costs this flow deliberately avoids: after the feature-bearing PR commit
passes the validation jobs, the final commit deleting only `.spec/features/`
does not re-run them (`ci.yml` verifies the parent commit's PR run before
skipping). Migrate durable knowledge to `.spec/STATUS.md` and `contributor/`
before that final commit. A cleanup commit mixed with any other change runs
the full suite. The version bump also shares the feature PR's CI cycle instead
of paying for a separate prep PR.

Two consequences worth knowing before tagging:

- **A tag on a commit CI never saw fails the release.** That is the intended
  behaviour, not a misconfiguration — it is what keeps a red commit off PyPI,
  which matters because PyPI has no unpublish and a burned version cannot be
  reused.
- **Tag the release commit, not whatever `master` has drifted to.** The `v0.1.0`
  tag was created twelve days after that version was uploaded and sits two
  commits past the source that was actually published. Nothing shipped wrong —
  both were CI-only — but `git checkout v0.1.0` does not give you the released
  tree, and the tag cannot be moved.

A `v*` tag is immutable: the `release tags` ruleset blocks deletion and
force-update, and no one can bypass it. Creating tags is unrestricted, so the
push above works normally — but a tag pointing at the wrong commit cannot simply
be moved. This matches the index it feeds: a version published to PyPI can never
be re-uploaded, so a bad tag is best followed by a new patch version. If a tag
genuinely must be removed, set the ruleset's `enforcement` to `disabled`, fix
it, and set it back to `active` — deliberately, and as two visible steps.

A release run can be repeated, for example when GitHub had no free runner for one
platform: use *Re-run failed jobs*. A repeat only adds the files that are missing.
It leaves the release's notes alone, so they can be edited by hand, and it never
replaces a published file except `SHA256SUMS`, which it extends
(`.github/scripts/publish_release.py`).

The release's notes are the version's `## [X.Y.Z]` section of `CHANGELOG.md`,
written by `.github/scripts/changelog_notes.py` before anything is built: a tag
whose version has no section is refused there, not after PyPI has the version.
A candidate gets its final's section under a line saying it is a candidate. A
manual run of the workflow is the rehearsal, and prints the notes into its
summary.

After the final, one more pull request deletes the fragments the release
collated:

```bash
git rm -q --ignore-unmatch -- 'changelog.d/[0-9]*.md' 'changelog.d/+*.md'
git commit -m "chore(release): clear the X.Y.Z changelog fragments"
```

It may not be skipped: a fragment left behind is collated again into the next
release. `changelog.d/README.md` and `changelog.d/template.md` stay.

The release workflow builds and publishes the core package **and every workspace
plugin** (`uv build --all-packages`). One-time setup: each PyPI project
(`functualize` plus all `functualize-*` plugins) must have a
[trusted publisher](https://docs.pypi.org/trusted-publishers/) configured for
`release.yml` in this repository, and the repo needs a `pypi` GitHub environment.

Every package is released together at one version — the build publishes all
thirteen, so a plugin left behind at the previous number is published again under
a version that already exists on the index. `--skip-existing` swallows that
silently rather than failing, which is why the count above is worth running.

The `functualize>=X.Y.Z,<1.0.0` dependency pins inside plugin `pyproject.toml`s
are *floors*, not exact versions, and deliberately do not track the release.
Raise one only when that plugin starts requiring core API that older versions do
not have — otherwise it forces an upgrade nobody needs.

**Thirteen** workspace plugins, all at exactly two levels below `plugins/` —
the depth `members = ["plugins/*/*"]` and `.claude/hooks/spec_gate.py` are
taught. An implementation is a *sibling* of the domain it implements rather than
a child, so the tree shows the relationship without adding a third level that
both of those would need teaching about.

This paragraph used to describe `plugins/functualize-fullscreen-tui/` and say it
"does not count toward the thirteen". **That directory does not exist**, at
either depth. The current count is thirteen workspace plugins, measured with:
`ls -d plugins/*/functualize-*/ | wc -l`.

## Commit Message Convention

We use [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>)!: <subject>

<body — why, not what>

<footer — Fixes #N, BREAKING CHANGE:, Co-Authored-By:>
```

| Type | Use for |
|------|---------|
| `feat` | New user-visible capability |
| `fix` | Bug fix |
| `docs` | Documentation only |
| `refactor` | Code change that neither fixes a bug nor adds a feature |
| `test` | Adding or updating tests |
| `perf` | Performance work with no behavior change |
| `ci` | Workflows, CI config, release automation |
| `build` | Build backend, packaging, dependency pins |
| `chore` | Maintenance that fits nothing above (incl. version bumps) |
| `revert` | Reverting a previous commit |

Rules:

- **Subject**: imperative mood, lowercase, no trailing period, ≤72 characters.
  "add group options panel", not "Added group options panel."
- **Scope** is optional and is a *single* token — `fix(engine):`, not
  `fix(cli,scaffold):`. If a change genuinely spans scopes, omit the scope; that
  is usually a sign it should be two commits.
- **`!`** before the colon marks a breaking change, and the footer must carry a
  `BREAKING CHANGE:` paragraph explaining the migration.
- **Body** explains *why* the change is right, and what a reader would otherwise
  have to re-derive. The diff already says what changed.

There is no `release:` type. A version bump is `chore(release): v0.2.0`.

### What a message must not carry

A squash merge publishes the PR title as the commit subject and the PR body as
the commit body, so all three — title, body, and every commit message on the
branch — are permanent and public the moment the PR merges. Three things belong
in none of them:

- **A tracker key or tracker URL.** Work is dispatched from a tracker, and its
  keys and board URLs (`AB-123`, `https://….invalid/browse/AB-123`) resolve
  nowhere outside it, so they say nothing a reader of the change needs. Say what
  the change does in the project's own terms. A GitHub issue reference is *not*
  this class: it is public, and `Fixes #123` in the body is how this repository
  links issues.
- **An internal identifier** — a task, run or workspace id. It is opaque here,
  and it expires with the platform that minted it.
- **A machine identity** — an agent, model, harness or automation account named
  as an author. Attribution records who is accountable for a change; a tool is
  not. The shape it arrives in is a `Co-authored-by:` trailer, and once
  squash-merged it is permanent.

The check reads text and only text: how a contributor arrives at a commit is
their business, and what the record says afterwards is this repository's. The
tracking context and the tooling that produced a change live in the tracker and
the PR conversation, never in the commit.

The strings themselves stay out of the repository. Attribution trailers are
validated against an allow-list of maintainer addresses
(`MESSAGE_HYGIENE_REVIEWER_ALLOWLIST`), so a trailer naming anything else fails —
and because it fails *closed*, an unset allow-list fails every attributed trailer
rather than accepting all of them. Agent, model and harness names are refused by
a deny-list held in the repository variable `MESSAGE_HYGIENE_IDENTITY_DENYLIST`:
a name that must never be committed cannot be committed to configure the check
that refuses it. Keys work the same way — the permitted `PREFIX-N` tokens are
listed in `.github/scripts/verify_message_hygiene.py`, and a token whose prefix
is not listed fails, so no tracker is named here and swapping trackers needs no
edit. Adding a benign prefix to that list is a one-line PR.

The deny-list arm reads prose. A name inside a fenced code block, an inline code
span, a path or a code file name — `evals/providers/x_agent.py`, `x_router.py` —
is the change describing the code it touches, not attributing the change to an
author, and a branch that integrates a provider has to name those. That arm
therefore matches each line with code removed, while the violation it reports
still prints the line as written. The trailer, tracker-key, tracker-URL and
identifier arms are not narrowed: they read every line, code included, because a
key or a run id in a code block is the same bookkeeping as one in a sentence.
A block that is opened and never closed is not treated as code either: the text
is a whole commit range, so an unterminated fence in one commit would otherwise
exempt every later commit, and the check fails closed instead.

One half is not machine-checked. A model or harness named as free prose — "run by
X" in a body — has no structural signature, so only a name already on that
deny-list is caught; a new one is a reviewer's job until it is added.

### How this is enforced

| Gate | Checks | Where |
|------|--------|-------|
| `conventional-pre-commit` | Commit subject type and shape, at commit time | `.pre-commit-config.yaml` (needs `pre-commit install --hook-type commit-msg`) |
| PR Title workflow | PR title type, single-token scope, lowercase subject, no trailing period | `.github/workflows/pr-title.yml` |
| Message Hygiene workflow | Tracker keys and URLs, internal identifiers and machine identities in the PR title, the PR body and every commit message in the range | `.github/workflows/message-hygiene.yml` |
| Spec Task Graph workflow | A PR whose range changes `src/functualize/**` or `plugins/**/src/**` without carrying a `.spec/features/*/tasks.md` with a parseable `## Task Dependency Graph` — the pull-request half of the write-time gate in `.claude/hooks/spec_gate.py` | `.github/workflows/spec-task-graph.yml` |
| `master` ruleset | Changes arrive by PR; squash is the only merge method; `lint`, `lint-imports`, `typecheck`, `test-fast`, `test-full` (3.11, 3.12, 3.13), `gitleaks`, `lint-title`, `spec-only-change` and `spec-artifacts-cleared` must pass; no force-push; no branch deletion | GitHub repository ruleset named `master` |
| `release tags` ruleset | A `v*` tag cannot be deleted or moved once pushed | GitHub repository ruleset named `release tags` |

The first two overlap deliberately. The hook cannot see a PR title, and the PR
title is what becomes the commit on `master` — so the title is the one that must
be right. The local hook only catches mistakes earlier. Multi-token scopes pass
the hook and fail the workflow, because restricting scope shape locally would
mean enumerating every allowed scope.

The ruleset requires **zero approving reviews**. Its job is to guarantee that
every change reaches `master` through a PR with green CI, not to simulate a
review process that a single maintainer cannot perform on their own work.

`test-full` **is** required, and is green. It was held out of the ruleset while
it was red for reasons unrelated to any individual change, because a
permanently-failing required check trains people to merge past a red tick; it
was added once that was fixed.

It is a matrix job, so GitHub reports it as three separate checks — `test-full
(3.11)`, `test-full (3.12)` and `test-full (3.13)` — and all three are required
by name. A bare `test-full` context is never reported by anything, so requiring
it would wedge every PR. Adding or removing a Python version from the matrix
means editing the ruleset to match, or the new version goes unenforced and the
dropped one blocks every merge.

`spec-only-change` and `spec-artifacts-cleared` were added on 2026-09-09, and
each closes a hole rather than adding coverage.

`research-artifacts-cleared` was added on 2026-09-23 for the same reason, on the
other half of the 2026-09-22 member rule. It is the same job shape —
`git ls-files contributor/architecture/research/`, a message naming the
migration, then `exit 1` — and it is **reported but not yet required**: nothing
in the `master` ruleset lists it, so it is visible on every PR and blocks
nothing. Registering it is a repository-settings change (ruleset `master`,
context `research-artifacts-cleared`), and until that happens the exclusion is
watched rather than enforced. `.github/workflows/ci.yml` carries the same note at
the job.

`message-hygiene` was added on 2026-09-25 for the same class of hole: § *What a
message must not carry* already bound new messages in review, and nothing
automated applied it. It reads the PR title, the PR body and every commit message
in the range, and it is **reported but not yet required** — nothing in the
`master` ruleset lists it, so it is visible on every PR and blocks nothing.
Registering it is a repository-settings change (ruleset `master`, context
`message-hygiene`), and two repository variables must be set first:
`MESSAGE_HYGIENE_IDENTITY_DENYLIST`, the agent, model and harness names that must
never be committed, and `MESSAGE_HYGIENE_REVIEWER_ALLOWLIST`, the maintainer
addresses a `Co-authored-by:` trailer may name — until that one is set, every
attributed trailer fails, because refusing an unvalidated trailer is the only
direction that does not silently accept a machine.
`.github/workflows/message-hygiene.yml` carries the same note at the job.

`contract-diff-carries-task-graph` was added on 2026-09-27, and it is the same
class of hole once more — this time inside the spec workflow's own enforcement
claim. `.claude/rules/spec-workflow.md` § *What is mechanically enforced* has said
since that workflow landed that a change to `src/functualize/**` or
`plugins/**/src/**` requires a `.spec/features/*/tasks.md` with a wave list, and
only a `PreToolUse` hook ever checked it. A hook is a property of one harness: it
fires for no other harness and for none of the shell, which the same rule
excludes in writing. So a branch that changed three `src/functualize/**` modules
and the documented CLI contract reached `master` with no task graph, no
exemption, and nothing that failed anywhere.

The new workflow reads the pull request's *range* — the base commit, the head
commit, and the `.spec/features/**` the range added, which may already have been
cleared by the branch's own last commit — and it imports `is_gated` and
`has_wave_graph` from the hook rather than restating them, so "gated path" and
"parseable graph" keep one definition. It adds no exemption, and cannot: the
write-time gate's `.spec/EXEMPT` token and its `Spec-exempt:` line were removed on
2026-09-16, and a required gate with an in-band escape hatch is not a gate. It is
**reported but not yet required** — nothing in the `master` ruleset lists it, so
it is visible on every PR and blocks nothing. Registering it is a
repository-settings change (ruleset `master`, context
`contract-diff-carries-task-graph`); `.github/workflows/spec-task-graph.yml`
carries the same note at the job.

Two passes are deliberate. A range that touches no `src/functualize/**` or
`plugins/**/src/**` path passes whatever else it carries — tests, docs, CI,
`.spec/**` — because the rule is about shipped code and the check's path set is
the hook's own. And a docs-only edit to the *documented* contract still passes:
`f8abb7d` rewrote `docs/guides/composition.md` and the exit-code table a reader
takes the contract from, and `docs/` is a gated path neither in the hook nor
here. The range that shipped in spite of the rule changed three
`src/functualize/**` modules as well, and that is what this refuses. Widening the
path set to `docs/` would make the check stricter than the gate it reports and
would refuse work the gate allows; what "contract-bearing" includes beyond
shipped code is a member decision, not a check's.

`spec-artifacts-cleared` is what `.spec/CONSTITUTION.md` grants its
`.spec/features/` tracking exception *on the condition of* — "it blocks merge
while `git ls-files .spec/features/` is non-empty, so master still accumulates
none of it". Four other documents say the same. None of it was true: the job
ran, reported, and blocked nothing. Requiring it is what makes those five
statements accurate.

`spec-only-change` is required for a subtler reason. The nine gated jobs carry
`if: (!cancelled()) && …`, and any `if:` displaces the implicit `success()` —
that is what makes the gate fail open when it errors. But it also means a
*cancelled* run leaves those jobs `skipped`, and GitHub counts `skipped` as a
passing required check while `cancelled` blocks. Cancelling a run would
otherwise satisfy every gated context with nothing executed. `spec-only-change`
carries no `if:`, so it reports `cancelled` and holds the merge. Do not give
that job a condition.

Despite its historical name, `spec-only-change` now recognizes only the final
deletion-only artifact commit on a PR — one whose every changed path is a
deletion under `.spec/features/` or `contributor/architecture/research/`, the two
trees the artifact gates refuse. It checks the parent commit's
latest completed CI run and requires every validation job to have succeeded;
the earlier run's overall conclusion is expected to be red solely because the
artifact gates refuse the still-present artifacts. If the run
cannot be found or a validation job is not green, the cleanup commit runs full
CI. The three required `test-full` matrix contexts still appear on the final
commit through inexpensive skip steps, while both artifact gates run — the spec
gate must pass, and the research gate reports on the tree this push clears. An
empty `.spec/features/` directory by itself is not a skip signal:
later code changes have not been covered by the previous run.

Repository and organization admins can bypass the ruleset. Do not use it:
every change — the version bump included — reaches `master` through a PR.

### The changelog is written by hand, one fragment per pull request

`CHANGELOG.md` is **not** generated from commit messages, and should not be.
Its entries explain consequences ("a job module's import-time side effects run
at first invocation rather than at boot") — the kind of thing a generator cannot
produce from a subject line. Conventional Commits are used here for navigation
and for grouping release notes, not as changelog source.

The entries are written as **fragments** and collated by
[towncrier](https://towncrier.readthedocs.io/), which orders and places what
people wrote and writes no prose of its own
([ADR-051](contributor/adr/051-the-changelog-is-collated-from-fragments.md)):

- A pull request with a user-visible change adds
  `changelog.d/<PR number>.<type>.md` (or `changelog.d/+<slug>.<type>.md` before
  it has a number). The types, their sections and how to write the entry are in
  [`changelog.d/README.md`](changelog.d/README.md). Never a tracker key in the
  file name.
- Do not edit `CHANGELOG.md` by hand outside a release. Two pull requests
  appending under one heading is how the file lost every version before 0.5.0
  on 2026-12-13.
- The `changelog-fragment` check asks every pull request for one. It does not
  ask for a no-code or documentation-only range, for the cleanup that deletes
  fragments after a final, or for a pull request labelled `no-changelog`
  (internal tooling, tests, CI). It reports and is not yet a required context.
- At release, `towncrier build --version X.Y.Z --keep` collates the fragments
  (see *Release Process* above and `.agents/skills/release/`). The GitHub Release body
  and the docs site's Changelog page are both taken from that section, so the
  three always say the same thing.

Adding any other changelog generator still needs an ADR.

## Pull Request Guidelines

**The PR title is the commit message.** This repo squash-merges, and the squash
commit takes the PR title verbatim — so the title must itself be a valid
conventional commit (`feat(tui): render group flags mid-path`). The PR body
becomes the commit body.

- Keep PRs focused on a single change
- Include tests for new functionality
- Update documentation if behavior changes
- Ensure CI passes before requesting review
- Reference issues in the body (`Fixes #123`), not in the title
- Keep tracker keys and URLs, internal identifiers and machine identities out of
  the title and the body: the squash publishes both, permanently. See
  § *What a message must not carry*

Merge policy — squash only. Merge commits and rebase merges are disabled, and
branches are deleted on merge. One PR becomes exactly one commit on `master`,
which keeps history linear and makes `git log --oneline` a readable record of
what shipped.

## Key Files

| File | Purpose |
|------|---------|
| `pyproject.toml` | Package metadata, deps, tool config (ruff, mypy, pytest, import-linter) |
| `mise.toml` | Pins Python + uv versions |
| `uv.lock` | Locked dependency versions |
| `.pre-commit-config.yaml` | Local hooks: ruff, gitleaks, standard checks |
| `CHANGELOG.md` | Keep a Changelog format |
| `LICENSE` | Apache-2.0 |
| `NOTICE` | Copyright attribution, required by Apache-2.0 §4(d) |
| `CODE_OF_CONDUCT.md` | Contributor Covenant 2.1 |

## Documentation

```bash
# Install docs dependencies
uv sync --group docs

# Live preview with hot reload (http://127.0.0.1:8000)
uv run mkdocs serve

# Build and validate (strict mode catches broken links)
uv run mkdocs build --strict
```

Automatic deployment: every push to `master` triggers `.github/workflows/docs.yml` which deploys to GitHub Pages.

## Reporting Issues

Use [GitHub Issues](https://github.com/raicing-ai/functualize/issues) with the provided templates for bug reports and feature requests.

## License

By contributing, you agree that your contributions will be licensed under the Apache License 2.0.

# Testing Guide

This document describes how to test functualize plugins with direct pytest
for fast local iteration.

## Quick Reference

```bash
# Test a specific plugin directly
pytest plugins/adapters/functualize-lambda/tests/ -v

# Test a plugin + its root tests
pytest plugins/adapters/functualize-mcp/tests/ tests/plugins/test_mcp_*.py -v

# Run all plugin tests
pytest tests/plugins/ -v

# Run everything (skipping slow property tests)
pytest tests/ -v

# E2E CLI integration tests
invoke --search-root tests/e2e test-cli

# Lint
ruff check .

# Typecheck
mypy src/functualize
```

## Architecture

```
plugins/<group>/functualize-{name}/
├── src/...                 # Plugin source
├── tests/
│   ├── __init__.py
│   ├── conftest.py         # Fixtures (fake app, helpers)
│   └── test_plugin.py     # Unit tests
├── README.md
└── pyproject.toml          # Has [project.optional-dependencies] dev = [...]
```

## Plugin Test Conventions

### Test Structure

Each plugin's `tests/` folder follows this pattern:

- `conftest.py` — Fake app objects and shared fixtures
- `test_plugin.py` — Core unit tests
- `test_integration.py` — (optional) Integration tests requiring services

### Writing Tests

Plugins should be testable without the full functualize runtime. Use fake
objects that satisfy the minimal interface:

```python
# conftest.py
class FakeApp:
    def get_jobs(self): ...
    def get_job(self, name): ...
    def execute(self, job_name, **kwargs): ...

@pytest.fixture
def fake_app():
    return FakeApp(descriptors=[...])
```

Then test the plugin's logic directly:

```python
# test_plugin.py
from functualize_http import HttpServerCore

class TestJobExecution:
    def test_execute_job(self, fake_app):
        core = HttpServerCore(fake_app)
        status, body = asyncio.run(
            core.handle_request("POST", "/jobs/greet/execute", b'{}')
        )
        assert status == 200
```

### Markers

- Tests in `*_properties.py` files are property-based (hypothesis) and
  skipped by default. Run with `--run-slow`.
- Use `@pytest.mark.integration` for tests needing external services.

## Known Quirks

### Running multiple plugin tests together locally

If you run `pytest plugins/*/*/tests/` in a single invocation, pytest may
complain about conftest path collisions (`ImportPathMismatchError`) because
multiple plugins have identically-named `tests/conftest.py`.

**Workarounds:**
- Run one plugin at a time: `pytest plugins/adapters/functualize-mcp/tests/ -v`
- Use a loop: `for p in plugins/*/*/tests; do pytest "$p" -v; done`

This is by design — each plugin is independently testable, not meant to be
collected as a single flat namespace.

## Adding Tests to a New Plugin

1. Create `plugins/<group>/functualize-{name}/tests/`:
   ```
   tests/__init__.py
   tests/conftest.py
   tests/test_plugin.py
   ```

2. Add dev dependencies to the plugin's `pyproject.toml`:
   ```toml
   [project.optional-dependencies]
   dev = ["pytest>=7.4.0", "pytest-cov>=4.1.0"]
   ```
