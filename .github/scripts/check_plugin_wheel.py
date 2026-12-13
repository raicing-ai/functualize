#!/usr/bin/env python3
"""Check one plugin distribution the way a user receives it: as built wheels.

    python .github/scripts/check_plugin_wheel.py <dist-name> [--python 3.12]

A suite that only runs from `uv sync --all-packages` cannot see a missing file,
an undeclared dependency or a missing `py.typed`. This builds the plugin and
core, then checks what was built (plugin test standard P1, P2, P3):

1. build     `uv build` for core and the plugin into a scratch `dist/`
2. twine     `twine check --strict` on the plugin's wheel and sdist
3. license   SPDX `License-Expression` present, no `License ::` classifier
             (PEP 639 makes them exclusive and PyPI rejects both; twine does
             not catch it)
4. typed     `Typing :: Typed` classifier if and only if `py.typed` is in the wheel
5. install   a fresh venv holding only the two wheels (no workspace on the path)
6. load      every entry point the plugin declares loads; `functualize.remote_providers`
             ones also register through core's own provider registry
7. pip-check `uv pip check` in that venv

Exit 0 when all pass; otherwise 1, naming the step that failed. Generic over
the distribution name: every plugin row of the CI job runs it unchanged.
"""

from __future__ import annotations

import argparse
import email
import json
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_LOAD_CHECK = r"""
import json, sys
from importlib.metadata import distribution

dist = distribution(sys.argv[1])
loaded, remote = [], []
for ep in dist.entry_points:
    ep.load()
    loaded.append(f"{ep.group}:{ep.name}")
    if ep.group == "functualize.remote_providers":
        remote.append(ep.name)
if remote:
    from functualize._config.registry import ProviderRegistry

    registry = ProviderRegistry()
    registry.discover_entry_points()
    registered = set(registry.list_remote_providers())
    missing = sorted(set(remote) - registered)
    if missing:
        raise SystemExit(f"declared but not registered by core: {missing}")
print(json.dumps(loaded))
"""


class StepError(Exception):
    def __init__(self, step: str, detail: str) -> None:
        super().__init__(f"[{step}] {detail}")
        self.step = step


def _run(step: str, argv: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=cwd)
    if result.returncode != 0:
        raise StepError(
            step, f"{' '.join(argv)}\n{result.stdout}\n{result.stderr}".strip()
        )
    return str(result.stdout)


def _plugin_dir(dist_name: str) -> Path:
    for pyproject in sorted(ROOT.glob("plugins/*/*/pyproject.toml")):
        if tomllib.loads(pyproject.read_text())["project"]["name"] == dist_name:
            return pyproject.parent
    raise StepError("build", f"no plugins/*/*/pyproject.toml names {dist_name!r}")


def _only(paths: list[Path], what: str) -> Path:
    if len(paths) != 1:
        raise StepError(
            "build", f"expected one {what}, found {[p.name for p in paths]}"
        )
    return paths[0]


def check(dist_name: str, python: str, scratch: Path) -> list[str]:
    plugin = _plugin_dir(dist_name)
    module = dist_name.replace("-", "_")
    dist = scratch / "dist"
    for package in ("functualize", dist_name):
        _run("build", ["uv", "build", "--package", package, "-o", str(dist)], cwd=ROOT)
    wheel = _only(sorted(dist.glob(f"{module}-*.whl")), f"{dist_name} wheel")
    sdist = _only(sorted(dist.glob(f"{module}-*.tar.gz")), f"{dist_name} sdist")
    core = _only(sorted(dist.glob("functualize-*.whl")), "core wheel")
    print(f"build      ok  {wheel.name}, {sdist.name}, {core.name}")

    _run(
        "twine",
        [
            "uvx",
            "--from",
            "twine",
            "twine",
            "check",
            "--strict",
            str(wheel),
            str(sdist),
        ],
    )
    print("twine      ok")

    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        meta_name = next(n for n in names if n.endswith(".dist-info/METADATA"))
        metadata = email.message_from_bytes(archive.read(meta_name))
    classifiers = metadata.get_all("Classifier") or []
    if metadata.get("License-Expression") != "Apache-2.0":
        raise StepError(
            "license", f"License-Expression is {metadata.get('License-Expression')!r}"
        )
    legacy = [c for c in classifiers if c.startswith("License ::")]
    if legacy:
        raise StepError("license", f"legacy license classifier(s): {legacy}")
    print("license    ok  Apache-2.0, no License :: classifier")

    typed = "Typing :: Typed" in classifiers
    marker = any(n.endswith(f"{module}/py.typed") for n in names)
    if typed != marker:
        raise StepError(
            "typed", f"Typing :: Typed declared={typed}, py.typed in wheel={marker}"
        )
    print(f"typed      ok  classifier={typed}, py.typed={marker}")

    venv = scratch / "venv"
    _run("install", ["uv", "venv", "-q", "--python", python, str(venv)])
    venv_python = venv / (
        "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    )
    _run(
        "install",
        [
            "uv",
            "pip",
            "install",
            "-q",
            "--python",
            str(venv_python),
            str(core),
            str(wheel),
        ],
    )
    print(f"install    ok  fresh venv, Python {python}, two wheels only")

    out = _run(
        "load", [str(venv_python), "-I", "-c", _LOAD_CHECK, dist_name], cwd=scratch
    )
    loaded: list[str] = [str(name) for name in json.loads(out.strip().splitlines()[-1])]
    declared = tomllib.loads((plugin / "pyproject.toml").read_text())["project"].get(
        "entry-points", {}
    )
    expected = sorted(
        f"{group}:{name}" for group, eps in declared.items() for name in eps
    )
    if sorted(loaded) != expected:
        raise StepError("load", f"loaded {sorted(loaded)}, declared {expected}")
    print(f"load       ok  {', '.join(loaded) or '(no entry points)'}")

    _run("pip-check", ["uv", "pip", "check", "--python", str(venv_python)])
    print("pip-check  ok")
    return loaded


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check a plugin distribution as built wheels."
    )
    parser.add_argument("dist_name")
    parser.add_argument(
        "--python", default=f"{sys.version_info.major}.{sys.version_info.minor}"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="plugin-wheel-") as scratch:
        try:
            check(args.dist_name, args.python, Path(scratch))
        except StepError as failure:
            print(f"FAILED {failure}", file=sys.stderr)
            return 1
    print(f"{args.dist_name}: all wheel checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
