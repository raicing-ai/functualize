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
import asyncio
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
        self._hook_names = []
        self._event_names = []

        @app.hooks.on_job_success
        def capture_success(rc, result=None):
            self._hook_names.append(rc.name)

        @app.hooks.on_event("job.execute.start")
        def capture_event(event):
            self._event_names.append(event.payload.get("job_name"))

        class VaultProvider:
            def identifier(self):
                return "g8"

            def is_ready(self):
                return True

            def fetch(self, reference):
                assert reference == "probe", reference
                return "G8_VAULT_VALUE"

        app.config_registry.register_remote_provider(VaultProvider())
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
            path = ""
            in_completion = True
            for segment in name.split("."):
                if segment not in data.command_tree.get(path, []):
                    in_completion = False
                    break
                path = (path + " " + segment).strip()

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
        results["__doors__"] = self._doors(app)
        results["__hook_names__"] = self._hook_names
        results["__event_names__"] = self._event_names
        results["__vault_sync__"] = _guard(lambda: self._vault_sync(app))
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(results, handle, default=repr)

    def _vault_sync(self, app):
        from pathlib import Path
        from functualize.app.utils import vault_sync
        from functualize.app.vault import resolve_vault_identity, _read_value

        expected = resolve_vault_identity(
            app, job="push-release", field="api_key")
        report = vault_sync(app, cwd=Path.cwd())
        value = _guard(lambda: _read_value(app, expected, cwd=Path.cwd()))
        return {"read_key": expected.encode(),
                "write_keys": [key for key, _ in report.synced],
                "value": value,
                "active_environment": app.configuration.active_environment(),
                "failed": report.failed,
                "unresolved": report.unresolved}

    def _doors(self, app):
        # Every door runs a job that returns its own rc.name.
        from functualize.types import RunRequest
        from functualize.app import FunctualizeApp
        from functualize.app.config import JobSources
        from functualize_http import HttpServerCore
        from functualize_lambda import LambdaAdapter
        from functualize_mcp._config import MCPConfig
        from functualize_mcp._server import JobTool
        from functualize_mcp._tools import MCPToolRegistry
        from functualize_mcp._translator import JobToolTranslator
        from functualize._cli.tui.cli_arg_parser import (
            build_group_option_trie, parse_job_args, resolve_tui_command,
            tokenize_bar_text,
        )
        from functualize._cli.tui.descriptor_fields import get_descriptor_fields
        from functualize._cli.tui.smart_bar_autocomplete import SmartBarAutoComplete
        from functualize._cli.completions.provenance import CompletionProvenanceClassifier

        name = "deploy"
        doors = {}
        direct = _guard(lambda: app.execute(RunRequest(job_name=name, surface="app.execute")))
        doors["app.execute"] = {
            "job": getattr(direct, "return_value", None),
            "result_job": getattr(direct, "job_name", None),
        } if not isinstance(direct, dict) else direct

        translator = JobToolTranslator()
        tool = JobTool.for_job(translator.translate(app.get_job(name)), app)
        mcp = _guard(lambda: asyncio.run(tool.run({})))
        doors["mcp.per_job"] = (
            {"job": (mcp.structured_content or {}).get("return_value"),
             "is_error": mcp.is_error}
            if not isinstance(mcp, dict) else mcp
        )
        registry = MCPToolRegistry(app, config=MCPConfig())
        generic = _guard(lambda: asyncio.run(registry._run_job(name)))
        doors["mcp.run_job"] = (
            {"job": generic.get("return_value"), "status": generic.get("status")}
            if isinstance(generic, dict) and "raised" not in generic else generic
        )

        async def run_async():
            started = await registry._run_job_async(name)
            if "execution_id" not in started:
                return started
            for _ in range(100):
                state = await registry._get_execution_status(started["execution_id"])
                if state.get("status") != "running":
                    return state
                await asyncio.sleep(.01)
            return {"raised": "MCP async execution did not complete"}

        async_result = _guard(lambda: asyncio.run(run_async()))
        doors["mcp.run_job_async"] = (
            {"job": async_result.get("return_value"), "status": async_result.get("status")}
            if isinstance(async_result, dict) and "raised" not in async_result
            else async_result
        )

        def post():
            code, payload = asyncio.run(HttpServerCore(app).handle_request(
                "POST", f"/jobs/{name}/execute", b'{"arguments":{}}'))
            return {"job": payload.get("return_value"), "code": code}
        doors["http"] = _guard(post)

        def thin():
            lam = LambdaAdapter()
            lam(app)
            result = lam.make_handler(name)({"arguments": {}}, None)
            body = result.get("body")
            return {"job": body,
                    "code": result.get("statusCode")}
        doors["lambda"] = _guard(thin)

        def inline():
            resolution = resolve_tui_command(build_group_option_trie(app),
                                             tokenize_bar_text(name))
            desc = app.get_job(resolution.job_name)
            kwargs = parse_job_args(resolution.args, get_descriptor_fields(desc) or [])
            result = app.execute(RunRequest(
                job_name=resolution.job_name, surface="tui.inline",
                kwargs=dict(kwargs), group_option_values=resolution.group_values or None))
            return {"job": result.return_value, "result_job": result.job_name}
        doors["tui.inline"] = _guard(inline)

        class State:
            text = name
            cursor_position = len(name)

        def smartbar():
            bar = SmartBarAutoComplete(
                app=app, provenance=CompletionProvenanceClassifier(app))
            candidates = [getattr(getattr(c, "main", c), "plain", None) or str(c)
                          for c in bar.get_candidates(State())]
            return {"job": name if any(name in str(c) for c in candidates) else None,
                    "candidates": candidates}
        doors["tui.smartbar"] = _guard(smartbar)

        def child_mount():
            from pathlib import Path
            child = FunctualizeApp("g8-child", job_sources=JobSources(
                children={"ns": str(Path.cwd() / "child")}, lazy=True))
            desc = child.get_job("ns.hello")
            result = child.execute(RunRequest(
                job_name="ns.hello", surface="app.execute"))
            return {"job": result.return_value, "registered": desc.name,
                    "result_job": result.job_name}
        doors["child.mount"] = _guard(child_mount)
        return doors


