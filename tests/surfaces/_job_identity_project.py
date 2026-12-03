"""Build the G8 job-identity parity project and boot it for every door.

One generated project holds the declaration table from the shape's measured
project (§3) plus the two job-shape axis jobs (a plugin ``JobProvider`` job and
a child-mount job). :func:`run_door` drives the real ``func`` (subprocess doors)
and returns, for each probed job, the **door-assigned identity** observable set
the shape's C2 contract names:

1. ``rc.name`` / run-record ``job`` — the name the run recorded itself under;
2. validation-panel title (only reachable on a failed validation);
3. the resolving environment variable and its config section;
4. the vault entry key (read + ``vault_sync`` write key);
5. the fingerprint / freshness / history key;
6. hook + event ``job_name``;
7. ``builtin info`` name and shell-completion entry.

Every door writes the same observable carriers, so a probe that reads them off
the booted app and the run store shows whether each door assigned the *same*
identity to the *same* definition. The G8 oracle (in ``test_job_identity_parity``)
compares these across doors and against the spec's per-cell expected identity.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# The probe plugin (shape §11 form, C2 contract) — generated source.
# ---------------------------------------------------------------------------
#: Written into the generated project as ``.functualize/plugins/job_identity_probe``
#: and loaded by the real ``func``. ``func job-identity dump`` reads, per job,
#: every identity carrier the C2 contract names through the same seams the
#: product uses — ``job_detail``, ``extract_completion_data``,
#: ``resolve_vault_identity``, ``config_section_for``, ``fingerprint_key``,
#: ``env_name_for`` — so a divergence between doors is a real divergence, not a
#: probe artifact.
PROBE_SOURCE = r"""
import json
import traceback


def _guard(fn):
    try:
        return fn()
    except BaseException as exc:  # noqa: BLE001 - every outcome is a cell
        return {"raised": f"{type(exc).__name__}: {exc}",
                "tb": traceback.format_exc().strip().splitlines()[-3:]}


class JobIdentityProbe:
    name = "job-identity-probe"
    version = "1.0.0"
    description = "job identity observable probe (test only)"

    def __call__(self, app):
        self._app = app
        app.extensions.register_plugin_command(
            "dump", self._dump, namespace="job-identity"
        )

    def _dump(self, jobs: str = "", out: str = "") -> None:
        from functualize._cli.completions.data import extract_completion_data
        from functualize._cli.info import job_detail
        from functualize._config.resolved_field import env_name_for
        from functualize._primitives.fingerprint import fingerprint_key

        app = self._app
        names = json.loads(open(jobs).read()) if jobs else [d.name for d in app.get_jobs()]
        data = extract_completion_data(app)
        by_name = {j.name: j for j in app.get_jobs()}

        results = {}
        for name in names:
            desc = app.get_job(name)
            if desc is None:
                results[name] = {"registered": False}
                continue

            # 1. registry + builtin info name + completion entry
            detail = _guard(lambda: job_detail(app, name))
            info_name = detail.get("name") if isinstance(detail, dict) else None

            # 2. config section + resolving env var + group/field env spelling
            section_scope = _guard(lambda: app.execution_engine.config_section_for(name))
            section = section_scope[0] if isinstance(section_scope, list | tuple) else None
            env_var = _guard(lambda: env_name_for(section or name, "api_key"))

            # 3. vault entry key (read identity + vault_sync write key)
            from functualize.app.vault import resolve_vault_identity

            vault = _guard(lambda: resolve_vault_identity(
                app, job=name.rsplit(".", 1)[-1], field="api_key").encode())

            # 4. fingerprint / freshness / history key
            fp = _guard(lambda: fingerprint_key(name, "HASH", "run"))

            # 5. completion entry present
            in_completion = name in by_name or name in data.paths()

            results[name] = {
                "registered": True,
                "descriptor_name": getattr(desc, "name", None),
                "descriptor_group": getattr(desc, "group", None),
                "descriptor_python_name": getattr(desc, "python_name", None),
                "descriptor_module_path": getattr(desc, "module_path", None),
                "descriptor_source_file": getattr(desc, "source_file", None),
                "info_name": info_name,
                "config_section": section,
                "config_scope": section_scope[1] if isinstance(section_scope, list | tuple) else None,
                "env_var": env_var,
                "vault": vault if isinstance(vault, dict) else _guard(lambda: str(vault)),
                "fingerprint": fp,
                "in_completion": in_completion,
            }
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(results, handle, default=repr)


