**Find jobs and runs by their tags, with one query.** Jobs and runs now have the
same kind of tag, a name with an optional value, and `--where` searches both:

```bash
func builtin info jobs --where 'team=data and not slow'
func --run-tag env=prod,nightly load
func builtin run list --where 'team=data and env=prod and func.status=failure'
```

A run now saves the tags of its job next to those of its start, so the last
query finds it by both. `JOB_TAGS = ["team=data"]` at the top of a file tags
every job in it. A start tag may be a name alone, `--run-tag` takes several tags
with commas between them, and double quotes keep a comma or a space in a value.
`app.get_jobs(where=...)`, `list_runs(where=...)` and the MCP tools
`discover_jobs` and `list_runs` take the same query. `--tag` works as before.
Runs from older versions have no job tags. See
[Tags](https://raicing-ai.github.io/functualize/guides/tags/).
