# AI Capability

The AI domain SDK (`functualize-ai`) provides LLM interaction for jobs — structured output, tool calling, streaming, and budget enforcement. It works with any provider via the `AIProvider` protocol.

---

## Quick Start

```python
from functualize_ai import AI, ToolScope, AILimits
from functualize.job import RunContext

def summarize(ai: AI, rc: RunContext):
    summary = ai.complete("Summarize this document...", response_model=Summary)
    rc.log(f"Summary: {summary.title}")
```

The `AI` capability is injected via DI when an AI provider plugin is installed.

---

## Methods

### `ai.complete(prompt, response_model=None)`

Call the LLM and optionally parse structured output:

```python
# Raw text response
text = ai.complete("What is Python?")

# Structured output (validated against Pydantic model)
from pydantic import BaseModel

class Summary(BaseModel):
    title: str
    key_points: list[str]

result = ai.complete("Summarize...", response_model=Summary)
# result is a validated Summary instance
```

### `ai.run(prompt, tools=ToolScope)`

Multi-turn execution with tool access:

```python
scope = ToolScope.only(["search", "read-file"])
result = ai.run("Find and summarize the README", tools=scope)
# result is an AIResult with output, tool_calls, token_usage, duration
```

When an AI provider plugin injects `ai` into a job, this call offers matching
jobs from the app without a `job_registry=` argument. Each job tool includes
its inherited group options when the app's discovery cache contains them;
these options are optional inputs in the published schema. An explicit
`job_registry=[]` selects no job tools. A directly constructed `AI` and a
`ToolScope.to_tool_defs(registry)` call without group context retain their
descriptor-only behavior.

### `ai.stream(prompt)`

Streaming response as an iterator:

```python
for chunk in ai.stream("Write a long essay..."):
    print(chunk, end="")
```

### `ai.extract(text, model=T)`

Extract structured data from unstructured text:

```python
class Contact(BaseModel):
    name: str
    email: str

contact = ai.extract("Email john@example.com, he's John Smith", model=Contact)
```

---

## ToolScope

Restrict which tools the AI can access (deny-by-default):

```python
from functualize_ai import ToolScope

# By job name
scope = ToolScope.only(["read-file", "search-docs"])

# By tag
scope = ToolScope.tagged("safe", "read-only")

# By group
scope = ToolScope.group("utilities")

# Plain Python functions
def search(query: str) -> str:
    return f"Results for {query}"

scope = ToolScope.functions([search])

# Combine scopes
combined = scope_a + scope_b

# Add instructions
scope = scope.with_instructions("Only search public docs")
# Require approval before any tool in this scope runs.
# The gate sees the tool name, its arguments and a ToolCallContext,
# and must return True to let the call run.
def approve(tool_name, args, ctx):
    return tool_name != "delete-records"

scope = scope.approval_required(approve)
# Without a gate, every call to these tools is refused:
locked = scope.approval_required()
```

A refused call is returned to the model as a refusal message, and the run
continues. Approval applies only to the tools of the scope it was called
on, so `+` does not spread it. A gate that raises ends the run.

---

## Budget Enforcement

Control AI spending with `AILimits`:

```python
from functualize_ai import AILimits

limits = AILimits(
    budget_usd=1.00,       # Max cumulative spend per scope
    max_tool_calls=10,     # Stop after N tool calls
    timeout_seconds=60,    # Wall-clock timeout
    max_tokens=4096,       # Max response tokens
)

result = ai.run("Complex analysis...", tools=scope, limits=limits)
```

Budget is tracked per `WorkflowScope` via the `ai:budget_spent` state key.

---

## Configuration

Select the implementation in the framework settings file. This is read before
the application configuration chain exists. In each project directory,
`[tool.functualize]` in `pyproject.toml` is the first choice and
`.functualize.toml` the second: where both files declare settings in the same
directory, the `pyproject.toml` table wins and `.functualize.toml` is not read.
(The declaration table in
[Where project configuration is declared](configuration.md#where-project-configuration-is-declared)
covers this precedence; rows 1–3 are the ones that apply here.)

<!-- ai-config:pyproject -->
```toml
# pyproject.toml
[tool.functualize.ai]
provider = "pydantic"
```

The same key as a standalone file, the second choice in its directory:

<!-- ai-config:provider -->
```toml
# .functualize.toml
[ai]
provider = "pydantic"
```

Configure the provider's behavior in the application configuration file (or
`config.<env>.toml` for an environment-specific value):

<!-- ai-config:settings -->
```toml
# config.base.toml
[ai]
model = "gpt-4o"
max_tokens = 2048
budget_usd = 5.00
timeout_seconds = 120
```