plugin = JobIdentityProbe()
"""

# ---------------------------------------------------------------------------
# The measured project (shape §3) — declaration table as generated source.
# ---------------------------------------------------------------------------

#: ``jobs/deploy.py`` — bare function, string invoke, ref invoke, name_ kwarg.
JOBS_DEPLOY = '''
from functualize.job import RunContext, job


@job
def deploy() -> str:
    """Deploy the thing."""
    return "deployed"


@job
def ship_by_string(rc: RunContext) -> str:
    """Invoke by registered name."""
    return str(rc.invoke("deploy").return_value)


@job
def ship_by_ref(rc: RunContext) -> str:
    """Invoke by callable reference."""
    return str(rc.invoke(deploy).return_value)


@job
def name_kwarg(name_: str = "x") -> str:
    """A job whose parameter is spelled name_."""
    return name_
'''

#: ``jobs/infra.py`` — ``JOB_GROUP`` module constant grouping.
JOBS_INFRA = '''
from functualize.job import job

JOB_GROUP = "infra"


@job
def provision_db() -> str:
    """Provision a database."""
    return "provisioned"
'''

#: ``jobs/decorated.py`` — explicit ``@job(group=...)``.
JOBS_DECORATED = '''
from functualize.job import job


@job(group="ops")
def rotate_keys() -> str:
    """Rotate keys."""
    return "rotated"
'''

#: ``jobs/db.py`` — class job with a method (the MCH-343 cell).
JOBS_DB = '''
from pydantic import BaseModel

from functualize.job import job


@job(group="pg")
class LocalDb(BaseModel):
    host: str = "localhost"

    def start_up(self) -> str:
        """Start the local db."""
        return "started"
'''

#: ``jobs/needs.py`` — a job with a required config field (validation panel).
JOBS_NEEDS = '''
from pydantic import BaseModel

from functualize.job import job


class PushReleaseConfig(BaseModel):
    api_key: str


@job
def push_release(config: PushReleaseConfig) -> str:
    """Push a release; needs config.api_key."""
    return "pushed"
'''

#: ``jobs/callers.py`` — calls by bare name and by dotted name.
JOBS_CALLERS = '''
from functualize.job import RunContext, job


@job
def call_bare(rc: RunContext) -> str:
    """Invoke provision_db by bare canonical last-segment name."""
    return str(rc.invoke("provision-db").return_value)


@job
def call_dotted(rc: RunContext) -> str:
    """Invoke by dotted group-qualified name."""
    return str(rc.invoke("infra.provision-db").return_value)
'''

#: ``scripts/deploy.py`` — a *different* ``deploy`` (collision with jobs/deploy).
SCRIPTS_DEPLOY = '''
from functualize.job import RunContext, job


@job
def deploy() -> str:
    """A different deploy (collides with jobs/deploy.py)."""
    return "script-deployed"


@job
def ship_by_ref(rc: RunContext) -> str:
    """Invoke this file's deploy by ref."""
    return str(rc.invoke(deploy).return_value)
'''

#: ``scripts/entry.py`` — PEP 723 single-file entry point.
SCRIPTS_ENTRY = '''#!/usr/bin/env -S func
# /// script
# [tool.functualize]
# job = "ship_it"
# ///


def ship_it() -> str:
    """The PEP 723 entry point."""
    return "shipped"
'''

#: ``loose/tool_kit.py`` — a job outside any project.
LOOSE_TOOL_KIT = '''
def make_thing() -> str:
    """A loose job with no project."""
    return "made"
