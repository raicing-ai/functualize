"""The reference checker, run as its README says, against its sample config."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from conftest import journey

HERE = Path(__file__).parent


@pytest.fixture
def project(tmp_path: Path) -> object:
    return journey.Project.from_directory(tmp_path, HERE)


def test_it_reports_the_good_reference_and_both_mistakes(project: object) -> None:
    result = project.run((sys.executable, "check_references.py", "config.base.toml"))

    assert result.returncode == 1, result.output
    lines = result.output.splitlines()
    assert any(
        "prod/db-password" in line and "ok (profile=deploy, region=eu-west-1)" in line
        for line in lines
    )
    assert any(
        "porfile" in line and "Did you mean 'profile'?" in line for line in lines
    )
    assert any(
        "warehouse" in line and "'account' must be 12 digits" in line for line in lines
    )


def test_a_clean_config_passes(project: object) -> None:
    clean = project.root / "clean.toml"
    clean.write_text(
        '[[vault_secret]]\njob = "deploy"\nfield = "token"\n'
        'source = "aws-ssm:///prod/token?region=us-east-1 | aws-sm://prod/token"\n'
    )

    result = project.run((sys.executable, "check_references.py", "clean.toml"))

    assert result.returncode == 0, result.output
    assert result.output.count(" -> ok (") == 2
