# Plan

```
BEFORE                                        AFTER
_cli/vault_cmd.py                             _cli/vault_cmd.py  shows the refusal
   v                                             v
app/vault.py  vault_remove, vault_inspect     app/vault.py  the name as typed first;
   v          act on the completed name          v          the completed name only
app/utils.py resolve_name (completes d)       app/utils.py  to inspect or to refuse
```

Layers and import directions do not change; `resolve_name` is untouched, because
storing and running jobs rely on it.

Skills consulted: `python-design-patterns`. No refactoring catalogue was used.

## Files

`app/vault.py`, `_cli/vault_cmd.py`.

## Surviving smells

- `app/vault.py` stays over 500 lines, as before this change.
