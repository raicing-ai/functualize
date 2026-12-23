# Release 0.5.1 — tasks

The 0.5.1 cut: a patch release whose only changes since v0.5.0 are the release
pipeline (per-platform binaries on `macos-15`, release candidates) and the
restored changelog history. No behaviour in `src/` or `plugins/**/src/`
changes; the only gated edits are the version declarations.

The release skill's candidate rule applies — a patch that touches the release
pipeline and the standalone binaries gets a candidate — so the tree is bumped
to the final `0.5.1` and `v0.5.1rc1` is tagged first on the merged commit.

## Tasks

- **T1 — bump the version declarations.** Root `pyproject.toml`, every
  `plugins/*/*/pyproject.toml`, `src/functualize/__init__.py` (`__version__`)
  and the SQLite substrate's `_plugin.py` `version` field to `0.5.1`. The
  `_cli/main.py` comment that quotes `builtin version` output follows.
  Plugin floors stay `functualize>=0.5.0,<0.6.0` (a patch admits
  `0.5.1rc1`); example child floors stay `>=0.5.0`.
- **T2 — date the changelog.** `## [0.5.1] - 2026-12-23` under an empty
  `## [Unreleased]`; link block repointed.
- **T3 — regenerate `uv.lock`.** `uv sync --all-extras`.
- **T4 — verify.** `release_version.py check --tag v0.5.1rc1` and
  `--tag v0.5.1` both accept the tree; CI green on the branch.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": "W1", "tasks": ["T1", "T2"]},
    {"id": "W2", "tasks": ["T3"]},
    {"id": "W3", "tasks": ["T4"]}
  ]
}
```
