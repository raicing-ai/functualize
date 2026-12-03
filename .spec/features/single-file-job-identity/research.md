## Research — `single-file-job-identity`

Findings from the Specify retrieval pass (prior art and premises), at the branch base:
master `13e80ffc` merged into the approved shape `f2155c00`. These findings change what the spec has to say. Facts that are simply true sit in `spec.md` §2.

`src/` is unchanged between `6699d442` (where the shape was measured) and `13e80ffc`:
`git diff --stat 6699d442 13e80ffc -- src` prints nothing.

### R1 — Three documents say single-file mode bypasses the project. The code does not.

| Document | Text |
| --- | --- |
| `docs/cli/modes.md:9` | "Run a specific Python file directly, bypassing project-level discovery." |
| `docs/guides/modes.md:11` | "Run a single Python file as a job without any project setup." |
| `contributor/architecture/developer-modes.md:16,36` | Mode D: "Direct import, no scan" / "`full_import_and_extract(file)` — single file only" |
| `docs/guides/configuration.md:140` | row 11, "Single-file mode `func file.py job` … The named file … no project involved" |

`src/functualize/_cli/main.py:1785-1786` runs `auto_discover(cwd)`. `main.py:1787-1834` keeps every config-declared jobs directory, and drops only the implicit working directory. The comments there say this is deliberate. So a single-file run inside a project **does** register the project's jobs, and that is the only reason the identity split exists. The shape's step 1 ("a registered job has `site(fn)`") depends on this discovery.

**Consequence for the spec:** the behaviour stays as it is, and is now stated (B7). The four passages are corrected in this feature, because they describe the very door being fixed (AC-12). That change is docs only.

### R2 — Two documents claim what this feature restores

- `CHANGELOG.md:38` (Unreleased): injection "now works the same through `func file.py job`, through `func job` from a project".
- `docs/guides/jobs-discovery.md:217-218`: "This works the same through `func file.py ask`, through `func ask` from the project directory, and through a `FunctualizeApp`, on cold and warm boots."

Both are true for injection. Both are false for identity whenever a project discovers the file (shape §2–§3). The feature makes them true, and leaves the text unchanged.

### R3 — The canonical-name rule is already documented, and the script door is the exception

`docs/guides/jobs-discovery.md:30-55` ("Job names are canonical") says:

> **Typing the Python spelling still works.** `func data_sync`, `rc.invoke("data_sync")` and `Deps("data_sync")` all reach `data-sync`. That is normalization, not aliasing: there is one name.

`resolve_name` (`src/functualize/_types/naming.py:131`) is that one policy. `rg -n '\bresolve_name\(' src` returns 11 lines: the definition and 10 call sites, in `_types/naming.py` (the group trie), `_engine`, `_discovery`, `app/` and `_cli/info.py`. None is on the script door's path: `import_job` (`app/utils.py:549`) resolves by `getattr` (`utils.py:593`). The spec does not contradict prior art here. It extends the documented rule to the one door that skips it.

### R4 — Discovery already has a definition-site key

`claim_order` (`src/functualize/_discovery/collisions.py:58-78`) orders claimants by `(source_file, owner_class + "." + python_name)`. Its docstring explains why it must be "total and stable" across cold and warm boots. The shape's `site(fn)` is the same triple, with the path resolved. Plan should reuse that key rather than define a second one. It is noted here because it bears on decomposition (plan §architecture).

### R5 — "No filesystem source" already has one definition

`_PROVENANCE_MARKERS = frozenset({"<entry_point>", "<dynamic>"})` is defined at `src/functualize/_discovery/collisions.py:203` and used at `:189`. The same two literals are tested inline at `src/functualize/_discovery/lazy_wrapper.py:95`. They are produced at:

- `<entry_point>`: `_discovery/providers.py:924-926`, `:973`, `:1020-1022`;
- `<dynamic>`: `_app/impl.py:58` and `:847-850`, the descriptor that `register_dynamic_job` publishes.

The script door registers its target and its peers through `register_dynamic_job`, so **their** descriptors carry `source_file="<dynamic>"`. That has no effect on the `invoke(fn)` fallback, which applies only to lazy entries, and dynamic entries are live. The site lookup (shape step 1) must, however, read `site` from discovered descriptors, never from the script door's own dynamic re-registration.

### R6 — Only one of the two `_resolve_job_name` implementations has the fallback

`rg -n 'def _resolve_job_name' src` returns two definitions: `Invoke._resolve_job_name` (`_engine/capabilities/invoke.py:262-288`, identity and `__wrapped__` only) and `WiredInvoke._resolve_job_name` (`:706-753`, plus the lazy fallback at `:733-753`). The fallback rule in the shape applies to `WiredInvoke`. Measured green for G9 at `6699d442` (shape §11).

### R7 — An existing test pins the collision case, and stays green

`tests/cli/test_single_file_name_collision.py` (171 lines) asserts that the target's own code runs when a project job shares its name, and that the project job is still reachable by its own name. It asserts no qualified name string (`rg -n 'hello\.greet' tests/cli/test_single_file_name_collision.py` returns nothing; every `hello.` hit is the file name `scripts/hello.py`). Its four tests (three for the collision, and `test_a_file_with_no_collision_keeps_its_bare_identity` (line 156), a one-word job outside a project reading `GREET_NAME`) express the same intent as shape UC-4 and B1, so they remain valid regression rows.

### R8 — Docs describing the `invoke(fn)` fallback

`contributor/architecture/developer-modes.md:173` says that `rc.invoke(<callable>)` "resolves unmaterialized proxies via a module/qualname metadata fallback". After the fix that is true only for entries with no filesystem source, so the sentence changes with the code (AC-12).
