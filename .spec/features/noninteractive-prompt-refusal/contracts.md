# Noninteractive prompt refusal — external contracts

Status: awaiting reporter confirmation with `spec.md`. The approved shape is `d2841464b27b81928d2182bd211c438c9be6ab72`; D1=A is the reporter's subsequent choice.

## Job and collector declarations

- Job authors continue to declare prompts through `Prompt.ask(PromptRequest)`, `Prompt.text`, `Prompt.confirm`, and `Prompt.choice`, or their `RunContext` counterparts. Existing signatures and `PromptRequest` fields do not change.
- A plugin collector continues to implement `PromptCollector.collect(request: PromptRequest) -> PromptResponse`. It may declare `needs_terminal = False` to be eligible without terminal stdin and stdout. If the attribute is absent, its effective value is `True`. This optional attribute is not added as a required `PromptCollector` protocol member.
- `PromptResponse(value=<declared default>, source="default")` remains the response when no collector is eligible and a default exists. Without a default, the existing `InputNotAvailable` exception remains the external refusal for a required job prompt.
- A required Pydantic config field missing from all configured sources retains the original validation error and CLI field-level panel, including source hints and exit 2, regardless of which collector packages are installed. A missing shell sudo password retains its current `MissingValueError` contract and exit 2.

## Observable stream contract

Off a terminal, terminal-dependent collectors receive no prompt request. They may not consume stdin or emit an interactive password warning as a side effect of prompt resolution. A headless collector that explicitly opts in may answer according to its own contract. With both stdin and stdout on TTYs, prompt responses and masking remain as before.

No new CLI flag, environment variable, public exception, event payload, API response type, or database schema is introduced.
