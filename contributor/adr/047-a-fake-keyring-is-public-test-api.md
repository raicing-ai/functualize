# ADR-047: A fake OS keyring is public test API

**Status**: accepted
**Date**: 2026-12-01
**Deciders**: maintainer

## Context

The vault key comes from `$FUNCTUALIZE_VAULT_KEY` or from the OS keyring, and
a keyring can be unlocked, locked, empty or missing. Each state is a different
answer from a run (ADR-023): unlocked reads silently, locked refuses at once and
names `func builtin vault unlock`, missing refuses and names the env key. Those
answers are behaviour a project — and every credential plugin — needs to test.

Core already had a faithful way to produce them: `tests/integration/_fake_keyring.py`,
a stand-in for the `secretstorage` package that the real `keyring` Secret
Service backend and functualize's real adapter run on top of. It lived in the
test tree, so nothing outside core's own suite could use it.

The Bitwarden credential plugin's promotion to Tier 1 needed exactly that: its
journey tests cover both key sources (environment and keyring), and the plugin
test standard asks for them. The plan first reached into core's test tree by
path, which the architecture gate named as *Inappropriate Intimacy*. The
alternative, copying the fake, would have been a second stand-in drifting from
the backend it imitates.

A test must never produce these states on the developer's real keyring: an
unlock prompt from a test, or a probe against a real Secret Service daemon, is
the hazard the fake exists to remove.

## Decision

Publish the stand-in as `functualize.testing.FakeKeyring` (and the state type
`FakeKeyringState`):

- `FakeKeyring(root, *, state, key, unlock)` — the five states core's E2E
  already relied on (`unlocked`, `locked`, `empty`, `absent`, `raises`) and an
  unlock answer (`accept`, `cancel`), with state shared through `root` by every
  process of one test.
- `env()` for a `func` child (a two-line shim package first on `PYTHONPATH`, the
  Secret Service backend selected, the fake configured); `activate()` for the
  current process, which re-runs `keyring`'s own backend selection with the fake
  swapped in — so "absent" reads as no keyring in-process exactly as in a child
  — and restores everything after.
- `calls()`, `locked` and `stored_key` to observe what a run touched and left —
  the touches, whether an unlock happened, and the key still stored.
- The stand-in module itself is private (`testing/_secretstorage.py`); its
  configuration variables are namespaced `FUNCTUALIZE_FAKE_KEYRING_*`.
- Its environment also points the D-Bus session bus at an address nothing
  listens on. If the shim ever fails to load, the real `secretstorage` finds no
  bus instead of the developer's keyring. (This was observed: with the shim
  deliberately broken during development, child processes reached the real
  session bus.)

Core's keyring E2E moves onto it and the private copy is deleted: one fake.

### Amendment — 2026-12-05: `stored_key`

`stored_key` is added to the public surface as a read-only property: the vault
key the keyring holds now, as hex, or `None` when it holds nothing.

The plugin test standard asks a keyring stand-in to report, after a run, both
what was touched *and* the stored key. `calls()` covered the first half; the
second had no accessor, so the value was only reachable by reading the fake's
own state file — the private layout this ADR exists to keep out of a consumer's
test. It belongs here rather than in a plugin's promotion PR: the file is
core's, and a testing-surface addition should not ride on a release claim.

It publishes what the fake already holds — it adds no writer, no real keyring
and no credential. Because it reads the state every process of the test shares,
it reports the stored key after a run, not whether an unlock occurred. `calls()`
and `locked` report the unlock event and the state the run left behind.

## Consequences

### Positive

- A project can test its own behaviour in each keyring state through a
  supported door, and a credential plugin's journey tests cover the keyring key
  source without reaching into core's test tree.
- One stand-in, pinned three ways: its own tests, core's keyring E2E, and every
  plugin journey that uses it.

### Negative

- Its behaviour is now a promise: changing a state's meaning is a public-API
  change, recorded in the changelog.
- Linux only. On macOS and Windows core reads the keyring through other
  adapters, so a Secret Service fake would test nothing a user runs there;
  construction raises `RuntimeError` saying so rather than passing vacuously.
- Requires the `keychain` extra (`functualize[keychain]`).

### Neutral

- The module ships in the wheel, as `FakeShell` and `FakeStdout` already do.
- It serves a stored key and does not accept new items; `vault init` writing
  to the keyring stays out of its scope.

## Alternatives Considered

| Alternative | Pros | Cons | Why rejected |
|-------------|------|------|-------------|
| Plugin tests import `tests/integration/_fake_keyring.py` by path | No API change | Couples a plugin's suite to core's test-tree layout; unusable by user projects | Named *Inappropriate Intimacy* by the plan's architecture gate |
| Copy the fake into each plugin | No coupling | Duplicate stand-ins drift from each other and from the backend | Duplicate Code with a correctness cost |
| Skip the keyring key source in plugin journeys | Simplest | Drops a dimension the plugin test standard requires | Coverage loss |
| Fakes for macOS and Windows keyrings too | Cross-platform | Different backends and adapters, each a project of its own | Out of scope; the Linux fake covers the adapter a CI runner uses |