'''

#: A plugin-provided job (no ``source_file``).
PLUGIN_SOURCE = '''
from functualize.plugin import Job, StaticProvider


def plugin_widget() -> str:
    """A job supplied by a JobProvider (source-less)."""
    return "widget"


class _WidgetProvider:
    name = "widget-provider"
    version = "1.0.0"
    description = "Supplies plugin_widget"

    def __call__(self, app):
        app.extensions.add_job_provider(StaticProvider([plugin_widget]))


plugin = _WidgetProvider()
'''

#: A child-mount project's job.
CHILD_JOB = '''
from functualize.job import job


@job
def hello() -> str:
    """A child-mount job."""
    return "hello"
'''

#: A minimal pyproject pointing at ``jobs/``.
PYPROJECT = """[project]
name = "parity"
version = "0"

[tool.functualize]
jobs_directories = ["jobs"]
"""

#: Parent config that mounts the child project under namespace ``ns``.
PARENT_CONFIG = """[children]
ns = "child"
"""

#: A required-field config so the validation-panel title is reachable.
NEEDS_CONFIG = """[push-release]
# api_key intentionally absent -> validation failure -> panel title
"""

#: The user-level alias config (writes ``~/.config/functualize/config.toml``).
ALIAS_CONFIG = """[aliases]
sbs = "ship-by-string"
"""

FIELD = "api_key"


def write_project(root: Path) -> Path:
    """Lay the measured project out under ``root`` and return it."""
    project = root / "proj"
    (project / "jobs").mkdir(parents=True, exist_ok=True)
    (project / "scripts").mkdir(parents=True, exist_ok=True)
    (project / ".functualize" / "plugins").mkdir(parents=True, exist_ok=True)

    (project / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (project / "jobs" / "deploy.py").write_text(JOBS_DEPLOY, encoding="utf-8")
    (project / "jobs" / "infra.py").write_text(JOBS_INFRA, encoding="utf-8")
    (project / "jobs" / "decorated.py").write_text(JOBS_DECORATED, encoding="utf-8")
    (project / "jobs" / "db.py").write_text(JOBS_DB, encoding="utf-8")
    (project / "jobs" / "needs.py").write_text(JOBS_NEEDS, encoding="utf-8")
    (project / "jobs" / "callers.py").write_text(JOBS_CALLERS, encoding="utf-8")
    (project / "scripts" / "deploy.py").write_text(SCRIPTS_DEPLOY, encoding="utf-8")
    (project / "scripts" / "entry.py").write_text(SCRIPTS_ENTRY, encoding="utf-8")
    (project / ".functualize" / "plugins" / "widget.py").write_text(
        PLUGIN_SOURCE, encoding="utf-8"
    )
    (project / ".functualize.toml").write_text(NEEDS_CONFIG, encoding="utf-8")

    # A byte-identical copy of jobs/deploy.py (the copy_of_deploy cell).
    (project / "scripts" / "copy_of_deploy.py").write_text(
        JOBS_DEPLOY, encoding="utf-8"
    )

    # A symlink into jobs/deploy.py (the linked.py cell).
    elsewhere = root / "elsewhere"
    elsewhere.mkdir(parents=True, exist_ok=True)
    (elsewhere / "linked.py").symlink_to(project / "jobs" / "deploy.py")

    # A loose job with no project around it.
    loose = root / "loose"
    loose.mkdir(parents=True, exist_ok=True)
    (loose / "tool_kit.py").write_text(LOOSE_TOOL_KIT, encoding="utf-8")

    # A child project mounted under namespace ``ns``.
    child = project / "child"
    (child / "jobs").mkdir(parents=True, exist_ok=True)
    (child / "jobs" / "hello.py").write_text(CHILD_JOB, encoding="utf-8")
    (child / "pyproject.toml").write_text(
        '[project]\nname = "child"\nversion = "0"\n\n'
        '[tool.functualize]\njobs_directories = ["jobs"]\n',
        encoding="utf-8",
    )
    (project / ".functualize.toml").write_text(
        NEEDS_CONFIG + "\n" + PARENT_CONFIG, encoding="utf-8"
    )
    return project


def environment(project: Path, root: Path | None = None) -> dict[str, str]:
    """A fresh ``HOME`` + all ``XDG_*`` roots for one boot."""
    root = root or project.parent
    home = root / ".home"
    home.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    env["XDG_CACHE_HOME"] = str(home / ".cache")
    env["XDG_STATE_HOME"] = str(home / ".state")
    env["XDG_DATA_HOME"] = str(home / ".data")
    # The alias config lives at the user level.
    cfg = home / ".config" / "functualize"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "config.toml").write_text(ALIAS_CONFIG, encoding="utf-8")
    return env


def func(
    project: Path, *argv: str, root: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run the real ``func`` in a subprocess, cwd = project."""
    env = environment(project, root)
    return subprocess.run(
        [sys.executable, "-m", "functualize", *argv],
        cwd=project,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )


def install_probe(project: Path) -> None:
    """Write the probe plugin into the generated project."""
    path = project / ".functualize" / "plugins" / "job_identity_probe.py"
    path.write_text(PROBE_SOURCE, encoding="utf-8")


def _runs_file(project: Path) -> Path:
    """Where the subprocess ``func`` wrote its run store.

    Read the file the writer used directly rather than re-resolving the
    substrate: ``RunStore.for_project`` performs an upward ``.functualize/``
    walk that, under pytest's per-test ``tmp_path`` redirection, can resolve to
    a *different* directory than the one the ``func`` subprocess (launched with
    ``cwd=project``) wrote to. Parsing ``project/.functualize/runs.json`` is the
    ground truth for the door-assigned identity this matrix measures.
    """
    return project / ".functualize" / "runs.json"


def _read_runs_envelope(project: Path) -> dict[str, Any]:
    path = _runs_file(project)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    runs = data.get("runs") if isinstance(data, dict) else None
    return runs if isinstance(runs, dict) else {}


def run_ids(project: Path, root: Path | None = None) -> list[str]:
    """Every run id in the project's run store, oldest first."""
    return sorted(_read_runs_envelope(project))


def read_run_job(
    project: Path, root: Path | None = None, run_id: str | None = None
) -> str | None:
    """The ``job`` field of a run record — the door-assigned identity.

    With ``run_id`` that record's job; otherwise the most recent record. For a
    job that invokes children the *top-level* record (the door's own assigned
    name) is the first new id after the launch — callers capture ids before and
    after and pass the first-new one, so a nested child's record never masks the
    door's own assignment.
    """
    runs = _read_runs_envelope(project)
    if run_id is None:
        if not runs:
            return None
        run_id = sorted(runs)[-1]
    record = runs.get(run_id)
    return None if record is None else record.get("job")


def run_job(
    project: Path, job: str, *args: str, root: Path | None = None
) -> dict[str, Any]:
    """Run one job through the project door and return its door-assigned identity.

    Captures the first-new run record (the top-level launch) so a nested invoke
    cannot mask the door's own assignment. Returns the run's ``job``, the return
    code, and stdout/stderr for classification.
    """
    before = set(run_ids(project, root))
    result = func(project, job, *args, root=root)
    after = run_ids(project, root)
    new_ids = [i for i in after if i not in before]
    top = new_ids[0] if new_ids else None
    return {
        "job": read_run_job(project, root, run_id=top),
        "run_id": top,
        "all_new_jobs": [read_run_job(project, root, run_id=i) for i in new_ids],
        "code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def dump(
    project: Path, out_name: str = "g8.json", root: Path | None = None
) -> dict[str, Any]:
    """Run ``func job-identity dump`` and return the probe's per-job observables."""
    install_probe(project)
    out_path = project / out_name
    if out_path.exists():
        out_path.unlink()
    result = func(project, "job-identity", "dump", "--out", str(out_path), root=root)
    if result.returncode != 0 or not out_path.exists():
        return {
            "__error__": {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "code": result.returncode,
            }
        }
    return json.loads(out_path.read_text(encoding="utf-8"))
