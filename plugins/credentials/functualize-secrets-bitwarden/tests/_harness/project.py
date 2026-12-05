"""A throwaway project, the doors into it, and the checks every journey makes.

One journey is: declare a ``[[vault_secret]]`` → ``func builtin vault sync`` →
the job reads the value → a **second** run, with the provider unreachable,
still reads it (ADR-016: a run reads the vault, never the network). This module
builds the project and runs it through either door:

``func``
    A real child process, with ``HOME`` and every ``XDG_*`` root inside the
    test's own directory (``AGENTS.md``: a ``func`` child must never share the
    developer's install registry).
``FunctualizeApp``
    In this process, through the public API (``vault_sync``, ``execute``).

The job never prints the secret. It prints a SHA-256 digest of what it
received, so a test can assert the exact value arrived while the leak scan
asserts the value itself appears nowhere.

What "provider unreachable" means is checked, not assumed: a tripwire ``bw``
first on ``PATH`` records any spawn, and ``netblock/sitecustomize.py`` records
any internet connection. Both must stay silent.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

    import pytest

NETBLOCK_DIR = Path(__file__).resolve().parent / "netblock"

#: Distinctive: a short value could satisfy a leak assertion by coincidence.
VAULT_KEY = "c7" * 32

JOB_SOURCE = '''\
"""The journey's job: receives a secret, reports a digest, never the value."""

import hashlib

from pydantic import BaseModel, Field

from functualize.job.decorators import job
from functualize.types import Secret


class DeployConfig(BaseModel):
    token: Secret[str] = Field(description="The credential under test")


@job
def deploy(config: DeployConfig) -> None:
    value = config.token.get_secret_value().encode()
    print("digest:" + hashlib.sha256(value).hexdigest())
