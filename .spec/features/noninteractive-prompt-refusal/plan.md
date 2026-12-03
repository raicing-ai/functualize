# Noninteractive prompt refusal — architecture plan

Status: awaiting task-list review before Execute. Specify was confirmed by the reporter in Multica comment `01a23a40-44cf-724f-b193-bb909296ba5b` at branch head `71afd9440a4d204327abda8adc44e286b53fbea2`. The architecture pass found no false premise requiring a spec revision.

## Alignment

The approved shape is `.spec/features/noninteractive-prompt-refusal/shape.md` at `d2841464b27b81928d2182bd211c438c9be6ab72`, approved by the reporter's comment `01a239a7-a834-73d6-8b47-f24e3075754b`. D1=A was subsequently decided: leave `executor.py` untouched and preserve the Pydantic validation panel on every route.

In scope, in the shape's own words: “the eligibility rule in `active_collector`, the matrix and sharp cells above, and test collectors that legitimately answer without a terminal declaring `needs_terminal = False`.” Out of scope, in the shape's own words: “`StdoutSurface` intent semantics on a terminal (MCH-309), reading `/dev/tty` (MCH-288), any change to the inline plugin's code (retired by MCH-288), new headless collectors for MCP or HTTP (MCH-311/MCH-312), and the wording of existing messages beyond D1.”

## Architecture evidence and decision

The codemaps `overview.md`, `modules.md`, `dependencies.md`, `data-flow.md`, and `entry-points.md` in `contributor/architecture/codemaps/` were read. Prose retrieval with zvec-grep found `contributor/architecture/interactivity-model.md:64-92` and `docs/guides/interactivity.md:52-71`: prompt routing is host-owned and direct CLI without a TTY uses default/refusal. Serena's live symbol overview found `active_collector`, `iter_fanout_surfaces`, and `active_live_zone` in `surface_routing.py`, and `StdinCollector.is_available` plus `get_stdin_collector` in `stdin_collector.py`. Serena references show `active_collector` reached from `app/core.py`, `_app/boot.py`, and `_engine/agent_step.py`; graphify shows the same dependency direction and the fallback call to `get_stdin_collector`. The committed graph was built at `2269b8d…`, which this checkout cannot resolve, so its edges were checked against Serena and `rg` before relying on them.

**BEFORE smell — shotgun surgery:** terminal eligibility is enforced by the stdin fallback but not by pushed or registered collectors (`src/functualize/_engine/surface_routing.py:79-95`). Repairing the same safety rule in the inline plugin, the live stdout surface, and future collectors would require coordinated edits across separate owners. **Candidate AFTER smell check:** a new collector protocol member would create speculative generality and force every implementation to change; per-collector guards would retain shotgun surgery. Reusing the existing optional `needs_terminal` declaration and the fallback's existing predicate avoids both. No new class, registry, port, or dependency edge is needed.

The chosen architecture filters terminal-dependent collectors at the shared routing decision. When both streams are TTYs, the pushed-then-registered-then-fallback order stays intact. Otherwise the router skips collectors whose existing `needs_terminal` lookup is true and returns the first eligible headless collector, or `None`. The same `StdinCollector.is_available()` predicate decides both the router's terminal condition and the fallback's availability. `Prompt.ask` and the config/shell/gate/agent-step callers keep their existing no-collector behavior. The composition root still passes `active_collector` to the gate strategy.

## BEFORE

Arrows are imports or runtime calls; labels say which. The audience axis is public/delivery versus internal; the internal layer axis is foundation, peer, or composition root. The plugin is external to core.

```text
[external plugin] plugins/adapters/functualize-inline/src/functualize_inline/plugin.py
       --registers/collects via public API--> [public app/] src/functualize/app/core.py
[public/delivery ui/] src/functualize/ui/stdout_surface.py
       --registered or pushed collector--> [public app/] src/functualize/app/core.py
[public app/] src/functualize/app/core.py
       --runtime call--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal composition _app/] src/functualize/_app/boot.py
       --injects active_collector callable--> [internal peer _gate/] src/functualize/_gate/prompt_strategy.py
       --runtime callback--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/agent_step.py
       --imports/calls--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/executor.py
       --host.collector via app/core--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/capabilities/prompt.py
       --host.collector via app/core--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/executor.py
       --calls missing-config resolver--> [internal peer _engine/] src/functualize/_engine/missing_value.py
[internal peer _engine/] src/functualize/_engine/surface_routing.py
       --imports needs_terminal (fan-out only)--> [internal foundation _types/] src/functualize/_types/interactivity.py
       --imports fallback--> [internal peer _engine/] src/functualize/_engine/capabilities/stdin_collector.py
       --selects pushed/registered collector without eligibility check--> plugin or ui collector
[internal peer _engine/] src/functualize/_engine/capabilities/stdin_collector.py
       --is_available checks stdin AND stdout TTY only for fallback--> terminal streams
```

## AFTER

