# Plan

```
BEFORE                                      AFTER
job config, groups, plugin, TUI, get()      each caller passes the field's own mark
        | resolve(key, section, scope)              | resolve(..., secret=mark)
        v                                           v
_config/chain.py  asks every source         _config/chain.py  skips a `secrets_only`
        v                                           v         source when secret is false
_config/vault_source.py                     _config/vault_source.py  secrets_only = True
```

Layers and import directions do not change. `_engine` and `_cli` pass a boolean.
The `Source` protocol does not change.

Skills consulted: `python-design-patterns`. No refactoring catalogue was used.

## Files

`_config/{chain,job_config,resolved_field,vault_source}.py`, `_types/redaction.py`,
`_discovery/schema_extractor.py`, `_primitives/cache_format.py`, `_app/impl.py`,
`_engine/executor.py`, `_cli/tui/chain_resolution.py`, `_cli/vault_cmd.py`,
`app/vault.py`.

## Surviving smells

- A flag argument (`secret`) on `resolve`. Accepted: its default is the safe side, and a
  test lists every chain call that leaves it out.
