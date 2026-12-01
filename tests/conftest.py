"""Shared test configuration and fixtures for functualize tests.

This module provides:
- Hypothesis profiles (dev/default/ci)
- Slow test marker infrastructure
- XDG isolation fixtures (prevent home-dir bleed)
- Virtual filesystem fixtures (xdg_dirs, project_tree)
- In-process CLI runner (cli_run)
- sys.modules isolation (clean_sys_modules)
"""

from __future__ import annotations

import contextlib
import importlib
import logging
import os
import sys
import types
from collections.abc import Generator, Iterator
from io import StringIO
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

from functualize._primitives.entry_points import clear_entry_point_cache

# ===========================================================================
# Paths
# ===========================================================================

SUPPORT = Path(__file__).parent / "_support"
SUPPORT_PROJECTS = SUPPORT / "projects"
SUPPORT_CONFIGS = SUPPORT / "configs"
SUPPORT_JOBS = SUPPORT / "jobs"


# ===========================================================================
# Hypothesis Profiles
# ===========================================================================
# dev: quick smoke-check during active development (HYPOTHESIS_PROFILE=dev)
# default: balanced coverage for local full runs
# ci: thorough coverage in CI (HYPOTHESIS_PROFILE=ci in workflow)
#
# The profile is the ONE knob for how hard the property tier works, so it has
# to be reachable from outside. This previously called `load_profile("default")`
# unconditionally while `ci.yml` set `HYPOTHESIS_PROFILE: ci` — so the `ci`
# profile had never once run, and there was no way to ask for a faster local
# pass either.
#
# A per-test `@settings(max_examples=...)` still overrides whatever is loaded
# here, so pinning that inline gives a test up its tunability. Prefer leaving
# the budget to the profile unless a specific property genuinely needs more.

