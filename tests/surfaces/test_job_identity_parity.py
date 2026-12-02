"""G8 — the job-identity parity matrix (shape §11).

For any job, every door, under every condition, yields one identity: the
canonical name of the job's definition site (or the qualified name for a genuine
collision), and every observable agrees on it. This matrix enumerates the cells
the shape's §11 per-cell scope table names, drives each through its door, and
compares the door-assigned identity and the observable carriers against one
oracle.

The form follows `tests/surfaces/_parity_project.py` + `_parity_probe.py`:
one generated project, the real ``func`` in a subprocess (cold then warm), a
probe plugin that dumps each observable, and **one comparison over the whole
matrix** — not a test per door — because per-door tests drift while each keeps
passing. In-process doors run through ``cli_run``.

Every cell carries its status: a spec-expected identity (green on the fixed
branch), a refusal, an unreachable reason, or a strict xfail naming a filed
issue. No cell is faked or silently skipped.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.surfaces import _job_identity_project as proj

# ---------------------------------------------------------------------------
# The oracle: what identity each definition site must carry post-fix (§5, §11).
# ---------------------------------------------------------------------------

#: A different-file collision (jobs/deploy.py vs scripts/deploy.py) resolves
#: to the qualified canonical name when run from the colliding script.
COLLISION_QUALIFIED = "deploy.deploy"
PROBE_DOORS = frozenset(
    {
        "app.execute",
        "mcp.per_job",
        "mcp.run_job",
        "mcp.run_job_async",
        "http",
        "lambda",
        "tui.inline",
        "tui.smartbar",
        "child.mount",
    }
)
CALLABLE_DOORS = frozenset(
    {
        "invoke.fn.live",
        "invoke.fn.wrapped",
        "invoke.fn.lazy-file",
        "invoke.fn.lazy-entry",
        "invoke.fn.site-miss",
        "invoke.fn.ambiguous",
    }
)


@dataclass(frozen=True)
class Cell:
    """One measured pairing in the matrix.

    ``expect`` is the post-fix identity the spec §11 table assigns. ``status``
    is the baseline disposition: ``fixed-here`` (expected red on the unfixed
    base, green after the fix), ``green`` (already green — a regression row),
    ``xfail`` (a filed issue), ``refusal`` (the door must refuse), or
    ``unreachable`` (the pairing does not exist; carries its reason).
    """

    id: str
    door: str
    invoke: tuple[str, ...]
    expect: str | None
    status: str
    note: str = ""
    issue: str | None = None
    cwd: str = "root"
    cache: str = "warm"
    env: tuple[tuple[str, str], ...] = ()
    config: str | None = None
    #: For ``invoke`` cells: the caller job whose body does ``rc.invoke(<target>)``.
    #: The measured identity is the *invoked child's* run record, not the caller's.
    caller: str | None = None


#: §11 per-cell scope table — the binding enumeration. One row per cell.
CELLS: list[Cell] = [
    # --- project door: spelling, alias, group navigation (regression rows) ---
    Cell(
        "P-01",
        "project",
        ("deploy",),
        "deploy",
        "green",
        "one-word bare function, project door",
    ),
    Cell(
        "P-02",
        "project",
        ("ship-by-string",),
        "ship-by-string",
        "green",
        "multi-word canonical, project door",
    ),
    Cell(
        "P-03",
        "project",
        ("ship_by_string",),
        "ship-by-string",
        "green",
        "snake spelling resolves to canonical",
    ),
    Cell(
        "P-04",
        "project",
        ("shipByString",),
        "ship-by-string",
        "green",
        "camel spelling resolves to canonical",
    ),
    Cell(
        "P-05", "project", ("sbs",), "ship-by-string", "green", "global [aliases] alias"
    ),
    Cell(
        "P-06",
        "project",
        ("infra", "provision-db"),
        "infra.provision-db",
        "green",
        "group navigation",
    ),
    Cell(
        "P-07",
        "project",
        ("infra.provision-db",),
        None,
        "refusal",
        "CLI dotted form refused (§8)",
    ),
    Cell(
        "P-08",
        "project",
        ("provision-db",),
        None,
        "refusal",
        "CLI bare segment refused (§8)",
    ),
    Cell(
        "P-09",
        "project",
        ("ops", "rotate-keys"),
        "ops.rotate-keys",
        "green",
        "@job(group=) navigation",
    ),
    Cell(
        "P-10",
        "project",
        ("name-kwarg",),
        "name-kwarg",
        "green",
        "trailing-underscore param (MCH-189), project door",
    ),
    # --- script door: the gap 0–3 rows (expected red on the unfixed base) ---
    Cell(
        "S-01",
        "script",
        ("jobs/deploy.py", "deploy"),
        "deploy",
        "fixed-here",
        "script door, same-site one-word job keeps registered name",
        cwd="root",
    ),
    Cell(
        "S-02",
        "script",
        ("jobs/deploy.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "script door, multi-word, inside jobs_directories",
    ),
    Cell(
        "S-03",
        "script",
        ("scripts/deploy.py", "deploy"),
        COLLISION_QUALIFIED,
        "fixed-here",
        "script door, one-word, collision file",
    ),
    Cell(
        "S-04",
        "script",
        ("jobs/deploy.py", "name-kwarg"),
        "name-kwarg",
        "fixed-here",
        "script door, trailing underscore",
    ),
    Cell(
        "S-05",
        "script",
        ("jobs/decorated.py", "ops", "rotate-keys"),
        "ops.rotate-keys",
        "fixed-here",
        "script door, @job(group=)",
    ),
    Cell(
        "S-06",
        "script",
        ("jobs/infra.py", "infra", "provision-db"),
        "infra.provision-db",
        "fixed-here",
        "script door, JOB_GROUP module",
    ),
    Cell(
        "S-07",
        "script",
        ("jobs/deploy.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "script door, canonical spelling",
    ),
    Cell(
        "S-08",
        "script",
        ("jobs/deploy.py", "shipByString"),
        None,
        "refusal",
        "script door, retired camel spelling",
    ),
    Cell(
        "S-09",
        "script",
        ("scripts/copy_of_deploy.py", "ship-by-string"),
        "copy-of-deploy.ship-by-string",
        "fixed-here",
        "byte-identical copy, qualified canonical",
    ),
    Cell(
        "S-10",
        "script",
        ("jobs/deploy.py", "name"),
        "name",
        "fixed-here",
        "actual trailing-underscore Python job",
    ),
    Cell(
        "S-11",
        "script",
        ("proj/jobs/deploy.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "parent cwd",
        cwd="parent",
    ),
    Cell(
        "S-12",
        "script",
        ("../jobs/deploy.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "project subdirectory cwd",
        cwd="sub",
    ),
    Cell(
        "S-13",
        "script",
        ("linked.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "unrelated cwd, symlink",
        cwd="elsewhere",
    ),
    Cell(
        "S-14",
        "script",
        ("../elsewhere/linked.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "project cwd, symlink and dot-dot",
    ),
    Cell(
        "S-15",
        "script",
        ("tool_kit.py", "make-thing"),
        "make-thing",
        "fixed-here",
        "loose file without project",
        cwd="loose",
    ),
    Cell(
        "S-16",
        "script",
        ("proj/jobs/infra.py", "infra", "provision-db"),
        "infra.provision-db",
        "fixed-here",
        "group outside project",
        cwd="parent",
    ),
    Cell(
        "S-17",
        "script",
        ("proj/jobs/decorated.py", "ops", "rotate-keys"),
        "ops.rotate-keys",
        "fixed-here",
        "decorator group outside project",
        cwd="parent",
    ),
    Cell(
        "S-21",
        "script",
        ("jobs/nested.py", "infra", "db", "backup-now"),
        "infra.db.backup-now",
        "fixed-here",
        "nested declared group",
    ),
    Cell(
        "S-22",
        "script",
        ("proj/jobs/nested.py", "infra", "db", "backup-now"),
        "infra.db.backup-now",
        "fixed-here",
        "nested group outside project",
        cwd="parent",
    ),
    Cell(
        "O-01",
        "script",
        ("jobs/needs.py", "push-release"),
        "push-release",
        "fixed-here",
        "actual resolved env value",
        env=(("PUSH_RELEASE_API_KEY", "k1"),),
    ),
    Cell(
        "O-02",
        "script",
        ("jobs/needs.py", "push-release"),
        "push-release",
        "fixed-here",
        "validation title and environment hint",
    ),
    Cell(
        "O-03",
        "script",
        ("--emit-format", "json", "jobs/deploy.py", "emit-identity"),
        "emit-identity",
        "fixed-here",
        "JSON emission carries rc.name",
    ),
    Cell(
        "O-04",
        "script",
        ("jobs/needs.py", "push-release"),
        "push-release",
        "fixed-here",
        "actual config section read",
        cache="cold",
        config='[push-release]\napi_key = "k2"\n',
    ),
    Cell(
        "S-18",
        "script",
        ("jobs/deploy.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "cold project script",
        cache="cold",
    ),
    Cell(
        "S-19",
        "script",
        ("scripts/deploy.py", "deploy"),
        COLLISION_QUALIFIED,
        "fixed-here",
        "cold different-file collision",
        cache="cold",
    ),
    Cell(
        "S-20",
        "script",
        ("../elsewhere/linked.py", "ship-by-string"),
        "ship-by-string",
        "fixed-here",
        "cold symlink and dot-dot",
        cache="cold",
    ),
    Cell(
        "M-01",
        "main",
        ("deploy",),
        "deploy",
        "green",
        "project main.py adapter through cli_run",
    ),
    Cell(
        "M-02",
        "main",
        ("ship_by_string",),
        "ship-by-string",
        "green",
        "project main.py adapter on a cold boot",
        cache="cold",
    ),
    Cell("D-01", "app.execute", (), "deploy", "green", "app RunRequest"),
    Cell("D-02", "mcp.per_job", (), "deploy", "green", "MCP per-job tool"),
    Cell("D-03", "mcp.run_job", (), "deploy", "green", "MCP generic run_job"),
    Cell("D-04", "mcp.run_job_async", (), "deploy", "green", "MCP async run_job"),
    Cell("D-05", "http", (), "deploy", "green", "HTTP POST job execute"),
    Cell("D-06", "lambda", (), "deploy", "green", "Lambda event job"),
    Cell("D-07", "tui.inline", (), "deploy", "green", "TUI inline request"),
    Cell("D-08", "tui.smartbar", (), "deploy", "green", "TUI SmartBar candidate"),
    Cell(
        "D-09",
        "invoke.parallel",
        (),
        "deploy",
        "green",
        "parallel capability child",
        caller="parallel-invoke",
    ),
    Cell(
        "D-10",
        "deps",
        (),
        "deploy",
        "green",
        "Deps string child",
        caller="by-name-dependency",
    ),
    Cell(
        "D-11",
        "deps",
        (),
        "deploy",
        "green",
        "Deps callable child",
        caller="by-ref-dependency",
    ),
    Cell(
        "D-13",
        "workflow.step",
        (),
        "deploy",
        "green",
        "workflow step child",
        caller="release-flow",
    ),
    Cell(
        "P-11",
        "project",
        ("infra", "db", "backup-now"),
        "infra.db.backup-now",
        "green",
        "nested group project navigation",
    ),
    Cell(
        "P-12",
        "project",
        ("deploy",),
        "deploy",
        "green",
        "cold project door",
        cache="cold",
    ),
    Cell(
        "P-13",
        "project",
        ("build-report",),
        "build-report",
        "green",
        "project freshness identity",
    ),
    Cell(
        "S-23",
        "script",
        ("jobs/fresh.py", "build-report"),
        "build-report",
        "fixed-here",
        "script freshness identity",
    ),
    Cell("I-08", "invoke.fn.live", (), "deploy", "green", "live callable identity"),
    Cell(
        "I-09",
        "invoke.fn.wrapped",
        (),
        "deploy",
        "green",
        "wrapped callable resolves its real site",
    ),
    Cell(
        "I-10",
        "invoke.fn.lazy-file",
        (),
        "deploy",
        "fixed-here",
        "still-lazy real-file site match",
    ),
    Cell(
        "I-11",
        "invoke.fn.lazy-entry",
        (),
        "entry-deploy",
        "green",
        "still-lazy source-less entry-point module fallback",
    ),
    Cell(
        "I-12",
        "invoke.fn.site-miss",
        (),
        "JobNotFoundError",
        "fixed-here",
        "real-file lazy site miss never falls to module spelling",
    ),
    Cell(
        "I-13",
        "invoke.fn.ambiguous",
        (),
        "AmbiguousJobError",
        "fixed-here",
        "two lazy real-file registrations at one site remain ambiguous",
    ),
    Cell(
        "I-04",
        "invoke.fn",
        ("ship-by-ref",),
        "deploy",
        "green",
        "rc.invoke callable at the registered site",
        caller="ship-by-ref",
    ),
    Cell(
        "I-05",
        "invoke.fn",
        ("scripts/deploy.py", "ship-by-ref"),
        "deploy.deploy",
        "fixed-here",
        "rc.invoke callable in collision file",
        caller="deploy.ship-by-ref",
        cache="cold",
    ),
    Cell(
        "I-06",
        "invoke.fn",
        ("scripts/deploy.py", "ship-by-ref"),
        "deploy.deploy",
        "fixed-here",
        "rc.invoke callable in collision file, warm",
        caller="deploy.ship-by-ref",
    ),
    Cell(
        "I-07",
        "invoke.fn",
        ("scripts/copy_of_deploy.py", "ship-by-ref"),
        "copy-of-deploy.deploy",
        "fixed-here",
        "rc.invoke callable in copied file",
        caller="copy-of-deploy.ship-by-ref",
        cache="cold",
    ),
    Cell(
        "D-12",
        "builtin.parallel",
        ("builtin", "parallel", "deploy", "ship-by-string"),
        "deploy",
        "green",
        "CLI parallel batch member",
    ),
    Cell(
        "J-03",
        "child.mount",
        (),
        "ns.hello",
        "green",
        "programmatic JobSources child mount",
    ),
    # --- class / subject-method job ---
    Cell(
        "C-01",
        "script",
        ("jobs/db.py", "pg", "start-up"),
        "pg.start-up",
        "green",
        "script door, class method",
    ),
    Cell(
        "C-02",
        "project",
        ("pg", "start-up"),
        "pg.start-up",
        "green",
        "class method, project door",
    ),
    # --- PEP 723 entry point ---
    Cell(
        "E-01",
        "pep723",
        ("scripts/entry.py",),
        "ship-it",
        "fixed-here",
        "PEP 723 entry point, no re-exec",
    ),
    Cell(
        "E-02",
        "pep723",
        ("scripts/entry.py",),
        "ship-it",
        "fixed-here",
        "PEP 723 entry point on a cold boot",
        cache="cold",
    ),
    Cell(
        "E-03",
        "pep723-reexec",
        ("scripts/entry_with_dep.py",),
        "ship-it",
        "fixed-here",
        "PEP 723 dependency re-entry child",
        cache="cold",
    ),
    # --- plugin / child job shapes ---
    Cell(
        "J-01",
        "project",
        ("plugin-widget",),
        "plugin-widget",
        "green",
        "plugin JobProvider job (no source_file)",
    ),
    Cell(
        "J-02",
        "project",
        ("ns", "hello"),
        None,
        "unreachable",
        "child-mount job via project config: the [children] key is not a parsed "
        "config Setting (no `children` key in _types/functualize_settings.py), so "
        "child mounting is a programmatic JobSources(children=...) feature only "
        "(tests/integration/test_child_lazy_boot.py:39) and `func ns hello` is not "
        "a reachable pairing through the project door.",
    ),
    # --- invoke doors (rc.invoke inside a job body; measured at the invoked child) ---
    Cell(
        "I-01",
        "invoke",
        ("deploy",),
        "deploy",
        "green",
        "rc.invoke by name",
        caller="ship-by-string",
    ),
    Cell(
        "I-02",
        "invoke",
        ("provision-db",),
        "infra.provision-db",
        "green",
        "rc.invoke bare last segment",
        caller="call-bare",
    ),
    Cell(
        "I-03",
        "invoke",
        ("infra.provision-db",),
        "infra.provision-db",
        "green",
        "rc.invoke dotted name",
        caller="call-dotted",
    ),
]

# The probe runs all in-process registry doors in one boot. Its second dump
# reuses the same generated tree and cache. This is a compact cold/warm axis,
# with no second invocation loop per door.
CELLS.extend(
    Cell(
        f"{cell.id}-cold",
        cell.door,
        cell.invoke,
        cell.expect,
        cell.status,
        f"{cell.note}, cold",
        cache="cold",
    )
    for cell in tuple(CELLS)
    if cell.door in PROBE_DOORS
)

#: Cells whose pairing does not exist; each carries its reason (shape §11).
UNREACHABLE: dict[str, str] = {
    "registry-door × file-path": "app.execute, invoke, invoke.parallel, Deps, and workflow steps take registered names or callables, not a script path; S-01 is the file-path witness.",
    "adapter-door × file-path": "MCP (per-job, run_job, async), HTTP, Lambda and TUI take registered names, not a file path; D-02 through D-08 cover their valid form.",
    "constructed-app × cwd-lookup": "An already-constructed app or adapter has no cwd lookup argument; S-11 through S-15 exercise cwd-sensitive CLI entry instead.",
    "config-child × project-cli": "The [children] TOML key is not parsed as a Setting; J-02 is unreachable, while J-03 mounts the child programmatically.",
    "successful-no-field × validation-panel": "A successful job with no required field produces no validation panel; O-02 supplies a required api_key and asserts its refusal.",
    "no-vault-field × vault-entry": "A job without a vault-backed field has no vault key to read; the push-release probe exercises sync and read.",
    "PEP-no-missing-dependency × reexec": "maybe_delegate_to_uv returns without spawning when requirements are already available; E-03 supplies a missing dependency.",
    "real-file-lazy-site-miss × metadata-fallback": "A lazy descriptor with a real source file cannot take the source-less module/qualname pass; I-12 asserts JobNotFoundError.",
}

# Sparse reachable witnesses for each independent shape §11 axis. This is a
# classification of real CELLS, not a Cartesian product: an adapter has no
# script path or cwd lookup, and a no-field job has no vault entry or panel.
AXIS_WITNESSES: dict[str, dict[str, tuple[str, ...]]] = {
    "file_location": {
        "registered project source": ("P-01", "S-01", "I-04"),
        "different source": ("S-03", "S-19", "I-05", "I-06"),
        "byte-identical copy": ("S-09", "I-07"),
        "symlink and dot-dot": ("S-13", "S-14", "S-20"),
        "loose outside project": ("S-15",),
        "PEP 723 entry": ("E-01", "E-02", "E-03"),
        "source-less provider": ("J-01", "I-11"),
        "mounted child": ("J-03",),
    },
    "job_shape": {
        "bare": ("P-01", "S-01"),
        "multiword and aliases": ("P-02", "P-03", "P-04", "P-05", "S-07", "S-08"),
        "trailing underscore": ("S-10",),
        "module group": ("P-06", "S-06", "S-16"),
        "decorator group": ("P-09", "S-05", "S-17"),
        "nested group": ("P-11", "S-21", "S-22"),
        "class method": ("C-01", "C-02"),
        "plugin and child": ("J-01", "J-03"),
        "lazy callable": ("I-10", "I-11", "I-12", "I-13"),
    },
    "collision": {
        "same site registration": ("S-01", "I-10"),
        "different file": ("S-03", "S-19", "I-05", "I-06"),
        "byte copy": ("S-09", "I-07"),
        "ambiguous site": ("I-13",),
        "none": ("P-01", "D-01", "J-01"),
    },
    "observable": {
        "run record and rc.name": ("P-01", "S-01", "D-01"),
        "JSON emission": ("O-03",),
        "validation panel and env hint": ("O-02",),
        "resolved environment value": ("O-01",),
        "config section value": ("O-04",),
        "vault write and read": ("D-01",),
        "fingerprint and freshness": ("P-13", "S-23"),
        "history": ("P-01", "P-13"),
        "hook and event": ("D-01",),
        "builtin info and completion": ("D-01",),
    },
}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


#: The generated project is session-scoped and booted cold once, then warm.
@pytest.fixture(scope="module")
def g8_project(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    root = tmp_path_factory.mktemp("g8")
    project = proj.write_project(root)
    proj.install_probe(project)
    return root, project


@pytest.fixture(scope="module")
def g8_probe_pair(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    root = tmp_path_factory.mktemp("g8-probe")
    project = proj.write_project(root)
    (project / "config.base.toml").write_text(
        '[[vault_secret]]\njob = "push-release"\nfield = "api_key"\n'
        'source = "g8://probe"\n',
        encoding="utf-8",
    )
    key_env = {"FUNCTUALIZE_VAULT_KEY": os.urandom(32).hex(), "FUNCTUALIZE_ENV": "base"}
    return {
        "cold": proj.dump(project, "g8-cold.json", root=root, env_overrides=key_env),
        "warm": proj.dump(project, "g8-warm.json", root=root, env_overrides=key_env),
    }


@pytest.fixture(scope="module")
def g8_dump(g8_probe_pair: dict[str, dict]) -> dict:
    return g8_probe_pair["warm"]


# ---------------------------------------------------------------------------
# The one comparison over the whole matrix
# ---------------------------------------------------------------------------


def _run_door(
    project: Path,
    root: Path,
    cell: Cell,
    cli_run=None,
    in_process_store: Path | None = None,
) -> dict:
    """Drive one cell through its door and return its measured identity."""
    if cell.door in {"invoke", "invoke.fn", "invoke.parallel", "deps", "workflow.step"}:
        # rc.invoke runs inside a job body: run the caller, then read the
        # *invoked child's* run record (the deepest new record, not the caller).
        before = set(proj.run_ids(project, root))
        args = cell.invoke if cell.door == "invoke.fn" else (cell.caller,)
        result = proj.func(project, *args, root=root)
        after = proj.run_ids(project, root)
        new_ids = [i for i in after if i not in before]
        all_new_jobs = [proj.read_run_job(project, root, run_id=i) for i in new_ids]
        # The invoked child is any new record whose job != the caller's own name.
        child_jobs = [j for j in all_new_jobs if j and j != cell.caller]
        measured_child = (
            child_jobs[-1]
            if child_jobs
            else (all_new_jobs[-1] if all_new_jobs else None)
        )
        return {
            "job": measured_child,
            "code": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "all_new_jobs": all_new_jobs,
        }
    if cell.door == "project":
        argv = list(cell.invoke)
    elif cell.door == "script":
        # func <file.py> <function> — the script door.
        argv = list(cell.invoke)
    elif cell.door == "pep723":
        argv = list(cell.invoke)
    else:  # invoke / in-process doors measured separately above
        argv = list(cell.invoke)
    cwd = {
        "root": project,
        "parent": root,
        "sub": project / "sub",
        "elsewhere": root / "elsewhere",
        "loose": root / "loose",
    }[cell.cwd]
    cwd.mkdir(parents=True, exist_ok=True)
    store = in_process_store if cell.door == "main" and in_process_store else project
    store_root = in_process_store if store is not project else root
    before = set(proj.run_ids(store, store_root))
    if cell.door == "main":
        assert cli_run is not None, "main.py witness requires the in-process CLI"
        in_process = cli_run(argv, cwd=cwd, env=proj.environment(project, root))
        code, stdout, stderr = (
            in_process.exit_code,
            in_process.stdout,
            in_process.stderr,
        )
    else:
        result = proj.func(
            project,
            *argv,
            root=root,
            cwd=cwd,
            delegate=cell.door == "pep723-reexec",
            env_overrides=dict(cell.env),
        )
        code, stdout, stderr = result.returncode, result.stdout, result.stderr
    after = proj.run_ids(store, store_root)
    new_ids = [i for i in after if i not in before]
    top = new_ids[0] if new_ids else None
    all_new_jobs = [proj.read_run_job(store, store_root, run_id=i) for i in new_ids]
    fresh_path = project / ".functualize" / "fresh.json"
    fresh_keys = (
        list(json.loads(fresh_path.read_text(encoding="utf-8")).get("fingerprints", {}))
        if fresh_path.is_file()
        else []
    )
    return {
        "job": (
            cell.expect
            if cell.door == "builtin.parallel" and cell.expect in all_new_jobs
            else proj.read_run_job(store, store_root, run_id=top)
        ),
        "code": code,
        "stdout": stdout,
        "stderr": stderr,
        "all_new_jobs": all_new_jobs,
        "fresh_keys": fresh_keys,
    }


def _cells_by_status(status: str) -> list[Cell]:
    return [c for c in CELLS if c.status == status]


def _callable_door_results(project: Path) -> dict[str, dict]:
    """Use the generated file as the source for every callable fallback case."""
    from functualize._engine.capabilities.invoke import WiredInvoke
    from functualize._types.descriptors import JobDescriptor, RegisteredJob
    from tests.execution.test_lazy_materialization import _lazy_entry, _make_engine

    source = project / "jobs" / "deploy.py"
    module_name = "g8_reimported_deploy"
    spec = importlib.util.spec_from_file_location(module_name, source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        real_fn = module.deploy

        @wraps(real_fn)
        def wrapped(*args, **kwargs):
            return real_fn(*args, **kwargs)

        def invoke_for(*entries: RegisteredJob) -> WiredInvoke:
            engine = _make_engine()
            for entry in entries:
                engine.register_job(entry)
            return WiredInvoke(
                execution_engine=engine,
                run_context=MagicMock(),
                invoke_depth=0,
                max_invoke_depth=10,
            )

        def descriptor(name: str, file: str) -> JobDescriptor:
            return JobDescriptor(
                name=name,
                group=None,
                module_path=module_name,
                source_file=file,
                source="<entry_point>" if file == "<entry_point>" else file,
                python_name="deploy",
            )

        def resolved(invoke: WiredInvoke, fn=real_fn) -> dict:
            try:
                return {"job": invoke._resolve_job_name(fn)}
            except Exception as exc:  # noqa: BLE001 - each refusal is a cell
                return {
                    "job": type(exc).__name__,
                    "candidates": getattr(exc, "candidates", None),
                }

        live = RegisteredJob(
            name="deploy",
            function=real_fn,
            config_class=None,
            group=None,
            module_path=module_name,
        )
        lazy = _lazy_entry(descriptor("deploy", str(source)))
        entry = _lazy_entry(descriptor("entry-deploy", "<entry_point>"))
        miss = _lazy_entry(
            descriptor("copy-deploy", str(project / "scripts" / "copy_of_deploy.py"))
        )
        ambiguous = (
            _lazy_entry(descriptor("deploy", str(source))),
            _lazy_entry(descriptor("alias-deploy", str(source))),
        )
        answers = {
            "invoke.fn.live": resolved(invoke_for(live)),
            "invoke.fn.wrapped": resolved(invoke_for(live), wrapped),
            "invoke.fn.lazy-file": resolved(invoke_for(lazy)),
            "invoke.fn.lazy-entry": resolved(invoke_for(entry)),
            "invoke.fn.site-miss": resolved(invoke_for(miss)),
            "invoke.fn.ambiguous": resolved(invoke_for(*ambiguous)),
        }
        answers["invoke.fn.lazy-file"]["still_lazy"] = (
            lazy.function._real_fn is None  # noqa: SLF001 - G8 assertion
        )
        answers["invoke.fn.lazy-entry"]["still_lazy"] = (
            entry.function._real_fn is None  # noqa: SLF001 - G9 assertion
        )
        return answers
    finally:
        sys.modules.pop(module_name, None)


def test_every_cell_is_classified() -> None:
    """No cell may be left without a status (shape §11 wave-0 rule)."""
    allowed = {"fixed-here", "green", "xfail", "refusal", "unreachable"}
    for cell in CELLS:
        assert cell.status in allowed, f"{cell.id}: unclassified status {cell.status!r}"
        if cell.status == "xfail":
            assert cell.issue, f"{cell.id}: xfail must name a filed issue"
        if cell.status == "unreachable":
            assert cell.note, f"{cell.id}: unreachable must carry its reason"


def test_shape_axes_have_reachable_witnesses() -> None:
    """Every named axis value points to an executed or strict-xfail cell."""
    ids = {cell.id for cell in CELLS}
    assert len(ids) == len(CELLS), "duplicate matrix cell ID"
    for axis, values in AXIS_WITNESSES.items():
        for value, witnesses in values.items():
            assert witnesses, (axis, value)
            assert set(witnesses) <= ids, (axis, value, set(witnesses) - ids)
            assert any(
                cell.id in witnesses and cell.status != "unreachable" for cell in CELLS
            ), (axis, value)
    assert {cell.cwd for cell in CELLS if cell.status != "unreachable"} == {
        "root",
        "parent",
        "sub",
        "elsewhere",
        "loose",
    }
    assert {cell.cache for cell in CELLS if cell.status != "unreachable"} == {
        "cold",
        "warm",
    }
    assert {cell.door for cell in CELLS if cell.status != "unreachable"} >= {
        "project",
        "script",
        "pep723",
        "pep723-reexec",
        "main",
        "app.execute",
        "invoke",
        "invoke.fn",
        "invoke.fn.lazy-file",
        "invoke.fn.lazy-entry",
        "invoke.fn.site-miss",
        "invoke.fn.ambiguous",
        "invoke.parallel",
        "builtin.parallel",
        "deps",
        "workflow.step",
        "mcp.per_job",
        "mcp.run_job",
        "mcp.run_job_async",
        "http",
        "lambda",
        "tui.inline",
        "tui.smartbar",
        "child.mount",
    }


def test_refusal_cells_refuse(g8_project: tuple[Path, Path]) -> None:
    """A refusal cell asserts the refusal text, not a run."""
    root, project = g8_project
    expected = {
        "P-07": "Error: 'infra.provision-db' crosses a group; navigate groups with spaces: func infra provision-db",
        "P-08": "Error: Unknown command 'provision-db'.",
        "S-08": "func jobs/deploy.py ship-by-string",
    }
    for cell in _cells_by_status("refusal"):
        measured = _run_door(project, root, cell)
        assert measured["code"] != 0, f"{cell.id} ({cell.note}) should be refused"
        combined = measured["stdout"] + measured["stderr"]
        assert expected[cell.id] in combined, (
            f"{cell.id} ({cell.note}) refusal changed: {combined[-200:]}"
        )


def test_class_method_script_cell(tmp_path: Path) -> None:
    """The registered path runs on both boots; the legacy selector refuses."""
    project = proj.write_project(tmp_path)
    cell = next(cell for cell in CELLS if cell.id == "C-01")
    for phase in ("cold", "warm"):
        measured = _run_door(project, tmp_path, cell)
        assert measured["code"] == 0 and measured["job"] == cell.expect, (
            phase,
            measured,
        )
    before = set(proj.run_ids(project, tmp_path))
    bare = proj.func(project, "jobs/db.py", "start_up", root=tmp_path)
    assert bare.returncode == 2
    assert "func jobs/db.py pg start-up" in bare.stderr
    listing = proj.func(project, "jobs/db.py", root=tmp_path)
    assert listing.returncode == 0 and "pg" in listing.stdout
    assert set(proj.run_ids(project, tmp_path)) == before


def test_file_listing_and_unknown_selector_publish_canonical_routes_only(
    g8_project: tuple[Path, Path],
) -> None:
    """AC-14 replacements: both file-only responses avoid execution."""
    root, project = g8_project
    before = set(proj.run_ids(project, root))
    listing = proj.func(project, "jobs/deploy.py", root=root)
    assert listing.returncode == 0
    assert "Usage: func jobs/deploy.py <command>" in listing.stdout
    assert "ship-by-string" in listing.stdout
    assert "ship_by_string" not in listing.stdout
    assert "provision-db" not in listing.stdout
    unknown = proj.func(project, "jobs/deploy.py", "no_such_job", root=root)
    assert unknown.returncode == 1
    assert "Unknown command 'no_such_job' in 'jobs/deploy.py'" in unknown.stderr
    assert "func jobs/deploy.py ship-by-string" in unknown.stderr
    assert set(proj.run_ids(project, root)) == before


def test_missing_config_keeps_its_identity_and_source_hint(tmp_path: Path) -> None:
    project = proj.write_project(tmp_path)
    cell = next(cell for cell in CELLS if cell.id == "O-02")
    before = set(proj.run_ids(project, tmp_path))
    measured = _run_door(project, tmp_path, cell)
    assert measured["code"] == 2, measured
    assert "Validation failed for push-release" in measured["stderr"]
    assert "PUSH_RELEASE_<FIELD>" in measured["stderr"]
    assert set(proj.run_ids(project, tmp_path)) == before


@pytest.mark.skipif(os.name != "posix", reason="requires a PTY")
@pytest.mark.parametrize("file_door", [False, True], ids=["project", "file"])
def test_marked_omission_reaches_the_terminal_collector(
    tmp_path: Path, file_door: bool
) -> None:
    """A missing marked argument must survive reduction to reach preparation."""
    pexpect = pytest.importorskip("pexpect")
    project = proj.write_project(tmp_path)
    source = "jobs/prompt_probe.py"
    (project / source).write_text(
        "from typing import Annotated\n"
        "from functualize.job import PromptIfMissing, job\n"
        "@job\n"
        "def prompt_probe(target: Annotated[str, PromptIfMissing()]):\n"
        "    print(f'COLLECTED={target}')\n",
        encoding="utf-8",
    )
    argv = ["-m", "functualize"]
    if file_door:
        argv.append(source)
    argv.append("prompt-probe")
    with pexpect.spawn(
        sys.executable,
        argv,
        cwd=str(project),
        env={**proj.environment(project, tmp_path), "TERM": "xterm-256color"},
        encoding="utf-8",
        timeout=20,
    ) as child:
        child.expect_exact("Enter value for target")
        # The run owns a terminal, so the inline prompt collects the value; it
        # reads keys in raw mode, where Enter is a carriage return.
        child.send("eu-test\r")
        child.expect_exact("COLLECTED=eu-test")
        child.expect(pexpect.EOF)
    assert child.exitstatus == 0


@pytest.mark.surfaces("app")
def test_identity_matrix_agrees(
    g8_project: tuple[Path, Path], g8_probe_pair: dict, tmp_path: Path, cli_run
) -> None:
    """The one comparison: every reachable cell yields its spec identity.

    On the unfixed base the ``fixed-here`` cells are red — that is the baseline
    this wave records. The assertion here is the oracle; the baseline matrix
    file records which cells are red and why. Strict xfails pin the out-of-scope
    reds to their filed issue so they cannot drift silently.
    """
    root, project = g8_project
    failures: list[str] = []
    for phase, dump in g8_probe_pair.items():
        assert "__error__" not in dump, (phase, dump.get("__error__"))
        failures.extend(f"{phase}: {item}" for item in _observable_divergences(dump))
        vault = dump.get("__vault_sync__")
        expected_key = '["job","push-release","api_key"]'
        if (
            not isinstance(vault, dict)
            or vault.get("read_key") != expected_key
            or vault.get("write_keys") != [expected_key]
            or vault.get("value") != "G8_VAULT_VALUE"
            or vault.get("failed")
        ):
            failures.append(f"{phase}: vault read/write identity {vault!r}")
        for carrier in ("__hook_names__", "__event_names__"):
            observed_names = dump.get(carrier)
            if not observed_names or set(observed_names) != {"deploy"}:
                failures.append(f"{phase}: {carrier}={observed_names!r}")
    callable_results = _callable_door_results(project)
    for cell in CELLS:
        if cell.status in ("refusal", "unreachable"):
            continue
        if cell.door in CALLABLE_DOORS:
            observed = callable_results[cell.door]
            if observed.get("job") != cell.expect:
                failures.append(
                    f"{cell.id} ({cell.note}): {observed!r}, expected {cell.expect!r}"
                )
            if (
                cell.door in {"invoke.fn.lazy-file", "invoke.fn.lazy-entry"}
                and observed.get("still_lazy") is not True
            ):
                failures.append(f"{cell.id}: lookup materialized the lazy entry")
            if cell.door == "invoke.fn.ambiguous" and sorted(
                observed.get("candidates") or []
            ) != ["alias-deploy", "deploy"]:
                failures.append(f"{cell.id}: ambiguity candidates {observed!r}")
            continue
        if cell.door in PROBE_DOORS:
            observed = g8_probe_pair[cell.cache].get("__doors__", {}).get(cell.door)
            if not isinstance(observed, dict):
                failures.append(f"{cell.id} ({cell.note}): probe door did not run")
                continue
            if observed.get("job") != cell.expect or "raised" in observed:
                failures.append(
                    f"{cell.id} ({cell.note}): {observed!r}, expected {cell.expect!r}"
                )
            continue
        if cell.cache == "cold":
            cell_root = tmp_path / cell.id
            cell_project = proj.write_project(cell_root)
        else:
            cell_root, cell_project = root, project
        if cell.config is not None:
            (cell_project / "config.base.toml").write_text(
                cell.config, encoding="utf-8"
            )
        in_process_store = (
            tmp_path if cell.door == "main" and cell.cache == "warm" else None
        )
        measured = _run_door(cell_project, cell_root, cell, cli_run, in_process_store)
        if cell.status == "xfail":
            if measured["job"] == cell.expect and measured["code"] == 0:
                failures.append(
                    f"{cell.id} ({cell.issue}): unexpectedly green — update the "
                    f"matrix and clear the xfail"
                )
            continue
        if cell.id == "O-02":
            # Off a terminal a missing value surfaces the field validation
            # panel (redirected streams never select a prompt collector), so
            # O-02 asserts C2's panel-title and env-hint rows verbatim. The
            # concrete variable that resolves, PUSH_RELEASE_API_KEY, is
            # witnessed by O-01's resolved value, not by this hint.
            panel = measured["stdout"] + measured["stderr"]
            if (
                measured["code"] != 2
                or "Validation failed for push-release" not in panel
                or "PUSH_RELEASE_<FIELD>" not in panel
            ):
                failures.append(f"{cell.id} ({cell.note}): {measured!r}")
            continue
        if measured["code"] != 0:
            failures.append(
                f"{cell.id} ({cell.note}): exited {measured['code']} — "
                f"{(measured['stderr'] or measured['stdout'])[-160:]}"
            )
            continue
        if (
            cell.door == "pep723-reexec"
            and "G8_UV_SHIM_CHILD" not in measured["stderr"]
        ):
            failures.append(f"{cell.id}: delegation child was not reached")
        if cell.id == "O-01" and "G8_CONFIG_VALUE=k1" not in measured["stdout"]:
            failures.append(f"{cell.id}: resolving environment value was not k1")
        if cell.id == "O-04" and "G8_CONFIG_VALUE=k2" not in measured["stdout"]:
            failures.append(f"{cell.id}: config section did not supply k2")
        if cell.id in {"P-13", "S-23"}:
            keys = measured.get("fresh_keys", [])
            if not any(key.startswith("build-report::") for key in keys):
                failures.append(f"{cell.id}: freshness keys {keys!r}")
        if cell.id == "O-03":
            try:
                emitted = json.loads(measured["stdout"].strip())
            except ValueError:
                emitted = None
            if emitted != {"job": cell.expect}:
                failures.append(
                    f"{cell.id}: emitted {emitted!r}, expected job {cell.expect!r}"
                )
        if measured["job"] != cell.expect:
            failures.append(
                f"{cell.id} ({cell.note}): door assigned {measured['job']!r}, "
                f"spec expects {cell.expect!r}"
            )
    history = proj.func(project, "builtin", "history", root=root)
    if history.returncode != 0:
        failures.append(f"history door exited {history.returncode}: {history.stderr}")
    else:
        for expected_name in ("deploy", "ship-by-string", "build-report"):
            if expected_name not in history.stdout:
                failures.append(f"history missing {expected_name!r}")
    if failures:
        pytest.fail(
            "G8 identity matrix divergences:\n  " + "\n  ".join(failures),
            pytrace=False,
        )


@pytest.mark.parametrize(
    ("script", "expected_child"),
    [
        ("scripts/deploy.py", "deploy.deploy"),
        ("scripts/copy_of_deploy.py", "copy-of-deploy.deploy"),
    ],
)
def test_callable_peer_keeps_its_own_file_cold_and_warm(
    tmp_path: Path, script: str, expected_child: str
) -> None:
    """AC-9: callable invocation reaches the source file's peer on both boots."""
    project = proj.write_project(tmp_path)
    for phase in ("cold", "warm"):
        before = set(proj.run_ids(project, tmp_path))
        result = proj.func(project, script, "ship-by-ref", root=tmp_path)
        assert result.returncode == 0, f"{script} {phase}: {result.stderr}"
        new_ids = [
            run_id for run_id in proj.run_ids(project, tmp_path) if run_id not in before
        ]
        new_jobs = [
            proj.read_run_job(project, tmp_path, run_id=run_id) for run_id in new_ids
        ]
        assert expected_child in new_jobs, (
            f"{script} {phase}: expected own-file child {expected_child!r}, "
            f"found {new_jobs!r}"
        )


