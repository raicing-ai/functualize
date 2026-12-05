# FakeKeyring.stored_key — Task List

Goal: a project's test can observe the vault key a `FakeKeyring` holds after a
run, through the public test API, without reading the fake's own state file.

Scope: one read-only accessor on `functualize.testing.FakeKeyring`, its
documentation, its decision record, its public-surface pin, and one test that
observes it after a child run. No writer, no real keyring, no credential.

## Tasks

- **T1** — `stored_key` on `src/functualize/testing/fake_keyring.py`: a
  read-only property returning the hex key from the state every process of one
  test shares, `None` when the keyring holds nothing.
- **T2** — `docs/api/testing.md`: the member in the class sketch, the
  description table, and the worked example.
- **T3** — `contributor/adr/047-a-fake-keyring-is-public-test-api.md`: a dated
  amendment recording the accessor as part of the public testing surface.
- **T4** — `tests/test_public_api_surface.py`: pin `FakeKeyring`'s public
  members by name and the property as read-only.
- **T5** — `tests/test_testing_fake_keyring.py`: observe
  `keyring.stored_key == key` after a child run through `env()`, for `unlocked`,
  `locked` (after a child unlock) and `empty`.
- **T6** — `CHANGELOG.md`: an `[Unreleased]` entry.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 1, "tasks": ["T1", "T2", "T3", "T6"]},
    {"id": 2, "tasks": ["T4", "T5"]}
  ]
}
```

T4 and T5 assert against the accessor and can only be written once its shape is
fixed by T1; the documentation, the decision amendment and the changelog entry
describe the decision and are independent of the implementation.
