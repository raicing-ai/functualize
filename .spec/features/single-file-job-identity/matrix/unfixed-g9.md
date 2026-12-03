# G9 — lazy entry-point regression, unfixed baseline

Wave 0 of `single-file-job-identity`. A **regression gate**, not a fix: it pins the
behaviour that must stay green when the Wave-1 site rule lands. Run against the
**unfixed** source at `0b6367a44a11dedfa8d5a03d282fe5bcb447efd7`
(branch `sdd/single-file-job-identity`).

- **Command:** `uv run pytest tests/execution/test_lazy_materialization.py -k "EntryPoint or Fallback" -p no:cacheprovider`
- **Base SHA:** `0b6367a44a11dedfa8d5a03d282fe5bcb447efd7`
- **Result:** `4 passed, 18 deselected in 0.31s` — **green, as measured in the approved shape.**

Full file for completeness:
`uv run pytest tests/execution/test_lazy_materialization.py -p no:cacheprovider` →
`22 passed in 6.94s`.

## What the gate pins

Two new tests in `tests/execution/test_lazy_materialization.py`
(`TestInvokeByCallableEntryPoint`):

1. `test_entry_point_lazy_registration_resolves_without_materializing` —
   `invoke(imported_fn)` against a **still-lazy** entry-point job resolves to the
   registered job by the descriptor metadata fallback
   (`_engine/capabilities/invoke.py:733-753`, matching
   `entry.function.__module__` + `entry.function.__qualname__`) **without
   materializing** the proxy. The proxy stays lazy throughout.

2. `test_two_entry_point_registrations_raise_ambiguous` — two lazy entry-point
   registrations matching one callable raise the existing `AmbiguousJobError`
   (`src/functualize/_types/errors.py:294`, carrying `.name` and `.candidates`).

## Why this is the regression guard for the fix

The shape's C3 contract keeps the **module-name lookup pass only for source-less
lazy entries** (entry points), while **real-file lazy entries are matched by site**
(Wave 1). The descriptor metadata fallback
(`entry.function.__module__ == fn_module and entry.function.__qualname__ == fn_qualname`)
is exactly the pass that must survive for entry points. The first test proves a
still-lazy entry point resolves via that pass; the second proves ambiguity is
preserved rather than silently resolved. If Wave 1 (site-first) breaks either —
by materializing the proxy, by matching a real-file entry by module+qualname
instead of site, or by collapsing ambiguity — G9 turns red.

Descriptor naming is load-bearing here: `LazyJobFunction.__init__` sets
`__qualname__ = descriptor.attribute_name` (= `python_name or func_name`) and
`__module__ = descriptor.module_path`. So `python_name` must be the raw module
attribute (e.g. `make_thing`) while `name` is the registered address
(e.g. `tool-kit.make-thing`); the metadata fallback matches on the former.

## Full output (base `0b6367a4`)

```console
$ uv run pytest tests/execution/test_lazy_materialization.py -k "EntryPoint or Fallback" -p no:cacheprovider
============================= test session starts ==============================
platform linux -- Python 3.13.15, pytest-9.0.3, pluggy-1.6.0
rootdir: /home/ubuntu/multica_workspaces/machine-72f392eec472/mch-332-ba5f8a1bf878/workdir/functualize
configfile: pyproject.toml
plugins: hypothesis-6.153.0, cov-7.1.0, syrupy-5.3.2, textual-snapshot-1.0.0, logfire-4.37.0, asyncio-4.13.0, xdist-3.8.0, anyio-4.13.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collected 22 items / 18 deselected / 4 selected

tests/execution/test_lazy_materialization.py ....                        [100%]

======================= 4 passed, 18 deselected in 0.31s =======================
```
