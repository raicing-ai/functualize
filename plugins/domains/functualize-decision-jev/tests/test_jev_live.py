"""One real decision against the live Jev endpoint (release-time).

Skipped, at module level, unless ``JEV_API_KEY`` is set: it is the only test in
the suite that makes a network request, and a run without the credential has
nothing to measure. It reads its settings the way the app does, from the
``JEV_*`` spellings of ``[jev]`` (``JEV_API_KEY``, ``JEV_ENDPOINT``,
``JEV_MODEL``), so the operator points it at any host that speaks the wire:

    JEV_API_KEY=<opencode key> JEV_ENDPOINT=https://opencode.ai/zen/v1/systemone \
        uv run pytest plugins/domains/functualize-decision-jev/tests/ -k live -q

The values are captured at import, because the package conftest removes every
``JEV_*`` variable before each test runs. The key is never printed. A ``429``
also skips, naming the wait the service asked for, as the capability probe does:
the free tier's burst budget is a fact about the account, not a defect in the
adapter.

The request is the capability matrix's row C stable decision. Its three values
are copied from ``tests/jev_probe/contract.py`` (``QUIET_STATE``, ``OWNER``,
``INTENT``) rather than imported, because that package skips at module level
too. The test asserts the answer's *shape* and never which option wins: the
matrix measured the winner as a distribution, not a constant (row C2).
"""

from __future__ import annotations

import os

import pytest
from functualize_decision_jev import JevConfig
from functualize_decision_jev._provider import JevDecisionProvider

from functualize.plugin import (
    ChoiceRequest,
    DecisionFailure,
    DecisionUnavailableError,
)

#: The live settings, captured at import from the chain's ``JEV_*`` spellings.
_CONFIG = JevConfig(
    **{
        name[len("JEV_") :].lower(): value
        for name, value in os.environ.items()
        if name in {"JEV_API_KEY", "JEV_ENDPOINT", "JEV_MODEL"}
    }
)

if _CONFIG.api_key is None or not _CONFIG.api_key.get_secret_value():
    pytest.skip(
        "JEV_API_KEY is not set: the live Jev decision needs a credential",
        allow_module_level=True,
    )


#: `tests/jev_probe/contract.py` `QUIET_STATE` — row C's stable state.
QUIET_STATE = (
    "Ticket: my parcel was delivered to the wrong address and I want a refund."
)
#: `tests/jev_probe/contract.py` `OWNER`.
OWNER = "Which team owns this ticket?"
#: `tests/jev_probe/contract.py` `INTENT`.
INTENT = {
    "shipping": "the parcel's journey",
    "billing": "money",
    "returns": "the customer wants a refund",
}


def test_one_live_choice() -> None:
    request = ChoiceRequest(state=QUIET_STATE, instructions=OWNER, options=INTENT)

    failure: DecisionUnavailableError | None = None
    try:
        result = JevDecisionProvider(_CONFIG).choose(request)
    except DecisionUnavailableError as error:
        failure = error
    if failure is not None:
        if failure.kind is DecisionFailure.RATE_LIMITED:
            pytest.skip(
                f"NOT MEASURED (rate limited): Retry-After {failure.retry_after} s"
                f" — {failure}"
            )
        # The error's own text is already scrubbed of the key, but a traceback
        # through the transport would print the request headers it was given,
        # so the failure is reported as that text alone.
        pytest.fail(f"live decision failed: {failure}", pytrace=False)

    assert result.provider == "jev"
    assert result.value in INTENT
    assert result.distribution is not None
    assert set(result.distribution) == set(INTENT)
