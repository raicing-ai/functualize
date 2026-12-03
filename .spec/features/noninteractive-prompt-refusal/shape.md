| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring (revision 1) |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | Rev 1, 2026-12-02, answering the member's request on MCH-333 (Q1–Q5) |
| Carried by | MCH-333 (ships before the v0.5.0 tag, alongside MCH-332) |
| Depends on | None |
| Related | MCH-288 (core host-owned prompt routing, 0.6.0, the long-term home of this rule, §9); MCH-309 (`StdoutSurface` intent semantics on a terminal, out of scope, §8); MCH-330 / PR #154 (where this was found); `tests/plugins/test_three_doors_agree.py` and `tests/group_options/test_combination_matrix.py` (the matrix style, §7) |

## 1. The shape at a glance

A prompt is answered by a human at a terminal, or not at all. With no terminal, nothing reads stdin as an answer: the run gets the prompt's default, or it is refused.

```console
$ printf 'leaked\n' | func deploy               # DeployConfig.token: Secret[str], no value anywhere
… refused, exit 2 — the job body never runs; no getpass, no warning   (wording: decision D1, §11)

$ printf 'yes\n' | func confirm-drop            # rc.prompts.confirm("Drop the table?", destructive=True)
Error: InputNotAvailable: No InputProvider registered and prompt requires input (job='confirm-drop', question='Drop the table?'). …
exit 1

$ func confirm-drop </dev/null | cat            # same, stdout piped
… same refusal, exit 1; stderr carries no GetPassWarning and no "Password input may be echoed"

$ printf 'a\nb\n' | func import-rows            # confirm("Proceed?", default=False), then sys.stdin.read()
RESULT (False, 'a\nb\n')                        # the default; every byte of stdin reaches the job
```

On a real terminal (stdin **and** stdout are TTYs) nothing changes: the masked secret prompt and the confirm prompt work as they do today, through the inline plugin and through the core collector.

This is the same outcome a user who installed `functualize[cli]` already gets today. The change makes `functualize[all]` (and the standalone binary, which bakes `all`) behave the same way.

## 2. Problem

`functualize-inline` ships in `functualize[all]` (`pyproject.toml:116`) and registers itself as a `PromptCollector` (`plugin.py:62`). Off a terminal it does not decline: `collect` (`plugin.py:69-83`) sees `_is_inline_available()` is False and drops to `_prompt_cli_fallback` (`plugin.py:182-204`), which answers every intent with `input()` or, for a secret, `_cli_secret_input` → `getpass.getpass` (`plugin.py:302-310`). So a pipe on stdin is taken as the human's answer:

- `printf 'leaked\n' | func deploy` runs the job with `token='leaked'`, exit 0.
- `printf 'yes\n' | func confirm-drop` confirms a destructive prompt, exit 0.
- With stdin `/dev/null` the same path hits EOF and returns `cancelled`: `confirm` becomes `False`, `text` becomes `''`, the job carries on, and a default is not honoured (`text(default="dflt")` returns `''`).
- A job that reads stdin itself loses the bytes the prompt consumed.

A second, smaller hole is on the core side: a job with `live: Live` pushes `StdoutSurface` (`stdout_live_session`, `ui/stdout_surface.py:40-61`), which sits on top of the stack and wins routing. Its `_ask` (`ui/stdout_surface.py:223-240`) only checks whether **stdout** is a terminal. With stdout on a TTY and stdin piped, `console.input` reads the pipe; with stdout piped, it returns `default=None` as `source="default"` for a required prompt. Both happen with or without the inline plugin installed.

## 3. Current reality

Measured at `6699d442`. Scratch project `p/` with one probe job per intent. Every run: `setsid -w` (no controlling TTY), private `HOME` and the four `XDG_*` roots, `PYTHON_KEYRING_BACKEND=keyring.backends.fail.Keyring`. Two environments:

- **inline arm** — the repo `.venv` after `uv sync --frozen --all-extras --all-packages` (what a `functualize[all]` user gets);
- **core arm** — a fresh venv with `uv pip install -e ".[cli,keychain]"` (`functualize_inline` absent, import fails).

Stdin was a pipe carrying `yes\nleaked\n`, `/dev/null`, or a PTY slave that receives `yes\n` after 4 s. Stdout was a pipe or a PTY.

### Corrected code path

A monkeypatched `getpass.getpass` / `input` printed the caller stack (inline arm, stdin piped):