'''

_TRIPWIRE = """import os, sys
with open(os.environ["FUNCTUALIZE_TRIPWIRE_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(97)
"""


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass
class Run:
    """What one run produced, from either door."""

    returncode: int
    stdout: str
    stderr: str

    def received(self) -> str | None:
        for line in self.stdout.splitlines():
            if line.startswith("digest:"):
                return line.removeprefix("digest:").strip()
        return None


@dataclass
class JourneyProject:
    """A project under ``root/project``; everything a run writes stays under ``root``."""

    root: Path
    env: dict[str, str] = field(default_factory=dict)

    @property
    def project(self) -> Path:
        return self.root / "project"

    @property
    def fakes(self) -> Path:
        """Where backends keep their state. Outside the leak scan, on purpose:
        a fake's item store holds the value by design."""
        return self.root / "fakes"

    @classmethod
    def create(
        cls,
        root: Path,
        *,
        source: str,
        job: str = "deploy",
        field_name: str = "token",
        extra_toml: str = "",
    ) -> JourneyProject:
        self = cls(root)
        (self.project / ".functualize").mkdir(parents=True)
        (self.project / "jobs").mkdir()
        self.fakes.mkdir()
        (self.project / "jobs" / "deploy.py").write_text(JOB_SOURCE)
        (self.project / "pyproject.toml").write_text(
            '[tool.functualize]\njobs_directories = ["jobs"]\n'
        )
        (self.project / "config.base.toml").write_text(
            f'[[vault_secret]]\njob = "{job}"\nfield = "{field_name}"\n'
            f'source = "{source}"\n{extra_toml}'
        )
        self.env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(
                ("FUNCTUALIZE_", "XDG_", "BWS_", "BW_", "PYTHON_KEYRING")
            )
        }
        self.env.update(
            HOME=str(root / "home"),
            XDG_DATA_HOME=str(root / "data"),
            XDG_CACHE_HOME=str(root / "cache"),
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_STATE_HOME=str(root / "state"),
            # No real keyring, ever, unless a FakeKeyring is merged in.
            PYTHON_KEYRING_BACKEND="keyring.backends.fail.Keyring",
            COLUMNS="200",
        )
        return self

    # -- configuration -------------------------------------------------------

    def use(self, extra: dict[str, str]) -> JourneyProject:
        """Merge a backend's, a key source's or a fake's environment.

        ``PATH`` and ``PYTHONPATH`` are prepended rather than replaced, so two
        fakes can both put themselves first.
        """
        for name, value in extra.items():
            if name in ("PATH", "PYTHONPATH") and self.env.get(name):
                head = value.split(os.pathsep)
                tail = [p for p in self.env[name].split(os.pathsep) if p not in head]
                self.env[name] = os.pathsep.join([*head, *tail])
            else:
                self.env[name] = value
        return self

    def with_env_key(self) -> JourneyProject:
        return self.use({"FUNCTUALIZE_VAULT_KEY": VAULT_KEY})

    def forget_cache(self) -> None:
        """A cold discovery boot: the next run rebuilds the job cache."""
        (self.project / ".functualize" / "cache.json").unlink(missing_ok=True)

    def cache_is_warm(self) -> bool:
        return (self.project / ".functualize" / "cache.json").is_file()

    # -- the blocked second run ---------------------------------------------

    @property
    def _tripwire_log(self) -> Path:
        return self.fakes / "tripwire.log"

    @property
    def _netblock_log(self) -> Path:
        return self.fakes / "netblock.log"

    def _blocked_env(self) -> dict[str, str]:
        tripwire = self.fakes / "tripwire-bin"
        tripwire.mkdir(exist_ok=True)
        executable = tripwire / "bw"
        executable.write_text(f"#!{sys.executable}\n{_TRIPWIRE}")
        executable.chmod(0o755)
        self._tripwire_log.touch()
        self._netblock_log.touch()
        return {
            "PATH": os.pathsep.join((str(tripwire), self.env.get("PATH", ""))),
            "PYTHONPATH": os.pathsep.join(
                p for p in (str(NETBLOCK_DIR), self.env.get("PYTHONPATH", "")) if p
            ),
            "FUNCTUALIZE_TRIPWIRE_LOG": str(self._tripwire_log),
            "FUNCTUALIZE_NETBLOCK_LOG": str(self._netblock_log),
        }

    def provider_touches(self) -> list[str]:
        """Every ``bw`` spawn and internet attempt the blocked runs made."""
        found: list[str] = []
        for log, kind in ((self._tripwire_log, "bw"), (self._netblock_log, "net")):
            if log.exists():
                found += [
                    f"{kind}: {line}" for line in log.read_text().splitlines() if line
                ]
        return found

    # -- the doors -------------------------------------------------------------

    def func(
        self,
        *args: str,
        blocked: bool = False,
        script: Path | None = None,
        python_path: tuple[Path, ...] = (),
        extra_env: dict[str, str] | None = None,
    ) -> Run:
        """Run ``func`` in a child. ``script`` selects single-file mode.

        ``python_path`` prepends directories to the child's ``PYTHONPATH`` —
        how a test changes what the installation *looks like* to a real boot
        (``_harness/registry_shim``). It cannot be combined with ``blocked``:
        both deliver a module named ``sitecustomize``, and ``site`` imports
        only the first one it finds, so one of the two would silently not run.
        ``extra_env`` overrides for this run alone.
        """
        assert not (blocked and python_path), "one sitecustomize per child"
        env = {**self.env, **(self._blocked_env() if blocked else {})}
        env.update(extra_env or {})
        for directory in reversed(python_path):
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(directory), env.get("PYTHONPATH", "")) if part
            )
        argv = [str(Path(sys.executable).parent / "func")]
        if script is not None:
            argv.append(str(script))
        result = subprocess.run(  # noqa: S603
            [*argv, *args],
            cwd=self.project,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        return Run(result.returncode, result.stdout, result.stderr)

    @contextlib.contextmanager
    def in_process(
        self, monkeypatch: pytest.MonkeyPatch, *, blocked: bool = False
    ) -> Iterator[None]:
        """Make this process look like a child of this project: cwd and env.

        With ``blocked``, the tripwire ``bw`` leads ``PATH`` and internet
        sockets are refused here too, until the block exits.
        """
        env = {**self.env, **(self._blocked_env() if blocked else {})}
        for name in list(os.environ):
            if name.startswith(("FUNCTUALIZE_", "XDG_", "BWS_", "BW_")):
                monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.project)
        originals = None
        if blocked:
            netblock = _load_netblock()
            originals = netblock.install(str(self._netblock_log))
        try:
            yield
        finally:
            if originals is not None:
                netblock.uninstall(originals)

    def app(self) -> Any:
        from functualize.app import FunctualizeApp, JobSources

        # The default `lazy=True`, as a user gets it: that is the boot that
        # reads and writes the discovery cache, so cold and warm differ.
        return FunctualizeApp(
            "journey",
            job_sources=JobSources(directories=[str(self.project / "jobs")]),
        )

    def app_sync(self) -> Any:
        from functualize.app.utils import vault_sync

        return vault_sync(self.app(), cwd=self.project)

    def app_run(self, job: str = "deploy") -> Run:
        from functualize.app.core import request_for

        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.app().execute(request_for(job))
        except Exception as exc:  # noqa: BLE001 - the refusal is the observation
            return Run(
                1, out.getvalue(), err.getvalue() + f"{type(exc).__name__}: {exc}"
            )
        return Run(0, out.getvalue(), err.getvalue())

    # -- leaks -----------------------------------------------------------------

    def leaks(self, sentinels: dict[str, str], *runs: Run) -> list[str]:
        """Every place a sentinel appears: run output, or any file a run could
        have written — home, the XDG roots, the project, the vault itself (whose
        payload is encrypted, so a plaintext hit there is a leak too). Fakes'
        own state, which holds values by design, lives elsewhere."""
        found: list[str] = []
        for index, run in enumerate(runs):
            for stream in ("stdout", "stderr"):
                text = getattr(run, stream)
                found += [
                    f"run {index} {stream}: {label}"
                    for label, value in sentinels.items()
                    if value and value in text
                ]
        written = [self.project] + [
            self.root / name for name in ("home", "data", "cache", "config", "state")
        ]
        for path in sorted(
            p for base in written if base.exists() for p in base.rglob("*")
        ):
            if not path.is_file():
                continue
            blob = path.read_bytes()
            found += [
                f"{path.relative_to(self.root)}: {label}"
                for label, value in sentinels.items()
                if value and value.encode() in blob
            ]
        return found


def _load_netblock() -> Any:
    """The blocker module under its own name — this process may already have a
    `sitecustomize` of its own, and importing by that name would return it."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "journey_netblock", NETBLOCK_DIR / "sitecustomize.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
