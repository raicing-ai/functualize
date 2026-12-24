# Contracts

```
func builtin vault put --group ADDRESS --field NAME [--undeclared] ...

[[vault_secret]]
group = "cloudflare_dev.d1.main"
field = "api_token"
source = "aws-sm://dev/main"
undeclared = true
```

`functualize.app.vault`:

- `resolve_vault_identity(app, *, group=None, job=None, field, undeclared=False)`
- `vault_put(app, identity, value, *, replace=False, undeclared=False, cwd=None)`

New `VaultPathError.reason` values: `undeclared_job` (opt-in with a job),
`malformed_group` (empty address segment), `unchecked_jobs` (a job, file or
plugin did not load, or a name collision left a job out, so its options are
unknown). `field_not_secret` also covers a
declared descendant. `functualize.job.Vault.read` keeps its signature.
