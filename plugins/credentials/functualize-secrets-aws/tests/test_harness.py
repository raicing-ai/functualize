"""The journey harness is trustworthy before any journey relies on it.

A network guard that silently lets traffic through would make every
"the second run made no network call" assertion vacuous, and a leak scan that
cannot find a planted value would pass on every leak. Both are proven here
against something real: a listening socket and a planted sentinel.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

from ._journey import DOORS, Project, leaks


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project.create(tmp_path)


@pytest.fixture
def tcp_listener() -> object:
    server = socket.create_server(("127.0.0.1", 0))
    yield server.getsockname()[1]
    server.close()


def _connect_script(port: int) -> str:
    return (
        "import socket\n"
        f"socket.create_connection(('127.0.0.1', {port}), timeout=2).close()\n"
        "print('connected')\n"
    )


class TestTheNetworkGuard:
    def test_it_refuses_and_records_a_tcp_connect(
        self, project: Project, tcp_listener: int
    ) -> None:
        result = project.run(
            (sys.executable, "-c", _connect_script(tcp_listener)), block_network=True
        )

        assert result.returncode != 0
        assert "network blocked by the test guard" in result.stderr
        assert result.connections == (f"('127.0.0.1', {tcp_listener})",)

    def test_without_it_the_same_connect_succeeds(
        self, project: Project, tcp_listener: int
    ) -> None:
        """The control: the refusal above is the guard's, not the socket's."""
        result = project.run((sys.executable, "-c", _connect_script(tcp_listener)))

        assert result.returncode == 0, result.stderr
        assert "connected" in result.stdout
        assert result.connections == ()

    def test_a_unix_socket_passes(self, project: Project, tmp_path: Path) -> None:
        path = tmp_path / "local.sock"
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.listen(1)
        try:
            script = (
                "import socket\n"
                "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
                f"s.connect({str(path)!r})\n"
                "print('connected')\n"
            )
            result = project.run((sys.executable, "-c", script), block_network=True)
        finally:
            server.close()

        assert result.returncode == 0, result.stderr
        assert result.connections == ()


class TestTheLeakScan:
    def test_it_names_the_surface_and_the_sentinel(self) -> None:
        found = leaks(
            {"stdout": "x hunter2 y", "stderr": "clean"},
            {"the secret": "hunter2", "the access key": "AKIAEXAMPLE"},
        )

        assert found == ["the secret in stdout"]

    def test_its_report_never_contains_the_value(self) -> None:
        found = leaks({"log": "hunter2"}, {"the secret": "hunter2"})

        assert "hunter2" not in " ".join(found)

    def test_an_empty_sentinel_never_matches(self) -> None:
        assert leaks({"stdout": "anything"}, {"unset": ""}) == []


class TestTheIsolation:
    def test_the_child_sees_only_the_isolated_home(self, project: Project) -> None:
        script = (
            "import os; print(os.environ['HOME']); print(os.environ['XDG_DATA_HOME'])"
        )
        result = project.run((sys.executable, "-c", script))

        home, data = result.stdout.split()
        assert home == str(project.home)
        assert data.startswith(str(project.home))

    def test_no_aws_or_functualize_variable_leaks_in(
        self, project: Project, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AWS_PROFILE", "someone-elses")
        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", "00" * 32)
        fresh = Project.create(project.root.parent / "fresh")
        script = (
            "import os; print(os.environ.get('AWS_PROFILE'), "
            "os.environ.get('FUNCTUALIZE_VAULT_KEY'))"
        )

        result = fresh.run((sys.executable, "-c", script))

        assert result.stdout.split() == ["None", "None"]


@pytest.mark.parametrize("door", DOORS)
def test_every_door_runs_a_job(project: Project, door: str) -> None:
    """Each door reaches a job at all, before any vault is involved."""
    if door == "app":
        result = project.run((sys.executable, ".door/app_door.py", "run", "greet"))
        expected = "status SUCCESS"
    elif door == "single-file":
        result = project.func("jobs.py", "greet")
        expected = "hello"
    else:
        result = project.func("greet")
        expected = "hello"

    assert result.returncode == 0, result.output
    assert expected in result.output
