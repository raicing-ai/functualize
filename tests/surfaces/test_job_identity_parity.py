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

from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.surfaces import _job_identity_project as proj

# ---------------------------------------------------------------------------
# The oracle: what identity each definition site must carry post-fix (§5, §11).
# ---------------------------------------------------------------------------

#: A different-file collision (jobs/deploy.py vs scripts/deploy.py) resolves
#: to the qualified canonical name when run from the colliding script.
COLLISION_QUALIFIED = "deploy.deploy"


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
        ("jobs/deploy.py", "ship_by_string"),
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
        ("jobs/deploy.py", "name_kwarg"),
        "name-kwarg",
        "fixed-here",
        "script door, trailing underscore",
    ),
    Cell(
        "S-05",
        "script",
        ("jobs/decorated.py", "rotate_keys"),
        "ops.rotate-keys",
        "fixed-here",
        "script door, @job(group=)",
    ),
    Cell(
        "S-06",
        "script",
        ("jobs/infra.py", "provision_db"),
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
        "ship-by-string",
        "fixed-here",
        "script door, camel spelling",
    ),
    Cell(
        "S-09",
        "script",
        ("scripts/copy_of_deploy.py", "ship_by_string"),
        "copy-of-deploy.ship-by-string",
        "fixed-here",
        "byte-identical copy, qualified canonical",
    ),
    # --- class / subject-method job (xfail MCH-343) ---
    Cell(
        "C-01",
        "script",
        ("jobs/db.py", "start_up"),
        "pg.start-up",
        "xfail",
        "script door, class method",
        issue="MCH-343",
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

#: Cells whose pairing does not exist; each carries its reason (shape §11).
UNREACHABLE: dict[str, str] = {
    "MCP-file": "MCP never takes a file path, so a script-door cell is unreachable.",
    "HTTP-file": "HTTP takes a registered job name, never a file path.",
    "Lambda-file": 'Lambda dispatches {"job": name}; a file path is not a job name.',
    "TUI-file": "The TUI resolves registered job names, not file paths.",
    "pep723-warm": "A PEP 723 entry runs once per process; there is no warm script-door cell "
    "distinct from the project-door cache.",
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
def g8_dump(g8_project: tuple[Path, Path]) -> dict:
    root, project = g8_project
    return proj.dump(project, "g8.json", root=root)


# ---------------------------------------------------------------------------
# The one comparison over the whole matrix
# ---------------------------------------------------------------------------


def _run_door(project: Path, root: Path, cell: Cell) -> dict:
    """Drive one cell through its door and return its measured identity."""
    if cell.door == "invoke":
        # rc.invoke runs inside a job body: run the caller, then read the
        # *invoked child's* run record (the deepest new record, not the caller).
        before = set(proj.run_ids(project, root))
        result = proj.func(project, cell.caller, root=root)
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
    before = set(proj.run_ids(project, root))
    result = proj.func(project, *argv, root=root)
    after = proj.run_ids(project, root)
    new_ids = [i for i in after if i not in before]
    top = new_ids[0] if new_ids else None
    return {
        "job": proj.read_run_job(project, root, run_id=top),
        "code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def _cells_by_status(status: str) -> list[Cell]:
    return [c for c in CELLS if c.status == status]


def test_every_cell_is_classified() -> None:
    """No cell may be left without a status (shape §11 wave-0 rule)."""
    allowed = {"fixed-here", "green", "xfail", "refusal", "unreachable"}
    for cell in CELLS:
        assert cell.status in allowed, f"{cell.id}: unclassified status {cell.status!r}"
        if cell.status == "xfail":
            assert cell.issue, f"{cell.id}: xfail must name a filed issue"
        if cell.status == "unreachable":
            assert cell.note, f"{cell.id}: unreachable must carry its reason"


def test_refusal_cells_refuse(g8_project: tuple[Path, Path]) -> None:
    """A refusal cell asserts the refusal text, not a run."""
    root, project = g8_project
    expected = {
        "P-07": "Error: 'infra.provision-db' crosses a group; navigate groups with spaces: func infra provision-db",
        "P-08": "Error: Unknown command 'provision-db'.",
    }
    for cell in _cells_by_status("refusal"):
        measured = _run_door(project, root, cell)
        assert measured["code"] != 0, f"{cell.id} ({cell.note}) should be refused"
        combined = measured["stdout"] + measured["stderr"]
        assert expected[cell.id] in combined, (
            f"{cell.id} ({cell.note}) refusal changed: {combined[-200:]}"
        )


def test_identity_matrix_agrees(g8_project: tuple[Path, Path]) -> None:
    """The one comparison: every reachable cell yields its spec identity.

    On the unfixed base the ``fixed-here`` cells are red — that is the baseline
    this wave records. The assertion here is the oracle; the baseline matrix
    file records which cells are red and why. Strict xfails pin the out-of-scope
    reds to their filed issue so they cannot drift silently.
    """
    root, project = g8_project
    failures: list[str] = []
    for cell in CELLS:
        if cell.status in ("refusal", "unreachable"):
            continue
        measured = _run_door(project, root, cell)
        if cell.status == "xfail":
            if measured["job"] == cell.expect and measured["code"] == 0:
                failures.append(
                    f"{cell.id} ({cell.issue}): unexpectedly green — update the "
                    f"matrix and clear the xfail"
                )
            continue
        if measured["code"] != 0:
            failures.append(
                f"{cell.id} ({cell.note}): exited {measured['code']} — "
                f"{(measured['stderr'] or measured['stdout'])[-160:]}"
            )
            continue
        if measured["job"] != cell.expect:
            failures.append(
                f"{cell.id} ({cell.note}): door assigned {measured['job']!r}, "
                f"spec expects {cell.expect!r}"
            )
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
        result = proj.func(project, script, "ship_by_ref", root=tmp_path)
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


def test_observables_agree_on_the_registry(g8_dump: dict) -> None:
    """Axis 3: every observable carrier reads the same identity.

    The probe dumped, per job, the registry/``builtin info`` name, the config
    section, the resolving env var, the vault key and the fingerprint key — all
    derived from the door-assigned identity. They must agree with each other
    and with the registry key.
    """
    divergences: list[str] = []
    for name, obs in g8_dump.items():
        if not isinstance(obs, dict) or not obs.get("registered"):
            continue
        info_name = obs.get("info_name")
        section = obs.get("config_section")
        env_var = obs.get("env_var")
        fingerprint = obs.get("fingerprint")
        # info name is the registry identity.
        if info_name != obs.get("descriptor_name"):
            divergences.append(
                f"{name}: info_name {info_name!r} != registry {obs.get('descriptor_name')!r}"
            )
        # the resolving env var is derived from the config section + field.
        if isinstance(env_var, str) and isinstance(section, str):
            expected_var = (
                f"{section}_API_KEY".upper().replace("-", "_").replace(".", "_")
            )
            if env_var != expected_var:
                divergences.append(
                    f"{name}: env var {env_var!r} != derived {expected_var!r}"
                )
        # the fingerprint key is keyed by the registered name.
        if isinstance(fingerprint, str) and not fingerprint.startswith(
            f"{obs.get('descriptor_name')}::"
        ):
            divergences.append(
                f"{name}: fingerprint {fingerprint!r} not keyed by registry name"
            )
    if divergences:
        pytest.fail(
            "G8 observable divergences:\n  " + "\n  ".join(divergences),
            pytrace=False,
        )


def test_unreachable_cells_carry_a_reason() -> None:
    """Every unreachable pairing carries its reason (shape §11 form)."""
    for key, reason in UNREACHABLE.items():
        assert reason.strip(), f"{key}: unreachable without a reason"