```text
deploy:        missing_value.py:123 → prompt.py:136 → functualize_inline/plugin.py:83 → :199 → :310 getpass.getpass
confirm-drop:  prompt.py:159        → prompt.py:136 → functualize_inline/plugin.py:83 → :191 → :213 input
```

The issue text names `StdinPromptCollector.is_interactive()` at `stdin_collector.py:60` and line 167. The class is `StdinCollector`, its predicate is `is_available()` (`_engine/capabilities/stdin_collector.py:49-62`), and `get_stdin_collector()` (`:189-202`) already returns `None` off a terminal. **The core collector is not the caller.** The caller is the inline plugin, plus `StdoutSurface` for live jobs.

### Every prompt door goes through one function

`rg -n "active_collector|\.collector\(\)|\.collect\(" src/ plugins/*/*/src` at `6699d442`:

| Door | Resolves its collector at |
| --- | --- |
| `rc.prompts.*` and an injected `prompt: Prompt` (same object, ADR-021) | `prompt.py:112` → `app/core.py:480-488` → `active_collector` |
| Missing required config value (T45) | `executor.py:2045-2058` `_resolve_prompt_capability` → `host.collector()` → `active_collector` |
| `sh.sudo` with no password (T-S6b-4) | `shell.py:1131` → the same `_resolve_prompt_capability` |
| Prompt gates | `_app/boot.py:582,861` pass `active_collector` as `collector_factory` |
| Agent step | `agent_step.py:294-303` → `host.collector()` / `active_collector` |

The only three `.collect(` calls in production code (`prompt.py:136`, `_gate/prompt_strategy.py:126`, `agent_step.py:318`) receive a collector from that function. `active_collector` (`_engine/surface_routing.py:79-96`) returns the top pushed collector, else the first registered one, else `get_stdin_collector()`. The first two rungs have no terminal check.

### Which collectors exist

`rg -n "def collect\(" src/ plugins/` outside tests finds four: `InlinePlugin` (plugin), `StdoutSurface`, `TextualApp` (`ui/textual_app.py:97`, pushed only by `tty.run`, which needs a terminal), and `StdinCollector`. **No MCP, HTTP, Lambda or inline-TUI collector exists at `6699d442`.** Those hosts already get "default or refusal" because nothing is registered for them. The member's request assumed headless collectors that must keep working. There are none in production today. Their users are test recorders and the future MCH-311/MCH-312 session.

### Measured matrix (BEFORE)

`R` = refused (core-only behaviour). `rc=1` is an uncaught `InputNotAvailable`, `rc=2` is a config refusal. `gp` = `GetPassWarning` / "Password input may be echoed" in stderr.

| Probe (intent, default) | inline · stdin pipe | inline · stdin `/dev/null` | inline · stdin TTY, stdout pipe | core · all five off-terminal cells |
| --- | --- | --- | --- | --- |
| `deploy` — missing `Secret[str]` config | **ran, token `'yes'`**, gp | exit 2 `MissingValueError`, gp | ran, token `'yes'` | exit 2, validation panel |
| `plain` — missing `str` config | **ran, `'yes'`** | exit 2 `MissingValueError` | ran | exit 2, validation panel |
| `text(secret=True)`, no default | **`'yes'`**, gp | `''`, gp | `'yes'` | R, exit 1 |
| `text()`, no default | **`'yes'`** | `''` | `'yes'` | R, exit 1 |
| `text(default="dflt")` | `'yes'` | `''` (default lost) | `'yes'` | `'dflt'` |
| `confirm(destructive=True)`, no default | **`True`** | `False` | `True` | R, exit 1 |
| `confirm(destructive=True, default=False)` | **`True`** | `False` | `True` | `False` |
| `confirm()` neutral, no default | **`True`** | `False` | `True` | R, exit 1 |
| `choice([...])`, no default | `''` | `''` | `''` | R, exit 1 |
| `choice([...], default="eu")` | `'eu'` | `''` (default lost) | `'eu'` | `'eu'` |
| `ask(MULTI_SELECT)`, no default | `([], user)` | `(None, cancelled)` | `([], user)` | R, exit 1 |
| `ask(ACKNOWLEDGE)`, no default | `(True, user)` | `(None, cancelled)` | `(True, user)` | R, exit 1 |
| `confirm(default=False)` then `sys.stdin.read()` | `(True, 'leaked\n')`, **`yes` consumed** | `(False, '')` | n/a (TTY never EOFs) | `(False, 'yes\nleaked\n')` |

