# Domain capability injection

## Scope and authority

The approved shape is `.spec/features/domain-capability-injection/shape.md` at `d7d230709e884f5617a4e3c1db145d932751fe50`, approved by the issue reporter in comment `01a2263e-d568-7dfb-93c5-38e1ea0b6690`. Its §7 binding outcomes govern this specification. This work repairs the existing declaration and selection surfaces; it adds no new declaration syntax or CLI option.

## Behavior

1. A job declaring `ai: AI` or `tasks: Tasks` is admitted when a provider implementation for that domain is installed and selected. The job receives the selected capability instance. Its injected parameters do not appear in CLI help, completion, job information, or input schemas, and a caller cannot supply them as call arguments.
2. With exactly one installed provider in a domain and no configured selector, that provider is selected. With two or more, `[ai] provider` or `[tasks] provider` selects the named implementation. Without a selector, an ambiguous domain is refused with a message naming the config key. A selector naming an unavailable implementation is refused rather than ignored.
3. With no installed provider, a job requiring `AI` or `Tasks` is refused before its Python body runs. The diagnostic names `functualize-ai-pydantic` or `functualize-tasks-local`, respectively, as an installable example.
4. These outcomes hold on cold and warm discovery, through `func` single-file, `func` current-project discovery, and `FunctualizeApp` with `JobSources(functions=[...])` and ordinary installed entry points. The cache continues to store declaration contracts; provider availability is decided for every boot.
5. The existing `travel_plan` example reaches its PydanticAI model call with `TestModel`. The `todo` job declares `tasks: Tasks` and uses the injected value. The jobs guide distinguishes built-in capabilities from plugin-provided domain capabilities and points to the provider selection guide.

## Acceptance evidence

- End-to-end tests use the installed `functualize.domains` and per-domain provider entry points, with the `installed_plugins` marker. They do not call `provide()` or hand-register a provider to simulate successful injection.
- The two-provider cases use a second test distribution whose real entry point is visible to the loader, then check configured selection and ambiguity. Both AI and Tasks are exercised.
- Each cold and warm production path is sabotaged after a commit: removing its activation or capability binding makes its own test fail. Restore before checking the task.
- The CLI and app tests assert an actual job result or model-call observation, not only registry metadata. Root and package-local checks, lint, type checking and import contracts pass.

## Boundaries

No provider API, config spelling, persisted cache layout, HTTP/UI surface, credential handling, external model request, post-release plugin test standard, release or tag action is added here. The existing `Provide` qualifier mechanism is left intact for non-domain injection.
