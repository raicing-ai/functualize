"""Every example test fails when the plugin is not registered (S3).

An example whose test passes without the plugin is a test of the job, not of
the plugin. This runs the examples' suite with the `aws-sm` and `aws-ssm` entry
points removed (the harness's test-only `sitecustomize` drops them in every
child process) and requires every example test to fail.
"""

from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from ._journey import DROP_ENTRY_POINTS_VAR

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_every_example_test_fails_without_the_plugin(
    tmp_path: Path, emulator_url: str
) -> None:
    report = tmp_path / "report.xml"
    env = {
        **os.environ,
        DROP_ENTRY_POINTS_VAR: "aws-sm,aws-ssm",
        "AWS_ENDPOINT_URL": emulator_url,
        "FUNCTUALIZE_REQUIRE_EMULATOR": "1",
    }

    subprocess.run(
        (
            sys.executable,
            "-m",
            "pytest",
            str(EXAMPLES),
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junitxml={report}",
        ),
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    cases = ET.parse(report).getroot().iter("testcase")
    outcomes = {
        f"{case.get('classname')}::{case.get('name')}": (
            "failed"
            if case.find("failure") is not None or case.find("error") is not None
            else "skipped"
            if case.find("skipped") is not None
            else "passed"
        )
        for case in cases
    }

    assert len(outcomes) >= 4, outcomes
    assert {name for name, outcome in outcomes.items() if outcome != "failed"} == set()
    # Failing is only evidence if the provider's absence is the reason. A
    # crash inside the test-only entry-point wrapper would also fail every
    # test, so a failure that passes through the wrapper does not count.
    crashed = {
        f"{case.get('classname')}::{case.get('name')}"
        for case in ET.parse(report).getroot().iter("testcase")
        for found in (case.find("failure"), case.find("error"))
        if found is not None
        and "sitecustomize" in f"{found.get('message', '')}{found.text or ''}"
    }
    assert crashed == set(), crashed
