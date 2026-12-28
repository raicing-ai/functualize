**A running job can add tags to its own run.** `rc.tag("quality=suspect")` saves the
tag at once, so the run is found while it still works, and also if it dies:

```bash
func builtin run list --where 'live/quality=suspect'
```

`rc.tag("harness=codex", children=True)` also gives the tag to the jobs that the run
starts later. A value never changes once it is added, and a wrong tag raises
`RunTagError` from `functualize.types`. In a query, `live/` looks only at these tags.
`TestRunContext.tags(rc)` returns them in a test. See
[Tags](https://raicing-ai.github.io/functualize/guides/tags/#tag-a-run-from-its-job).
