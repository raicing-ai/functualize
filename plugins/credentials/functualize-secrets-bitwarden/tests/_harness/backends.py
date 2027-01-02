"""Every way this suite reaches ``bw``: a fake executable, or a real Vaultwarden.

Both answer the same small interface, :class:`BwpmBackend`, so a journey test is
written once and runs against either:

``FakeBw``
    A ``bw`` stand-in on ``PATH`` (``_SHIM_SOURCE``). It models the JSON the real
    CLI emits and logs every invocation — argv and whether a session was in the
    environment, never its value. Fast; runs everywhere.
``VaultwardenBw``
    The real ``bw`` CLI against a throwaway Vaultwarden, with an account this
    module creates itself. Configured by:

    ``FUNCTUALIZE_BWPM_VAULTWARDEN_URL``  e.g. ``https://localhost:8322``
    ``FUNCTUALIZE_BWPM_VAULTWARDEN_CA``   the server's self-signed certificate

    Current ``bw`` refuses plain ``http://`` servers, so the server must speak
    TLS and ``bw`` trusts the certificate through ``NODE_EXTRA_CA_CERTS``. Every
    ``bw`` this module runs has its own ``BITWARDENCLI_APPDATA_DIR``, so the
    operator's real ``bw`` profile is never read or written.

``FUNCTUALIZE_REQUIRE_EMULATOR=1`` turns "no Vaultwarden configured" from a skip
into a failure (:func:`vaultwarden_or_skip`) — set on the CI leg that provides
one, so a broken backend turns the leg red instead of testing nothing.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import pytest

URL_VAR = "FUNCTUALIZE_BWPM_VAULTWARDEN_URL"
CA_VAR = "FUNCTUALIZE_BWPM_VAULTWARDEN_CA"
REQUIRE_VAR = "FUNCTUALIZE_REQUIRE_EMULATOR"


class BwpmBackend(Protocol):
    """What a test needs from wherever ``bw`` answers."""

    kind: str

    def add_item(self, item: dict[str, Any]) -> str:
        """Store one item (``bw``'s item JSON shape); return its id."""
        ...

    def env(self) -> dict[str, str]:
        """Merge over a child's (or this process's) environment."""
        ...

    def lock(self) -> None:
        """Put the vault in the locked state."""
        ...


# --- The fake ---------------------------------------------------------------

_SHIM_SOURCE = """\
import base64
import json
import os
import sys
import uuid

state_dir = os.environ["BWPM_SHIM_DIR"]
argv = sys.argv[1:]
log_path = os.path.join(state_dir, "invocations.jsonl")
with open(log_path, "a", encoding="utf-8") as log:
    log.write(
        json.dumps({"argv": argv, "session_env": bool(os.environ.get("BW_SESSION"))})
        + "\\n"
    )


def fail(message):
    print(message, file=sys.stderr)
    sys.exit(1)


status = json.load(
    open(os.path.join(state_dir, "status.json"), encoding="utf-8")
)
items = json.load(open(os.path.join(state_dir, "items.json"), encoding="utf-8"))


def save_item(item_id, edited):
    items["by_id"][item_id] = edited
    items["list"] = [edited if item["id"] == item_id else item for item in items["list"]]
    with open(os.path.join(state_dir, "items.json"), "w", encoding="utf-8") as store:
        json.dump(items, store)


if argv[:3] == ["--nointeraction", "status", "--raw"]:
    if status.get("status_stderr") is not None:
        fail(status["status_stderr"])
    if status.get("status_stdout") is not None:
        print(status["status_stdout"])
        sys.exit(0)
    print(json.dumps({"serverUrl": "https://shim.invalid", "status": status["state"]}))
elif argv == ["--nointeraction", "sync", "--raw"]:
    move = status.get("move_on_sync")
    if move is not None:
        sync_number, item_id, organization_id = move
        with open(log_path, encoding="utf-8") as log:
            sync_count = sum(json.loads(line)["argv"] == argv for line in log)
        if sync_count == sync_number:
            save_item(item_id, {**items["by_id"][item_id], "organizationId": organization_id})
    print("Syncing complete.")
elif argv[:3] == ["--nointeraction", "get", "item"] and argv[-1] == "--raw":
    if status.get("get_stderr") is not None:
        fail(status["get_stderr"])
    if status.get("get_stdout") is not None:
        print(status["get_stdout"])
        sys.exit(0)
    found = items["by_id"].get(argv[3])
    if found is None:
        fail("Not found. " + argv[3])
    print(json.dumps(found))
elif argv[:3] == ["--nointeraction", "list", "items"] and argv[-1] == "--raw":
    if status.get("list_stderr") is not None:
        fail(status["list_stderr"])
    if status.get("list_stdout") is not None:
        print(status["list_stdout"])
        sys.exit(0)
    print(json.dumps(items["list"]))
elif argv[:3] == ["--nointeraction", "list", "collections"] and argv[-1] == "--raw":
    collections_path = os.path.join(state_dir, "collections.json")
    collections = (
        json.load(open(collections_path, encoding="utf-8"))
        if os.path.exists(collections_path)
        else []
    )
    print(json.dumps(collections))
elif argv[:3] == ["--nointeraction", "list", "organizations"] and argv[-1] == "--raw":
    organizations_path = os.path.join(state_dir, "organizations.json")
    organizations = (
        json.load(open(organizations_path, encoding="utf-8"))
        if os.path.exists(organizations_path)
        else []
    )
    print(json.dumps(organizations))
elif argv == ["--nointeraction", "encode"]:
    print(base64.b64encode(sys.stdin.buffer.read()).decode())
elif argv[:3] == ["--nointeraction", "edit", "item"] and argv[4:] == ["--raw"]:
    item_id = argv[3]
    edited = json.loads(base64.b64decode(sys.stdin.read(), validate=True))
    errors = {
        "refused": "You do not have permission to edit this item",
        "conflict": "The client copy of this cipher is out of date. Resync the client and try again.",
        "missing": "Not found.",
        "failed": "Edit failed",
    }
    if status.get("edit_outcome") is not None:
        # A misbehaving child can echo its input. Production must withhold it.
        fail(errors[status["edit_outcome"]] + "\\n" + json.dumps(edited))
    if item_id not in items["by_id"]:
        fail("Not found.")
    if edited["id"] != item_id:
        fail("shim: edit object id does not match the requested item")
    save_item(item_id, edited)
    print(json.dumps(edited))
elif argv == ["--nointeraction", "create", "item", "--raw"]:
    payload = json.loads(base64.b64decode(sys.stdin.read(), validate=True))
    errors = {
        "refused": "You do not have permission to create this item",
        "conflict": "409 Conflict",
        "missing": "Not found.",
        "failed": "Create failed",
    }
    if status.get("create_outcome") is not None:
        # A misbehaving child can echo its input. Production must withhold it.
        fail(errors[status["create_outcome"]] + "\\n" + json.dumps(payload))
    new_id = str(uuid.uuid4())
    created = {**payload, "id": new_id}
    items["by_id"][new_id] = created
    items["list"].append(created)
    with open(os.path.join(state_dir, "items.json"), "w", encoding="utf-8") as store:
        json.dump(items, store)
    print(json.dumps(created))
else:
    fail("shim: unexpected invocation " + repr(argv))
"""


class BwShim:
    """Handle over an installed fake ``bw``: its state files and invocation log."""

    kind = "fake"

    def __init__(self, bin_dir: Path, state_dir: Path, session: str | None) -> None:
        self.bin_dir = bin_dir
        self.state_dir = state_dir
        self.session = session

    @property
    def invocations(self) -> list[dict[str, Any]]:
        """Every invocation so far, oldest first: ``argv`` and ``session_env``
        (whether the child saw a session, never its value)."""
        log = self.state_dir / "invocations.jsonl"
        if not log.exists():
            return []
        return [
            json.loads(line)
            for line in log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def _items(self) -> dict[str, Any]:
        return dict(json.loads((self.state_dir / "items.json").read_text("utf-8")))

    def add_item(self, item: dict[str, Any]) -> str:
        items = self._items()
        item = {**item, "id": item.get("id") or str(uuid.uuid4())}
        if item["id"] in items["by_id"]:
            raise ValueError("fixture items carry duplicate ids")
        items["by_id"][item["id"]] = item
        items["list"].append(item)
        (self.state_dir / "items.json").write_text(json.dumps(items), "utf-8")
        return str(item["id"])

    def set_state(self, state: str) -> None:
        """Rewrite the probe answer — the child re-reads the file each run."""
        status = json.loads((self.state_dir / "status.json").read_text("utf-8"))
        status["state"] = state
        (self.state_dir / "status.json").write_text(json.dumps(status), "utf-8")

    def lock(self) -> None:
        self.set_state("locked")

    def env(self) -> dict[str, str]:
        env = {
            "PATH": os.pathsep.join((str(self.bin_dir), os.environ.get("PATH", ""))),
            "BWPM_SHIM_DIR": str(self.state_dir),
        }
        if self.session is not None:
            env["BW_SESSION"] = self.session
        return env


def install_bw_shim(
    root: Path,
    *,
    state: str = "unlocked",
    items: list[dict[str, Any]] | None = None,
    collections: list[dict[str, Any]] | None = None,
    organizations: list[dict[str, Any]] | None = None,
    session: str | None = None,
    status_stderr: str | None = None,
    status_stdout: str | None = None,
    get_stderr: str | None = None,
    get_stdout: str | None = None,
    list_stderr: str | None = None,
    list_stdout: str | None = None,
    edit_outcome: str | None = None,
    create_outcome: str | None = None,
    move_on_sync: tuple[int, str, str] | None = None,
) -> BwShim:
    """Write a fake ``bw`` under ``root`` and return its handle.

    ``items`` is a list of item dicts (each with ``id`` and ``name``); the shim
    serves ``get item <id>`` from the same dicts it lists, as the real CLI
    serves one item store. Re-installing into the same ``root`` starts a fresh
    invocation log, so assertions stay about *this* shim.
    ``move_on_sync`` gives the sync number, item ID and new organization ID.
    """
    entries = list(items or [])
    by_id = {entry["id"]: entry for entry in entries}
    if len(by_id) != len(entries):
        raise ValueError("fixture items carry duplicate ids")

    bin_dir = root / "bin"
    state_dir = root / "bw-state"
    bin_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "invocations.jsonl").unlink(missing_ok=True)
    executable = bin_dir / "bw"
    # This interpreter, not `/usr/bin/env python`: a `func` child's PATH need
    # not carry one, and the fake must run wherever the provider spawns `bw`.
    executable.write_text(f"#!{sys.executable}\n{_SHIM_SOURCE}", encoding="utf-8")
    executable.chmod(0o755)
    (state_dir / "status.json").write_text(
        json.dumps(
            {
                "state": state,
                "status_stderr": status_stderr,
                "status_stdout": status_stdout,
                "get_stderr": get_stderr,
                "get_stdout": get_stdout,
                "list_stderr": list_stderr,
                "list_stdout": list_stdout,
                "edit_outcome": edit_outcome,
                "create_outcome": create_outcome,
                "move_on_sync": move_on_sync,
            }
        ),
        encoding="utf-8",
    )
    (state_dir / "items.json").write_text(
        json.dumps({"by_id": by_id, "list": entries}), encoding="utf-8"
    )
    (state_dir / "collections.json").write_text(
        json.dumps(list(collections or [])), encoding="utf-8"
    )
    (state_dir / "organizations.json").write_text(
        json.dumps(list(organizations or [])), encoding="utf-8"
    )
    return BwShim(bin_dir, state_dir, session)


# --- The real thing ---------------------------------------------------------


def vaultwarden_or_skip() -> tuple[str, Path]:
    """The configured Vaultwarden, or a skip — a failure under the require flag."""
    url = os.environ.get(URL_VAR)
    ca = os.environ.get(CA_VAR)
    missing = [name for name, value in ((URL_VAR, url), (CA_VAR, ca)) if not value]
    if shutil.which("bw") is None:
        missing.append("`bw` on PATH")
    if not missing and url is not None and ca is not None:
        return url, Path(ca)
    why = (
        f"No Vaultwarden backend: missing {', '.join(missing)}. See "
        f"tests/_harness/backends.py for how to start one."
    )
    if os.environ.get(REQUIRE_VAR) == "1":
        pytest.fail(f"{REQUIRE_VAR}=1, but {why}", pytrace=False)
    pytest.skip(why)


_KDF_ITERATIONS = 600_000


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _enc_string(plaintext: bytes, enc_key: bytes, mac_key: bytes) -> str:
    """A type-2 EncString: AES-256-CBC + HMAC-SHA256, as Bitwarden clients write."""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext) + padder.finalize()
    encryptor = Cipher(algorithms.AES(enc_key), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    mac = hmac.new(mac_key, iv + ciphertext, hashlib.sha256).digest()
    return f"2.{_b64(iv)}|{_b64(ciphertext)}|{_b64(mac)}"


def _registration(email: str, password: str) -> dict[str, Any]:
    """The client-side key work a Bitwarden client does before signing up.

    ``bw`` has no ``register`` command, so this is the only headless way to
    create an account: PBKDF2-SHA256 master key, its hash, HKDF-stretched
    enc/mac keys wrapping a random user key, and an RSA keypair whose private
    half the user key wraps.
    """
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

    master_key = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), email.encode(), _KDF_ITERATIONS, 32
    )
    master_hash = _b64(
        hashlib.pbkdf2_hmac("sha256", master_key, password.encode(), 1, 32)
    )

    def stretch(info: bytes) -> bytes:
        return HKDFExpand(algorithm=hashes.SHA256(), length=32, info=info).derive(
            master_key
        )

    user_key = os.urandom(64)
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_der = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    private_der = private.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return {
        "email": email,
        "masterPasswordHash": master_hash,
        "masterPasswordHint": None,
        "userSymmetricKey": _enc_string(user_key, stretch(b"enc"), stretch(b"mac")),
        "userAsymmetricKeys": {
            "publicKey": _b64(public_der),
            "encryptedPrivateKey": _enc_string(
                private_der, user_key[:32], user_key[32:]
            ),
        },
        "kdf": 0,
        "kdfIterations": _KDF_ITERATIONS,
    }


