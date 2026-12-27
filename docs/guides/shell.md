# Shell Capability

A job runs external commands through the `Shell` capability. You get secret masking, timeouts, retries, cleanup, timing data and a test double, which `subprocess.run` does not give you.

```python
from functualize.job import Shell


def build(sh: Shell) -> None:
    """Build the wheel."""
    sh(["uv", "build"])
```

This guide explains how the capability is meant to be used, what each option does, and which one to choose.

## The idea behind it

**A command's output belongs to the job.** `sh(...)` collects the output and returns it. It does not print it, because only the job knows whether the output is a value to use, a message for a person, or noise.

**What ran is always shown.** The command line is written to stderr as `$ uv build`, with secrets masked. `silent=True` turns that off.

**stdout stays clean.** A job's stdout is its data. A command's output goes there only when the job asks for it, so `func build | jq …` works.

**A failure stops the job.** A command that exits with another code than 0 raises `ShellError`. You never need to check a return code to be safe.

**The error and the output are separate.** The message of a `ShellError` names the command and its exit code. The output is on `error.result`, and the job decides whether a reader should see it. Output can be very long, and it can hold secrets that the command itself printed.

## Choose what happens to the output

| You want to… | Write | What a person sees |
|---|---|---|
| Use the output as a value | `sh(cmd).stdout` | Only the command line |
| Do something, and stay quiet when it works | `sh(cmd)` | Only the command line |
| Show progress while it runs | `sh(cmd, stream=True)` | stdout, line by line |
| Show everything, like a terminal does | `sh(cmd, stream=True, pty=True)` | stdout and stderr, in order |
| Handle the text yourself | `sh(cmd, stream=my_function)` | What your function writes |
| Let the command use the terminal directly | `sh(cmd, capture=False)` | stdout and stderr, but not in the terminal UI |

Four details decide most choices:

- **`stream=True` shows stdout only.** stderr is still collected in `result.stderr`. Many tools report on stderr, for example `python -m unittest`, `docker compose` and `git push`.
- **`stream=True` follows the surface.** The text goes to stdout on the command line and to the output panel in the terminal UI. The result still holds all of it.
- **`pty=True` gives the command a terminal.** The command may then use colours and progress bars. stdout and stderr arrive together in `result.stdout`, lines end in `\r\n`, and `result.stderr` is empty. Do not use it for output that you parse. On Windows it falls back to pipes.
- **`capture=False` bypasses Functualize.** `result.stdout` and `result.stderr` are empty, and the output does not reach the panel of the terminal UI. Use it only for a command that reads from the keyboard.

### Read a value

```python
def release(sh: Shell, out: Stdout) -> None:
    commit = sh(["git", "rev-parse", "HEAD"], silent=True).stdout.strip()
    out.emit({"commit": commit})
```

`silent=True` hides the command line. It suits small lookups that would only distract.

### The result

`sh(...)` returns a `ShellResult`:

| Field | Meaning |
|---|---|
| `returncode` | The exit code. `127` means that the program was not found, `124` that it timed out |
| `ok` | True when the exit code is 0 |
| `stdout`, `stderr` | The collected output. Empty with `capture=False` |
| `command` | The command as text, with secrets masked |
| `duration_ms` | How long it took |
| `pid` | The process id, or `None` when nothing started |

## When a command fails

Pick one of these four. The first is right most of the time.

**Let it fail.** The job stops, and `func` exits with 1:

```python
sh(["uv", "build"])
```

```console
$ func build
$ uv build
Error: ShellError: Command failed (exit 2): uv build
```

**Show why.** Do this when a person needs the command's own words to act:

```python
from functualize.job import Log, Shell, ShellError


def deploy(sh: Shell, log: Log) -> None:
    result = sh(["docker", "compose", "up", "-d"], stream=True, check=False)
    if not result.ok:
        log.error(result.stderr.strip())
        raise ShellError(result)
```

`log.error` writes to stderr on the command line and to the panel in the terminal UI. Check first that the command does not print secrets.

**Say what it means.** Catch the error and raise one that tells the reader what to do:

```python
try:
    sh(["docker", "info"])
except ShellError as error:
    raise RuntimeError("Docker is not running. Start it, then try again.") from error
```