Provider selection is read twice, and the readers differ. Boot-time selection —
which installed implementation loads — reads the framework settings walk and
nothing else: the three declarations of
[Where project configuration is declared](configuration.md#where-project-configuration-is-declared)
(rows 1–3: `[tool.functualize]` in `pyproject.toml` first, `.functualize.toml`
second, `.functualize/.functualize.toml` third, one per directory) from the
working directory upward, stopping at the first layer that declares
`root = true` — that layer included. No environment variable selects the boot
provider, and it does not read the application configuration file. When no
root stops the walk, the trailing layer is the user data directory, searched
for the same three declarations as every project directory — `pyproject.toml`
first, `.functualize.toml` second, `.functualize/.functualize.toml` third. The
directory is `$XDG_DATA_HOME/functualize` when `XDG_DATA_HOME` is set,
`%LOCALAPPDATA%\functualize` on Windows (falling back to
`~/AppData/Local/functualize`), and `~/.local/share/functualize` as the Unix
default. A project file outranks it. One of the three candidates, at the path
the variable spells:

<!-- ai-config:user-data -->
```toml
# $XDG_DATA_HOME/functualize/.functualize.toml
[ai]
provider = "pydantic"
```

The AI plugin's own `AIConfig`, the object `resolve_ai_provider(app)` selects
from, is read through the application configuration chain, so it accepts
`AI_PROVIDER` like any other key:

<!-- ai-config:provider-environment -->
```bash
export AI_PROVIDER=pydantic
```

`AI_PROVIDER` therefore does not change which provider boots; it changes what
`resolve_ai_provider(app)` selects, and a provider name that is not installed
raises `AINotAvailableError` there. The `FUNCTUALIZE_AI_*` spellings configure
neither path.

<!-- ai-config:environment -->
```bash
export AI_MODEL=gpt-4o
export AI_MAX_TOKENS=2048
export AI_BUDGET_USD=5.00
export AI_TIMEOUT_SECONDS=120
```

---

## Testing

Use `MockAI` for fast, deterministic tests without API keys:

```python
from functualize_ai.testing import MockAI

ai = MockAI(responses={
    "*summarize*": Summary(title="Test", key_points=["point1"]),
    "*": "Default response",
})

result = ai.complete("Please summarize...", response_model=Summary)
assert result.title == "Test"
assert ai.call_count == 1
assert "summarize" in ai.last_prompt
```

MockAI matches prompts using glob patterns against the `responses` dict.

---

## Events

The AI capability emits structured events:

| Event | Payload |
|-------|---------|
| `ai.call.started` | prompt_length, model, tools_count |
| `ai.call.completed` | TokenUsage, duration_ms, tool_calls_count |
| `ai.call.failed` | error message, duration_ms |
| `ai.budget.exceeded` | limit, actual_spend, job_name |
| `ai.tool.called` | tool_name, args, duration_ms, status |

Subscribe via the event bus:

```python
@app.hooks.on_event("ai.call.completed")
def log_usage(event):
    print(f"Tokens used: {event.payload['token_usage'].total_tokens}")
```

---

## Gate Strategies

The AI SDK registers one gate **strategy** and two gate **presets**. They are
different things, they are reached through different APIs, and mixing them up
is a `ValueError` at import time — so the distinction comes first.

### Strategies vs. presets

A **strategy** is one way to resolve a gate. A **preset** is a named fallback
ladder over several strategies.

| Name | Kind | Registered by |
|---|---|---|
| `resolve` | strategy | core, at boot |
| `prompt` | strategy | core, at boot |
| `ai_inbound` | strategy | `functualize-ai` |
| `ai_outbound` | strategy | `functualize-mcp` |
| `decision` | strategy | `functualize-decision-jev` |
| `"ai_inbound"` | preset → `ai_inbound` → `prompt` → `resolve` | `functualize-ai` |
| `"ai"` | preset → `ai_outbound` → `ai_inbound` → `prompt` → `resolve` | `functualize-ai` |

Note that `"ai_inbound"` names **both** a strategy and a preset. Which one you
get depends on where you write it, and that is the trap the next section is
about.

`decision` differs from `ai_inbound` in who decides. A gate declares it with
`Gate(decide=ChoiceDecision(...))` (see [Workflows](workflows.md#decision-gates)):
a decision provider **proposes** one of the declared options for one field,
with a probability for each option, and the workflow's own thresholds decide.
The proposal is accepted only when its probability reaches `accept_at` and
leads the runner-up by at least `min_margin`. The provider's own `confidence`
score is recorded on the result and never consulted — a provider cannot raise
its own acceptance by claiming certainty. A proposal below either threshold,
or a provider that fails or is rate-limited, does not retry or wait: the gate
blocks for a person, and `blocked_reason` says what was proposed against what
the workflow requires.

### `Gate(strategy=...)` accepts only the five bare strategy names

```python
Gate(name="triage", awaits=Approval, strategy="ai_inbound")   # ok
Gate(name="triage", awaits=Approval, strategy="ai")           # ValueError
```

```
ValueError: Gate strategy must be one of
['ai_inbound', 'ai_outbound', 'decision', 'prompt', 'resolve'], got 'ai'
```

`Gate` validates in `__post_init__`, against a fixed set — not against the
registry. That is deliberate: a `Gate` is part of a declaration that is read at
import time, long before any plugin has registered anything, so it cannot know
which presets exist. The cost is that presets are unreachable from a `Gate`.

A gate that names `ai_inbound` still gets the *ladder*, because the walker
expands it: `Gate(strategy="ai_inbound")` is walked as
`["ai_inbound", "prompt", "resolve"]`. So the common case needs no preset.
A `decision` gate is walked the same way, as `["decision", "prompt", "resolve"]`
— which is how a refused proposal falls through to a person. Every rung of a
walked gate receives the walk's step results so far in
`GateContext.workflow_context`; the `decision` strategy reads the step its
`ChoiceDecision.state` names from there.

### Presets resolve through two APIs, neither of them `Gate`

```python
# From inside a job, via the Invoke capability
result = rc.invoke(review, awaits_input=Approval, force_gate=True, gate_strategy="ai")

# Directly on the app
approval = app.gates.resolve_gate(Approval, gate_strategy="ai", gate_name="triage")
```

Both accept a strategy name, a preset name, or an explicit list of strategy
names.

!!! warning "The `ai` preset needs **both** plugins, and fails hard without them"

    `functualize-ai` registers the `"ai"` preset, but that preset's first rung
    is `ai_outbound` — which `functualize-mcp` registers. A preset referencing
    an unregistered strategy raises rather than falling through:

    ```
    ValueError: Unregistered gate strategy 'ai_outbound' referenced in
    preset 'ai'. Register the strategy before using the preset.
    ```

    So with only `functualize-ai` installed, `gate_strategy="ai"` is an error,
    not a degraded ladder. Use `gate_strategy="ai_inbound"` — its preset
    references nothing `functualize-ai` does not itself register.

    This is the one place a missing plugin is *not* a graceful block, and it is
    intentional: a preset is a registry entry, so a dangling reference in one
    is a wiring mistake in the application rather than a capability that
    happens to be absent at this gate.

### What happens when the plugin is not installed

`ai_inbound` resolves to nothing until `functualize-ai` is installed,
`ai_outbound` until `functualize-mcp` is, and `decision` until
`functualize-decision-jev` is. The walk **blocks** rather than raising, and says
which package it wanted:

```python
result = app.execute("review")

result.status                      # RunStatus.BLOCKED
result.metadata["blocked_on"]      # 'triage'
result.metadata["blocked_reason"]
# Begins with "unregistered gate strategy 'ai_inbound' (install functualize-ai
# to register it)"; subsequent rung failures keep their existing text.
```

The missing `ai_inbound` rung is recorded as an `unavailable` candidate, with
source `strategy:ai_inbound` and the install hint in its detail. The ladder
still tries `prompt` and `resolve`, recording each result. A read through
`gate_draft(...)["resolution"]["candidates"]` reports those recorded
outcomes without running the strategies again. This recording does not change
the human-facing `blocked_reason` text: unregistered strategies come first,
then failed rungs with their existing details, separated by `;`. In this
example `resolve` fails because nothing supplied `approved`.

`blocked_reason` appears only when there is something to say. A gate waiting
for a human by design carries `blocked_on` and no reason at all.

Two cases still raise instead of blocking, and both are deliberate:

- **A single explicitly-named strategy** — `gate_strategy="ai_inbund"` has no
  ladder to fall down, so a typo stays loud rather than becoming a silent
  block.
- **A preset referencing an unregistered strategy** — a preset is a registry
  entry, so a dangling reference in one is a wiring mistake in the
  application, not a missing capability at this gate.

### A note on *inbound* and *outbound*

This page uses the two words on **two different axes**, and any prose touching
both has to say which it means.

- **The scenario**, used everywhere else in this guide: *outbound* is a job
  calling an LLM; *inbound* is an external agent driving a job.
- **The gate strategy**, used in the table above: the direction the *answer*
  travels. `ai_inbound` is implemented by calling an LLM — which is the
  *outbound* scenario — because the resolved value comes back **in** to the
  gate.

Both namings are internally coherent. They collide only where the two axes
meet, which is exactly here.

---

## Related

- [AI Outbound Example](../examples/standalone/ai-outbound.md)
- [AI Inbound Example](../examples/standalone/ai-inbound.md)
- [ToolScope Builder](domain-sdks.md)
- [Workflows Guide](workflows.md)
- [Composing Capabilities](composition.md) — the combination matrix for using AI alongside `Fingerprint`, `Deps` and the guard pipeline
