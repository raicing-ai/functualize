# Plan

## BEFORE

```
_cli/vault_cmd.py (delivery) --> app/vault.py (public)
                                   resolve_vault_identity: declared groups only
                                     --> app.get_group_options_spec
                                           --> _app/impl.py (canonical key)
                                                 X _types/group_options.py (raw group)
app/utils.py vault_sync --> _config/vault_declarations.py (raw target)
_engine --port--> _app/vault_reader.py (raw address) --> _config/vault_source.py
```

Smells: **primitive obsession** (an address is a bare string with two
spellings) and, from it, **shotgun surgery** (each reader must remember to
canonicalize).

## AFTER

```
_types/naming.py normalize_name   (foundation, the one policy)
   ^            ^
   |            +-- _types/group_options.py  canonical at class creation
   +-- _primitives/vault_identity.py  VaultIdentity.for_group(address, field)
          ^               ^                     ^
   app/vault.py    _app/vault_reader.py   _config/vault_declarations.py
   (undeclared= opt-in; put, sync)
```

Every arrow points down to a foundation layer; no peer-layer edge is added.

Skills consulted: `python-design-patterns`. No refactoring catalogue skill is
available in this session; the smell names used are the ones this repository's
workflow lists.

## Approach

The canonical form is applied where an address enters: class creation, the
identity constructor for groups, and the declaration parser. Discovery's cache
persists group paths, so its version is bumped to drop raw ones.

## Surviving smells

- **Flag argument**: `undeclared: bool` on two public functions. Accepted: a
  second pair of functions would duplicate validation. No review needed beyond
  B1 itself.
- `app/vault.py` stays over 500 lines, as before this change.
- `_plugins/loader.py` was over 500 lines before this change (`PluginLoader.load_all`
  is a *long method*); recording failed loads adds about 25. Not split here: the
  split is its own refactor, outside this feature.

## Risks

An entry stored under a raw spelling would stop resolving. No released command
could write one: `put` and `sync` only stored a declaration found under its
canonical key.

`vault put --undeclared`, and `vault sync` for a block with `undeclared = true`,
import the modules of jobs that take an injected type, because a cached job names
that type but not its fields. One that does not load refuses the store, so a
permanently broken job file has to be fixed or removed first. The same holds for
a plugin that does not load, a file the pre-filter cannot read, a malformed job
entry point, and a job a name collision leaves out.

Behaviour that changes for every command, not only the vault: on a cold scan,
what a job module prints on import goes to stderr, and a module calling
`sys.exit()` on import is reported as not loaded instead of ending the command.
A malformed job entry point is now listed in `builtin info`'s discovery failures.

Not covered, and recorded as follow-ups: `JobSources(lazy=False)` drops standalone
`GroupOptions` and keeps a stale failure until `refresh()`; a job whose
annotations do not resolve carries no contract for its options, so the check
skips it without importing it.
