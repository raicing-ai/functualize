**Three small things about tags no longer work as they did in 0.5.1.**

- A tag whose name starts with `func.` is refused, because Functualize now
  provides tags with such names. `--run-tag func.job:x` worked before.
- A typed value that begins with a double quote loses its quotes, and is refused
  if the quote is not closed. `--run-tag 'note:"a"'` kept them before. This also
  applies to `FUNCTUALIZE_RUN_TAGS`, and not to `[run] tags` in a settings file.
- Tags that a plugin's job transform adds now appear in listings, and the MCP
  settings `include_tags`, `exclude_tags` and `job_tools_tag` see them. The same
  is true of the new `JOB_TAGS`. Check those settings if a plugin adds tags.

If a settings file or the environment uses the new tag forms below, 0.5.1
refuses to start with it.
