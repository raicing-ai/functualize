# ADR-051: The changelog is collated from fragments with towncrier

**Status**: accepted
**Date**: 2026-12-25
**Deciders**: maintainer

## Context

`CHANGELOG.md` is hand-written prose in Keep a Changelog form, and that is the
part worth keeping: its entries say what a change does to the reader ("a plain
field no longer receives a stored secret") and how to move ("do this instead"),
which no subject line can. `CONTRIBUTING.md` § *The changelog is written by
hand* forbids generating it from commit messages and asks for an ADR before a
changelog generator is added. towncrier generates no prose, but it changes how
the file is written, so it gets one. This is that ADR.

What surrounds the prose is weaker than the prose:

- **Nothing asks a pull request for its entry.** The only checks are the
  release skill's Gate 2 and audit Phase 3, both agent-run at release time and
  both satisfied by a dated heading. Of the 101 `feat`/`fix` commits on
  `master` up to 2026-12-25, 80 touched `CHANGELOG.md`. A miss can be breaking: the 0.4.0
  section carries "hook registration moved to `app.hooks` (0.3.0, undocumented
  until now)", a change that "landed in `0.3.0` and was not written down".
- **Every pull request edits one block of one file.** All of them append under
  `## [Unreleased]`, and several agents open pull requests at once. On
  2026-12-13 a merge conflict dropped the header and every version before 0.5.0
  from the file; #168 restored them.
- **The GitHub Release does not show it.** `release.yml` creates the release
  with `generate_release_notes: true`, so its body is the list of every PR title,
  `ci`, `test` and `chore` included. That is the page most readers open, and a
  candidate gets the same list. v0.3.0's body says only "See the changelog".
- **The docs site does not publish it.** `mkdocs.yml` has no changelog page.

Two constraints shape any fix:

1. **A candidate and its final share one commit.** The release skill tags
   `vX.Y.Z` on the commit that carried `vX.Y.ZrcN`, and checks
   `git diff --stat vX.Y.ZrcN HEAD` prints nothing. So the changelog text for
   `X.Y.Z` must already be in the tree when the first candidate is tagged.
2. **The prose stays written by people.** A tool may gather and order what
   people wrote; it may not write it.

Both comparators looked at while deciding (Zen Browser and Multica, read
2026-12-25) write their notes by hand. Zen keeps one typed source that feeds
both its release-notes page and its GitHub Release, with Breaking Changes,
Known Issues and Security as their own sections; Multica writes a curated web
changelog per release and leaves its GitHub Release as a commit list.

## Decision

