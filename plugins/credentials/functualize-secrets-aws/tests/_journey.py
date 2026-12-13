"""The user journey, driven through the doors a user actually uses.

A journey is: declare a ``[[vault_secret]]`` → ``func builtin vault sync`` →
run a job that reads the value. This module builds the project, runs each door
in a **child process** with an isolated ``HOME`` and all four ``XDG_*`` roots
(``AGENTS.md``: a ``func`` subprocess must never share the fixed fake home),
blocks the network on request, and scans everything a user can see for leaked
secrets.

Three doors (``contributor/architecture/surface-boundary.md``):

``func`` (project directory)
    ``func db`` run from the project root.
``func`` (single file)
    ``func jobs.py db`` run from the project root.
``FunctualizeApp``
    ``.door/main.py`` building the app with ``remote_first()``, driven by
    ``.door/app_door.py``: ``vault_sync(app)`` then
    ``app.execute(RunRequest(...))``. The door lives in a dot-directory so job
    discovery never imports it.

All three run as children so they share one isolation and one network guard;
the App door is still the library's own entry point, not the CLI.

The job never prints the secret. It logs ``sha256:<hex>`` of the value it was
given, so a test can prove the right value arrived while the leak scan proves
the value itself appears nowhere.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import textwrap
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

#: Where the network guard records every refused connection.
NETGUARD_LOG_VAR = "FUNCTUALIZE_TEST_NETGUARD_LOG"

#: Test-only switches read by the injected `sitecustomize` (never by the plugin).
DROP_ENTRY_POINTS_VAR = "FUNCTUALIZE_TEST_DROP_ENTRY_POINTS"
REVERSE_ENTRY_POINTS_VAR = "FUNCTUALIZE_TEST_REVERSE_ENTRY_POINTS"
BREAK_MODULES_VAR = "FUNCTUALIZE_TEST_BREAK_MODULES"

#: The job every journey runs, and the field its secret lands in.
JOB = "db"
FIELD = "password"

FUNC = Path(sys.executable).parent / "func"

_JOBS_PY = '''\
import hashlib

from pydantic import BaseModel

from functualize.job import Log
from functualize.types import Secret


class Config(BaseModel):
    password: Secret[str]


def db(log: Log, config: Config) -> str:
    """Prove the value arrived without ever printing it.

    Logged for the ``func`` doors, returned for the App door, whose
    ``execute()`` hands back the return value rather than printing logs.
    """
    marker = "sha256:" + hashlib.sha256(config.password.get_secret_value().encode()).hexdigest()
    log(marker)
    return marker


def cache(log: Log, config: Config) -> None:
    """A second secret-reading job, so one failing entry can sit beside a good one."""
    value = config.password.get_secret_value()
    log("sha256:" + hashlib.sha256(value.encode()).hexdigest())


def greet(log: Log) -> None:
    log("hello")
'''

_MAIN_PY = """\
from pathlib import Path

from functualize.app import FunctualizeApp, JobSources, remote_first

# This file lives in `<project>/.door/`, outside the job scan, so discovery
# never imports the door itself. The jobs are the project directory's.
app = FunctualizeApp(
    "journey",
    config_sources=remote_first(),
    job_sources=JobSources(directories=[str(Path(__file__).parent.parent)], lazy=False),
)
"""

_APP_DOOR_PY = '''\
"""Drive the FunctualizeApp door: `python app_door.py sync|run`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from functualize.app.utils import vault_sync
from functualize.types import RunRequest

from main import app

if sys.argv[1] == "sync":
    report = vault_sync(app, cwd=Path(__file__).parent.parent)
    for identity, provider in report.synced:
        print(f"synced {identity} from {provider}")
    for identity, reason in report.failed:
        print(f"failed {identity}: {reason}")
    sys.exit(0 if report.ok else 2)
else:
    result = app.execute(RunRequest(job_name=sys.argv[2], surface="app.execute"))
    print(f"status {result.status.name}")
    print(f"returned {result.return_value}")
    sys.exit(0 if result.status.name == "SUCCESS" else 1)
'''

_NETGUARD_PY = '''\
"""Test network guard: refuse and record every IPv4/IPv6 connect.

Loaded as `sitecustomize` from a directory prepended to PYTHONPATH, so it runs
before any functualize or botocore code. Unix sockets pass (a keyring over
D-Bus is local, not network).
"""
import os
import socket

_LOG = os.environ.get("FUNCTUALIZE_TEST_NETGUARD_LOG")

