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
import uuid
from pathlib import Path

import pytest

from ._emulator import Seeder, credentials_env
from ._journey import BREAK_MODULES_VAR, REVERSE_ENTRY_POINTS_VAR, Project, sha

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


def test_loading_the_entry_points_stays_within_the_budget() -> None:
    # The fastest of three: the budget is about what the import costs, not
    # about a scheduler hiccup on a loaded CI runner.
    best = min(_measure()[0] for _ in range(3))

    assert best < BUDGET_MS, f"{best:.1f} ms against a {BUDGET_MS} ms budget"


def test_loading_the_entry_points_does_not_import_the_aws_sdk() -> None:
    _, boto3, botocore = _measure()

    assert (boto3, botocore) == (False, False)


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


# Loading through core's own loader, beside every other plugin (L1, L3, L5, L8).

_ORDER = (
    "from importlib.metadata import entry_points as e; "
    "print(','.join(x.name for x in e(group='functualize.remote_providers')))"
)


def test_core_lists_both_providers(tmp_path: Path) -> None:
    """L1/L8: core's real entry-point loader registered them, by these names."""
    result = Project.create(tmp_path).func("builtin", "vault", "status")

    providers = next(
        line for line in result.output.splitlines() if "Providers:" in line
    )
    assert {"aws-sm", "aws-ssm"} <= {
        p.strip() for p in providers.split(":", 1)[1].split(",")
    }


@pytest.mark.integration
def test_the_journey_is_the_same_in_either_load_order(
    tmp_path: Path, seeder: Seeder, emulator_url: str
) -> None:
    """L3: with every workspace plugin installed, the order core meets the
    entry points in does not change what syncs or what a job reads."""
    value = f"order-{uuid.uuid4().hex[:10]}"
    source = f"aws-sm://{seeder.secret(f'order-{uuid.uuid4().hex[:8]}', value)}"
    env = {**credentials_env(emulator_url), "FUNCTUALIZE_VAULT_KEY": "66" * 32}
    seen = {}
    for label, extra in (
        ("forward", {}),
        ("reversed", {REVERSE_ENTRY_POINTS_VAR: "1"}),
    ):
        project = Project.create(tmp_path / label)
        project.declare(source)
        order = project.run((sys.executable, "-c", _ORDER), env=extra).stdout.strip()
        synced = project.sync("cwd", env={**env, **extra})
        ran = project.job("cwd", env={**env, **extra}, block_network=True)
        assert synced.returncode == 0, synced.output
        seen[label] = (order, sha(value) in ran.output)

    assert seen["forward"][0] != seen["reversed"][0], "the order did not change"
    assert seen["forward"][1] and seen["reversed"][1]


def test_a_plugin_that_cannot_load_is_named_and_nothing_else_breaks(
    tmp_path: Path,
) -> None:
    """L5: core names the failed entry points; unrelated commands still run;
    a declaration needing the plugin is reported, not silently skipped."""
    project = Project.create(tmp_path)
    project.declare("aws-sm://prod/db")
    broken = {
        BREAK_MODULES_VAR: "functualize_secrets_aws",
        "FUNCTUALIZE_VAULT_KEY": "77" * 32,
    }

    greet = project.func("greet", env=broken)
    sync = project.sync("cwd", env=broken, block_network=True)

    assert greet.returncode == 0
    assert "hello" in greet.output
    assert "Failed to load remote provider entry point 'aws-sm'" in greet.output
    assert sync.returncode != 0
    assert "no plugin registers aws-sm" in sync.output
    assert sync.connections == ()