plugin = JobIdentityProbe()
"""

# ---------------------------------------------------------------------------
# The measured project (shape §3) — declaration table as generated source.
# ---------------------------------------------------------------------------

#: ``jobs/deploy.py`` — bare function, string invoke, ref invoke, name_ kwarg.
JOBS_DEPLOY = '''
from functualize.job import Deps, Invoke, RunContext, Stdout, job


@job
def deploy(rc: RunContext) -> str:
    """Deploy the thing."""
    return rc.name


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


@job
def name_() -> str:
    """A job whose Python name itself ends in an underscore."""
    return "named"


@job(deps=Deps("deploy"))
def by_name_dependency() -> str:
    """A string dependency runs the declared job."""
    return "by-name"


@job(deps=Deps(deploy))
def by_ref_dependency() -> str:
    """A callable dependency runs the declared job."""
    return "by-ref"


@job
def parallel_invoke(invoke: Invoke) -> str:
    """Invoke a peer through the parallel capability."""
    return str(invoke.parallel([("deploy", {})])[0].return_value)


@job
def emit_identity(rc: RunContext, out: Stdout) -> str:
    """Emit the actual run identity over the JSON wire."""
    out.emit({"job": rc.name})
    return rc.name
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

JOBS_NESTED = '''
from functualize.job import job

JOB_GROUP = "infra.db"


@job
def backup_now() -> str:
    """Nested declared group."""
    return "backed-up"
'''

#: ``jobs/decorated.py`` — explicit ``@job(group=...)``.
JOBS_DECORATED = '''
from functualize.job import job


@job(group="ops")
def rotate_keys() -> str:
    """Rotate keys."""
    return "rotated"
'''

#: ``jobs/db.py`` — class job with a method (the class-job cell).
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
from functualize.types import Secret


class PushReleaseConfig(BaseModel):
    api_key: Secret[str]


@job
def push_release(config: PushReleaseConfig) -> str:
    """Push a release; needs config.api_key."""
    print("G8_CONFIG_VALUE=" + config.api_key.get_secret_value())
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

JOBS_WORKFLOW = '''
from functualize.workflow import END, Edge, Step, workflow


@workflow(steps=[Step("deploy")], edges=[Edge(source="deploy", target=END)])
def release_flow() -> str:
    """The workflow step is the same registered deploy job."""
    return "flow"
'''

JOBS_FRESH = '''
from functualize.job import Fingerprint, RunContext, job


@job(cache=Fingerprint(sources=["input.txt"]))
def build_report(rc: RunContext) -> str:
    """Use the registered identity as the freshness key."""
    return rc.name
'''

#: ``scripts/deploy.py`` — a *different* ``deploy`` (collision with jobs/deploy).
SCRIPTS_DEPLOY = '''
from functualize.job import RunContext, job


@job
def deploy(rc: RunContext) -> str:
    """A different deploy (collides with jobs/deploy.py)."""
    return rc.name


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

# The uv shim executes the exact child argv requested by maybe_delegate_to_uv.
# It supplies only the named local dependency, so the child sees a successful
# dependency resolution without network access or a different functualize build.
SCRIPTS_ENTRY_WITH_DEP = """#!/usr/bin/env -S func
# /// script
# dependencies = ["g8-reentry-probe"]
# [tool.functualize]
# job = "ship_it"
# ///

def ship_it() -> str:
    return "shipped"
"""
UV_SHIM = """#!/usr/bin/env python3
import os
import subprocess
import sys
from pathlib import Path