if _LOG:
    _connect = socket.socket.connect
    _connect_ex = socket.socket.connect_ex

    def _refused(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            with open(_LOG, "a", encoding="utf-8") as fh:
                fh.write(f"{address!r}\\n")
            return True
        return False

    def connect(self, address):
        if _refused(self, address):
            raise OSError(101, "network blocked by the test guard")
        return _connect(self, address)

    def connect_ex(self, address):
        if _refused(self, address):
            return 101
        return _connect_ex(self, address)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex

# Test-only switches for loading and uninstall scenarios.
import importlib.metadata as _md
import sys as _sys

_DROP = {n for n in os.environ.get("FUNCTUALIZE_TEST_DROP_ENTRY_POINTS", "").split(",") if n}
_REVERSE = os.environ.get("FUNCTUALIZE_TEST_REVERSE_ENTRY_POINTS") == "1"
for _name in filter(None, os.environ.get("FUNCTUALIZE_TEST_BREAK_MODULES", "").split(",")):
    _sys.modules[_name] = None  # `import <name>` now raises ImportError

if _DROP or _REVERSE:
    _entry_points = _md.entry_points

    def entry_points(**params):
        found = _entry_points(**params)
        if isinstance(found, dict):
            # Python 3.11's no-argument call returns SelectableGroups, a dict
            # of group -> EntryPoints; iterating it yields group names. Read it
            # through dict's own methods, which skip its DeprecationWarning.
            found = [ep for eps in dict.values(found) for ep in eps]
        kept = [ep for ep in found if not (ep.group.startswith("functualize.") and ep.name in _DROP)]
        if _REVERSE:
            kept.reverse()
        return _md.EntryPoints(kept)

    _md.entry_points = entry_points
'''

#: Variables a child never inherits from the developer's shell. The D-Bus
#: session address is dropped so no child can ever reach the developer's real
#: keyring daemon; keyring's `fail` backend is set instead (a test that needs a
#: keyring supplies core's FakeKeyring environment over it).
_SCRUBBED_PREFIXES = (
    "AWS_",
    "FUNCTUALIZE_",
    "XDG_",
    "PYTHON",
    "BW_",
    "VIRTUAL_ENV",
    "DBUS_SESSION_BUS_ADDRESS",
)

_OPS_PY = '''\
"""A job group whose options carry a secret: group-scoped vault entries."""
import hashlib

from pydantic import Field

from functualize.job import GroupOptions, Log
from functualize.types import Secret

JOB_GROUP = "ops"


class OpsOptions(GroupOptions, group="ops"):
    password: Secret[str] = Field(default="")


def status(options: OpsOptions, log: Log) -> str:
    marker = "sha256:" + hashlib.sha256(options.password.get_secret_value().encode()).hexdigest()
    log(marker)
    return marker
'''


def sha(value: str) -> str:
    """The marker the journey job logs for ``value``."""
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


@dataclass
class Outcome:
    """What one door invocation showed a user."""

    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    connections: tuple[str, ...] = ()

    @property
    def output(self) -> str:
        return self.stdout + self.stderr


@dataclass
class Project:
    """A journey project on disk, plus the isolated machine it runs on."""

    root: Path
    home: Path
    env: dict[str, str] = field(default_factory=dict)
    guard: Path | None = None

    @classmethod
    def create(cls, base: Path) -> Project:
        root = base / "project"
        home = base / "home"
        root.mkdir(parents=True)
        home.mkdir()
        (root / "jobs.py").write_text(_JOBS_PY)
        door = root / ".door"
        door.mkdir()
        (door / "main.py").write_text(_MAIN_PY)
        (door / "app_door.py").write_text(_APP_DOOR_PY)
        guard = base / "netguard"
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(_NETGUARD_PY)
        project = cls(root=root, home=home)
        project.env = project._base_env(guard)
        project.guard = guard
        return project

    @classmethod
    def from_directory(cls, base: Path, source: Path) -> Project:
        """A copy of an example directory, run on the same isolated machine.

        Copied so a run never writes into the repository, and so the example's
        own files are what the doors see.
        """
        import shutil

        root = base / "project"
        home = base / "home"
        shutil.copytree(
            source, root, ignore=shutil.ignore_patterns("__pycache__", "test_*.py")
        )
        home.mkdir()
        guard = base / "netguard"
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(_NETGUARD_PY)
        project = cls(root=root, home=home)
        project.env = project._base_env(guard)
        project.guard = guard
        return project

    def _base_env(self, guard: Path) -> dict[str, str]:
        env = {
            k: v for k, v in os.environ.items() if not k.startswith(_SCRUBBED_PREFIXES)
        }
        env.update(
            HOME=str(self.home),
            XDG_CONFIG_HOME=str(self.home / ".config"),
            XDG_DATA_HOME=str(self.home / ".local" / "share"),
            XDG_CACHE_HOME=str(self.home / ".cache"),
            XDG_STATE_HOME=str(self.home / ".local" / "state"),
            AWS_CONFIG_FILE=str(self.home / ".aws" / "config"),
            AWS_SHARED_CREDENTIALS_FILE=str(self.home / ".aws" / "credentials"),
            AWS_EC2_METADATA_DISABLED="true",
            PYTHONPATH=str(guard),
            PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring",
            NO_COLOR="1",
        )
        env.update(
            {k: v for k, v in os.environ.items() if k.startswith("FUNCTUALIZE_TEST_")}
        )
        return env

    def declare(self, source: str, *, overlay: str | None = None) -> None:
        """Write ``config.base.toml`` (and ``config.prod.toml``) for the job."""
        self._config("base", source)
        if overlay is not None:
            self._config("prod", overlay)

    def add_ops_group(self, source: str) -> None:
        """Add the ``ops`` group module and declare its group option's source."""
        (self.root / "ops.py").write_text(_OPS_PY)
        with (self.root / "config.base.toml").open("a") as fh:
            fh.write(
                f'\n[[vault_secret]]\ngroup = "ops"\nfield = "{FIELD}"\nsource = "{source}"\n'
            )

    def declare_jobs(self, sources: Mapping[str, str]) -> None:
        """Write one ``config.base.toml`` declaring ``password`` for each job."""
        blocks = [
            f'[[vault_secret]]\njob = "{job}"\nfield = "{FIELD}"\nsource = "{source}"\n'
            for job, source in sources.items()
        ]
        (self.root / "config.base.toml").write_text("\n".join(blocks))

    def _config(self, slot: str, source: str) -> None:
        (self.root / f"config.{slot}.toml").write_text(
            textwrap.dedent(
                f"""\
                [[vault_secret]]
                job = "{JOB}"
                field = "{FIELD}"
                source = "{source}"
                """
            )
        )

    def run(
        self,
        args: Iterable[str],
        *,
        env: Mapping[str, str] | None = None,
        block_network: bool = False,
        timeout: float = 120,
    ) -> Outcome:
        """Run ``args`` in the project directory as a user would."""
        argv = tuple(args)
        child = dict(self.env)
        child.update(env or {})
        # A caller's PYTHONPATH (FakeKeyring's shim, say) must not drop the
        # guard: without it a "no network" assertion passes vacuously.
        if self.guard is not None and str(self.guard) not in child.get(
            "PYTHONPATH", ""
        ):
            child["PYTHONPATH"] = os.pathsep.join(
                p for p in (child.get("PYTHONPATH", ""), str(self.guard)) if p
            )
        log = self.home / "netguard.log"
        if log.exists():
            log.unlink()
        if block_network:
            child[NETGUARD_LOG_VAR] = str(log)
        done = subprocess.run(
            argv,
            cwd=self.root,
            env=child,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        connections = tuple(log.read_text().splitlines()) if log.exists() else ()
        return Outcome(argv, done.returncode, done.stdout, done.stderr, connections)

    # The three doors -------------------------------------------------------

    def func(self, *args: str, **kw: object) -> Outcome:
        return self.run((str(FUNC), *args), **kw)  # type: ignore[arg-type]

    def sync(self, door: str, **kw: object) -> Outcome:
        if door == "app":
            return self.run((sys.executable, ".door/app_door.py", "sync"), **kw)  # type: ignore[arg-type]
        return self.func("builtin", "vault", "sync", **kw)

    def job(self, door: str, **kw: object) -> Outcome:
        if door == "cwd":
            return self.func(JOB, **kw)
        if door == "single-file":
            return self.func("jobs.py", JOB, **kw)
        if door == "app":
            return self.run((sys.executable, ".door/app_door.py", "run", JOB), **kw)  # type: ignore[arg-type]
        raise ValueError(f"unknown door {door!r}")


DOORS = ("cwd", "single-file", "app")


def leaks(surfaces: Mapping[str, str], sentinels: Mapping[str, str]) -> list[str]:
    """Every ``(surface, sentinel-name)`` pair where a sentinel appears.

    Returns names, never values: a failing leak assertion must not itself print
    the secret it caught.
    """
    found = []
    for surface, text in surfaces.items():
        for name, value in sentinels.items():
            if value and value in text:
                found.append(f"{name} in {surface}")
    return found


def vault_surfaces(project: Project, **kw: object) -> dict[str, str]:
    """The text of every read-only `vault` command, plain and `--json`."""
    out: dict[str, str] = {}
    for cmd in ("status", "list", "inspect"):
        for extra in ((), ("--json",)):
            identity = ("--job", JOB, "--field", FIELD) if cmd == "inspect" else ()
            result = project.func("builtin", "vault", cmd, *identity, *extra, **kw)
            assert result.returncode == 0, (
                f"vault {cmd} failed with exit {result.returncode}"
            )
            out[f"vault {cmd} {' '.join(extra)}".strip()] = result.output
    return out
