"""Installed but unconfigured, the plugin costs nothing (spec B10; L2, N1).

Core loads every ``functualize.remote_providers`` entry point on every boot
(``_app/boot.py`` step 5), whether or not a project uses it. So whatever the
plugin imports at module load, every ``func`` command pays, including
``func --help`` in a project that never declared a secret.
``contributor/reference/performance.md`` § *Plugin Import Budget* sets the bar:
import plus instantiation under 50 ms, no heavy SDK at module level.

Measured before the fix (floci-independent, this repository's venv):
183-249 ms per import+instantiate; ``func greet`` and ``func --help`` both
import boto3 (about 150-175 ms cumulative).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from ._journey import Project

#: performance.md: "Plugin import + instantiation must complete in <50ms."
BUDGET_MS = 50.0

_MEASURE = """\
import sys, time
from importlib.metadata import entry_points
eps = [ep for ep in entry_points(group="functualize.remote_providers")
       if ep.name in ("aws-sm", "aws-ssm")]
assert len(eps) == 2, eps
start = time.perf_counter()
for ep in eps:
    ep.load()()
elapsed = (time.perf_counter() - start) * 1000
print(f"{elapsed:.3f} {'boto3' in sys.modules} {'botocore' in sys.modules}")
"""

_R2 = (
    "R2: the plugin imports boto3 at module load, so every boot pays for it "
    "(fixed by task 5.1; remove this marker then)"
)


def _measure() -> tuple[float, bool, bool]:
    """One fresh interpreter: (ms, boto3 imported, botocore imported).

    The entry-point *scan* is excluded: it is core's cost and is paid with or
    without this plugin. Only ``load()`` + instantiation is timed.
    """
    done = subprocess.run(
        (sys.executable, "-I", "-c", _MEASURE),
        capture_output=True,
        text=True,
        check=True,
    )
    ms, boto3, botocore = done.stdout.split()
    return float(ms), boto3 == "True", botocore == "True"


def _imported_modules(stderr: str) -> set[str]:
    """Module names from ``PYTHONPROFILEIMPORTTIME`` output."""
    names = set()
    for line in stderr.splitlines():
        if line.startswith("import time:") and "|" in line:
            names.add(line.rsplit("|", 1)[1].strip())
    return names


@pytest.mark.xfail(strict=True, reason=_R2)
def test_loading_the_entry_points_stays_within_the_budget() -> None:
    # The fastest of three: the budget is about what the import costs, not
    # about a scheduler hiccup on a loaded CI runner.
    best = min(_measure()[0] for _ in range(3))

    assert best < BUDGET_MS, f"{best:.1f} ms against a {BUDGET_MS} ms budget"


@pytest.mark.xfail(strict=True, reason=_R2)
def test_loading_the_entry_points_does_not_import_the_aws_sdk() -> None:
    _, boto3, botocore = _measure()

    assert (boto3, botocore) == (False, False)


@pytest.mark.xfail(strict=True, reason=_R2)
@pytest.mark.parametrize("args", [("greet",), ("--help",)], ids=["job", "help"])
def test_a_func_command_with_no_declaration_never_imports_boto3(
    tmp_path: Path, args: tuple[str, ...]
) -> None:
    project = Project.create(tmp_path)

    result = project.func(*args, env={"PYTHONPROFILEIMPORTTIME": "1"})

    assert result.returncode == 0, result.output
    assert {"boto3", "botocore"}.isdisjoint(_imported_modules(result.stderr))


def test_a_func_command_with_no_declaration_behaves_as_without_the_plugin(
    tmp_path: Path,
) -> None:
    """Inert in behaviour today (L2); only its cost is wrong."""
    project = Project.create(tmp_path)

    result = project.func("greet")

    assert result.returncode == 0, result.output
    assert "hello" in result.output
    assert "aws" not in result.output.lower()
