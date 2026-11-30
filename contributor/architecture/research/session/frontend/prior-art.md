# Prior art: native front-ends over interpreted runtimes

Scope: what a Rust `func` front-end (CLI manager / invoker / session manager) can learn from tools that already split a fast native client from a slower, stateful or interpreted core. Citations are bracketed keys resolved in **Sources**.

Context correction worth recording first: functualize already ships a native `func` binary. `install.sh` downloads a per-target archive and installs `func`; the release workflow builds it with **PyApp** (`cargo install pyapp`), i.e. a Rust launcher that bootstraps an embedded Python distribution [func-install][func-release][pyapp]. So the proposal is not "add native code" but "add a second native layer above the PyApp launcher" — or fold manager duties into PyApp's own management-command surface. That distinction matters for the embedded-vs-exec decision below.

## Comparison

| Tool | Native part | Python / interpreted part | Handoff mechanism | Warm state, where it lives | Invalidation trigger | Version-skew handling | Fallback when native/daemon absent | Known failure modes |
|---|---|---|---|---|---|---|---|---|
| **Pants v2 / pantsd** [pantsd][pants-opts] | Rust engine (graph, FS, process execution); Python "rules" run as sidecar processes | Pants itself is Python; rules execute in sandboxed processes | Client connects to a per-buildroot daemon over a socket ("pailgun"/nailgun protocol), sends argv + modified env, daemon forks the run [pantsd] | Build graph + FS watch state in daemon RAM; LMDB/store on disk under `~/.cache/pants` | Filesystem events (watchman) + option/config changes; daemon fingerprint/bootstrapping options | Daemon restarted when its fingerprint (options, code) does not match; client reconnects | `--no-pantsd` runs everything in the client process [pants-opts] | Documented invalidation bugs; remedy is "try `--no-pantsd`, then `rm -r .pants.d/pids/`" [pants-trouble]; long runs grow until OOM-killed [pants-oom] |
| **Gradle daemon** [gradle-daemon] | JVM client (thin) | JVM daemon runs the build (not Python, but same client/server shape) | Client starts or connects to daemon, streams output; daemon runs the build | Build caches, Kotlin/script compilation, JIT warmth in daemon heap (512 MB default) | Build inputs; daemon only reused if Java home **and** JVM args are identical | Client and daemon may run different JVMs; incompatible args force a new daemon | `--no-daemon`; on `--no-daemon` the client JVM may host the build | Multiple daemons accumulate; stale state needs `gradle --stop`; idle daemons expire (`org.gradle.daemon.idletimeout`) [gradle-cli] |
| **Bazel server** [bazel-cs] | C++/Java client | Java server (Skyframe) | Client finds server by output base, sends command over gRPC-ish channel | Loaded packages, action graph, in-memory caches, per **output base** | File changes, command-line/startup options, workspace edits | Client checks server version; mismatch ⇒ stop server, start new one [bazel-cs] | `--batch` (no server); server exits after idle (`--max_idle_secs`, 3 h default) | One server per workspace/userid ⇒ memory pressure; must `bazel shutdown`; documented `--shutdown_on_low_sys_mem` mitigation [bazel-cs] |
| **Buck2 / buckd** [buck2-daemon] | Rust client + Rust daemon | n/a (Starlark) | Client talks to daemon over a per-project socket | DICE graph + file watch in daemon | FS watch (ignores `[project].ignore`), config | Compatibility key = BLAKE3 of binary version, user version, startup config, trace mode; different key ⇒ different namespace, old tenants evicted [buck2-daemon] | `--no-buckd` | Daemon per project root by default; opt-in sharing across tenants is Linux-only; must `buck2 kill` to evict |
| **Turborepo `turbod`** [turbo-9401][turbo-4608] | Rust | JS package graph | Client connects to Unix socket in temp dir (`turbod.sock`) | Package graph + file-watch state | FS events | None meaningful; stale daemon is the bug | `--no-daemon` documented | `--no-daemon` silently ignored for `watch` (requires the daemon) [turbo-9401]; "failed to contact turbod / timed out waiting for initial fsevents cookie" [turbo-4608]; watch silently no-ops when non-TTY [turbo-notty] |
| **watchman** [watchman-since] | C++ daemon | none | Client query API (`since <clockspec>`), triggers | Recursive watch tree, per-root clock | Kernel events; "since" cursor returns the delta | Client/daemon protocol version negotiated | Per-command `watchman` client works, just slower | Cookies/clock loss forces full rescan; watch limits (`ENOSPC`) [pants-trouble] |
| **sccache** [sccache] | Rust client + optional server | none (compiler wrapper) | Client hashes inputs, forwards to local/remote cache or runs compiler | Hash→object cache on disk / remote | Content hash of preprocessed source + compiler identity | Cache key includes compiler version/flags | Runs compiler directly | Cache misses on env-dependent builds; server optional so no hard dependency |
| **uv / `uv run`** [uv-run][uv-run-docs] | Rust binary | Real CPython + venv | **Supervises, does not exec**: resolves project/env, then spawns the console script or interpreter and forwards signals [uv-run-docs] | `.venv`, `uv.lock`, interpreter cache; no daemon | Stale lockfile, missing packages, changed `.python-version`/`requires-python` | uv version independent of project; env rebuilt by sync | `python` directly; `--no-sync`, `--no-project` | Lockfile rewrites on `uv run`; inexact sync leaves removed packages installed [uv-run]; SIGINT forwarded only on second signal or different process group [uv-run-docs] |
| **uvx / PEP 723 scripts** [uv-run][pep723] | Rust | Ephemeral cached env per script hash | Same supervision model; env keyed by script metadata | Cached env per (deps, python) tuple under uv cache | Script header change ⇒ new env | `requires-python` may select another interpreter | `python script.py` | Header edits silently create new envs; no project context ⇒ different `sys.path` than `python -m` |
| **ruff server / ty** [ruff-editors][ruff-setup][ty-lsp] | Rust LSP server | none | JSON-RPC over stdio, spawned per editor client | In-memory index per workspace root | FS watch + `didChange`; root markers | Single binary; editor extension may lag server | Editor falls back to CLI lint/format | Root detection ambiguity; multi-root workspaces (see lessons) |
| **mise** [mise-shims][mise-trouble][mise-activate] | Rust | none (manages tools) | Three modes: `activate` hook-env (eval shell code per prompt), shims (symlink to `mise`), `mise exec` | Config parse cache; tool installs | Prompt/`cd`; config mtime; `hook-env` early-returns when nothing changed | Tool versions pinned per project; mise version independent | `mise exec -- cmd`; shims for GUI/editors | Shims silently fall through to system binary (`python3` on Debian) [mise-shims]; activation absent in non-login shells/editors/CI [mise-trouble]; prompt slowness if hook costs grow [mise-trouble] |
| **direnv** [direnv-man][nix-direnv] | Go (static binary) | bash sub-shell evaluating `.envrc` | Hook per prompt: export diff applied to current shell; also `direnv exec DIR cmd` | Allowed-file list in `$XDG_DATA_HOME/direnv/allow`; export cache keyed by file mtime/hash | mtime change of `.envrc`; `cd` in/out | n/a | Nothing loads unless `allow`ed | Trust: unreviewed `.envrc` from a cloned repo would execute on `cd`; hence allow/deny [direnv-man]. `source_env` bypasses the security check [direnv-stdlib] |
| **Mercurial `chg`** [chg-readme][chg-src][hg-cmdserver] | C client | Python `hg` command server | Client forks a server if none, then sends argv + **environment** over a socketpair; server `fork()`s per command and wires the client's stdio fds; `--cmdserver pipe/unix` [hg-cmdserver][chg-src] | Imported modules + repo state in the server process | Config files reloaded per command; **sensitive env/args (`--config`, `--cwd`, `--repo`) force a restart** [chg-readme][chg-src] | Server binary is the same `hg`; `CHGHG`/`HG` select it | Falls back to `execvp` of real `hg` when stdio fds are missing, `serve`/`-d` requested, or env is unsupported [chg-src] | State bleed across commands if env handling is wrong; needs `--kill-chg-daemon`; interactive stdin needs `ui.interactive=True` because stdin is a pipe [hg-cmdserver] |
| **Emacs server / emacsclient** [emacs-server] | C client | Emacs Lisp server | Client connects to socket, sends files/expressions; server evaluates | Whole editor state in the server | n/a (explicit commands) | Client/server version mismatch warns or refuses | `emacs -Q file` / batch | Server hangs block all clients; stale socket after crash |
| **PyApp / PyOxidizer / PyO3 embed** [pyapp][pyoxidizer][func-release] | Rust binary embedding CPython | Bundled interpreter + site-packages | **In-process**: run entry point inside the same process, no exec | Installed Python distribution on disk; process RSS | Install/upgrade of the app | Interpreter ABI fixed at build time | Standalone `python`/pipx install | One binary per platform/ABI; can't reuse the user's interpreter or venv; upgrades replace the runtime |