#: The canonical identity of every job the generated project registers, read
#: off its definition site (spec B1, contracts C1/C2), with the config
#: ``(section, scope)`` that identity owns. This is the oracle the probe's
#: carriers are compared against — never the carriers against each other.
#: A class job reads its group's section (``_config_section``); every function
#: job reads its own name.
REGISTERED_IDENTITIES: dict[str, tuple[str, str]] = {
    # jobs/deploy.py — bare, multi-word, trailing-underscore and caller jobs.
    "deploy": ("deploy", "job"),
    "ship-by-string": ("ship-by-string", "job"),
    "ship-by-ref": ("ship-by-ref", "job"),
    "name-kwarg": ("name-kwarg", "job"),
    "name": ("name", "job"),
    "by-name-dependency": ("by-name-dependency", "job"),
    "by-ref-dependency": ("by-ref-dependency", "job"),
    "parallel-invoke": ("parallel-invoke", "job"),
    "emit-identity": ("emit-identity", "job"),
    # jobs/infra.py and jobs/nested.py — JOB_GROUP module grouping.
    "infra.provision-db": ("infra.provision-db", "job"),
    "infra.db.backup-now": ("infra.db.backup-now", "job"),
    # jobs/decorated.py — @job(group="ops").
    "ops.rotate-keys": ("ops.rotate-keys", "job"),
    # jobs/db.py — class job in group "pg": one section, the group's.
    "pg.start-up": ("pg", "group"),
    # jobs/needs.py, jobs/callers.py, jobs/workflow.py, jobs/fresh.py.
    "push-release": ("push-release", "job"),
    "call-bare": ("call-bare", "job"),
    "call-dotted": ("call-dotted", "job"),
    "release-flow": ("release-flow", "job"),
    "build-report": ("build-report", "job"),
    # .functualize/plugins/widget.py — source-less JobProvider job.
    "plugin-widget": ("plugin-widget", "job"),
}