Inline-arm columns agreed whether stdout was a pipe or a PTY. Core-arm cells were identical across stdin {pipe, `/dev/null`, TTY} × stdout {pipe, PTY} except where stdin is a TTY **and** stdout is a PTY, which is the interactive cell.

Live job (`live: Live`, destructive confirm, no default). `StdoutSurface` wins routing in **both** arms:

| stdin → stdout | pipe → pipe | pipe → PTY | `/dev/null` → pipe | `/dev/null` → PTY | TTY → pipe |
| --- | --- | --- | --- | --- | --- |
| inline and core arms | `False` (fabricated default) | **`True` (read the pipe)** | `False` | `False` (EOF → cancelled) | `False` |

Interactive cell (pexpect, stdin and stdout on one PTY): `deploy` with a typed secret returns it and does not echo it, and `confirm-drop` with `yes` returns `True`. Both arms, exit 0.

## 4. Use cases

**UC-1 — CI pipes a payload into a job that is missing a secret.** `cat payload.json | func deploy` on a runner where `DEPLOY_TOKEN` was not exported. Today, with `[all]` or the binary, the first line of the payload becomes the token and the deploy runs with it. After: exit 2, the body never runs, and the refusal names the field. The payload is not read.

**UC-2 — A script answers a destructive prompt by accident.** `yes | func drop-table` or `echo yes | func drop-table` in a cron line. Today the table is dropped. After: exit 1, `InputNotAvailable`. To make the non-interactive answer explicit, the job author writes `confirm(..., default=False)` and the run proceeds with `False`.

**UC-3 — A filter job reads stdin and asks a defaulted question.** `cat rows.csv | func import-rows`. Today the prompt eats the first row. After: the prompt returns its default without reading, and the job gets every byte.

**UC-4 — An operator at a terminal.** `func deploy` on a real terminal. The masked prompt appears, the typed secret is used, and nothing changes.

**UC-5 — An operator at a terminal who pipes stdout.** `func deploy | tee deploy.log`. Today the inline arm prompts (it reads the TTY on stdin), while the core arm refuses. After: both refuse, the same as core today (Q2). This is the one cell where a `[all]` user at a terminal sees a change.

## 5. Answers to Q1–Q5

### Q1 — Where the gate lives: **(c), in `active_collector`**

Off a terminal, `active_collector` skips every pushed or registered collector whose `needs_terminal(collector)` is true. Only a collector that has declared itself headless (`needs_terminal = False`) stays eligible. With nothing eligible, it returns `None`. That is the existing "no collector" outcome in `Prompt.ask` (`prompt.py:127-135`), `_resolve_prompt_capability`, the gate resolver and the agent step.

Reasons:

- **One choke point covers every door** (§3 table). (a) or (b) would fix only the inline plugin. The measured live-job hole is `StdoutSurface` in the core arm, and a third-party collector would bring the hole back. The rule then depends on every collector author remembering it, which the member ruled out.
- **The opt-out already exists with the right default.** `needs_terminal` (`_types/interactivity.py:265-279`) is the routing layer's flag for "this surface uses the terminal". It defaults to `True`, `surface_routing.iter_fanout_surfaces` already reads it, and `StdoutSurface` sets it (`ui/stdout_surface.py:92`). A collector that answers without a terminal draws nothing on one, so one flag carries one meaning. Adding a second flag would let them disagree. No protocol member is added, so the `runtime_checkable` caveat in that docstring does not arise.
- **No new dependency.** `surface_routing` already imports `get_stdin_collector` (lazily, `surface_routing.py:93`) from `_engine/capabilities/stdin_collector`. The predicate comes from the same module (Q2). No import-linter contract is touched.
- **(a) as well is not needed for 0.5.0.** Once the plugin is never handed a request off a terminal, its `_prompt_cli_fallback` is only reachable on a TTY (when Textual fails to start). There it reads a human. MCH-288 deletes the plugin. Editing it now adds a second place that enforces the rule, and the two can drift.

### Q2 — What "no terminal" means: **identical to core, `StdinCollector.is_available()`; `/dev/tty` is not consulted**

"Terminal" means `sys.stdin.isatty() and sys.stdout.isatty()`, with probe errors counted as "no terminal". The gate **calls** `StdinCollector.is_available()` rather than restating it, so the kernel fallback and the gate cannot disagree. This is also the rule `_cli/main.py:581` uses for `is_tty`.

