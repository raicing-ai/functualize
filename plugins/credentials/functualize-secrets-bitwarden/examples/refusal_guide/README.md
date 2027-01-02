# Refusal guide

When `func builtin vault sync` cannot fetch a value, it says which provider
refused and by which exception **class**, and exits non-zero:

```console
$ func builtin vault sync
...
bwpm: BwSessionLockedError during fetch
```

It never prints the provider's own message, because that text could carry a
credential. `refusal_guide.py` turns the class into the fix, and checks a
reference before you sync. Run it from this directory.

## Look up a refusal

```bash
python refusal_guide.py "bwpm: BwSessionLockedError during fetch"
```

```console
The vault is locked. Pass `BW_SESSION` to the single command: `BW_SESSION="$(bw unlock --raw)" func builtin vault sync` (or `push`). The plugin never unlocks for you.
```

A bare class name works too: `python refusal_guide.py AmbiguousKeyError`.

## Check a reference before syncing

```bash
python refusal_guide.py "bws://DB_PASSWORD?project=aaaaaaaa-1111-4222-8333-444444444444"
```

```console
bws: key 'DB_PASSWORD' in organization $BWS_ORGANIZATION_ID, project aaaaaaaa-1111-4222-8333-444444444444
```

A typo is refused with the closest valid spelling and nothing is fetched:

```bash
python refusal_guide.py "bwpm://deploy-token/pasword"
```

```console
InvalidReferenceError: Unknown field 'pasword'. Did you mean 'password', or 'field:pasword' for a custom field? Honoured fields: notes, password, totp, uri, username, or a custom field as 'field:<name>'.
  in reference: 'deploy-token/pasword'
```

## Try one fetch from Python

```python
from refusal_guide import diagnose

print(diagnose("bwpm://deploy-token/password"))
```

`diagnose` fetches once and returns `ok: …` or `<ExceptionClass>: <fix>`. It
never returns the value.

## The table

`REMEDIES` in `refusal_guide.py` holds one entry for every exception class the
plugin exports. The test fails if a class is added without a fix. The
plugin's README carries the same table.