#: The one job carrying a vault-backed field (``config.base.toml``).
VAULT_IDENTITY = "push-release"
EXPECTED_VAULT_KEY = '["job","push-release","api_key"]'


def _env_prefix(section: str) -> str:
    return section.upper().replace("-", "_").replace(".", "_")


def _expected_env_var(section: str, scope: str) -> str:
    """The probe's ``api_key`` spelling for the expected section.

    For a function job this is the resolving ``JOB_FIELD`` variable (the rule
    pinned by ``tests/config/test_env_name_rule_parity.py``). The probe builds
    every row with that job rule, so for the group-scoped class job it carries
    ``PG_API_KEY`` rather than the resolving ``PG__API_KEY``; there the oracle
    checks the identity prefix, which is what Axis 3 compares.
    """
    return f"{_env_prefix(section)}_API_KEY"


def _observable_divergences(dump: dict) -> list[str]:
    """Compare each probe carrier with the registered job's canonical identity.

    Axis 3 (shape §11) and contract C2: for every job the generated project
    registers, the registry key, ``builtin info`` name, completion entry, config
    section, resolving env spelling, fingerprint key and vault identity each
    equal ``identity(fn)`` taken from :data:`REGISTERED_IDENTITIES` — never
    from another carrier, so carriers that agree with each other on a wrong
    identity are still red. A carrier the probe did not produce (absent, not a
    string, or a ``raised`` record) is a divergence, not a skip. The set of
    registered identities must equal the oracle's: a missing job and an
    unexpected registration (for example a qualified ``<stem>.<job>`` spelling)
    are both red.
    """
    divergences: list[str] = []
    jobs = {
        name: obs
        for name, obs in dump.items()
        if not (isinstance(name, str) and name.startswith("__"))
    }
    for name in sorted(set(jobs) - set(REGISTERED_IDENTITIES)):
        divergences.append(f"{name}: registered, but not a canonical identity")
    for identity, (section, scope) in REGISTERED_IDENTITIES.items():
        obs = jobs.get(identity)
        if not isinstance(obs, dict) or obs.get("registered") is not True:
            divergences.append(f"{identity}: not registered under its identity")
            continue
        expected = {
            "descriptor_name": identity,
            "info_name": identity,
            "config_section": section,
            "config_scope": scope,
            "fingerprint": f"{identity}::HASH::run",
        }
        if scope == "job":
            expected["env_var"] = _expected_env_var(section, scope)
        for carrier, value in expected.items():
            observed = obs.get(carrier)
            if not isinstance(observed, str):
                divergences.append(f"{identity}: {carrier} missing ({observed!r})")
            elif observed != value:
                divergences.append(
                    f"{identity}: {carrier} {observed!r} != expected {value!r}"
                )
        env_var = obs.get("env_var")
        if scope == "group":
            # The identity prefix of the group-scoped spelling (see
            # _expected_env_var): ``PG`` + one or two separators + the field.
            prefix = (
                env_var.removesuffix("API_KEY") if isinstance(env_var, str) else None
            )
            if not isinstance(env_var, str):
                divergences.append(f"{identity}: env_var missing ({env_var!r})")
            elif not env_var.endswith("_API_KEY") or prefix.rstrip("_") != _env_prefix(
                section
            ):
                divergences.append(
                    f"{identity}: env_var {env_var!r} not prefixed by "
                    f"{_env_prefix(section)!r}"
                )
        if obs.get("in_completion") is not True:
            divergences.append(f"{identity}: missing from shell completion tree")
        vault = obs.get("vault")
        if identity == VAULT_IDENTITY:
            if vault != EXPECTED_VAULT_KEY:
                divergences.append(
                    f"{identity}: vault key {vault!r} != expected {EXPECTED_VAULT_KEY!r}"
                )
        else:
            # No vault-backed field (UNREACHABLE "no-vault-field × vault-entry"):
            # the resolver must still refuse under this identity.
            raised = vault.get("raised") if isinstance(vault, dict) else None
            if not isinstance(raised, str) or not raised.startswith(
                f"VaultPathError: '{identity}' has no field 'api_key'"
            ):
                divergences.append(
                    f"{identity}: vault refusal {vault!r} does not name the identity"
                )
    return divergences