def _post(url: str, ca: Path, payload: dict[str, Any]) -> tuple[int, str]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    context = ssl.create_default_context(cafile=str(ca))
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()[:300].decode(errors="replace")


@dataclass
class VaultwardenBw:
    """A throwaway Vaultwarden account, signed in through an isolated ``bw``."""

    url: str
    ca: Path
    appdata: Path
    email: str = field(
        default_factory=lambda: f"ci-{uuid.uuid4().hex[:12]}@example.test"
    )
    password: str = field(default_factory=lambda: f"pw-{uuid.uuid4().hex}")
    session: str | None = None
    kind: str = "vaultwarden"
    #: Tracked here because asking `bw status` costs a Node start, and an
    #: unlock re-runs the 600 000-round KDF: both are seconds per test.
    locked: bool = False

    def register(self) -> None:
        """Vaultwarden 1.37's two-step sign-up; ``SIGNUPS_VERIFY`` must be off."""
        status, token = _post(
            f"{self.url}/identity/accounts/register/send-verification-email",
            self.ca,
            {
                "email": self.email,
                "name": "functualize-ci",
                "receiveMarketingEmails": False,
            },
        )
        if status != 200:
            raise RuntimeError(
                f"Vaultwarden refused the sign-up request ({status}): {token}"
            )
        status, body = _post(
            f"{self.url}/identity/accounts/register/finish",
            self.ca,
            {
                **_registration(self.email, self.password),
                "emailVerificationToken": token.strip().strip('"'),
            },
        )
        if status != 200:
            raise RuntimeError(f"Vaultwarden refused the sign-up ({status}): {body}")

    def _bw_env(self, *, session: bool = True) -> dict[str, str]:
        env = {
            "BITWARDENCLI_APPDATA_DIR": str(self.appdata),
            "NODE_EXTRA_CA_CERTS": str(self.ca),
        }
        if session and self.session:
            env["BW_SESSION"] = self.session
        return env

    def bw(
        self, *args: str, stdin: str | None = None, **extra_env: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bw", "--nointeraction", *args],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            env={**os.environ, **self._bw_env(), **extra_env},
        )

    def login(self) -> None:
        self.appdata.mkdir(parents=True, exist_ok=True)
        configured = self.bw("config", "server", self.url)
        if configured.returncode != 0:
            raise RuntimeError(f"`bw config server` failed: {configured.stderr[-300:]}")
        login = self.bw(
            "login",
            self.email,
            "--passwordenv",
            "FUNCTUALIZE_BW_PASSWORD",
            "--raw",
            FUNCTUALIZE_BW_PASSWORD=self.password,
        )
        if login.returncode != 0 or not login.stdout.strip():
            raise RuntimeError(f"`bw login` failed: {login.stderr[-300:]}")
        self.session = login.stdout.strip()

    def unlock(self) -> None:
        """Unlock if a test locked it; otherwise free."""
        if not self.locked:
            return
        unlocked = self.bw(
            "unlock",
            "--passwordenv",
            "FUNCTUALIZE_BW_PASSWORD",
            "--raw",
            FUNCTUALIZE_BW_PASSWORD=self.password,
        )
        if unlocked.returncode != 0 or not unlocked.stdout.strip():
            raise RuntimeError(f"`bw unlock` failed: {unlocked.stderr[-300:]}")
        self.session = unlocked.stdout.strip()
        self.locked = False

    def lock(self) -> None:
        self.bw("lock")
        self.locked = True

    def add_item(self, item: dict[str, Any]) -> str:
        template = self.bw("get", "template", "item", "--raw")
        if template.returncode != 0:
            raise RuntimeError(
                f"`bw get template item` failed: {template.stderr[-300:]}"
            )
        body = {
            **json.loads(template.stdout),
            **{k: v for k, v in item.items() if k != "id"},
        }
        encoded = self.bw("encode", stdin=json.dumps(body))
        created = self.bw("create", "item", encoded.stdout.strip(), "--raw")
        if created.returncode != 0:
            raise RuntimeError(f"`bw create item` failed: {created.stderr[-300:]}")
        return str(json.loads(created.stdout)["id"])

    def delete_item(self, item_id: str) -> None:
        self.bw("delete", "item", item_id, "--permanent")

    def env(self) -> dict[str, str]:
        return self._bw_env()
