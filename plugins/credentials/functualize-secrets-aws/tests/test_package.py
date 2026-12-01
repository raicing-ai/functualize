"""The artifact, not the workspace (spec B12; P3, P5, P7, constitution).

A suite that only runs from ``uv sync --all-packages`` cannot see a missing
``py.typed``, an untrue classifier, an undeclared import, or a version floor
that was never tried. These read the built wheel and the source tree.

The isolated install itself (fresh venv, only the core and plugin wheels, every
entry point loaded through core's loader, ``pip check``) is the shared
``.github/scripts/check_plugin_wheel.py`` the credential plugins' CI job runs.
"""

from __future__ import annotations

import ast
import email
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import functualize_secrets_aws as pkg
import pytest

PACKAGE = Path(__file__).resolve().parents[1]
SRC = PACKAGE / "src" / "functualize_secrets_aws"
REPO = PACKAGE.parents[2]

#: What the package publishes. Changing it is a public API change: update the
#: README's API reference and give the new name an example caller.
PUBLIC = [
    "HONOURED_KEYS",
    "AccessDeniedError",
    "AccountMismatchError",
    "AwsReference",
    "BinarySecretError",
    "CredentialsNotFoundError",
    "EndpointUnreachableError",
    "InvalidReferenceError",
    "ParameterStoreProvider",
    "RegionNotSetError",
    "SecretNotFoundError",
    "SecretsManagerProvider",
    "SsoSessionExpiredError",
    "UnknownOverrideError",
    "parse_reference",
]

#: Distributions the plugin may import at run time: its declared dependencies.
DECLARED = {"boto3", "functualize_secrets_aws"}

#: The oldest boto3 the plugin admits (`boto3>=1.34.0`).
BOTO3_FLOOR = "1.34.0"


def test_the_public_surface_is_exactly_this() -> None:
    assert sorted(pkg.__all__) == sorted(PUBLIC)
    for name in PUBLIC:
        assert hasattr(pkg, name), name


def _imports(tree: ast.AST) -> set[str]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_every_runtime_import_is_stdlib_or_declared() -> None:
    imported: set[str] = set()
    for path in SRC.rglob("*.py"):
        imported |= _imports(ast.parse(path.read_text()))
    foreign = {name for name in imported if name not in sys.stdlib_module_names}

    assert foreign <= DECLARED, f"undeclared: {sorted(foreign - DECLARED)}"


def test_nothing_imports_a_private_core_module() -> None:
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("functualize._"), (
                    f"{path.name}: {node.module}"
                )
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("functualize._"), path.name


def test_no_module_holds_mutable_state() -> None:
    """`.spec/CONSTITUTION.md` forbids module-level mutable state; `__all__`
    is the export declaration, not state."""
    offenders = []
    for path in SRC.rglob("*.py"):
        for node in ast.parse(path.read_text()).body:
            if not isinstance(node, ast.Assign | ast.AnnAssign) or node.value is None:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                continue
            value = node.value
            mutable = isinstance(value, ast.Dict | ast.List | ast.Set) or (
                isinstance(value, ast.Call)
                and ast.unparse(value.func)
                in {"dict", "list", "set", "threading.Lock", "threading.RLock"}
            )
            if mutable:
                offenders.append(f"{path.name}:{node.lineno}")

    assert offenders == []


@pytest.fixture(scope="module")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dist")
    subprocess.run(
        (
            "uv",
            "build",
            "--package",
            "functualize-secrets-aws",
            "--wheel",
            "-o",
            str(out),
        ),
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    (built,) = out.glob("functualize_secrets_aws-*.whl")
    return built


def test_the_wheel_carries_its_type_marker_and_licence(wheel: Path) -> None:
    names = zipfile.ZipFile(wheel).namelist()

    assert "functualize_secrets_aws/py.typed" in names
    assert any(n.endswith("licenses/LICENSE") for n in names), names
    assert any(n.endswith("licenses/NOTICE") for n in names), names


def test_the_wheel_metadata_is_true(wheel: Path) -> None:
    with zipfile.ZipFile(wheel) as zf:
        (meta,) = [n for n in zf.namelist() if n.endswith(".dist-info/METADATA")]
        message = email.message_from_bytes(zf.read(meta))
    classifiers = message.get_all("Classifier") or []

    assert message["License-Expression"] == "Apache-2.0"
    assert not [c for c in classifiers if c.startswith("License ::")]
    assert "Typing :: Typed" in classifiers
    for version in ("3.11", "3.12", "3.13"):
        assert f"Programming Language :: Python :: {version}" in classifiers


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv to build a venv")
def test_the_unit_suite_passes_at_the_boto3_floor(wheel: Path, tmp_path: Path) -> None:
    """P4: the declared floor is tried, not assumed. Needs the package index."""
    core = tmp_path / "core"
    subprocess.run(
        ("uv", "build", "--package", "functualize", "--wheel", "-o", str(core)),
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    (core_wheel,) = core.glob("functualize-*.whl")
    venv = tmp_path / "venv"
    subprocess.run(("uv", "venv", "-q", "-p", sys.executable, str(venv)), check=True)
    python = venv / "bin" / "python"
    subprocess.run(
        (
            "uv",
            "pip",
            "install",
            "-q",
            "-p",
            str(python),
            str(core_wheel),
            str(wheel),
            f"boto3=={BOTO3_FLOOR}",
            "pytest",
            "hypothesis",
        ),
        check=True,
        capture_output=True,
    )
    suite = tmp_path / "suite" / "tests"
    shutil.copytree(
        Path(__file__).parent, suite, ignore=shutil.ignore_patterns("__pycache__")
    )
    unit = [
        "tests/test_reference.py",
        "tests/test_reference_properties.py",
        "tests/test_providers.py",
        "tests/test_errors.py",
    ]

    done = subprocess.run(
        (str(python), "-m", "pytest", "-q", "-p", "no:cacheprovider", *unit),
        cwd=suite.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    installed = subprocess.run(
        (str(python), "-c", "import boto3; print(boto3.__version__)"),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    assert installed == BOTO3_FLOOR
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
