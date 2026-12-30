# Contracts: screen-switch-proof

External interfaces only. Behavior is in `spec.md`. Names are provisional until
the general prompt rules are specified; nothing here is released.

## Keys in the screens

| Key | When | Effect |
|---|---|---|
| `ctrl+t` | any time | change between the inline and the full screen |
| `f2` | input is locked | unlock |
| `ctrl+c` | a job is running | cancel; 1 second or more later: forced stop |
| `ctrl+q` | a job is running | refused with a message (temporary) |

All other keys are unchanged.

## Jobs

```python
class RunStopped(BaseException):          # functualize.types
    """Raised in a job whose run was stopped from the terminal.

    Not an ``Exception``, so ``except Exception`` lets it through. Catch it only
    to clean up, then raise it again.
    """

    reason: Literal["cancelled", "not_answered"]
```

In the new screens, a prompt whose run is cancelled raises this. It does not return
`False`, `None` or a default. Everywhere else prompts behave as before.

## Hosts

`functualize.ui.TerminalSession` runs one job for a terminal and changes its screens.
It is exported because the command line may use public names only. It is provisional and
undocumented until a later step fixes its interface.

## Results

| What happened | Saved status | Exit code of `func` |
|---|---|---|
| The job let `RunStopped("cancelled")` through | `cancelled` | 1 |
| The run was stopped as "not answered", whatever the job does with the exception | `failure` | 1 |
| The job caught a cancel and returned, or failed in another way | its own | its own |
| Forced stop, result not saved | none; stays unfinished | 130 |
| Forced stop, result already saved | the saved one | 130 |

As today, a `func` that is left with `Ctrl+Q` returns the code of its last job.

## Messages

On stderr, one line each, wrapped here:

```text
functualize: the full screen could not open (<reason>). Back to the inline screen.
functualize: force stopped. <job> (<run id>) did not finish and stays unfinished.
functualize: force stopped. <job> (<run id>) had already finished: <status>.
Sent a kill signal to <n> commands started through Functualize; not checked whether they ended.
Could not send a kill signal to <n> commands: <commands>.
functualize: the terminal could not be restored, so func cannot ask "<question>".
functualize: the terminal could not be restored. Run `reset` if it behaves strangely.
```

A message never contains an answer, a default or a secret.

## Unchanged

`PromptCollector`, `PromptRequest`, `PromptResponse`, `Surface`, `push_surface`,
the run record's format, every command's output, and `func <job>`.