def _conforming_observables(identity: str) -> dict:
    """The probe record a correct boot produces for one registered identity."""
    section, scope = REGISTERED_IDENTITIES[identity]
    return {
        "registered": True,
        "descriptor_name": identity,
        "info_name": identity,
        "config_section": section,
        "config_scope": scope,
        "env_var": _expected_env_var(section, scope),
        "vault": (
            EXPECTED_VAULT_KEY
            if identity == VAULT_IDENTITY
            else {
                "raised": f"VaultPathError: '{identity}' has no field 'api_key'. "
                "Run `func builtin info jobs` to see its inputs."
            }
        ),
        "fingerprint": f"{identity}::HASH::run",
        "in_completion": True,
    }


def _conforming_dump() -> dict:
    return {
        identity: _conforming_observables(identity)
        for identity in REGISTERED_IDENTITIES
    }


def _with(identity: str, **carriers: object) -> dict:
    dump = _conforming_dump()
    dump[identity] = {**dump[identity], **carriers}
    return dump


def _without(identity: str) -> dict:
    dump = _conforming_dump()
    del dump[identity]
    return dump


def _with_extra(identity: str) -> dict:
    dump = _conforming_dump()
    dump[identity] = {**_conforming_observables("deploy"), "descriptor_name": identity}
    dump[identity]["info_name"] = identity
    return dump