If the check only decides whether the job may start, declare a [precondition](task-runner.md#with-guards) instead. The job then refuses with exit code 3 and does no work.

**Treat it as an answer.** With `check=False` a failure is an ordinary result:

```python
changed = not sh(["git", "diff", "--quiet"], check=False).ok
```

Use `check=False` only when the next line looks at the result. Otherwise a failure disappears.

A timeout raises `ShellError` even with `check=False`, because the command was killed and did not finish. What it printed before that is on `error.result`.

### Exit codes

`func` exits with 1 when a job fails, whatever code the command had. To pass the command's code on, end the job with it:

```python
result = sh(["python3", "check.py"], check=False, stream=True)
if not result.ok:
    sys.exit(result.returncode)
```

Do this only when a caller depends on the number. Codes 2 to 5 already [have a meaning](task-runner.md#pipeline-mode) in Functualize. A caller would read a command's 3 as "the job refused to start".

## Write the command

Use the first form that can express it.

**A list** is the default. Every item is one argument, so spaces and quotes in a value cannot break the command:

```python
sh(["git", "commit", "-m", message])
```

**A template** quotes each value for you. No shell runs, so `|`, `>` and `*` are plain text:

```python
sh("git commit -m {message}", message="Release v1.0")
```

**A shell line** needs `shell=True`. Use it for pipes, redirects and globs:

```python
sh("docker ps | grep nginx", shell=True)
sh("grep {pattern} *.log | sort -u", pattern=text, shell=True)
```

Pass values as parameters, as in the second line, and never with an f-string: a value from outside could then run as a command. A plain string without `shell=True` or parameters is refused, because it could mean either.

The shell is `/bin/sh` on Linux and macOS. On Windows it is `pwsh`, or `cmd` when that is missing. The `program` setting in `[shell]` changes it.

### Run it in the right place

A relative path starts where `func` was run, not where the job file is. Anchor paths when the job belongs to a project:

```python
ROOT = Path(__file__).resolve().parents[1]

sh(["npm", "ci"], cwd=str(ROOT / "web"))
```

`with sh.cd(path):` sets the folder for a block, and nested blocks add up. `with sh.prefix(["poetry", "run"]):` puts words in front of each command in a block. A `cwd=` on one call wins over `sh.cd`.

`env={"DEBUG": "1"}` adds to the current environment. With `replace_env=True` the command gets only what you pass.

## Commands that run for a long time

Set a limit when a command can hang. The command and everything it started are killed:

```python
sh(["npm", "test"], timeout=600)
```

**Follow something until Ctrl+C**, such as logs, a tunnel or a development server. Start it in the background, register how to stop it, and wait for it:

```python
def logs(sh: Shell) -> None:
    """Follow the logs until Ctrl+C."""
    follow = sh(["docker", "compose", "logs", "--follow"], background=True)
    sh.defer(["kill", "--", f"-{follow.pid}"], silent=True)
    os.waitpid(follow.pid, 0)
```

The minus sign before the id stops the command and everything it started. This works on Linux and macOS, and shows the output on the command line, not in the terminal UI.

!!! warning "Ctrl+C does not reach the command itself"
    A command runs in a session of its own, so the terminal sends Ctrl+C to `func` only. Without the cleanup above, the command can keep running after `func` ends. With `stream=True` alone, the first Ctrl+C does not end `func` either. With `pty=True` the command loses its terminal, which stops it only when it next writes something.

**Keep something running while the job works.** Use the same two lines, without the wait:

```python
server = sh(["npm", "run", "serve"], background=True)
sh.defer(["kill", "--", f"-{server.pid}"])
sh(["npm", "run", "test:e2e"], stream=True)
```

A background command returns at once. Its `returncode` of 0 means "started", and 127 means that it could not start, which raises no error. Its output goes straight to the terminal, and `result.stdout` stays empty.

### Clean up

`sh.defer(command)` runs a command when the job ends: after success, after a failure, and after Ctrl+C. The last one registered runs first. A cleanup that fails does not change the job's outcome. `sh.defer` takes a command, not a Python function.

```python
container = sh(["docker", "run", "-d", "nginx"]).stdout.strip()
sh.defer(["docker", "rm", "--force", container])
```

Cleanup does not run when the `func` process itself is ended with SIGTERM or SIGKILL, for example by a service manager or a cancelled CI job.

### Try again

```python
from functualize.job import Retry

sh(["curl", "-fsS", url], retry=Retry(attempts=3, on_exit_codes=(6, 7, 28)))
```

This repeats one command. Name the exit codes that a retry can fix. To repeat a whole job, use `Exec(retry=...)`.

## Commands that ask questions

Prefer the tool's own flag, such as `--yes`. If there is none, answer the prompt:

```python
from functualize.job import Responder

sh(["./install.sh"], pty=True, watchers=[Responder(r"\[y/N\]", "y\n")])
```

Many programs show a prompt only on a terminal, so `pty=True` is usually needed. `FailingResponder` also stops the command when a given text appears.

To send text to a command, use `in_stream`:

```python
sh(["ssh", host, "bash -s"], in_stream=Path("setup.sh").read_text())
```

A program that a person has to operate needs `capture=False`. It can read the keyboard through its stdin, but it cannot open `/dev/tty`, so password prompts of `ssh` and `sudo` do not work this way. Use a key for `ssh`, and `sh.sudo` for `sudo`.

### `sh.sudo()`

```python
sh.sudo(["systemctl", "restart", "nginx"])
```

The password comes from a settings document (`[shell] sudo_password` in `.functualize.toml`, `[tool.functualize.shell]` in `pyproject.toml`, or the global `config.toml`) or from `FUNCTUALIZE_SHELL_SUDO_PASSWORD`. Without one, a person at a terminal is asked. A `[shell]` table in `config.base.toml` is job configuration, not this setting.

## Secrets

Pass a secret as a `Secret`, for example from a [configuration field](configuration.md). It is masked in the command line, in `result.command` and in the error message:

```python
sh(["curl", "-H", header, url])                                # header is a Secret
sh(["docker", "login", "--password-stdin", registry], in_stream=token.get_secret_value())
```

- **The output is not masked.** If the command prints the secret, `stream=True` shows it, and it is in `result.stdout`.
- **Prefer `env=` or `in_stream=` over an argument.** Other users of the computer can read the arguments of a running command.
- **Wrap the value, not the text around it.** An f-string that contains a `Secret` holds only the mask.

## Test a job without running commands

`FakeShell` answers from a table and records every call:

```python
from functualize.job import ShellResult
from functualize.testing import CapturingLog, FakeShell


def test_deploy_starts_the_stack() -> None:
    sh = FakeShell({"docker compose up -d": ShellResult(0, "", "", "docker compose up -d", 1.0)})

    deploy(sh, log=CapturingLog())

    assert sh.calls[0].argv == ["docker", "compose", "up", "-d"]
```

A key is the exact command or a compiled regular expression. A command that is not in the table fails the test. Test the failure too: give the command a `ShellResult` with another code than 0, and `FakeShell` raises `ShellError` as the real shell does.

## Move from a Makefile or Taskfile

| Taskfile | Functualize job |
|---|---|
| `desc` | The function's docstring |
| `cmds` | One `sh([...])` for each command |
| Output of `cmds` | `stream=True`, with `pty=True` when stderr matters |
| `silent: true` | `silent=True` |
| `dir` | `cwd=`, or `with sh.cd(...)` |
| `env` | `env=` |
| `vars` with `sh:` | `sh([...], silent=True).stdout.strip()` |
| `{{.CLI_ARGS}}` | A parameter: `args: Annotated[list[str] \| None, Arg()] = None` |
| `requires: vars` | A parameter without a default |
| `deps` | `@job(deps=Deps("other"))` |
| `preconditions` | `Guards(preconditions=[Precondition("test -f .env", msg="…")])` |
| `status` | `Guards(status=["test -d node_modules"])` |
| `sources`, `generates` | `Fingerprint(sources=[...], generates=[...])` |
| `ignore_error: true` | `check=False`, and look at the result |
| `defer` | `sh.defer([...])` |
| `interactive: true` | `capture=False` |

Two habits need to change. A Taskfile prints all output, and a job prints what you choose. A Taskfile command is a shell line, and a job's command is a list, so pipes and globs need `shell=True` or a few lines of Python.

## All options

| Option | Default | Meaning |
|---|---|---|
| `capture` | `True` | Collect stdout and stderr in the result |
| `stream` | `None` | `True` shows stdout live; a function receives each piece of stdout as it arrives |
| `check` | `True` | Raise `ShellError` when the exit code is not 0 |
| `cwd` | `None` | Folder to run in |
| `env`, `replace_env` | `None`, `False` | Add to the environment, or replace it |
| `in_stream` | `None` | Text for the command's stdin |
| `timeout` | `None` | Seconds until the command is killed |
| `retry` | `None` | A `Retry` for this command |
| `shell` | `False` | Run the string with a shell |
| `pty` | `False` | Give the command a terminal |
| `watchers` | `None` | `Responder` objects that answer prompts |
| `background` | `False` | Start the command and return at once |
| `label` | program name | Name in the timing data |
| `silent` | `False` | Do not show the command line |

Each command appears in the timing data as `shell.<label>`, and sends the events `shell.command.start` and `shell.command.end`.

## See also

- [Composing Capabilities](composition.md): how `Shell` works together with the other capabilities
- [Task Runner Guide](task-runner.md): `@job` with dependencies, guards and fingerprints
- [`ShellError` and `FailingResponder`](../api/context.md#shell-capability-errors-and-responders) in the API reference
