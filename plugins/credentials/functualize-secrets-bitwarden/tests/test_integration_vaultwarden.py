"""Against a real ``bw`` CLI and a real Vaultwarden (spec A4).

The fakes in ``test_pm_provider.py`` prove this plugin's own logic. They
cannot prove that ``bw status`` really distinguishes "not logged in" from
"locked" on today's CLI, that ``bw get item --raw`` really emits the JSON
shape the extraction reads, or that the listed shapes hold against
**Vaultwarden** — every one of those is an assertion about ``bw`` and the
server, and a fake restates the assumption instead of testing it.

The account is this run's own: the ``vaultwarden`` fixture signs one up on the
configured server and logs in through a ``bw`` profile of its own
(``tests/_harness/backends.py``), so no operator credential and no operator
``bw`` profile is involved. Start a server — current ``bw`` refuses plain HTTP,
so it serves TLS with a throwaway certificate::

    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost \\
        -addext subjectAltName=DNS:localhost,IP:127.0.0.1 \\
        -addext basicConstraints=critical,CA:TRUE -keyout key.pem -out cert.pem
    docker run -d --name vaultwarden -p 127.0.0.1:8322:80 -v "$PWD:/ssl:ro" \\
        -e ROCKET_TLS='{certs="/ssl/cert.pem",key="/ssl/key.pem"}' \\
        -e SIGNUPS_ALLOWED=true -e SIGNUPS_VERIFY=false \\
        --tmpfs /data vaultwarden/server:1.37.5
    FUNCTUALIZE_BWPM_VAULTWARDEN_URL=https://localhost:8322 \\
    FUNCTUALIZE_BWPM_VAULTWARDEN_CA=$PWD/cert.pem \\
        uv run pytest plugins/credentials/functualize-secrets-bitwarden

``bw`` must be on ``PATH``. Without a server the module skips; it never falls
back to a fake, because a green run that tested nothing is worse than a skip
that says so. Under ``FUNCTUALIZE_REQUIRE_EMULATOR=1`` — set on the CI leg that
provides the server — the skip is a failure.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from functualize_secrets_bitwarden import InvalidReferenceError, PasswordManagerProvider

pytestmark = pytest.mark.integration

_ITEM_NAME = f"functualize-integration-{uuid.uuid4().hex[:8]}"  # gitleaks:allow


@pytest.fixture(scope="module")
def item(vaultwarden: Any) -> Any:
    """This module's own item, created through ``bw`` itself, then removed.

    Once per module: every ``bw`` call is a Node start, so the read-only tests
    share one item. The name carries a uuid tag so nothing can pass on another
    run's leftovers.
    """
    vaultwarden.unlock()
    item_id = vaultwarden.add_item(
        {
            "name": _ITEM_NAME,
            "login": {
                "username": "integration-user",
                "password": "bwpm-integration-password",  # gitleaks:allow
                "totp": "otpauth://totp/integration:fixture?secret=JBSWY3DPEHPK3PXP",
                "uris": [{"uri": "https://integration.example.com"}],
            },
            "notes": "created by the functualize integration suite",
            "fields": [
                {"name": "api-key", "value": "integration-field-value", "type": 1}
            ],
        }
    )
    try:
        yield item_id
    finally:
        vaultwarden.delete_item(item_id)


@pytest.fixture
def seeded(item: Any, vaultwarden: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The item, with this test's process environment pointed at the server."""
    for name, value in vaultwarden.env().items():
        monkeypatch.setenv(name, value)
    return item


class TestAgainstTheRealCli:
    def test_the_stored_seed_comes_back_for_totp(self, seeded: Any) -> None:
        value = PasswordManagerProvider().fetch(f"{seeded}/totp")
        assert value.startswith("otpauth://")

    def test_the_password_resolves(self, seeded: Any) -> None:
        assert (
            PasswordManagerProvider().fetch(f"{seeded}/password")
            == "bwpm-integration-password"
        )

    def test_the_username_uri_notes_and_custom_field_resolve(self, seeded: Any) -> None:
        provider = PasswordManagerProvider()
        assert provider.fetch(f"{seeded}/username") == "integration-user"
        assert provider.fetch(f"{seeded}/uri") == "https://integration.example.com"
        assert (
            provider.fetch(f"{seeded}/notes")
            == "created by the functualize integration suite"
        )
        assert provider.fetch(f"{seeded}/field:api-key") == "integration-field-value"

    def test_a_name_resolves_to_the_seeded_item(self, seeded: Any) -> None:
        """The listed shape matches the fetched shape for the same item."""
        assert (
            PasswordManagerProvider().fetch(f"{_ITEM_NAME}/password")
            == "bwpm-integration-password"
        )

    def test_an_unknown_field_refuses(self, seeded: Any) -> None:
        with pytest.raises(InvalidReferenceError, match="Unknown field"):
            PasswordManagerProvider().fetch(f"{seeded}/bogus")

    def test_is_ready_is_true_under_an_unlocked_session(self, seeded: Any) -> None:
        assert PasswordManagerProvider().is_ready() is True


def test_edit_round_trip_changes_only_the_selected_custom_field(
    vaultwarden: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    vaultwarden.unlock()
    for name, value in vaultwarden.env().items():
        monkeypatch.setenv(name, value)
    item_id = vaultwarden.add_item(
        {
            "name": _ITEM_NAME + "-push",
            "notes": "preserve this note",
            "login": {"username": "keep-user"},
            "fields": [
                {"name": "region", "value": "before-edit", "type": 0},
                {"name": "untouched", "value": "keep-field", "type": 1},
            ],
        }
    )
    try:
        before = vaultwarden.bw("get", "item", item_id, "--raw")
        assert before.returncode == 0
        provider = PasswordManagerProvider()
        ref = f"{item_id}/field:region"
        assert provider.current(ref) == "before-edit"
        provider.store(ref, "after-edit")
        assert provider.current(ref) == "after-edit"
        after = vaultwarden.bw("get", "item", item_id, "--raw")
        assert after.returncode == 0
        before_item, after_item = json.loads(before.stdout), json.loads(after.stdout)
        before_item["fields"][0]["value"] = "after-edit"
        # The server advances this metadata on every edit.
        before_item.pop("revisionDate")
        after_item.pop("revisionDate")
        assert after_item == before_item
    finally:
        vaultwarden.delete_item(item_id)