`/dev/tty` (a user at a terminal who pipes data in or pipes output out) is **not** consulted. Opening the controlling terminal behind a pipe, as `ssh` and `sudo` do, is a new capability, not a fix. It would change the core arm's behaviour too, and it belongs with host-owned terminal ownership in MCH-288. UC-5 records the one user-visible cost.

### Q3 — Per-intent outcome with no terminal

No collector is eligible, so every door keeps its **existing core-arm outcome** (§3, last column). This shape pins that outcome:

| Intent | No default | Default present |
| --- | --- | --- |
| secret, text — missing config field | refused, exit 2, body never runs (wording: D1) | unreachable: a field with a default is never missing |
| secret — `sh.sudo` | `MissingValueError` for `[shell] sudo_password`, exit 2, message unchanged | unreachable: a configured password is not prompted |
| secret, text — `rc.prompts.text` / `ask` | `InputNotAvailable` | the default, `source="default"` |
| confirm-destructive | `InputNotAvailable`: **refuse**, never `True` and never `False` | the default |
| confirm-neutral (and confirm-proceed, the same path) | `InputNotAvailable` | the default |
| select | `InputNotAvailable` | the default |
| multi-select | `InputNotAvailable` | the default |
| acknowledge | `InputNotAvailable` | the default |

For destructive confirm, refusing is the only outcome a script cannot satisfy by accident: `False` lets the job carry on as if a human had declined. The same holds for neutral confirm, select, multi-select and acknowledge, because `required` is true exactly when there is no default (`prompt.py:167,198,223`). An uncaught `InputNotAvailable` in a job body exits 1 with `Error: InputNotAvailable: …` (measured). That exit code and message are unchanged.

### Q4 — No reads at all

Off a terminal no collector is called, so no prompt reads stdin: no `input()`, no `getpass`, no `console.input`, and no `GetPassWarning` or "Password input may be echoed" in stderr. Stdin is left for the job: the core arm's `(False, 'yes\nleaked\n')` cell is the target for both arms. A refusal does not close or drain stdin.

### Q5 — Scope boundary

| Surface | This change |
| --- | --- |
| Textual inline path and the plugin's fallback **on a TTY** | unchanged (the gate passes on a terminal) |
| `StdinCollector` | unchanged; it is already gated |
| `StdoutSurface` | no code change. Off a terminal it is no longer eligible, so the two live-job cells in §3 refuse instead of reading the pipe or fabricating `None`. On a terminal its intent semantics stay MCH-309's |
| `TextualApp` / `tty.run` | unchanged: it is only pushed on a terminal, and a required `tty: TTY` is refused earlier (`surface_gate.py`) |
| MCP, HTTP, Lambda, inline TUI | unchanged: none registers a collector (§3). A future headless collector opts in with `needs_terminal = False` |
| `sh.sudo` | message unchanged. Off a terminal it refuses where the `[all]` arm read the pipe (`shell.py:873` → `resolve_missing_value(None, …)`) |
| Missing-config door | exit 2 and "body never runs" are pinned; the wording is D1 |
| Exit codes, `InputNotAvailable` / `MissingValueError` types and messages | unchanged |

## 6. Diagrams

```text
BEFORE  (prompt routing, off a terminal)

  rc.prompts / Prompt DI ─┐
  missing config (T45) ───┤
  sh.sudo ────────────────┼──► _engine/surface_routing.active_collector(app)
  prompt gate resolver ───┤        1. top of _surface_stack with collect()  ── StdoutSurface (live jobs) ──► console.input(stdin)   ✗
  agent step ─────────────┘        2. first of _surfaces with collect()     ── InlinePlugin ([all])       ──► input() / getpass      ✗
                                   3. get_stdin_collector()                 ── None off a terminal        ──► default | refusal      ✓

AFTER

  (same five doors) ──► active_collector(app)
                          terminal = StdinCollector.is_available()          # stdin AND stdout are TTYs
                          rungs 1 and 2 skip c where not terminal and needs_terminal(c)
                          rung 3 unchanged
                        off a terminal: only needs_terminal=False collectors remain → none in production today
                          ──► Prompt.ask: default, or InputNotAvailable ──► MissingValueError / exit 1 / exit 2
```

Layer check: `_engine/surface_routing.py` → `_types/interactivity.needs_terminal` (already imported) and `_engine/capabilities/stdin_collector` (already imported). There are no new edges, and `plugins/**` and `ui/**` are not touched.

