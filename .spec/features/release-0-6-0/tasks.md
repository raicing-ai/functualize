# Release 0.6.0 — tasks

The 0.6.0 cut: a minor release, because `changelog.d/` carries a breaking change
(tag names starting with `func.` and quoted typed values are refused) since
v0.5.1. It is also the first release collated by towncrier, and it publishes the
last `functualize-inline` tombstone. The only gated edits are the version
declarations.

A minor release always gets a candidate, so the tree is bumped to the final
`0.6.0` and `v0.6.0rc1` is tagged first on the merged commit.

## Tasks

- **T1 — bump the version declarations.** Root `pyproject.toml`, every
  `plugins/*/*/pyproject.toml`, `src/functualize/__init__.py` (`__version__`)
  and the SQLite substrate's `_plugin.py` `version` field to `0.6.0`. The
  `_cli/main.py` comment that quotes `builtin version` output follows.
- **T2 — raise the floors.** Plugin floors on core become
  `functualize>=0.6.0rc1,<0.7.0`; the `functualize-inline` tombstone's floor
  becomes `functualize[cli]>=0.6.0rc1`; example child floors become `>=0.6.0`.
- **T3 — collate the changelog.** `towncrier build --version 0.6.0 --keep`,
  a highlight above the first section, link block repointed.
- **T4 — regenerate `uv.lock` and re-pin the two evaluation corpus locks** to
  the 0.6.0 hermetic comparator identity.
- **T5 — verify.** `release_version.py check --tag v0.6.0rc1` and
  `--tag v0.6.0` both accept the tree; `changelog_notes.py release-notes`
  renders both; CI green on the branch.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": "W1", "tasks": ["T1", "T2", "T3"]},
    {"id": "W2", "tasks": ["T4"]},
    {"id": "W3", "tasks": ["T5"]}
  ]
}
```