Entries are written as **fragments**, one small Markdown file per change, and
[towncrier](https://towncrier.readthedocs.io/) collates them into
`CHANGELOG.md` at release time. towncrier is a collator: it orders and places
text people wrote, and it writes no prose. One `CHANGELOG.md` stays the single
source, and both the GitHub Release and the docs site are fed from it.

### Writing an entry

- A pull request with a user-visible change adds
  `changelog.d/<PR number>.<type>.md`, or `changelog.d/+<slug>.<type>.md` when
  it has no number yet. Never a tracker key in the name: like commit text, a
  file name is public and permanent.
- `<type>` is one of `breaking`, `added`, `changed`, `deprecated`, `removed`,
  `fixed`, `security`, `known`. They render, in that order, as *Breaking
  changes*, *Added*, *Changed*, *Deprecated*, *Removed*, *Fixed*, *Security*,
  *Known issues*. Breaking changes come first so an upgrader reads them first;
  "(breaking)" spelt inside other sections is retired.
- The fragment is the entry as it is written today: the consequence, before and
  after, the code to change. A change to one plugin names the package in its
  first words, as the Bitwarden entries do now. One changelog serves all
  fourteen packages, because they release in lockstep.

### Checking for it

- CI runs `towncrier check --compare-with origin/master` on every pull request.
- It is skipped where `ci_lanes.py` classifies the change as no-code, and on a
  pull request labelled `no-changelog` (internal tooling, tests, CI).

### Releasing

1. **Phase 0** runs `towncrier build --version X.Y.Z --keep`. That
   writes `## [X.Y.Z] - YYYY-MM-DD` and its sections into `CHANGELOG.md` and
   keeps the fragments. `--keep` is what lets a candidate and its final share
   one commit: a default build deletes the fragments, so building again for the
   final would change the tree.
2. The release owner adds a one- or two-sentence highlight at the top of the
   section, and reconciles it against the pull requests merged since the last
   tag: any user-visible change with no fragment gets one before the cut.
3. **Candidate:** `vX.Y.ZrcN` is tagged on that commit, as today.
4. **No-go:** the fix pull request adds its fragment; the `## [X.Y.Z]` section
   is removed and rebuilt with `--keep`; the next candidate is tagged on that
   commit. towncrier does not replace a section it already wrote, so the
   release skill does the removal.
5. **Go:** `vX.Y.Z` is tagged on the same commit, as today.
6. **Cleanup:** a pull request after the final deletes the fragments,
   `git rm -q --ignore-unmatch -- 'changelog.d/[0-9]*.md' 'changelog.d/+*.md'`,
   keeping `changelog.d/README.md` and the template.
   It may not be skipped: a fragment left behind is collated again into the
   next release.

The `## [Unreleased]` heading stays above towncrier's start marker and points
to `changelog.d/` and the docs site's preview; the link references at the
bottom of the file keep being updated by the release step.

### Publishing

- **GitHub Release:** the release workflow takes the `## [X.Y.Z]` section of
  `CHANGELOG.md` at the tag and uses it as the release body, under a line that
  marks a candidate as a candidate. Whether the generated PR list stays below
  it, grouped by a `.github/release.yml`, is settled in the implementing pull
  request.
- **Docs site:** a Changelog page includes `CHANGELOG.md`, and a *Coming next*
  block shows `towncrier build --draft` output built on each `master` push.

### Settings

```toml
[tool.towncrier]
directory = "changelog.d"
filename = "CHANGELOG.md"
title_format = "## [{version}] - {project_date}"
issue_format = "[#{issue}](https://github.com/raicing-ai/functualize/pull/{issue})"

[[tool.towncrier.type]]
directory = "breaking"
name = "Breaking changes"
showcontent = true
# then added, changed, deprecated, removed, fixed, security, known
```

### Rollout

0.5.1 shipped on 2026-12-25 with the hand-written process and left
`[Unreleased]` empty, so the switch starts from a clean file once this ADR is
accepted. The order:

1. Settings, `changelog.d/` with a README on how to write a fragment, and
   towncrier in the `dev` dependency group.
2. The CI check, report-only for one release, then a required context.
3. Phase 0 and the release checklist in `.agents/skills/release/`,
   `CONTRIBUTING.md` § *The changelog is written by hand* and the line in
   `AGENTS.md`.
4. The release-body step in `release.yml`, rehearsed with the manual release
   run before the next candidate.
5. The docs-site page.

### Implementation notes

Recorded when the rollout landed (2026-12-26), where it settled what this
record left open or corrected it:

- `--keep` and `--yes` cannot be combined (towncrier refuses), so Phase 0 runs
  `--keep` alone. The cleanup pattern names fragments only, because
  `changelog.d/*.md` would also delete the README and the template.
- **GitHub Release:** the body is the section alone, followed by one link to
  the compare view since the previous tag. The generated PR list is not kept:
  it repeats the section in subject lines and carries `ci`, `test` and `chore`.
  `publish_release.py` still falls back to it if the notes file is missing.
- **The check** is its own workflow (`changelog.yml`) so that adding or
  removing `no-changelog` runs it again without rerunning CI. It also passes a
  documentation-only range and a range that only deletes fragments, and it
  collates every fragment with `--draft` so one that does not parse fails on
  its pull request.
- `changelog.d/*.md` is in `ci_lanes.py`'s no-code allowlist: only towncrier
  reads a fragment.

## Consequences

### Positive

- A pull request without an entry is caught when it is opened, not at release.
- Parallel pull requests no longer edit the same lines, so they cannot conflict
  in the changelog or drop part of it.
- The GitHub Release, the docs site and `CHANGELOG.md` say the same thing, and
  a candidate shows the notes it is a candidate for.
- Breaking changes are a section of their own, first in every version.

### Negative

- Contributors and agents learn one more convention and one more tool.
- The release gains steps: build with `--keep`, rebuild on a no-go, clean up
  after the final. A skipped cleanup repeats entries in the next release.
- A section's date is the date of the Phase 0 build, which can be days before
  the final when candidates are tested.
- A fragment is reviewed apart from the rest of the release's notes, so the
  release owner's reconciliation pass is still needed for a coherent section.

### Neutral

- The prose and its standard do not change: Keep a Changelog form, SemVer, and
  entries that explain consequences.
- Conventional Commits keep their present role, navigation and grouping, and
  are still not changelog source.

## Alternatives Considered

| Alternative | Pros | Cons | Why rejected |
|-------------|------|------|-------------|
| Keep one hand-edited file and add a CI check that a PR edits it | Smallest change; no new tool | Keeps the shared-block conflicts that lost the file's history on 2026-12-13 | Fixes the missing entries but not the conflicts |
| Generate from Conventional Commits (git-cliff, semantic-release, GoReleaser's changelog) | No writing step | Produces subject lines, not consequences or upgrade steps; the 0.4.0 Release body shows the result | Contradicts the reason the changelog is hand-written |
| One typed notes file, as Zen Browser keeps (`stable.json`) | One source for page and Release; typed sections | Still one file every PR edits; a site-specific schema; no SemVer link | towncrier gives the same single source without the shared file |
| Notes written once per release, as Multica does | No per-PR step | Depends on reconstructing intent from many merged PRs; suits frequent releases written by a bot more than releases carrying many breaking changes | Entries are best written by whoever made the change, when they made it |
| Changesets (`@changesets/cli`) | Mature fragment flow with per-package versioning | Node tooling in a Python workspace; built around independent package versions, while ours are lockstep | towncrier fits a lockstep Python workspace |
