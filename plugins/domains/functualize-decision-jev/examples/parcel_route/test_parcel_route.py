"""The published scenario through the installed entry point and real HTTP transport."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

_SCRIPT = Path(__file__).with_name("parcel_route.py")
_SENTINEL = "sk-sentinel-parcel-example-never-print"


def _choice_body(probability: float) -> bytes:
    """The measured answers/model/usage envelope and choice field set."""
    return json.dumps(
        {
            "answers": {
                "decision": {
                    "choice": "shipping",
                    "confidence": 0.99,
                    "probabilities": {
                        "shipping": probability,
                        "human_review": 1 - probability,
                    },
                    "type": "choice",
                }
            },
            "model": "jev-1.13-free",
            "usage": {"input_tokens": 332, "output_tokens": 38},
        }
    ).encode()


@dataclass
class Stub:
    url: str = ""
    requests: list[dict[str, Any]] = field(default_factory=list)


@contextmanager
def _endpoint(body: bytes) -> Iterator[Stub]:
    stub = Stub()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            stub.requests.append(
                {
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": json.loads(self.rfile.read(length)),
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        stub.url = f"http://127.0.0.1:{server.server_address[1]}/v1/systemone"
        yield stub
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _run(
    tmp_path: Path, endpoint: str, *, key: bool = True
) -> subprocess.CompletedProcess[str]:
    project = tmp_path / "project"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("JEV_") and name != "OPENCODE_API_KEY"
    }
    env.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_STATE_HOME": str(home / "state"),
            "JEV_ENDPOINT": endpoint,
        }
    )
    if key:
        env["JEV_API_KEY"] = _SENTINEL
    return subprocess.run(
        [sys.executable, str(_SCRIPT)],
        cwd=project,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def test_accepted_proposal_routes_through_jev(tmp_path: Path) -> None:
    with _endpoint(_choice_body(0.90)) as stub:
        result = _run(tmp_path, stub.url)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "route=shipping  decided_by=decision"
    assert len(stub.requests) == 1
    request = stub.requests[0]
    assert request["headers"]["authorization"] == f"Bearer {_SENTINEL}"
    assert request["body"]["questions"]["decision"]["criteria"] == {
        "shipping": "the parcel's journey",
        "human_review": "a person should inspect this request",
    }
    assert _SENTINEL not in result.stdout + result.stderr


def test_weak_proposal_takes_declared_fallback(tmp_path: Path) -> None:
    with _endpoint(_choice_body(0.55)) as stub:
        result = _run(tmp_path, stub.url)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "route=human_review  decided_by=fallback"
    assert len(stub.requests) == 1
    assert _SENTINEL not in result.stdout + result.stderr


def test_missing_key_takes_fallback_without_sending(tmp_path: Path) -> None:
    with _endpoint(_choice_body(0.90)) as stub:
        result = _run(tmp_path, stub.url, key=False)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "route=human_review  decided_by=fallback",
        "detail=jev not_configured: JEV_API_KEY is not set",
    ]
    assert stub.requests == []
