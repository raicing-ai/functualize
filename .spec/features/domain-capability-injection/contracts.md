# Contracts — domain capability injection

## Job author

```python
from functualize_ai import AI
from functualize_tasks import Tasks

def prepare(ai: AI, tasks: Tasks) -> str: ...
```

`AI` and `Tasks` remain the existing importable classes. They are injected parameters: no caller-visible option, positional value, or schema property is added. Supplying either name at the call door retains the framework-supplied-argument refusal.

## Project configuration

```toml
[ai]
provider = "pydantic"

[tasks]
provider = "local"
```

Each key chooses one installed entry-point implementation of the matching domain. Omission chooses the only installed implementation; omission with several installed implementations is ambiguous. The selected name is the entry-point name from the domain SDK metadata group, not a second job-level selector.

## Boot and execution

- Domain metadata is read from `functualize.domains`; each metadata record names its provider entry-point group and job-facing capability class.
- The selected provider plugin registers through the normal application plugin host before `APP_READY`; its ready hook can use resolved configuration and register DI values before registry freeze.
- A job requiring a domain capability is admitted only if the matching job-facing type has a resolvable DI binding after ready hooks. The execution engine resolves that same binding when invoking the job. Unknown or ambiguous selection cannot become a silent default.
- Cold and warm boot make the same availability decision from current installed entry points and current project config. Descriptor cache layout is unchanged.

## Refusal examples

- No AI provider: message includes `functualize-ai-pydantic`.
- No Tasks provider: message includes `functualize-tasks-local`.
- Multiple AI providers, no selector: message includes `[ai] provider`.
- Multiple Tasks providers, no selector: message includes `[tasks] provider`.
- Named provider unavailable: message includes the configured provider name and corresponding configuration key.

The exact sentence and whether refusal surfaces during boot or execution are implementation details; the actionable content and nonzero CLI result are contract terms.