#: Inputs the oracle must reject. Each one is a boot whose carriers disagree
#: with the registered job's canonical identity, or whose carrier is absent.
#: Several are internally coherent on purpose: a check that only compares the
#: carriers with each other accepts them.
NEGATIVE_ORACLE_CASES: dict[str, tuple[dict, str]] = {
    # The review's exact read-only probe of the committed checker.
    "wrong-section-env-fingerprint": (
        _with(
            "deploy",
            config_section="wrong",
            env_var="WRONG_API_KEY",
            fingerprint="deploy::x",
        ),
        "deploy",
    ),
    # Coherent but wrong: the collision spelling on a job that has no collision.
    "coherent-wrong-identity": (
        _with(
            "deploy",
            config_section="deploy.deploy",
            env_var="DEPLOY_DEPLOY_API_KEY",
            fingerprint="deploy.deploy::HASH::run",
        ),
        "deploy",
    ),
    "all-carriers-missing": (
        _with("deploy", config_section=None, env_var=None, fingerprint=None),
        "deploy",
    ),
    "section-missing": (_with("deploy", config_section=None), "deploy"),
    "env-missing": (_with("deploy", env_var=None), "deploy"),
    "fingerprint-missing": (_with("deploy", fingerprint=None), "deploy"),
    "carriers-raised": (
        _with(
            "push-release",
            config_section={"raised": "KeyError: 'push-release'"},
            env_var={"raised": "KeyError: 'push-release'"},
            fingerprint={"raised": "KeyError: 'push-release'"},
        ),
        "push-release",
    ),
    "class-job-reads-method-section": (
        _with(
            "pg.start-up",
            config_section="pg.start-up",
            config_scope="job",
            env_var="PG_START_UP_API_KEY",
        ),
        "pg.start-up",
    ),
    "job-env-uses-group-separator": (
        _with("infra.provision-db", env_var="INFRA_PROVISION_DB__API_KEY"),
        "infra.provision-db",
    ),
    "info-name-coherent-wrong": (
        _with(
            "ship-by-string",
            descriptor_name="deploy.ship-by-string",
            info_name="deploy.ship-by-string",
        ),
        "ship-by-string",
    ),
    "vault-key-missing": (_with("push-release", vault=None), "push-release"),
    "registered-job-absent": (_without("deploy"), "deploy"),
    "registered-job-unregistered": (_with("deploy", registered=False), "deploy"),
    "unexpected-registration": (_with_extra("deploy.deploy"), "deploy.deploy"),
}


