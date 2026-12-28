# Testing Module

::: functualize.testing
    options:
      show_root_heading: true
      members_order: source

---

## Overview

`functualize.testing` provides test doubles and builders for unit testing jobs without spawning processes, hitting the filesystem, or standing up a live app.

**Module location:** `src/functualize/testing/`

### Public API

```python
from functualize.testing import (
    TestRunContext,
    CapturingLog,
    MockInvoke,
    AutoPrompt,
    NoopPerf,
    FakeShell,
    FakeShellCall,
    FakeStdout,
    FakeKeyring,
    FakeKeyringState,
)
```

`TestRunContext`, `CapturingLog`, `MockInvoke`, `AutoPrompt`, `NoopPerf`, and `FakeShell` are covered in the [Composing Capabilities](../guides/composition.md) and [Shell Capability](../guides/shell.md) guides. `FakeShellCall`, `FakeStdout` and `FakeKeyring` are documented here.

`TestRunContext.tags(rc)` returns the tags that a job added with [`rc.tag`](../guides/tags.md#test-a-job-that-adds-tags), in order, as `name` or `name=value`.

---

## `FakeShellCall`

A single recorded `FakeShell` invocation. `FakeShell` (the `Shell` capability's test double) appends one of these to `fake.calls` for every command it resolves, whether or not the command was actually mapped to a result.

```python
@dataclass(frozen=True)
class FakeShellCall:
    argv: list[str]
    command: str
    kwargs: dict[str, Any] = field(default_factory=dict)
```

| Attribute | Type | Description |
|---|---|---|
| `argv` | `list[str]` | The resolved argument vector — the list form, or the display string split back apart. |
| `command` | `str` | The display string the command resolved to (what a mapping key matches against). |
| `kwargs` | `dict[str, Any]` | The keyword options passed to the call — includes an effective `cwd` when the call ran inside a `sh.cd(...)` block. |

```python
from functualize.testing import FakeShell

fake = FakeShell({"git status": ShellResult(0, "clean\n", "", "git status", 12.0, None)})
deploy(sh=fake)

assert fake.calls[0].argv == ["git", "status"]
assert fake.calls[0].command == "git status"
```

---

## `FakeStdout`

An in-memory double for the `Stdout` capability (`out: Stdout`). Records what a job emits so pipeline behavior can be asserted without capturing a real process's stdout.

```python
class FakeStdout:
    def __init__(self, output_format: str = "auto") -> None: ...

    emitted: list[Any]      # objects passed to emit(), in order
    writes: list[str | bytes]  # raw payloads passed to write(), in order

    @property
    def text(self) -> str: ...  # everything written so far, as a pipe consumer would see it

    def emit(self, value: Any) -> None: ...
    def write(self, data: str | bytes) -> None: ...
```

| Member | Type | Description |
|---|---|---|
| `output_format` (constructor arg) | `str` | The format `emit` renders with — `"auto"` (default, dispatch by value type), `"json"`, `"ndjson"`, `"raw"`, or `"none"`. Mirrors the `--emit-format` flag so a test can pin the wire shape a caller would get. |
| `emitted` | `list[Any]` | The *objects* handed to `emit()`, in order — assert on data, not on formatting. |
| `writes` | `list[str \| bytes]` | Raw `write()` payloads, in order. |
| `text` (property) | `str` | The rendered stream exactly as a pipe would see it — assert on the wire format. |

```python
from functualize.testing import FakeStdout

fake = FakeStdout()
run_job(export, out=fake)

assert fake.emitted == [{"id": 1}, {"id": 2}]
assert fake.text.splitlines() == ['{"id":1}', '{"id":2}']
```

---

## `FakeKeyring`

A stand-in OS keyring — the Linux Secret Service — for testing what a project
does in each keyring state, without touching the machine's real keyring.
functualize's real keyring code (the `keyring` backend and its Secret Service
adapter) runs unchanged on top of it, so what a test observes is what a user's
run would do.

```python
FakeKeyringState = Literal["unlocked", "locked", "empty", "absent", "raises"]

class FakeKeyring:
    def __init__(
        self,
        root: Path,
        *,
        state: FakeKeyringState = "unlocked",
        key: str | None = None,
        unlock: Literal["accept", "cancel"] = "accept",
    ) -> None: ...

    def env(self) -> dict[str, str]: ...
    def activate(self) -> ContextManager[None]: ...
    def calls(self) -> list[str]: ...
    @property
    def locked(self) -> bool: ...
    @property
    def stored_key(self) -> str | None: ...
```

| Member | Description |
|---|---|
| `root` | A scratch directory the fake owns: its shim package, the state shared by every process of one test, and the call log. |
| `state` | `unlocked` and `locked` hold `key`; `empty` is unlocked and holds nothing; `absent` has no Secret Service at all; `raises` fails any process that touches it — for runs that must never reach the keyring. |
| `key` | The stored vault key (hex). Required for `unlocked` and `locked`. |
| `unlock` | The answer a person gives if a run asks to unlock: `accept` or `cancel`. |
| `env()` | Variables to merge into a **child** process's environment (`func`). |
| `activate()` | A context manager that puts the **current** process on the fake — an embedding `FunctualizeApp` — and restores everything on exit. It runs the same backend selection a fresh process runs, so `absent` reads as "no keyring" here exactly as in a child. |
| `calls()` | Every touch, in order: `import` (a child loaded the fake), `dbus_init`, `get_secret`, `unlock` (a prompt was requested). |
| `locked` | The state now, after any unlock a run performed. |
| `stored_key` | The vault key the keyring holds now, as hex — read-only, and `None` when it holds nothing (`empty`, `absent`). It is read after a run from the state every process shares, so a run can be observed to have left the stored key alone. |

```python
from functualize.testing import FakeKeyring

keyring = FakeKeyring(tmp_path / "keyring", state="locked", key=vault_key_hex)
run = subprocess.run(["func", "deploy"], env={**os.environ, **keyring.env()})

assert run.returncode != 0             # refused: the keyring is locked
assert "unlock" not in keyring.calls() # and a run never prompts
assert keyring.stored_key == vault_key_hex  # and the stored key is unchanged
```

**Platform.** Linux only: on macOS and Windows functualize reads the platform's
own keyring through a different adapter, so constructing a `FakeKeyring` there
raises `RuntimeError`. **Requires** the `keychain` extra (`functualize[keychain]`). It serves a stored key;
it does not accept new items. Its environment also points the D-Bus session bus
at an address nothing listens on, so a test that somehow misses the fake fails
rather than reaching the developer's real keyring.

Worked example: `examples/standalone/secrets_lab/tests/test_keyring_states.py`.
Decision record: ADR-047.
