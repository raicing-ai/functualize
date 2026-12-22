# functualize-secrets-aws examples

| Directory | Demonstrates | Needs |
|---|---|---|
| [`vault_sync_journey/`](vault_sync_journey/) | Declare two secrets, check them with the providers directly, `func builtin vault sync`, then a job reads them with no network | A local AWS emulator (or real AWS) |
| [`check_references/`](check_references/) | An offline lint of a config file's AWS references, for pre-commit or CI | Nothing |

Each directory's README gives its commands. Their tests run against the pinned
emulator:

```bash
export AWS_ENDPOINT_URL=http://localhost:4576
uv run pytest plugins/credentials/functualize-secrets-aws/examples/ -v
```
