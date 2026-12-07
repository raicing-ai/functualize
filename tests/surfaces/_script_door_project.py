"""Independent Wave-0 grouping oracle for the real project and file doors."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from tests.surfaces import _job_identity_project as parent_probe


@dataclass(frozen=True)
class GroupingCase:
    id: str
    kind: str
    module_group: str | None
    explicit_group: str | None
    identity: str

    @property
    def tokens(self) -> tuple[str, ...]:
        return tuple(self.identity.split("."))


MODULE_GROUPS = (None, "infra", "infra.aws")
FUNCTION_GROUPS = (None, "ops", "ops.db")
CLASS_GROUPS = (None, "db", "ops.db")


def grouping_cases() -> tuple[GroupingCase, ...]:
    """The two nine-cell tables in approved shape §11b, without resolver input."""
    cases = []
    for kind, groups, leaf in (
        ("function", FUNCTION_GROUPS, "run"),
        ("class", CLASS_GROUPS, "postgres.start-up"),
    ):
        for module_index, module_group in enumerate(MODULE_GROUPS):
            for group_index, explicit_group in enumerate(groups):
                group = explicit_group
                if group is None:
                    group = module_group
                    if kind == "class":
                        group = ".".join(filter(None, (group, "postgres")))
                        leaf_name = "start-up"
                    else:
                        leaf_name = leaf
                else:
                    leaf_name = "start-up" if kind == "class" else leaf
                identity = ".".join(filter(None, (group, leaf_name)))
                cases.append(
                    GroupingCase(
                        f"{'F' if kind == 'function' else 'C'}{module_index * 3 + group_index + 1:02d}",
                        kind,
                        module_group,
                        explicit_group,
                        identity,
                    )
                )
    return tuple(cases)


CASES = grouping_cases()


def write_project(root: Path, case: GroupingCase) -> Path:
    project = root / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "wave-zero"\nversion = "0"\n'
        '[tool.functualize]\njobs_directories = ["jobs"]\n',
        encoding="utf-8",
    )
    prefix = (
        "from functualize.job import RunContext, job\n"
        "with open(__file__ + '.imports', 'a', encoding='utf-8') as marker:\n"
        "    marker.write('imported\\n')\n"
    )
    if case.module_group is not None:
        prefix += f"JOB_GROUP = {case.module_group!r}\n"
    decorator = (
        "@job\n"
        if case.explicit_group is None and case.kind == "class"
        else f"@job(group={case.explicit_group!r})\n"
        if case.explicit_group is not None
        else ""
    )
    if case.kind == "function":
        body = (
            f"{decorator}def run(rc: RunContext) -> str:\n"
            f"    print('W0_MARKER', {case.id!r}, rc.name)\n"
            "    return rc.name\n"
        )
    else:
        prefix += "from pydantic import BaseModel\n"
        body = (
            f"{decorator}class Postgres(BaseModel):\n"
            "    host: str = 'default'\n"
            "    def start_up(self, rc: RunContext) -> str:\n"
            f"        print('W0_MARKER', {case.id!r}, rc.name, self.host)\n"
            "        return rc.name\n"
        )
    (jobs / "subject.py").write_text(prefix + "\n" + body, encoding="utf-8")
    if case.kind == "class":
        group = case.identity.rsplit(".", 1)[0]
        (project / "config.base.toml").write_text(
            f"[{group}]\nhost = 'configured-{case.id}'\n", encoding="utf-8"
        )
    return project


def cache_snapshot(root: Path, project: Path) -> dict | None:
    """Record a persisted descriptor's bytes and mtime, not merely a second run."""
    paths = [project / ".functualize" / "cache.json"]
    paths += list((root / ".home" / ".cache" / "functualize").rglob("cache.json"))
    paths = [path for path in paths if path.exists()]
    assert len(paths) <= 1, paths
    if not paths:
        return None
    path = paths[0]
    raw = path.read_bytes()
    data = json.loads(raw)
    source = str((project / "jobs" / "subject.py").resolve())
    entries = [
        entry for entry in data["entries"].values() if entry["source_file"] == source
    ]
    assert entries, (path, data["entries"])
    return {
        "path": str(path),
        "mtime_ns": path.stat().st_mtime_ns,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "names": sorted(entry["name"] for entry in entries),
    }


def observe(project: Path, root: Path, tokens: tuple[str, ...], *, file: bool) -> dict:
    before = set(parent_probe.run_ids(project, root))
    args = (("jobs/subject.py",) if file else ()) + tokens
    result = parent_probe.func(project, *args, root=root)
    new = [
        run_id for run_id in parent_probe.run_ids(project, root) if run_id not in before
    ]
    return {
        "code": result.returncode,
        "job": parent_probe.read_run_job(project, root, run_id=new[0]) if new else None,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "cache": cache_snapshot(root, project),
        "imports": (project / "jobs" / "subject.py.imports")
        .read_text()
        .count("imported")
        if (project / "jobs" / "subject.py.imports").exists()
        else 0,
    }


def independent_doors(
    root: Path, case: GroupingCase
) -> tuple[tuple[Path, Path], tuple[Path, Path]]:
    """Give each door its own cold state and a second process to classify."""
    project_root = root / "project-door"
    file_root = root / "file-door"
    project = write_project(project_root, case)
    shutil.copytree(project, file_root / "project")
    return (project_root, project), (file_root, file_root / "project")
