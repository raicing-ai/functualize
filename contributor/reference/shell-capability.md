# Shell Capability Reference

**Audience:** contributors working on the `Shell` capability or engine integration.

How to *use* the capability is in the [Shell guide](../../docs/guides/shell.md). This page
holds what a contributor needs on top of it: where the parts live, why they behave as they
do, and what must not change by accident.

## 1. Layer placement

| Layer | Location | Purpose |
|-------|----------|---------|
| Vocabulary | `_types/shell.py` | `ShellResult`, `ShellError`, `Responder`, `FailingResponder` |
| Implementation | `_engine/capabilities/shell.py` | `WiredShell`: command forms, subprocess lifecycle |
| Wiring | `_engine/executor.py` (`_resolve_shell_sinks`) | Chooses the echo and output channels of the surface |
| Public API | `functualize.job` | Re-exports for job authors |
| Testing | `functualize.testing` | `FakeShell` |
| Redaction | `_types/redaction.py` | `Secret`, `redact`, `reveal` |

## 2. Design intent

- **Output is returned, not printed.** Only the job knows whether output is a value, a
  message or noise. `stream=True` is how a job asks for it to be shown.
- **The echo is a diagnostic, streamed output is data.** `$ cmd` goes to stderr when output
  is piped; streamed stdout goes to stdout. So `func build | grep …` sees only the command's
  own output. In the TUI both go to the panel.
- **The echo is on by default.** A task runner that hides what it ran is confusing.
  `silent=True` removes it.
- **`ShellError` does not put the output in its message.** It names the command and the exit
  code, and carries the full `ShellResult` as `.result`. The job decides what to show. Keep
  them separate: output can be very long, and it is not redacted.
- **A bare string is refused.** It could be a shell line or a program name, and splitting it
  silently is where injection bugs start.
- **A timeout always raises**, also with `check=False`: a killed command has no clean exit.

## 3. Command forms

| Form | Runs as |
|---|---|
| `sh(["git", "commit", "-m", msg])` | argv, no shell |
| `sh("git commit -m {msg}", msg=msg)` | values quoted, then split to argv; no shell |
| `sh("cat *.log \| sort", shell=True)` | the platform shell, verbatim |
| `sh("grep {p} *.log", p=pattern, shell=True)` | values quoted, then the platform shell |

The platform shell is `/bin/sh -c`, or on Windows `pwsh` with a fallback to `cmd`. `[shell]
program` overrides it.

## 4. How output moves

| Call | `result.stdout` | `result.stderr` | Shown live |
|---|---|---|---|
| default | yes | yes | nothing |
| `stream=True` or a callable | yes | yes | stdout |
| `pty=True` | both streams, joined | empty | only with `stream` |
| `capture=False` | empty | empty | both, inherited from the process |
| `background=True` | empty | empty | both, inherited from the process |

Inherited output bypasses `sys.stdout`, so the TUI panel never receives it.

The options and their defaults are listed in the guide under *All options*, and the fields of
`ShellResult` under *The result*. The signature of `WiredShell.__call__` is the source.

## 5. Process lifecycle

- Each command starts in a session of its own (`start_new_session` on POSIX), so a timeout can
  kill the whole process group.
- The cost is that the terminal does not deliver Ctrl+C to the command. It can
  outlive `func` in every mode. With `pty=True` it loses its terminal and stops when it next
  writes. With `stream=True` alone, `func` waits in the reader threads until a second Ctrl+C.
  A job that follows something uses `background=True` with `defer`, as the guide shows.
- For the same reason `/dev/tty` cannot be opened by the command.
- A program that cannot start gives `returncode` 127, with the OS error in `stderr`.
- `sh.cd(path)` and `sh.prefix(words)` are nestable context managers. A prefix is put in front
  of the argv; it is not a shell statement.

## 6. `sh.sudo()`

`sh.sudo(["systemctl", "restart", "nginx"])` runs `sudo -S` and answers its prompt with a
`FailingResponder`, which stops on `Sorry, try again`.

- The password comes from `password=`, then from the `[shell] sudo_password` setting or
  `FUNCTUALIZE_SHELL_SUDO_PASSWORD`, then from a prompt when the surface is interactive.
- `preserve_env=True` adds `--preserve-env`. The default is `False`.
- Only the list form is accepted.

## 7. `sh.defer(command, **options)`

- Takes a command and the options of `sh(...)`, not a Python callable.
- Runs last in, first out, when the engine leaves the job: after success, failure, a timeout
  or Ctrl+C.
- Runs with `check=False`, so a failing cleanup never replaces the job's own outcome.
- Background commands that are still running are left alone. `defer` is how a job stops them.

## 8. Secret masking

`Secret` values in the list form, in template parameters and in `env` are replaced by the mask
in the echo, in `ShellResult.command`, in `ShellError` and in the event payloads.

The command's **output is not masked**, neither in the result nor when it is streamed.

## 9. Perf and events

- `shell.command.start` and `shell.command.end` events. Output is never sent as events.
- One perf phase for each call, named `shell.<label>`. The label defaults to the program name.
- A background command sends only the start event and has no perf phase.

## 10. Testing with `FakeShell`

```python
from functualize.job import ShellResult
from functualize.testing import FakeShell

sh = FakeShell({"git status": ShellResult(0, "clean\n", "", "git status", 1.0)})

assert sh(["git", "status"]).stdout == "clean\n"
assert sh.calls[0].argv == ["git", "status"]
```

- Keys are the exact command, or a compiled regular expression matched with `search`.
- `.calls` holds one record for each call, with `argv`, `command` and `kwargs`.
- A command without an entry raises `AssertionError`.
- A non-zero result raises `ShellError` unless `check=False`, as the real shell does.
