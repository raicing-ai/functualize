# Noninteractive prompt refusal — behavioral specification

Status: awaiting reporter confirmation before Plan. Shape authority: `shape.md` at `d2841464b27b81928d2182bd211c438c9be6ab72`; reporter approved that SHA in comment `01a239a7-a834-73d6-8b47-f24e3075754b`. D1 is A, recorded in the issue thread: a missing required Pydantic config value retains the validation panel on every route.

## Problem and users

A command with a pipe, closed stdin, or redirected stdout can currently ask for a human answer through an installed prompt surface. A pipeline may thereby supply a secret or confirm a destructive action accidentally; a closed stream may produce a fabricated answer or a password echo warning. Job authors and CI operators need a run that either uses a declared default or refuses without reading input. An operator using a terminal must still be able to answer normally.

## Behavior

1. A human terminal is available only when both stdin and stdout are TTYs. A failed stream probe counts as unavailable. A controlling terminal behind a redirected stream does not make the run interactive.
2. When that condition is false, a prompt collector that needs a terminal is ineligible, whether it is active for a job phase or registered for the application. A collector explicitly declared able to answer without a terminal remains eligible. Eligible collectors retain their normal ordering and outcomes.
3. If no eligible collector remains, a required prompt with no default refuses with `InputNotAvailable`. A prompt with a declared default returns that value with response source `default`. No answer is inferred from EOF, an empty string, or a pipe. Destructive and neutral confirmation, text and secret input, selection, multi-selection, and acknowledgement follow the same rule.
4. A missing required Pydantic config field refuses before the job body runs. On every route it preserves the original field-level validation panel and config-source hint, with exit code 2. This is D1=A; it supersedes the D1-pending wording in the approved shape's Q3 table. A shell sudo password that is absent keeps its existing `MissingValueError` refusal and exit code 2. An uncaught required prompt in a job body keeps its `InputNotAvailable` failure and exit code 1.
5. No terminal-ineligible prompt path invokes `input`, `getpass`, or a console read. It does not consume, drain, or close stdin, and emits neither `GetPassWarning` nor the password-echo warning. The job may read all bytes supplied on stdin after a defaulted prompt.
6. With both streams on a TTY, the typed answer remains effective. Secret input is masked, and a typed destructive confirmation remains effective.

## Acceptance criteria

- **S1 — pipe is not a secret:** With a missing required secret and piped stdin containing `leaked`, the job does not run; both the inline-plugin and core-only configurations show the Pydantic validation panel, exit 2, and never use `leaked` as the secret.
- **S2 — pipe never confirms destructive:** `yes` on piped stdin cannot satisfy a required destructive confirmation, regardless of the installed collector or whether stdout is a pipe or TTY. The run fails with `InputNotAvailable`, exit 1.
- **S3 — no password fallback:** With closed stdin and piped stdout, neither the missing-secret route nor a required secret prompt invokes `getpass` or emits password-echo warnings.
- **S4 — stdin intact:** A job that asks a defaulted confirmation and then reads stdin receives the declared default and every byte of its piped stdin, in both collector configurations.
- **S5 — interactive behavior:** On one PTY for stdin and stdout, secret text is accepted without echo and typed destructive confirmation succeeds, in both configurations.
- **S6 — live job:** A live job with piped stdin and PTY stdout does not read the pipe to satisfy a required destructive confirmation; it refuses.
- **S7 — redirected stdout:** With TTY stdin and piped stdout, a required prompt refuses in both configurations.
- **Matrix:** Compare core-only and inline-plugin runs across stdin {data pipe, closed, TTY}, stdout {pipe, TTY}, prompt intent {secret, text, destructive confirm, neutral confirm, select, multi-select, acknowledge}, and default {absent, present}. Every off-terminal reachable cell obeys the behavior above and the two configurations agree. Separately cover missing config, shell sudo password, prompt gates, agent step, and live-job doors. Mark unreachable combinations explicitly rather than treating them as passes.

The acceptance tests must prove the boundary by making the relevant assertions fail if terminal eligibility is removed, if only secret prompts are refused, or if stdout is omitted from the terminal test. Subprocess probes isolate `HOME` and all four XDG roots, disable keyring, and run off-terminal cells without a controlling TTY.

## Boundaries

The approved shape's in-scope surface is: “the eligibility rule in `active_collector`, the matrix and sharp cells above, and test collectors that legitimately answer without a terminal declaring `needs_terminal = False`.” Its out-of-scope surface is: “`StdoutSurface` intent semantics on a terminal (MCH-309), reading `/dev/tty` (MCH-288), any change to the inline plugin's code (retired by MCH-288), new headless collectors for MCP or HTTP (MCH-311/MCH-312), and the wording of existing messages beyond D1.”

This specification fixes observable behavior; the architecture and file-level work await Plan after confirmation.