## Lessons for a Rust `func`

### 1. Split by *knowledge*, not by *work*
Every mature system puts the fast path in the native layer and keeps semantics in one place. Pants keeps parsing/validation in Python and uses Rust only for the engine [pantsd]; ruff's server is Rust because linting *is* Rust, not because front-ends should re-derive Python semantics [ruff-editors]. For functualize: Rust may own **discovery-cache lookup, argv tokenisation against a manifest, help/completion rendering, watching, shell integration, session/attach, socket API**. It must **never** own config layering, secret resolution, type validation, DI, or output formatting — those are the behaviours users already test through `func`, `FunctualizeApp`, MCP and HTTP. Any divergence is a second implementation of the product. [pantsd][ruff-editors]

### 2. Make Python emit the manifest; never reimplement CLI semantics
Typer's own maintainers concluded that completion cannot be made fast by moving imports around, because the command tree *is* the imports [typer-231]. The only durable fix is a **generated artefact**: the Python side serialises the same command/parameter objects Click renders from, with a `schema_version`, source file hashes, env/config identity and plugin entry-point set. Rust reads it and does zero introspection. This is the Pants/Bazel model inverted: they cache *derived* state and recompute on invalidation; you cache a *contract* and refuse to serve it when the contract's inputs change. [typer-231][bazel-cs]

