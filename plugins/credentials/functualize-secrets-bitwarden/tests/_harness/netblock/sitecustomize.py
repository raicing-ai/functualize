"""Refuse, and record, every internet connection this process attempts.

Put this directory first on a child's ``PYTHONPATH`` and Python imports it at
start-up (``site`` loads ``sitecustomize``). From then on, opening an IPv4 or
IPv6 connection — or resolving a host name, which is how most attempts begin —
appends one line to ``$FUNCTUALIZE_NETBLOCK_LOG`` and raises ``OSError``.

It proves ADR-016's promise from the outside: a job run reads the local vault
and never the network. Unix sockets stay open — no provider reaches a remote
service through one, and blocking them would only break unrelated local IPC.

:func:`install` is also called in-process by the harness, for the
``FunctualizeApp`` door.
"""

from __future__ import annotations

import os
import socket
from typing import Any

LOG_VAR = "FUNCTUALIZE_NETBLOCK_LOG"
_INTERNET = {socket.AF_INET, socket.AF_INET6}


def _record(what: str, log_path: str | None) -> None:
    path = log_path or os.environ.get(LOG_VAR)
    if path:
        with open(path, "a", encoding="utf-8") as log:
            log.write(what + "\n")


def install(log_path: str | None = None) -> dict[str, Any]:
    """Patch the socket module; return the originals so a caller can restore."""
    originals: dict[str, Any] = {
        "connect": socket.socket.connect,
        "connect_ex": socket.socket.connect_ex,
        "getaddrinfo": socket.getaddrinfo,
        "create_connection": socket.create_connection,
    }

    def refuse(what: str) -> OSError:
        _record(what, log_path)
        return OSError(f"network blocked by the journey harness: {what}")

    def connect(self: socket.socket, address: Any) -> None:
        if self.family in _INTERNET:
            raise refuse(f"connect {address!r}")
        originals["connect"](self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        if self.family in _INTERNET:
            raise refuse(f"connect_ex {address!r}")
        return int(originals["connect_ex"](self, address))

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        raise refuse(f"getaddrinfo {host!r}")

    def create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        raise refuse(f"create_connection {address!r}")

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = getaddrinfo
    socket.create_connection = create_connection
    return originals


def uninstall(originals: dict[str, Any]) -> None:
    socket.socket.connect = originals["connect"]  # type: ignore[method-assign]
    socket.socket.connect_ex = originals["connect_ex"]  # type: ignore[method-assign]
    socket.getaddrinfo = originals["getaddrinfo"]
    socket.create_connection = originals["create_connection"]


# Only as a child's start-up hook: imported by the harness under another name,
# it must not patch on import (the harness installs it, and restores it).
if __name__ == "sitecustomize" and os.environ.get(LOG_VAR):
    install()