args = sys.argv[1:]
assert args[:3] == ["run", "--with", "functualize"], args
child = args[args.index("--") + 1:]
env = dict(os.environ)
dep_path = str(Path(__file__).resolve().parent.parent / "uv-deps")
env["PYTHONPATH"] = dep_path + os.pathsep + env.get("PYTHONPATH", "")
print("G8_UV_SHIM_CHILD", file=sys.stderr)
raise SystemExit(subprocess.call(child, env=env))
"""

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
from functualize.job import RunContext, job


@job
def hello(rc: RunContext) -> str:
    """A child-mount job."""
    return rc.name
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

# One declaration table drives the generated project. The right-hand side is
# source, never an independently hand-maintained second fixture.
DECLARATIONS = {
    "jobs/deploy.py": JOBS_DEPLOY,
    "jobs/infra.py": JOBS_INFRA,
    "jobs/nested.py": JOBS_NESTED,
    "jobs/decorated.py": JOBS_DECORATED,
    "jobs/db.py": JOBS_DB,
    "jobs/needs.py": JOBS_NEEDS,
    "jobs/callers.py": JOBS_CALLERS,
    "jobs/workflow.py": JOBS_WORKFLOW,
    "jobs/fresh.py": JOBS_FRESH,
    "scripts/deploy.py": SCRIPTS_DEPLOY,
    "scripts/entry.py": SCRIPTS_ENTRY,
    "scripts/entry_with_dep.py": SCRIPTS_ENTRY_WITH_DEP,
    "scripts/copy_of_deploy.py": JOBS_DEPLOY,
    ".functualize/plugins/widget.py": PLUGIN_SOURCE,
}


def write_project(root: Path) -> Path:
    """Lay the measured project out under ``root`` and return it."""
    project = root / "proj"
    (project / "jobs").mkdir(parents=True, exist_ok=True)
    (project / "scripts").mkdir(parents=True, exist_ok=True)
    (project / ".functualize" / "plugins").mkdir(parents=True, exist_ok=True)

    (project / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (project / "input.txt").write_text("source\n", encoding="utf-8")
    for relative_path, source in DECLARATIONS.items():
        target = project / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
    shim = root / "uv-shim" / "uv"
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text(UV_SHIM, encoding="utf-8")
    shim.chmod(0o755)
    dependency = root / "uv-deps" / "g8_reentry_probe.py"
    dependency.parent.mkdir(parents=True, exist_ok=True)
    dependency.write_text('MARKER = "resolved by child"\n', encoding="utf-8")
    (project / ".functualize.toml").write_text(NEEDS_CONFIG, encoding="utf-8")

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
    env["FUNCTUALIZE_ENV"] = "base"
    env.pop("FUNCTUALIZE_VAULT_KEY", None)
    # The alias config lives at the user level.
    cfg = home / ".config" / "functualize"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "config.toml").write_text(ALIAS_CONFIG, encoding="utf-8")
    return env


def func(
    project: Path,
    *argv: str,
    root: Path | None = None,
    cwd: Path | None = None,
    delegate: bool = False,
    env_overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the real ``func`` in a subprocess from the selected directory."""
    env = environment(project, root)
    env.update(env_overrides or {})
    if delegate:
        env["PATH"] = (
            str((root or project.parent) / "uv-shim") + os.pathsep + env.get("PATH", "")
        )
    return subprocess.run(
        [sys.executable, "-m", "functualize", *argv],
        cwd=cwd or project,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )


def install_probe(project: Path) -> None:
    """Write the probe plugin into the generated project."""
    path = project / ".functualize" / "plugins" / "job_identity_probe.py"
    if not path.exists() or path.read_text(encoding="utf-8") != PROBE_SOURCE:
        path.write_text(PROBE_SOURCE, encoding="utf-8")


def _read_runs_envelope(project: Path, root: Path | None = None) -> dict[str, Any]:
    """Read both project and XDG run stores under this isolated project root."""
    stores = [project / ".functualize" / "runs.json"]
    if root is not None:
        stores.extend((root / ".home" / ".cache").rglob("runs.json"))
    runs: dict[str, Any] = {}
    for path in stores:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        records = data.get("runs") if isinstance(data, dict) else None
        if isinstance(records, dict):
            runs.update(records)
    return runs


def run_ids(project: Path, root: Path | None = None) -> list[str]:
    """Every run id in the project's run store, oldest first."""
    return sorted(_read_runs_envelope(project, root))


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
    runs = _read_runs_envelope(project, root)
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
    project: Path,
    out_name: str = "g8.json",
    root: Path | None = None,
    env_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run ``func job-identity dump`` and return the probe's per-job observables."""
    install_probe(project)
    out_path = project / out_name
    if out_path.exists():
        out_path.unlink()
    result = func(
        project,
        "job-identity",
        "dump",
        "--out",
        str(out_path),
        root=root,
        env_overrides=env_overrides,
    )
    if result.returncode != 0 or not out_path.exists():
        return {
            "__error__": {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "code": result.returncode,
            }
        }
    return json.loads(out_path.read_text(encoding="utf-8"))