Conformance between the two front-ends is testable, not aspirational: generate an argv corpus from the manifest (every command × flag × arity error × `--help` × completion position), run both front-ends, diff stdout/stderr/exit code. Treat the Python front-end as the oracle; Rust is conformant only when byte-identical on the corpus. Pants' cache-invalidation guidance ("file a bug before clearing caches") shows how expensive it is to debug a warm path you cannot reproduce cold [pants-trouble] — a golden corpus is cheaper.

### 3. Handoff: exec first, fork-server only when measured, embedding last
Three mechanisms, with sharply different fidelity:

- **exec** (`execv` the venv's `python -m functualize ...`): perfect TTY, signal, exit-code, cwd and env fidelity, because there is no intermediary. Cost: full interpreter + import cost every invocation (typer users report 0.1–0.5 s for real apps [typer-231]). This must remain the default and the fallback, exactly as `--no-pantsd`, `--no-buckd`, `--no-daemon` do [pants-opts][buck2-daemon][turbo-9401].
- **fork-server** (Mercurial `chg`): the only design that removes interpreter startup *and* preserves the illusion of a normal process — the client forks the server, the server forks per command and inherits the client's stdio fds; when stdio is not usable (redirected, missing fds, `serve`/daemon flags) `chg` simply `exec`s real `hg` [chg-src][hg-cmdserver]. Costs are real: per-request env/cwd/config must be handled or state bleeds, which is why `chg` treats `--config`, `--cwd`, `--repo` and sensitive env vars as **restart triggers** and reloads config per command [chg-readme][chg-src]; interactive programs need explicit `ui.interactive=True` because stdin is a pipe [hg-cmdserver]. Note `uv` deliberately refuses this model: it supervises the child rather than ceding control, so it can print good errors, and consequently must forward signals and special-case SIGINT [uv-run-docs]. If you fork-server, you own that whole class of bugs.
- **embedding** (PyApp/PyO3/PyOxidizer): fastest and simplest to ship, but binds one interpreter ABI, ignores the user's venv, and turns every Python-package upgrade into a binary upgrade [pyapp][pyoxidizer]. functualize already uses PyApp for the *standalone* distribution [func-release]; that is the right place for embedding. A manager binary should not embed a second Python — it would then have two runtimes with different versions from the user's `pipx`/`uv tool` install.

Recommended phasing: 0.6.0 = Rust binary that reads the warm manifest, answers help/completion, then **execs**. Serve/attach becomes an opt-in mode later, with `FUNC_NO_SERVER=1` and automatic downgrade. This is consistent with the existing "no daemon in 0.6.0" decision and keeps boot ~5 ms for the static path.

### 4. Warm state needs an explicit key, not a mtime guess
Everything that caches does so against an identity: Bazel keys servers by output base (workspace path + uid) [bazel-cs]; Buck2 keys daemons by a BLAKE3 hash of binary version, user version, startup config and trace mode [buck2-daemon]; Gradle reuses a daemon only when Java home *and* JVM args match [gradle-daemon]; uv keys environments by (deps, interpreter) [uv-run]; sccache keys by content hash + compiler identity [sccache]. For functualize the cache key should be a tuple, not a timestamp:

`(schema_version, functualize_version, project_root_realpath, sorted job-file content hashes, config-file set + hashes, python executable id + site-packages fingerprint, enabled plugin entry points, relevant env vars)`.

Fast path may stat mtimes, but a hash mismatch must invalidate. Include the *front-end* schema version so a downgraded Rust binary refuses to read a newer manifest rather than mis-rendering it. Store per-project (like Bazel's output base), never a single global file: multi-checkout and worktree users are the normal case [bazel-cs][buck2-daemon].

### 5. Watching: borrow a watcher, don't grow one
pantsd, buckd and turbod all delegate or reimplement recursive watching, and all three have bug tails: watchman `ENOSPC`, turbod's fsevents cookie timeouts, pantsd watch failures [pants-trouble][turbo-4608]. If `func watch` is deferred, the front-end should still treat watching as an *external* capability: use watchman/`notify` behind an interface, persist a **clock/cursor** (`since` semantics) rather than a boolean "dirty" flag, and always support "no watcher available ⇒ recompute fully" [watchman-since]. A wrong "clean" answer is worse than a slow correct one.

### 6. Shell integration: hook-env for shells, shims for editors, aliases almost never
mise documents the trade-off explicitly: `activate` applies env to the current shell at each prompt/`cd`; shims cover editors/GUI apps that never see the hook but "do not cover everything activation does"; `mise exec` covers scripts/CI [mise-shims][mise-trouble]. The hook cost is only acceptable because it early-returns when nothing relevant changed [mise-trouble]. Managed **aliases** are the weakest option: they are static text, invisible to non-interactive shells, and cannot express completion or env — prefer a `func` on `PATH` plus generated completion files.

If you add a hook, make it print *only* shell code, be silent on error, and never execute project code. Which brings the trust model.

### 7. Auto-executing project code needs direnv's consent model
direnv's whole security design is that a `.envrc` from a cloned repo must not run on `cd` until `direnv allow`; it records allowed files under `$XDG_DATA_HOME/direnv/allow` and even then `source_env`/`source_up` bypass the check, a documented footgun [direnv-man][direnv-stdlib]. If `func` ever auto-loads `.functualize/` hooks, plugin code, or a project-local Python env on `cd`/prompt, it needs: an explicit allow per project, an allow record keyed by **content hash** (not path, so edits re-prompt), a visible "blocked" message, and a `--no-project-code` escape. Never let a prompt hook import user Python — that is arbitrary code execution on directory entry, at prompt latency, with the user's credentials in env.

### 8. Daemon pitfalls to design out, not debug later
Collected from the failures above:
- **One daemon per workspace, keyed and discoverable.** Bazel's output base, Buck2's namespace dir, turbod's per-hash socket dir [bazel-cs][buck2-daemon][turbo-9401].
- **Version handshake that restarts, never mixes.** Bazel stops a mismatched server; Buck2 evicts tenants with a different compatibility key [bazel-cs][buck2-daemon]. A front-end that talks to an older server is a correctness bug, not a perf bug.
- **Honour `--no-daemon` in every mode, including watch.** Turborepo shipped the opposite and had to add a warning after users found `--no-daemon` silently starting `turbod` [turbo-9401]; watch also silently no-ops in non-TTY environments [turbo-notty]. CI and editors are exactly where this bites.
- **Idle exit + memory ceiling.** Bazel 3 h/`--max_idle_secs` plus low-RAM shutdown; Gradle idle timeout; pantsd's OOM reports [bazel-cs][gradle-cli][pants-oom]. A long-lived Python process holding a user's plugin state will leak; plan a restart policy and a `func server restart`.
- **Logs on disk, per daemon, and a documented "kill it" path** (`rm -r .pants.d/pids/`, `gradle --stop`, `buck2 kill`, `chg --kill-chg-daemon`) [pants-trouble][gradle-daemon][buck2-daemon][chg-readme].
- **One invocation at a time, or explicit concurrency.** Bazel: one invocation per server, others block or fail fast [bazel-cs]. Python jobs may hold locks, TTYs and signals; serialise at the server, don't interleave.
- **Never daemonize silently.** If the user did not ask for a background process, a stray process after `func --help` is a bug (pantsd/turbod both show the confusion this causes).

### 9. Version skew: degrade, don't fail
Three independent versions exist: Rust front-end, Python package, manifest schema. Pants and Bazel both choose "restart the other side" [pantsd][bazel-cs]; `chg` chooses "exec the real thing" [chg-src]. For a CLI, degrading is better: if the manifest is missing, older than the front-end's minimum, or written by a different `functualize` major, the Rust binary should **exec the Python entry point** and print nothing. Completion can fall back to file completion. This keeps `pipx install functualize==old` + new `func` binary working, which is the realistic skew case for a tool distributed both standalone and via PyPI [func-install].

### 10. Serving editors: stdio per client, roots per client, no global cwd
ruff/ty expose LSP over stdio, spawned per editor session, and let the client declare roots via markers (`pyproject.toml`, `ruff.toml`, `.git`) [ruff-setup][ty-lsp]. LSP's base protocol supports stdio and socket transports, but stdio-per-client is what editors actually implement and it removes auth/multi-user problems. Consequences for a `func` API: one server process **per client/root**, project identity from `rootUri`/`workspaceFolders` and never from the server's own cwd, and multi-root handled as multiple roots rather than one merged workspace. A Unix socket is fine for same-user terminal integrations (herdr), but then: `0600`, `SO_PEERCRED` check, no env inheritance from the client into shared state (Mercurial restarts on sensitive env for exactly this reason [chg-src]), and bounded request sizes.

### 11. Completion is a latency product, budget it
Click/Typer completion re-invokes the program in a completion mode and pays import cost; real apps see 0.1 s+ and users notice [typer-231][click-completion]. A manifest-driven Rust completion path is the single biggest UX win available, but only if it is **static-first**: pre-generate command/flag completion at install/refresh time; for dynamic values (job names from a remote source, environment names), call Python with a hard deadline, cache with TTL, and fail silent rather than block the shell [argcomplete]. Never make the prompt wait on the network.

## Bottom line

A Rust `func` should be a **fast, dumb reader of a Python-authored manifest** plus **exec**, with optional watch/serve added behind an explicit flag and an unconditional passthrough. The precedents agree on the boundary (native = speed, Python = meaning), on the invalidation discipline (identity hash, restart on mismatch), and on the escape hatch (`--no-daemon` that actually works). They also agree on where it goes wrong: a warm path that cannot be reproduced cold, a daemon that outlives its version, shell hooks that execute project code without consent, and a second implementation of semantics that drifts.

## Sources

- [func-install] https://github.com/raicing-ai/functualize/blob/master/install.sh
- [func-release] https://github.com/raicing-ai/functualize/blob/master/.github/workflows/release.yml (PyApp build)
- [pyapp] https://github.com/ofek/pyapp
- [pyoxidizer] https://pyoxidizer.readthedocs.io/en/latest/
- [pantsd] https://v1.pantsbuild.org/architecture_pantsd.html
- [pants-opts] https://www.pantsbuild.org/dev/reference/global-options (`--no-pantsd`, concurrent invocations)
- [pants-trouble] https://www.pantsbuild.org/stable/docs/using-pants/troubleshooting-common-issues
- [pants-oom] https://chat.pantsbuild.org/t/32597574 (long-running `pants run` grows until OOM-killed)
- [gradle-daemon] https://docs.gradle.org/9.9.1/userguide/gradle_daemon.html
- [gradle-cli] https://docs.gradle.org/current/userguide/command_line_interface.html (`org.gradle.daemon.idletimeout`)
- [bazel-cs] https://bazel.build/run/client-server
- [buck2-daemon] https://buck2.build/docs/concepts/daemon/
- [turbo-9401] https://github.com/vercel/turborepo/issues/9401
- [turbo-4608] https://github.com/vercel/turborepo/issues/4608
- [turbo-notty] https://github.com/vercel/turborepo/issues/11677
- [watchman-since] https://meta.github.io/watchman/docs/cmd/since
- [sccache] https://github.com/mozilla/sccache
- [uv-run] https://pydevtools.com/handbook/explanation/what-happens-when-you-run-uv-run/
- [uv-run-docs] https://docs.astral.sh/uv/concepts/projects/run/ (signal handling)
- [pep723] https://peps.python.org/pep-0723/
- [ruff-editors] https://docs.astral.sh/ruff/editors/
- [ruff-setup] https://docs.astral.sh/ruff/editors/setup/ (root markers)
- [ty-lsp] https://docs.astral.sh/ty/features/language-server/
- [mise-shims] https://mise.jdx.dev/dev-tools/shims.html
- [mise-trouble] https://mise.jdx.dev/troubleshooting.html
- [mise-activate] https://mise.jdx.dev/cli/activate.html
- [direnv-man] https://direnv.net/man/direnv.1.html
- [direnv-stdlib] https://direnv.net/man/direnv-stdlib.1.html
- [nix-direnv] https://github.com/nix-community/nix-direnv
- [chg-readme] https://www.mercurial-scm.org/repo/hg/raw-file/tip/contrib/chg/README
- [chg-src] https://www.mercurial-scm.org/repo/hg/file/tip/contrib/chg/chg.c
- [hg-cmdserver] https://wiki.mercurial-scm.org/CommandServer
- [emacs-server] https://www.gnu.org/software/emacs/manual/html_node/emacs/Emacs-Server.html
- [typer-231] https://github.com/fastapi/typer/issues/231
- [click-completion] https://click.palletsprojects.com/en/stable/shell-completion/
- [argcomplete] https://pypi.org/project/argcomplete/
- [pep690] https://peps.python.org/pep-0690/ (rejected global lazy imports)
- [pep810] https://peps.python.org/pep-0810/ (explicit `lazy import`, 3.15, startup-time section)