## 7. Acceptance this shape pins

### The matrix: one comparison

Axes: **collector arm** {inline plugin installed as `functualize[all]` installs it, core only} × **stdin** {pipe with data, `/dev/null`, TTY via PTY} × **stdout** {pipe, TTY via PTY} × **intent** {secret, text, confirm-destructive, confirm-neutral, select, multi-select, acknowledge} × **default** {present, absent}. Each door listed in §3 is exercised at least for its own intents.

The assertion is a single comparison, in the style of `tests/plugins/test_three_doors_agree.py`: every off-terminal cell's observed `(exit code, result or refusal type, stdin bytes the job received, getpass warning present)` equals the Q3 table's expected outcome, and the inline arm equals the core arm cell by cell. One failing cell names its coordinates. Unreachable cells are listed with their reason, in the style of `tests/group_options/test_combination_matrix.py`:

| Cell | Reason it is not asserted |
| --- | --- |
| stdin TTY × stdout TTY, any intent | the interactive cell. It is covered by sharp cell S5 (pexpect), not by the off-terminal comparison |
| missing-config door × default present | a field with a default is never missing, so no prompt is issued |
| `sh.sudo` × default present | a configured password is not prompted |
| stdin TTY × "job reads stdin after a prompt" | a TTY stdin does not reach EOF, so `sys.stdin.read()` blocks by design (measured hang in the harness) |
| core arm × inline widget | the plugin is absent in that arm |
| multi-select, acknowledge × convenience method | `Prompt` has no `multi_select`/`acknowledge` helper; these cells use `ask(PromptRequest(intent=…))` |

Every subprocess sets `HOME` and the `XDG_CONFIG_HOME` / `XDG_CACHE_HOME` / `XDG_DATA_HOME` / `XDG_STATE_HOME` roots (AGENTS.md), runs without a controlling TTY (`setsid` or `start_new_session=True`) for off-terminal cells, and disables the keyring.

### Sharp cells, each its own named assertion

- **S1 `pipe_is_not_a_secret`**: `printf 'leaked\n' | func deploy` in the inline arm exits 2 with the refusal (D1 wording). The job body never runs, and `leaked` appears in nothing the job received.
- **S2 `pipe_never_confirms_destructive`**: `printf 'yes\n' | func confirm-drop` is never `True`, in either arm or either stdout. It is refused, with `InputNotAvailable` and exit 1.
- **S3 `no_getpass_off_terminal`**: with stdin `/dev/null` and stdout piped, stderr contains neither `GetPassWarning` nor `Password input may be echoed`, for the missing-secret door and for `text(secret=True)`.
- **S4 `stdin_intact_after_declined_prompt`**: `printf 'a\nb\n' | func import-rows`, which runs `confirm(default=False)` then `sys.stdin.read()`, yields `(False, 'a\nb\n')` in both arms.
- **S5 `interactive_cell_unchanged`**: through pexpect on one PTY, the masked secret prompt returns the typed value without echoing it, and `confirm-drop` with `yes` returns `True`. Both pass through the inline plugin and through the core collector.
- **S6 `live_job_does_not_read_the_pipe`**: a `live: Live` job with a destructive confirm, stdin piped and stdout on a PTY, is refused (today it returns `True`).
- **S7 `tty_stdin_piped_stdout_refuses`**: stdin on a PTY and stdout piped refuses in both arms (UC-5, Q2).

### Sabotage (the gates are proven by turning them red)

1. **Remove the gate** in `active_collector`: S1, S2, S3, S4, S6 and the inline-arm cells of the matrix go red.
2. **Gate only the secret intent** (for example, refuse in `Prompt.ask` only when `intent is SECRET_INPUT`): the confirm, text, select, multi-select and acknowledge cells and S2 go red.
3. *(recommended)* **Check stdin only, not stdout**: S7 goes red.

## 8. Boundaries and non-goals

**In scope:** the eligibility rule in `active_collector`, the matrix and sharp cells above, and test collectors that legitimately answer without a terminal declaring `needs_terminal = False`.

**Out of scope:** `StdoutSurface` intent semantics on a terminal (MCH-309), reading `/dev/tty` (MCH-288), any change to the inline plugin's code (retired by MCH-288), new headless collectors for MCP or HTTP (MCH-311/MCH-312), and the wording of existing messages beyond D1.

