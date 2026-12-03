# functualize-inline (retired)

> **TRANSITIONAL(retire-after-tag)** — this directory exists only so the next
> `functualize` release publishes this final, code-free version. The first commit
> after that release's tag deletes it.

**This package is retired.** Its terminal prompts are built into `functualize`
itself, under the `[cli]` extra: an inline widget when `func <job>` runs at a
terminal, a prompt inside the TUI's panel, a modal in a job-owned app, and a
plain prompt everywhere else.

This final version contains no code and registers no plugin. It depends on
`functualize[cli]`, so upgrading it moves you onto the prompts in core.

## What to do

```bash
pip uninstall functualize-inline
pip install -U "functualize[cli]"
```

Nothing in your jobs changes: `rc.prompts.confirm`, `choice`, `text` and `ask`
work as before. A `functualize` that finds an old copy of this package installed
skips it and tells you to uninstall it.
