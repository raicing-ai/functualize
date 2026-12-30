"""What this distribution claims about itself, checked against what it is.

The built-wheel checks — build, ``twine check --strict``, SPDX licence, ``py.typed``
in the wheel, a fresh-venv install with only core and this plugin, every entry
point loading, ``pip check`` — live in ``.github/scripts/check_plugin_wheel.py``,
which the CI row runs. This module covers the claims a build cannot see
(plugin test standard P3–P7, P9):

- the Python classifiers are the versions CI runs;
- the core requirement is exactly this plugin's own minor;
- the source imports no private core module and nothing it does not declare;
- no hand-typed runtime version;
- ``__all__`` is the pinned public surface;
- the package is resolvable everywhere it claims, refused on musl, and kept out
  of ``functualize[all]`` and the standalone binary.

The platform-resolution checks need PyPI and run only with
``FUNCTUALIZE_NETWORK_TESTS=1`` (set on the CI row).
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tomllib
from importlib.metadata import packages_distributions
from pathlib import Path

import functualize_secrets_bitwarden
import pytest

_PLUGIN = Path(__file__).resolve().parents[1]
_ROOT = Path(__file__).resolve().parents[4]
_SRC = _PLUGIN / "src" / "functualize_secrets_bitwarden"
_PROJECT = tomllib.loads((_PLUGIN / "pyproject.toml").read_text())["project"]

#: The legs the CI row runs (DEC-1). The classifiers must say exactly these.
_TESTED_PYTHONS = {"3.11", "3.12", "3.13"}

_PUBLIC_API = {
    "ACCESS_TOKEN_VAR",
    "CUSTOM_FIELD_PREFIX",
    "HONOURED_KEYS",
    "ORGANIZATION_VAR",
    "PM_FIELDS",
    "AmbiguousFieldError",
    "AmbiguousItemError",
    "AmbiguousKeyError",
    "BitwardenAuthError",
    "BitwardenRequestError",
    "BwBinaryMissingError",
    "BwCommandError",
    "BwNotLoggedInError",
    "BwSessionLockedError",
    "BwsReference",
    "FieldNotFoundError",
    "InvalidReferenceError",
    "ItemNotFoundError",
    "MissingOrganizationError",
    "PasswordManagerProvider",
    "PmReference",
    "SecretNotFoundError",
    "SecretsManagerProvider",
    "parse_pm_reference",
    "parse_reference",
}


def _requirement(name: str) -> str:
    for spec in _PROJECT["dependencies"]:
        if re.split(r"[<>=!~\[ ;]", spec, maxsplit=1)[0] == name:
            return str(spec)
    raise AssertionError(f"{name} is not a declared dependency")


def test_the_python_classifiers_are_the_versions_ci_runs() -> None:
    declared = {
        c.rsplit(" :: ", 1)[1]
        for c in _PROJECT["classifiers"]
        if c.startswith("Programming Language :: Python :: 3.")
    }
    assert declared == _TESTED_PYTHONS


def test_typed_is_claimed_and_the_marker_is_shipped() -> None:
    assert "Typing :: Typed" in _PROJECT["classifiers"]
    assert (_SRC / "py.typed").is_file()


def test_the_core_requirement_is_exactly_this_plugins_own_minor() -> None:
    """Both distributions are released together at one version (DEC-2).

    A release that bumps the version must move this range with it; this test
    is what makes forgetting that impossible.

    The floor is the minor's first release candidate, ``X.Y.0rc1``, not
    ``X.Y.0``: a pre-release sorts below its final, so ``>=X.Y.0`` would refuse
    the candidate core and the candidate's plugins could not be installed
    beside it. The release procedure sets ``rc1`` at every minor bump and leaves
    it through the patches of that minor, and ``release_version.py check``
    refuses a tag the floor does not admit.
    """
    major, minor, _ = _PROJECT["version"].split(".", 2)
    assert _requirement("functualize") == (
        f"functualize>={major}.{minor}.0rc1,<{major}.{int(minor) + 1}.0"
    )


def _imports() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(_SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, ast.Import):
                found += [(path.name, node.lineno, alias.name) for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.append((path.name, node.lineno, node.module))
    return found


def test_no_private_core_module_is_imported() -> None:
    private = [
        f"{f}:{line} {mod}"
        for f, line, mod in _imports()
        if mod == "functualize._" or mod.startswith("functualize._")
    ]
    assert private == []


def _normalised(name: str) -> str:
    """PEP 503: `bitwarden_sdk` and `bitwarden-sdk` are one distribution."""
    return re.sub(r"[-_.]+", "-", name).lower()


def test_every_imported_distribution_is_declared() -> None:
    declared = {
        _normalised(re.split(r"[<>=!~\[ ;]", spec, maxsplit=1)[0])
        for spec in _PROJECT["dependencies"]
    }
    owners = packages_distributions()
    undeclared = []
    for f, line, mod in _imports():
        top = mod.split(".", 1)[0]
        if top in sys.stdlib_module_names or top in {
            "functualize_secrets_bitwarden",
            "__future__",
        }:
            continue
        # A Rust wheel may not record its top-level module; fall back to the
        # module name, which PEP 503 normalisation then matches.
        dists = {_normalised(d) for d in owners.get(top, [top])}
        if not dists & declared:
            undeclared.append(f"{f}:{line} {mod} (from {sorted(dists)})")
    assert undeclared == []


def test_no_runtime_version_is_typed_by_hand() -> None:
    """A version string in source drifts from the package metadata (P6)."""
    typed = []
    for path in sorted(_SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {
                        "__version__",
                        "version",
                        "VERSION",
                    }:
                        typed.append(f"{path.name}:{node.lineno}")
    assert typed == []


def test_the_public_surface_is_pinned() -> None:
    assert set(functualize_secrets_bitwarden.__all__) == _PUBLIC_API
    assert len(functualize_secrets_bitwarden.__all__) == len(_PUBLIC_API)
    for name in _PUBLIC_API:
        assert hasattr(functualize_secrets_bitwarden, name), name


def test_it_stays_out_of_the_all_extra_and_the_standalone_binary() -> None:
    """`bitwarden-sdk` has no musl wheel, and two of the binary targets are musl
    (DEC-4). Opt-in by design: `pip install functualize-secrets-bitwarden`."""
    root = tomllib.loads((_ROOT / "pyproject.toml").read_text())
    everything = root["project"]["optional-dependencies"]["all"]
    assert not any("secrets-bitwarden" in spec for spec in everything)
    for recipe in (
        _ROOT / ".github/workflows/release.yml",
        _ROOT / ".github/scripts/bake.sh",
    ):
        assert "secrets-bitwarden" not in recipe.read_text(), recipe


_PLATFORMS_THAT_RESOLVE = [
    "x86_64-unknown-linux-gnu",
    "aarch64-unknown-linux-gnu",
    "x86_64-apple-darwin",
    "aarch64-apple-darwin",
    "x86_64-pc-windows-msvc",
]

_network = pytest.mark.skipif(
    os.environ.get("FUNCTUALIZE_NETWORK_TESTS") != "1",
    reason="resolves against PyPI; set FUNCTUALIZE_NETWORK_TESTS=1",
)


def _compile(platform: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "uv",
            "pip",
            "compile",
            "--python-platform",
            platform,
            "--no-header",
            "-q",
            "-",
        ],
        input=_requirement("bitwarden-sdk") + "\n",
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@_network
@pytest.mark.parametrize("platform", _PLATFORMS_THAT_RESOLVE)
def test_it_resolves_on_every_platform_it_claims(platform: str) -> None:
    result = _compile(platform)
    assert result.returncode == 0, result.stderr


@_network
def test_it_is_refused_on_musl_and_the_readme_says_so() -> None:
    result = _compile("x86_64-unknown-linux-musl")
    assert result.returncode != 0
    assert "bitwarden-sdk" in result.stderr
    assert "musl" in (_PLUGIN / "README.md").read_text()


def _sdk_floor() -> str:
    requirement = _requirement("bitwarden-sdk")
    floor = re.search(r">=\s*([\w.]+)", requirement)
    assert floor is not None, requirement
    return floor.group(1)


@_network
@pytest.mark.skipif(
    sys.version_info[:2] != (3, 11), reason="the lowest-direct run is the 3.11 row's"
)
def test_the_suite_passes_with_the_sdk_at_its_declared_floor() -> None:
    """AC-4: ``bitwarden-sdk`` resolved at the floor ``pyproject.toml`` declares.

    The fake-SDK tests show the provider's logic. ``test_real_sdk.py`` shows
    that the real SDK at the floor still has the calls the provider makes, and
    that its failures are named. This module and the Vaultwarden modules are
    left out: one would recurse, and the others do not touch the SDK.
    """
    floor = _sdk_floor()
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"FUNCTUALIZE_REQUIRE_EMULATOR", "FUNCTUALIZE_NETWORK_TESTS"}
        and not k.startswith("FUNCTUALIZE_BWPM_VAULTWARDEN")
    }
    env["FUNCTUALIZE_EXPECT_SDK"] = floor
    result = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "uv",
            "run",
            "--with",
            f"bitwarden-sdk=={floor}",
            "pytest",
            str(_PLUGIN / "tests"),
            "-q",
            "-p",
            "no:cacheprovider",
            "--ignore",
            str(_PLUGIN / "tests" / "test_packaging.py"),
        ],
        cwd=_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=480,
        check=False,
    )
    tail = (result.stdout + result.stderr)[-2000:]
    assert result.returncode == 0, tail
    assert re.search(r"\d+ passed", result.stdout), tail
