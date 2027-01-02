"""What each refusal means, and what to do about it.

``func builtin vault sync`` reports a value it could not fetch by provider and
exception **class** — ``bwpm: BwSessionLockedError during fetch`` — never by
the provider's message, which could carry a credential. This maps each class
to the fix, and checks a reference before you sync.

    python refusal_guide.py "bwpm: BwSessionLockedError during fetch"
    python refusal_guide.py "bws://DB_PASSWORD?project=<uuid>"
"""

from __future__ import annotations

import sys

from functualize_secrets_bitwarden import (
    ACCESS_TOKEN_VAR,
    CUSTOM_FIELD_PREFIX,
    HONOURED_KEYS,
    ORGANIZATION_VAR,
    PM_FIELDS,
    AmbiguousFieldError,
    AmbiguousItemError,
    AmbiguousKeyError,
    BitwardenAuthError,
    BitwardenRequestError,
    BwBinaryMissingError,
    BwCommandError,
    BwNotLoggedInError,
    BwSessionLockedError,
    BwsReference,
    FieldNotFoundError,
    InvalidReferenceError,
    ItemNotFoundError,
    MissingOrganizationError,
    PasswordManagerProvider,
    PmReference,
    SecretNotFoundError,
    SecretsManagerProvider,
    parse_pm_reference,
    parse_reference,
)

_FIELDS = ", ".join(PM_FIELDS)

#: Every exception class either provider raises, and its fix.
REMEDIES: dict[type[Exception], str] = {
    InvalidReferenceError: (
        "The `source` is malformed. Check it with the refusal guide "
        '(`python refusal_guide.py "<source>"`): it names the part that is '
        "wrong and the closest valid spelling."
    ),
    # --- bwpm:// (Password Manager, through your `bw` CLI) ---
    BwBinaryMissingError: (
        "No `bw` on PATH. Install the Bitwarden CLI (`npm i -g @bitwarden/cli`) "
        "where sync runs."
    ),
    BwNotLoggedInError: (
        "`bw` is not signed in to the server it is configured for. Run "
        "`bw login` (check `bw config server` first)."
    ),
    BwSessionLockedError: (
        "The vault is locked. Pass `BW_SESSION` to the single command: "
        '`BW_SESSION="$(bw unlock --raw)" func builtin vault sync` (or `push`). '
        "The plugin never unlocks for you."
    ),
    BwCommandError: (
        "`bw` failed or timed out. Run `bw sync`, then `bw status`, by hand to "
        "see what it says."
    ),
    ItemNotFoundError: (
        "No item with that uuid or exact name. Check with `bw list items "
        '--search "<name>"`; names are matched exactly.'
    ),
    AmbiguousItemError: (
        "More than one item has that name. Address the one you mean by its "
        "uuid: `bwpm://<uuid>/<field>`."
    ),
    FieldNotFoundError: (
        f"The item stores no value in that field. Built-in fields: {_FIELDS}; "
        f"a custom field is `{CUSTOM_FIELD_PREFIX}<exact name>`."
    ),
    AmbiguousFieldError: (
        "The item has two custom fields with that name. Rename one in Bitwarden."
    ),
    # --- bws:// (Secrets Manager, through the SDK) ---
    BitwardenAuthError: (
        f"Bitwarden did not accept the token in `${ACCESS_TOKEN_VAR}`: rejected, "
        "malformed, or the identity server unreachable. Check the token (issue a "
        "new one if needed) and, for a self-hosted server, `BWS_IDENTITY_URL`."
    ),
    MissingOrganizationError: (
        f"A key name needs an organization to search. Export "
        f"`${ORGANIZATION_VAR}`, or add `?organization=<uuid>` to the reference."
    ),
    AmbiguousKeyError: (
        "More than one secret has that key. Address it by uuid, or narrow it "
        "with `?project=<uuid>`."
    ),
    SecretNotFoundError: (
        "No secret with that key in the organization (and project). Check the "
        "key's spelling and that the machine account can see the project."
    ),
    BitwardenRequestError: (
        "Bitwarden refused or could not answer the request: usually a secret id "
        "or organization the machine account cannot read. Check its project "
        "access and, for a self-hosted server, `BWS_API_URL`."
    ),
}

#: The one refusal that is not an exception: ``bws: not ready``.
NOT_READY = (
    f"`bws` has no credentials: export `${ACCESS_TOKEN_VAR}` with a "
    "machine-account access token before syncing."
)


def remedy_for(report: str) -> str:
    """The fix for a sync report line, or for a bare exception class name."""
    if "bws: not ready" in report:
        return NOT_READY
    for error, remedy in REMEDIES.items():
        if error.__name__ in report:
            return remedy
    return "Not a refusal this plugin raises."


def describe(source: str) -> str:
    """Parse a ``bws://`` or ``bwpm://`` source and say what it will look up.

    Raises:
        InvalidReferenceError: With the reason, for a malformed reference.
    """
    scheme, _, rest = source.partition("://")
    if scheme == "bwpm":
        pm: PmReference = parse_pm_reference(rest)
        item = f"item id {pm.item_id}" if pm.item_id else f"item named {pm.item_name!r}"
        slot = (
            f"custom field {pm.custom_field!r}"
            if pm.custom_field is not None
            else f"field {pm.field!r}"
        )
        return f"bwpm: {item}, {slot}"
    if scheme == "bws":
        ref: BwsReference = parse_reference(rest)
        if ref.secret_id:
            return f"bws: secret id {ref.secret_id}"
        where = ref.organization or f"${ORGANIZATION_VAR}"
        narrowed = f", project {ref.project}" if ref.project else ""
        return f"bws: key {ref.key!r} in organization {where}{narrowed}"
    raise InvalidReferenceError(
        f"Expected bws:// or bwpm://, got {scheme!r}. "
        f"bws:// overrides: {', '.join(HONOURED_KEYS)}."
    )


def diagnose(source: str) -> str:
    """Fetch ``source`` once and report the outcome. Never returns the value."""
    scheme, _, rest = source.partition("://")
    provider = {"bws": SecretsManagerProvider, "bwpm": PasswordManagerProvider}[
        scheme
    ]()
    if not provider.is_ready():
        return NOT_READY
    try:
        provider.fetch(rest)
    except tuple(REMEDIES) as error:
        return f"{type(error).__name__}: {remedy_for(type(error).__name__)}"
    return "ok: the value resolves; run `func builtin vault sync`."


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    (given,) = argv
    if "://" not in given:
        print(remedy_for(given))
        return 0
    try:
        print(describe(given))
    except InvalidReferenceError as error:
        print(f"InvalidReferenceError: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