# `deadline=None` everywhere, not just in CI. Hypothesis's default is a 200ms
# wall-clock budget per example, which measures how loaded the machine is
# rather than anything about the code: this tier is normally run under `-n 10`,
# where a worker routinely loses a few hundred milliseconds to its peers. The
# `too_slow` health check is suppressed for the same reason — it also times
# input generation against the clock. Genuinely slow properties are found by
# `--durations`, which reports without failing.
settings.register_profile(
    "dev",
    max_examples=10,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.register_profile(
    "default",
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.register_profile(
    "ci",
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


# ===========================================================================
# Slow Test Marker (property-based tests)
# ===========================================================================


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-slow",
        action="store_true",
        default=False,
        help="Run slow tests (property-based / hypothesis)",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "slow: marks tests as slow (property-based, hypothesis)"
    )
    config.addinivalue_line(
        "markers",
        "surfaces(*names): restrict a cli_run test to the named entry points "
        "('func', 'app'). See tests/conftest.py::surfaces.",
    )


def _timing_instrumentation(config: pytest.Config) -> list[str]:
    """Name the active sources of timing distortion, if any.

    Deliberately uses the xdist env var and pytest-cov's parsed option rather
    than ``sys.gettrace()``: on 3.12+ coverage may attach via ``sys.monitoring``
    instead of the trace hook, so ``gettrace()`` can miss it. Both signals used
    here behave identically across 3.11-3.13.
    """
    active = []
    if os.environ.get("PYTEST_XDIST_WORKER"):
        active.append("xdist")
    if getattr(config.option, "cov_source", None):
        active.append("coverage")
    load = _oversubscription()
    if load is not None:
        active.append(f"a machine loaded {load:.1f}x its core count")
    return active


#: Above this many runnable processes per core, a wall-clock budget measures
#: the queue rather than the code. Chosen from a real observation: a review of
#: this branch ran `tests/perf/` on a 12-core machine at load 41.6 (3.5x) and
#: got a warm-command median of 5430ms against an 1800ms budget — 3x over, on a
#: commit that touched none of the boot path. Re-run alone at load 4.0 (0.3x),
#: the same file passed 12/12 in 5.3s.
#:
#: 2.0 rather than something tighter because the budgets already carry ~2x
#: headroom, so anything under a 2x-oversubscribed machine still fits inside
#: them; a serial pytest run on a 2-core CI box sits near 1x and keeps
#: asserting. The failure this prevents is the one that gets a perf test muted.
_MAX_LOAD_PER_CORE = 2.0

#: Above this many runnable processes per core a budget red is still a red, but
#: it is reported as one the load may explain. A serial `-m perf_budget` run on
#: a shared 6-core host went red in 1 of 3 runs at load 3.3-4.1 (0.55-0.7x):
#: `boot.total` 614ms against its 500ms budget, on a commit that touched no
#: boot code, and the same run passed on the idle host.
#:
#: This is a label, not a second skip threshold. Skipping at 0.5x would stop
#: asserting on a 2-core CI runner, where a serial pytest alone sits near it,
#: and remove the one place the budgets are enforced; `_MAX_LOAD_PER_CORE`
#: stays the only load that skips.
_CONTENDED_LOAD_PER_CORE = 0.5


def _host_load() -> tuple[float, float, float, int] | None:
    """The 1, 5 and 15-minute load averages and the core count, if readable.

    ``getloadavg`` is POSIX-only and ``cpu_count`` can return ``None``.
    """
    getloadavg = getattr(os, "getloadavg", None)
    cores = os.cpu_count()
    if getloadavg is None or not cores:
        return None
    try:
        one, five, fifteen = getloadavg()
    except OSError:  # pragma: no cover - documented on some platforms
        return None
    return one, five, fifteen, cores


def _oversubscription() -> float | None:
    """Runnable processes per core, when that is high enough to matter.

    A load that cannot be read means "no reason to think the machine is busy",
    which leaves the budgets enforced. Erring that way keeps the guard from
    silently disabling the whole file on a platform where it cannot measure.
    """
    sample = _host_load()
    if sample is None:
        return None
    one, _, _, cores = sample
    ratio = one / cores
    return ratio if ratio > _MAX_LOAD_PER_CORE else None


def _budget_red_load_note() -> str:
    """The host load beside a failed budget, so the red says what it ran on.

    Read when the assertion fails, not at collection: the 1-minute average then
    covers the boot the budget measured, where a collection-time reading can be
    a minute stale.
    """
    sample = _host_load()
    if sample is None:
        return (
            "host load: not readable on this platform, so load cannot be ruled "
            "out as the cause of this red"
        )
    one, five, fifteen, cores = sample
    ratio = one / cores
    reading = (
        f"host load {one:.2f} / {five:.2f} / {fifteen:.2f} (1 / 5 / 15 min) "
        f"on {cores} cores = {ratio:.2f}x per core"
    )
    if ratio > _CONTENDED_LOAD_PER_CORE:
        return (
            f"{reading}; above {_CONTENDED_LOAD_PER_CORE}x, where a budget has "
            "gone red with no code cause. Re-run it serially on an idle host "
            "before reading it as a regression; CI's test-fast job enforces it "
            "on a quiet runner"
        )
    return f"{reading}; at or below {_CONTENDED_LOAD_PER_CORE}x, so load does not explain it"


_PERF_BUDGET_REDS = pytest.StashKey[list[tuple[str, str]]]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    # A budget that fails stays failed — the load is attached, never used to
    # turn the red into a skip. Only the call phase is a budget verdict: a
    # setup error (a boot that raised) is not a timing.
    report = yield
    if report.when == "call" and report.failed and "perf_budget" in item.keywords:
        note = _budget_red_load_note()
        report.sections.append(("perf_budget host load", note))
        item.config.stash.setdefault(_PERF_BUDGET_REDS, []).append(
            (report.nodeid, note)
        )
    return report


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    # Repeated here because `--tb=line` and `--tb=no` print no report sections,
    # and a budget red without its load is the one that gets discounted.
    reds = terminalreporter.config.stash.get(_PERF_BUDGET_REDS, [])
    if not reds:
        return
    terminalreporter.section("perf_budget reds and the host load they ran at")
    for nodeid, note in reds:
        terminalreporter.write_line(f"{nodeid}: {note}")


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    # ── Wall-clock budgets, first ──────────────────────────────────────────
    #
    # A `perf_budget` assertion measures real elapsed time during boot, which
    # is only meaningful in a clean, serial process. The `test-full` tier runs
    # `pytest --run-slow --cov=functualize -n auto`: coverage inflates every
    # call in the boot path and the xdist workers contend for the runner's
    # cores, so the number describes the harness and the machine's load rather
    # than the code.
    #
    # This runs BEFORE the `--run-slow` early return below, because that tier
    # is the only one that carries coverage and xdist — guarding after it would
    # skip nothing where it matters.
    #
    # The third source is not the harness at all: a machine already running
    # several jobs per core. The premise of every budget below is that the
    # process gets a core when it asks for one, and that premise was assumed
    # rather than checked until a review measured 3x the budget on an
    # oversubscribed box (rre F5). Same principle as the two above — do not
    # assert a number that describes the machine.
    #
    # Nothing is lost: `test-fast` runs the same tests with plain `pytest`, so
    # every budget is still enforced on each PR.
    active = _timing_instrumentation(config)
    if active:
        skip_perf = pytest.mark.skip(
            reason=f"wall-clock budget is not measurable under {', '.join(active)}"
        )
        for item in items:
            if "perf_budget" in item.keywords:
                item.add_marker(skip_perf)

    if config.getoption("--run-slow"):
        return
    skip_slow = pytest.mark.skip(reason="Need --run-slow option to run")
    for item in items:
        # Auto-skip based on file naming convention
        if (
            "_properties" in item.nodeid
            or "_props" in item.nodeid
            or "_property" in item.nodeid
            or "slow" in item.keywords
        ):
            item.add_marker(skip_slow)


# ===========================================================================
# Core Isolation Fixtures
# ===========================================================================


@pytest.fixture(autouse=True)
def _isolate_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent tests from reading the developer's real home/XDG directories.

    Inspired by pyinvoke's `fake_user_home` autouse fixture. Patches
    Path.home() and strips all FUNCTUALIZE_* and XDG_* env vars so no
    test accidentally depends on the developer's local configuration.

    Individual tests that need XDG paths should use the `xdg_dirs` fixture,
    which sets up a clean temporary layout.
    """
    fake_home = Path("/tmp/functualize_test_fakehome_nonexistent")  # noqa: S108
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr(Path, "home", staticmethod(lambda: fake_home))
    # Strip real FUNCTUALIZE_* and XDG_* vars
    for key in list(os.environ):
        if key.startswith(("FUNCTUALIZE_", "XDG_")):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def _isolate_os_keyring(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep the suite off the developer's real OS keyring and session bus.

    The vault key is read from the OS keyring whether or not stdout is a
    terminal, so any test that resolves a key without $FUNCTUALIZE_VAULT_KEY
    would otherwise read the real Secret Service — or raise its unlock dialog
    on the desktop of whoever runs the suite. Before that rule, the TTY gate
    happened to keep every in-process test (and every piped subprocess) off
    the keyring; nothing here did it on purpose.

    `PYTHON_KEYRING_BACKEND` reaches in-process lookups and every subprocess
    a test spawns; the unreachable bus address makes the Secret Service probe
    answer "unknown" instead of asking the real one. A test that wants a
    keyring installs its own fake (`sys.modules`, or the env var for a
    subprocess), which overrides both.
    """
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")
    monkeypatch.setenv(
        "DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/functualize-test-bus"
    )
    keyring = sys.modules.get("keyring")
    if keyring is None or not hasattr(keyring, "set_keyring"):
        # Not imported yet: the first import reads the env var set above.
        yield
        return
    from keyring.backends.fail import Keyring as FailKeyring

    previous = keyring.get_keyring()
    keyring.set_keyring(FailKeyring())
    yield
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def _isolate_state_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Keep the suite's runtime state out of the repository's own `.functualize/`.

    `resolve_fresh_location` walks **upward** from its start directory, so any
    test that does not `chdir` resolves to the checkout's own `.functualize/`
    and writes there — `scopes.json`, `runs.json` and `state.json` alike, since
    the latter two are resolved as that path's siblings.

    Measured on this worktree before the fixture: `scopes.json` **1.6 MB**,
    `runs.json` 252 KB, `state.json` 52 KB, all of it suite residue. It is
    gitignored, so nothing was ever committed — the cost is not a dirty tree,
    it is that **tests stop being independent**:

    * A run inherits the previous run's records, so a test asserting "this is
      invocation 1" passes alone and fails second.
      `test_full_orchestration_flow` read `invocation=4` on its first call
      because three earlier runs of the same test had left a counter behind.
    * Durable state made the growth structural rather than incidental: before
      it, only some runs wrote; now every run does.
    * It is the most likely explanation for an earlier cache-path flake that
      only appeared under `-n auto`.

    **Redirects rather than forbids.** A test that builds a project tree under
    `tmp_path` (the `project_tree` fixture, the static trees in
    `tests/_support/projects/`) has its own `.functualize/` there and must keep
    resolving to it — that *is* the behaviour under test. So a directory found
    inside `tmp_path` is returned untouched, and only a walk that escaped to an
    ancestor is diverted into this test's own sandbox.

    Opt out with ``@pytest.mark.real_state_root`` for a test whose subject
    *is* the resolution — `tests/test_state_format.py` asserts that a directory
    with no `.functualize/` above it falls back to XDG, and this fixture would
    otherwise put one there and make standalone mode unreachable.
    """
    if request.node.get_closest_marker("real_state_root") is not None:
        return

    from functualize._primitives import fresh_format

    real_find = fresh_format.find_functualize_dir
    sandbox_root = tmp_path.resolve()
    sandbox = sandbox_root / ".functualize"

    def _scoped(start: Path) -> Path | None:
        # A query, and it must stay one: this used to `mkdir` the sandbox as a
        # side effect of being asked, which turned every boot that merely
        # *asked* where state lives (boot_standard's step 0.5) into one that
        # created `.functualize/` — and a real walk elsewhere then saw project
        # mode where the test built a standalone one (runtime-persistence-ports/T12, TD-1 D4).
        # Every writer creates its own parents, so nothing needs it made here.
        found = real_find(start)
        if found is not None and found.resolve().is_relative_to(sandbox_root):
            return found
        return sandbox

    monkeypatch.setattr(fresh_format, "find_functualize_dir", _scoped)


@pytest.fixture(autouse=True)
def _reset_entry_point_cache() -> Iterator[None]:
    """Give every test a cold entry-point snapshot.

    `_primitives.entry_points` scans the path once per process and reuses the
    result, which is right for a real run and wrong for a suite: a test that
    boots a real app would otherwise leave its snapshot in place for a later
    test that fabricates a distribution on `sys.path` and expects discovery to
    find it. The dependency would be invisible and order-sensitive, so the
    cache is cleared on both sides of every test rather than in the handful of
    tests that look like they need it today.

    Cheap: clearing an empty cache is a lock and an assignment, and the rescan
    only happens for tests that actually ask for entry points.
    """
    clear_entry_point_cache()
    yield
    clear_entry_point_cache()


#: Distributions whose plugins would change core's *defaults* if discovered.
#:
#: `plugin-taxonomy`/T5. Until that task, `functualize-substrate-sqlite` declared
#: itself in a group nothing read, so having it installed changed nothing. Now
#: it registers under `functualize.plugins` and **works** — which means the
#: storage backend this suite runs against would be decided by whatever happens
#: to be installed in the developer's environment. `uv sync` gives the
#: filesystem; `uv sync --all-packages` (what CI runs) gives SQLite. Same suite,
#: different backend, no signal.
#:
#: That is precisely the choice `FUNCTUALIZE_TEST_SUBSTRATE` exists to make
#: **deliberately**, and an ambient install bypasses both it and the
#: `json_substrate` marker that goes with it. So the root suite hides these
#: distributions from plugin discovery and keeps the filesystem default.
#:
#: This does not weaken the coverage it looks like it weakens. The question
#: "does an installed substrate plugin take effect" is exactly what
#: `tests/spec/test_a_substrate_plugin_loads_through_its_entry_point.py`
#: asserts, and that file opts back in with `@pytest.mark.installed_plugins` —
#: one place that boots the real thing on purpose, instead of ten thousand that
#: do it by accident.
_DEFAULT_CHANGING_DISTRIBUTIONS = frozenset(
    {
        # Installs a `StoreSubstrate` at APP_READY, so it decides where every
        # document in the run lives.
        "functualize-substrate-sqlite",
        # Registers a `PromptCollector`, so it decides whether there is any
        # surface able to answer a question. A large part of this suite asserts
        # the *absence* of one -- "fails rather than waiting for an answer",
        # "raises rather than defaulting", "the job body never runs" -- and all
        # of it passes trivially, in the wrong direction, when an inline prompt
        # surface is ambient.
        "functualize-inline",
    }
)


@pytest.fixture(autouse=True)
def _hide_default_changing_plugins(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Keep the ambient environment from choosing this suite's storage.

    Patched at `_primitives.entry_points.entry_points`, which is the single
    choke point every discovery site in `src/` goes through — filtering there
    covers the plugin loader without touching `importlib.metadata` globally,
    so `plugin_cmd.discover_extensions` (which reads `distributions()` for its
    listing) still sees the truth.
    """
    if request.node.get_closest_marker("installed_plugins"):
        yield
        return

    from functualize._primitives import entry_points as ep_module

    real = ep_module.entry_points

    def _filtered(*, group: str) -> tuple[object, ...]:
        found = real(group=group)
        return tuple(
            ep
            for ep in found
            if getattr(getattr(ep, "dist", None), "name", None)
            not in _DEFAULT_CHANGING_DISTRIBUTIONS
        )

    monkeypatch.setattr(ep_module, "entry_points", _filtered)
    # The loader imports the name, so the module-level binding is patched too.
    for module_path in ("functualize._plugins.loader",):
        module = importlib.import_module(module_path)
        if hasattr(module, "entry_points"):
            monkeypatch.setattr(module, "entry_points", _filtered)
    yield


#: The substrate every store resolves under, when asked to use another one.
#:
#: `store-substrate`/T8. Set `FUNCTUALIZE_TEST_SUBSTRATE=sqlite` and the whole
#: suite runs against `SQLiteSubstrate` instead of `JsonFileSubstrate`. That
#: second run is this feature's **sabotage step**: if the suite only passes on
#: files, something still reaches through the port, and the failures name it.
#:
#: SQLite rather than a pure in-memory stand-in, because a large part of this
#: suite spawns subprocesses — a second process cannot see another's
#: dictionaries, so every one of those tests would fail for a reason that says
#: nothing about the port.
_ALTERNATE_SUBSTRATE = os.environ.get("FUNCTUALIZE_TEST_SUBSTRATE", "").strip()


@pytest.fixture(autouse=True)
def _alternate_substrate(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Redirect the one substrate decision, when asked to.

    Patched at `JsonFileSubstrate.for_project` — inside the decision rather
    than at its name — because that is where a configured backend actually
    lands, and because the stores import `substrate_for_project` by name so
    rebinding the module attribute would not reach them.

    One database per resolved root, so two stores in one project share it and
    two projects do not.
    """
    if _ALTERNATE_SUBSTRATE != "sqlite":
        yield
        return

    if request.node.get_closest_marker("json_substrate"):
        pytest.skip(
            "this test is about JsonFileSubstrate — it names a path, a file "
            "size or a hand-written JSON fixture, so it cannot be true of "
            "another backend and its failure would say nothing about the port"
        )

    import sys as _sys

    _sys.path.insert(
        0,
        str(
            Path(__file__).resolve().parent.parent
            / "plugins"
            / "substrates"
            / "functualize-substrate-sqlite"
            / "src"
        ),
    )
    from functualize_substrate_sqlite.substrate import SQLiteSubstrate

    from functualize._primitives import substrate as substrate_module

    real = substrate_module.JsonFileSubstrate.for_project
    made: dict[str, object] = {}

    def _sqlite_for_project(cls: object, start: object) -> object:
        root = real(start).root
        return made.setdefault(str(root), SQLiteSubstrate(root / "state.db"))

    monkeypatch.setattr(
        substrate_module.JsonFileSubstrate,
        "for_project",
        classmethod(_sqlite_for_project),
    )
    yield


@pytest.fixture(autouse=True)
def _restore_environ() -> Iterator[None]:
    """Give every test back the environment it started with.

    A test that loads a `.env` in-process — `--dotenv-file` through the
    `CliRunner`, or a direct `load_dotenv()` — mutates `os.environ` for the
    rest of the session. `monkeypatch` cannot undo that: monkeypatch reverses
    what *monkeypatch* did, and this was done by production code holding a real
    reference to the process environment.

    This shipped. `tests/core/test_show_info.py`'s `dotenv_file` fixture writes
    `MY_VAR=hello`, and `tests/cli/test_cli_integration.py::test_no_dotenv_flag`
    asserts `MY_VAR` is *unset* to prove `--no-dotenv` suppresses loading. Each
    passes alone; run in one process in that order, the second reads the first's
    leak and fails — an order-dependent failure in the one test whose subject is
    environment isolation.

    Same reasoning as `_reset_entry_point_cache` above: the coupling is
    invisible and order-sensitive, so the environment is restored on both sides
    of every test rather than in the handful that look like they need it today.
    """
    saved = os.environ.copy()
    yield
    if os.environ != saved:
        # Restore by difference rather than clear-then-update: the TUI tests
        # run worker threads, and a thread that reads the environment during
        # teardown must never observe the empty window a `clear()` opens.
        for key in set(os.environ) - set(saved):
            os.environ.pop(key, None)
        for key, value in saved.items():
            if os.environ.get(key) != value:
                os.environ[key] = value


@pytest.fixture()
def xdg_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> types.SimpleNamespace:
    """Virtual XDG directory layout — lightweight, no external tools needed.

    Creates a real (but temporary) filesystem with standard XDG directories,
    wires up all env vars and Path.home(), and returns a namespace for
    convenient access to the paths.

    Usage::

        def test_global_config_loaded(xdg_dirs, cli_run, project_tree):
            config_dir = xdg_dirs.functualize_config
            config_dir.mkdir(parents=True)
            (config_dir / "config.toml").write_text('[cli]\\noutput = "json"\\n')
            ...
    """
    config_home = tmp_path / "xdg" / "config"
    data_home = tmp_path / "xdg" / "data"
    cache_home = tmp_path / "xdg" / "cache"
    home = tmp_path / "home"

    for d in (config_home, data_home, cache_home, home):
        d.mkdir(parents=True)

    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))

    return types.SimpleNamespace(
        root=tmp_path / "xdg",
        config=config_home,
        data=data_home,
        cache=cache_home,
        home=home,
        # Functualize-specific convenience paths
        functualize_config=config_home / "functualize",
        functualize_cache=cache_home / "functualize",
        functualize_data=data_home / "functualize",
    )


@pytest.fixture()
def project_tree(tmp_path: Path):
    """Factory fixture for creating project directory trees dynamically.

    Use for simple/dynamic test cases. For complex, multi-test project
    trees, prefer static fixtures in tests/_support/projects/.

    Usage::

        def test_job_discovery(project_tree, cli_run):
            root = project_tree(
                jobs={"hello.py": "def run():\\n    print('hi')\\n"},
                convention_dirs=True,
            )
            result = cli_run(["hello"], cwd=root)
            assert "hi" in result.stdout
    """

    _counter = [0]

    def _make(
        *,
        pyproject: str | None = None,
        functualize_toml: str | None = None,
        jobs: dict[str, str] | None = None,
        convention_dirs: bool = False,
        plugins: dict[str, str] | None = None,
        lib_files: dict[str, str] | None = None,
        extra_files: dict[str, str] | None = None,
    ) -> Path:
        _counter[0] += 1
        root = tmp_path / f"project_{_counter[0]}"
        root.mkdir(exist_ok=True)

        if pyproject:
            (root / "pyproject.toml").write_text(pyproject)
        if functualize_toml:
            (root / ".functualize.toml").write_text(functualize_toml)
        if convention_dirs:
            (root / ".functualize" / "jobs").mkdir(parents=True, exist_ok=True)
            (root / ".functualize" / "lib").mkdir(parents=True, exist_ok=True)
            (root / ".functualize" / "plugins").mkdir(parents=True, exist_ok=True)
        if jobs:
            jobs_dir = root / ".functualize" / "jobs"
            jobs_dir.mkdir(parents=True, exist_ok=True)
            for name, content in jobs.items():
                (jobs_dir / name).write_text(content)
        if plugins:
            plugins_dir = root / ".functualize" / "plugins"
            plugins_dir.mkdir(parents=True, exist_ok=True)
            for name, content in plugins.items():
                (plugins_dir / name).write_text(content)
        if lib_files:
            lib_dir = root / ".functualize" / "lib"
            lib_dir.mkdir(parents=True, exist_ok=True)
            for name, content in lib_files.items():
                (lib_dir / name).write_text(content)
        if extra_files:
            for rel_path, content in extra_files.items():
                target = root / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)

        return root

    return _make


@pytest.fixture()
def clean_sys_modules():
    """Snapshot sys.modules and restore after test completes.

    Pyinvoke-inspired: prevents import bleed between tests that exercise
    dynamic job discovery (which imports user modules at runtime). Without
    this, a test that imports `tests._support.projects.minimal.jobs.hello`
    could bleed into a subsequent test.
    """
    snapshot = sys.modules.copy()
    yield
    # Remove anything newly imported
    for name in list(sys.modules):
        if name not in snapshot:
            del sys.modules[name]
    # Restore anything that was modified
    sys.modules.update(snapshot)


# ===========================================================================
# In-Process CLI Runner (pyinvoke-inspired)
# ===========================================================================


#: The two entry points a project has. They are two genuinely different CLIs —
#: `tests/group_options/test_adapter_entry_point_parity.py` says so in its own
#: docstring — and until this fixture was parameterised, `cli_run` ran only the
#: first, so 23 test files exercised one of them. One of the defects that hid in
#: the gap made an app uninvocable from its second run onward, and the file
#: whose stated job is cross-surface config agreement was among the 23.
SURFACES = ("func", "app")


def _run_through_app(args: list[str]) -> None:
    """Invoke the same argv through a `FunctualizeApp` + `CliAdapter`.

    This is what a project's own ``main.py`` is: build an app over the current
    directory and hand it to the adapter. Building it in-process rather than
    shelling out to a generated script keeps the runner's monkeypatching and
    capture working exactly as they always did.

    **Discovery is resolved the way `func` resolves it**, through the same
    ``auto_discover`` seam, so the two surfaces see the same jobs. Constructing
    a bare ``FunctualizeApp("app")`` instead finds nothing in a project whose
    jobs live in a declared directory — which turns every test into a failure
    about the fixture rather than about the surface.

    What is *not* shared is what the second surface exists to exercise: the
    adapter's own command tree, built from cached descriptors on a warm boot.
    That is the builder pair the audit found disagreeing.

    Click runs in its **standalone** mode, as it does for a real entry point:
    it renders its own usage errors and exits, and the caller above already
    translates that ``SystemExit`` into a code. Running it non-standalone
    instead makes click *raise* for cases it normally handles — a bare group
    invocation becomes ``NoArgsIsHelpError`` rather than help text and exit 0 —
    so the fixture would report failures no real user could see.
    """
    from functualize.app import FunctualizeApp
    from functualize.app.adapters import CliAdapter
    from functualize.app.config import JobSources
    from functualize.app.utils import auto_discover

    cwd = Path.cwd()
    discovered = auto_discover(cwd)
    directories = list(discovered.job_sources.directories or []) or list(
        discovered.jobs_directories
    )
    if str(cwd.resolve()) not in directories:
        directories.append(str(cwd.resolve()))

    app = FunctualizeApp(
        "app", job_sources=JobSources(directories=directories, lazy=True)
    )
    adapter = CliAdapter()
    adapter(app)
    adapter.cli_command.main(args, prog_name="app.py")


def surfaces(*names: str) -> pytest.MarkDecorator:
    """Restrict a test or module to the named `cli_run` surfaces.

    Opting out is explicit and carries its reason in the test, because a silent
    default that quietly ran one surface is what produced the gap. Use it when
    a test is *about* the bare CLI — pre-boot dispatch, global-flag parsing,
    PEP-723 single-file scripts — rather than about behaviour a project should
    get from either entry point.

        pytestmark = surfaces("func")  # module-level

        @surfaces("func")              # or per test
        def test_version_flag(cli_run): ...
    """
    unknown = set(names) - set(SURFACES)
    assert not unknown, f"unknown surface(s): {sorted(unknown)}"
    return pytest.mark.surfaces(*names)


@pytest.fixture(params=SURFACES)
def cli_run(
    request: pytest.FixtureRequest,
    xdg_dirs: types.SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
):
    """In-process CLI runner that exercises the real main() path.

    Returns a callable: (args, cwd=None, env=None) -> SimpleNamespace(stdout, stderr, exit_code)

    **Parameterised over surface** (`func` | `app`), so a test written once runs
    on both entry points:

    - ``func`` — ``sys.argv = ["func", *args]`` into ``functualize._cli.main``;
    - ``app``  — a ``FunctualizeApp`` + ``CliAdapter`` over the same project
      tree, which is what a project's own ``main.py`` builds.

    The result object is identical in both, so no existing test needs
    rewriting. Restrict with :func:`surfaces` where the second is not
    meaningful.

    The `xdg_dirs` dependency ensures all XDG paths are isolated. Tests can
    write config files into `xdg_dirs.functualize_config` to test config
    resolution without touching the real filesystem.

    Usage::

        def test_version_flag(cli_run):
            result = cli_run(["--version"])
            assert result.exit_code == 0
            assert "functualize" in result.stdout.lower() or "0." in result.stdout

        def test_job_execution(cli_run, project_tree):
            root = project_tree(jobs={"hi.py": "def run():\\n    print('hi')\\n"})
            result = cli_run(["hi"], cwd=root)
            assert result.exit_code == 0
            assert "hi" in result.stdout
    """
    surface = request.param
    marker = request.node.get_closest_marker("surfaces")
    if marker is not None and surface not in marker.args:
        pytest.skip(f"restricted to surface(s) {list(marker.args)}")

    def _run(
        args: list[str] | str,
        *,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> types.SimpleNamespace:
        if isinstance(args, str):
            args = args.split()

        old_argv = sys.argv[:]
        stdout_buf = StringIO()
        stderr_buf = StringIO()

        if env:
            for k, v in env.items():
                monkeypatch.setenv(k, v)

        try:
            sys.argv = ["func"] + args
            if cwd:
                monkeypatch.chdir(cwd)

            # Reset logging to avoid handler accumulation across tests
            logging.root.handlers.clear()

            with (
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(stderr_buf),
            ):
                try:
                    if surface == "app":
                        _run_through_app(args)
                    else:
                        from functualize._cli.main import main

                        main()
                    code = 0
                except SystemExit as e:
                    code = e.code if e.code is not None else 0
                except Exception as exc:
                    # Capture unexpected exceptions as stderr + exit 1
                    stderr_buf.write(f"{type(exc).__name__}: {exc}\n")
                    code = 1
        finally:
            sys.argv = old_argv

        return types.SimpleNamespace(
            stdout=stdout_buf.getvalue(),
            stderr=stderr_buf.getvalue(),
            exit_code=code,
        )

    return _run


# ===========================================================================
# Convenience: expect() helper (pyinvoke-style assertion)
# ===========================================================================


def expect(
    result: types.SimpleNamespace,
    *,
    stdout_contains: str | list[str] | None = None,
    stderr_contains: str | list[str] | None = None,
    exit_code: int = 0,
    stdout_not_contains: str | list[str] | None = None,
) -> None:
    """Assert properties of a cli_run result.

    Designed for readable, pyinvoke-style test assertions::

        result = cli_run(["--version"])
        expect(result, stdout_contains="functualize", exit_code=0)
    """
    assert result.exit_code == exit_code, (
        f"Expected exit_code={exit_code}, got {result.exit_code}.\n"
        f"stdout: {result.stdout!r}\n"
        f"stderr: {result.stderr!r}"
    )

    if stdout_contains is not None:
        items = (
            [stdout_contains] if isinstance(stdout_contains, str) else stdout_contains
        )
        for item in items:
            assert item in result.stdout, (
                f"Expected {item!r} in stdout.\nstdout: {result.stdout!r}"
            )

    if stderr_contains is not None:
        items = (
            [stderr_contains] if isinstance(stderr_contains, str) else stderr_contains
        )
        for item in items:
            assert item in result.stderr, (
                f"Expected {item!r} in stderr.\nstderr: {result.stderr!r}"
            )

    if stdout_not_contains is not None:
        items = (
            [stdout_not_contains]
            if isinstance(stdout_not_contains, str)
            else stdout_not_contains
        )
        for item in items:
            assert item not in result.stdout, (
                f"Did NOT expect {item!r} in stdout.\nstdout: {result.stdout!r}"
            )