```text
[external plugin] plugins/adapters/functualize-inline/src/functualize_inline/plugin.py
       --unchanged registration--> [public app/] src/functualize/app/core.py
[public/delivery ui/] src/functualize/ui/stdout_surface.py
       --unchanged registration/push--> [public app/] src/functualize/app/core.py
[public app/] src/functualize/app/core.py
       --unchanged runtime call--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal composition _app/] src/functualize/_app/boot.py
       --unchanged callback injection--> [internal peer _gate/] src/functualize/_gate/prompt_strategy.py
       --runtime callback--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/agent_step.py
       --unchanged import/call--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/executor.py
       --unchanged host.collector--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/capabilities/prompt.py
       --unchanged host.collector--> [internal peer _engine/] src/functualize/_engine/surface_routing.py
[internal peer _engine/] src/functualize/_engine/executor.py
       --unchanged missing-config resolver--> [internal peer _engine/] src/functualize/_engine/missing_value.py
[internal peer _engine/] src/functualize/_engine/surface_routing.py
       --existing import, now also checks needs_terminal--> [internal foundation _types/] src/functualize/_types/interactivity.py
       --same-layer call to is_available and fallback--> [internal peer _engine/] src/functualize/_engine/capabilities/stdin_collector.py
       --TTY: original priority; no TTY: eligible headless only--> plugin or ui collector
[internal peer _engine/] src/functualize/_engine/capabilities/stdin_collector.py
       --unchanged stdin AND stdout TTY predicate--> terminal streams
```

The boundary crossing is `_engine` → `_types`, already permitted, and `_engine` → `_engine`, same-layer. The existing public `app/core.py` → internal `_engine` call and `_app` → peer callable injection remain as they are; no peer-to-peer import is added. No `_engine` → public `ui` or plugin import is introduced. The seven import-linter contracts in `pyproject.toml:343-463` were checked: `uv run lint-imports` on the confirmed branch reported **7 kept, 0 broken**. Execute must repeat it after the edit. The proposal does not add a forbidden import, global mutable state, ABC port, CLI dependency in the kernel, or new god object.

Skills consulted: repository-local `python-design-patterns` (KISS, single responsibility, no premature abstraction) and `design-patterns-refactoring` (Refactoring.Guru's shotgun surgery and speculative generality catalogue). The narrow routing change follows both: one owner of eligibility, existing optional declaration, no new hierarchy.

## Blast radius and file scopes

Serena `find_referencing_symbols(active_collector)` returned production references in `src/functualize/app/core.py`, `src/functualize/_app/boot.py`, and `src/functualize/_engine/agent_step.py`, plus test references in `tests/execution/test_surface_routing.py`, `tests/context/test_runcontext_prompt.py`, and `tests/context/test_prompt_properties.py`. The production references are read-only verification paths; the only production edit is `src/functualize/_engine/surface_routing.py`. Serena found `StdinCollector.is_available` referenced by `get_stdin_collector` in its own module; the new router call adds a second same-layer caller without changing its signature. Graphify `get_neighbors(active_collector)` and `get_neighbors(get_stdin_collector)` gave the matching extracted directions; its stale line numbers were not used as authority.

The `rg -n 'def collect\(|register_surface\(|push_surface\(|needs_terminal\s*=' tests -g '*.py'` hit set was examined to separate route tests from direct-provider and registration-only tests. The route-test doubles requiring `needs_terminal = False` live in `tests/config/test_missing_config_prompt.py`, `tests/group_options/test_group_options_missing_prompt.py`, `tests/context/test_runcontext_prompt.py`, `tests/context/test_prompt_properties.py`, `tests/workflow/test_agent_step_walk.py`, and `tests/cli/test_prompt_gates_actually_prompts.py`. `tests/execution/test_surface_routing.py` already models the flag and needs new eligibility assertions. `tests/test_prompt_aligned.py`, `tests/test_shell_interactive.py`, and `tests/core/test_app_plugin_registry.py` do not dispatch those doubles through `active_collector` in their present tests, so adding flags there would assert a contract they do not exercise.

One new integration test file covers the public CLI matrix and sharp cells without putting a test harness in shipped code. `CHANGELOG.md` records that redirected streams now refuse terminal prompts and explicitly headless collectors remain usable; this was called out in the approved shape's risk section. No `schema.md` is needed: there is no new internal type or stored schema.

## Risks and verification

- A fake collector without `needs_terminal = False` stops answering in non-TTY pytest. The scoped fixture tasks below change only fakes intended to answer without a terminal; the unit router test proves the default remains terminal-dependent.
- The stdout-piped terminal case changes for users with the inline plugin; S7 and the changelog make that visible. Interactive PTY behavior must remain green.
- A future headless collector may be registered behind a terminal-dependent one. Tests must prove the router skips the latter and keeps the original pushed/registered priority among eligible collectors.
- Existing global fallback caching is outside this eligibility change and does not become an architecture dependency. The plan adds no new mutable singleton.
- Verification: run the focused routing, fixture, and integration tests; sabotage the terminal guard after a commit and observe S1/S2/S6/S7 fail, then restore; run `ruff check`, `ruff format --check`, `mypy`, `lint-imports`, and the repository's pytest gates under its command discipline. A task is complete only with a real production call path and a red sabotage result.

## Surviving smells

None introduced or retained in the **changed routing decision**. The pre-existing shotgun surgery of terminal checks is removed by central eligibility; `needs_terminal` remains an optional declaration already used for fan-out, and the fallback reuses the same terminal predicate. No candidate AFTER introduced a forbidden pattern. No maintainer smell exception is requested.