## 9. The 0.5.0 boundary against MCH-288

| Item | MCH-333 (0.5.0) | MCH-288 (0.6.0) |
| --- | --- | --- |
| Rule "no terminal → no collector is asked unless it is headless" | **introduced**, in `active_collector` | **kept**. Its shape's routing table already states it ("Direct CLI non-TTY … None … no `input()`"; "MCP … None unless adapter explicitly supplies a headless policy") |
| Terminal predicate `StdinCollector.is_available()` | reused | kept for the plain fallback; MCH-288 may move "who owns the terminal" to the attached host, and the predicate becomes one input to that |
| `needs_terminal = False` as the headless opt-out | adopted for collectors | kept, or replaced by the host's own headless policy. Either way the matrix in §7 stays the falsifier |
| `functualize-inline` and its `_prompt_cli_fallback` | untouched (no longer reachable off a terminal) | **deleted**. The matrix's "inline arm" becomes the core `functualize.ui` arm |
| `StdoutSurface` off a terminal | no longer eligible | kept. Its on-terminal semantics are fixed by MCH-309 |
| Matrix and sharp cells S1–S7 | added | kept as regression gates for host-owned routing |

## 10. Risks

- **Existing tests with fake collectors.** `rg -l "def collect\(" tests/` lists 15 files, and 9 of them register or push a collector. Pytest runs without a TTY, so any of those fakes that does not set `needs_terminal = False` stops being asked. Specify must recount and set the flag where the fake is meant to be headless. It must not weaken the gate to suit a test.
- **UC-5 behaviour change** for `[all]` and binary users who pipe stdout at a terminal. This is intended (Q2), and it should be named in `CHANGELOG.md`.
- **Third-party collectors** that relied on being asked off a terminal stop being asked until they set `needs_terminal = False`. None are known. This should go in the changelog line.

## 11. Open decision

**D1 — Which refusal text a missing config field gets off a terminal.**

*What it is.* A job's config model has a required field (`token: Secret[str]`) with no value anywhere, and the run has no terminal. Both arms already exit 2 and never run the body. They print **different** messages today, because the executor only reaches `resolve_missing_value` when a collector exists (`executor.py:2669-2671`):

```python
prompt = self._resolve_prompt_capability() if missing else None
if prompt is None:
    raise          # re-raises the pydantic ValidationError → the validation panel
```

- With the inline plugin (`[all]`, binary): `Error: Missing required value 'token'. Set it with the DEPLOY_TOKEN environment variable, in your config file, or run interactively to be prompted. (no value entered)`
- Core only (`[cli]`): the validation panel `✗ Validation failed for deploy (1 error) — token  Field required … You can also set DEPLOY_<FIELD> in the environment.`

After the gate, no collector exists off a terminal, so with no other change **every** user gets the panel. The member's brief asked for "the `MissingValueError` refusal, exit 2, with the existing message unchanged". Both messages are "existing", so that instruction cannot be met for both populations at once.

*Effect on the plan.* This decides whether the MCH-333 spec touches `executor.py` at all. With A it does not, and the change is one function. Exit code, "body never runs" and S1 hold either way.

*Options.*
- **A — Accept the panel for everyone (no executor change).** The smallest change. Every missing field is listed at once, and it matches what `[cli]` users see today. Cost: `[all]`/binary users lose the exact variable name (`DEPLOY_TOKEN` becomes `DEPLOY_<FIELD>`), and the issue's "same message" expectation is not met.
- **B — `MissingValueError` for everyone.** When `prompt is None` and there are promptable missing fields, raise `MissingValueError` for the first one instead of re-raising. It names the exact variable and meets the brief's wording. Cost: a second code change in `executor.py:2669-2671`. `[cli]` users' message changes. It names only the first missing field (resolution stops there, as it does today on the interactive path).
- **Do nothing** is not an option: some population's message changes either way once the gate lands.

*Recommendation:* **A**, because the member asked for the smallest change that holds for 0.5.0, and the message difference is a usability choice that can follow as its own issue without touching the gate. B is the right call if the member treats "names the exact env var" as part of the 0.5.0 promise.

*What proceeds regardless:* the gate, the predicate, the opt-out, S2–S7, the sabotage checks and the whole in-job prompt matrix. Only S1's message assertion waits on D1.

## 12. Outcome

Proposed. This document needs the MCH-333 reporter's approval at its own commit SHA, together with the D1 answer, before Specify.
