# check_references

An offline check of every `aws-sm://` / `aws-ssm://` reference in a config
file: no network, no credentials. It parses each reference exactly as the
plugin will at sync time and checks that a provider for its scheme is
installed.

```bash
python check_references.py config.base.toml
```

On the sample config it reports the good reference with the identity it
selects, and the two mistakes — an unknown override (`?porfile=`, with a
suggestion) and an `account` that is not 12 digits — and exits 1. Use it as a
pre-commit hook or a CI lint step.