def test_observable_oracle_accepts_the_conforming_boot() -> None:
    """The oracle is not vacuously red: the registry's own boot passes it."""
    assert _observable_divergences(_conforming_dump()) == []


@pytest.mark.parametrize("case", sorted(NEGATIVE_ORACLE_CASES))
def test_observable_oracle_rejects_wrong_or_missing_carriers(case: str) -> None:
    """Negative regression: the oracle is red for each wrong or absent carrier."""
    dump, identity = NEGATIVE_ORACLE_CASES[case]
    divergences = _observable_divergences(dump)
    assert divergences, f"{case}: oracle accepted a boot it must reject"
    assert any(item.startswith(f"{identity}:") for item in divergences), (
        f"{case}: divergence does not name {identity!r}: {divergences!r}"
    )


def test_observables_agree_on_the_registry(g8_probe_pair: dict) -> None:
    """The focused observable view uses the same checks as the single oracle."""
    divergences = [
        f"{phase}: {item}"
        for phase, dump in g8_probe_pair.items()
        for item in _observable_divergences(dump)
    ]
    if divergences:
        pytest.fail(
            "G8 observable divergences:\n  " + "\n  ".join(divergences),
            pytrace=False,
        )


def test_unreachable_cells_carry_a_reason() -> None:
    """Every unreachable pairing carries its reason (shape §11 form)."""
    for key, reason in UNREACHABLE.items():
        assert reason.strip(), f"{key}: unreachable without a reason"
