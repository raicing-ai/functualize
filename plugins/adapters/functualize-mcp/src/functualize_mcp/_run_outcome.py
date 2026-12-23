"""The one run-outcome rule for every MCP door.

Three doors read the same finished run — the per-job tools
(``JobTool.run`` via ``_execute_job``), ``run_job`` and the async pair
(``run_job_async`` / ``get_execution_status``) — and for most of the
framework's life each carried its own copy of the answer to one question:
*what does this run read like on the wire, and is it an error?* The copies
agreed about the status spelling and disagreed about the reason: the
per-job tools sent ``error: str(exception)`` and answered ``isError:
true``, while ``run_job`` dropped the exception entirely and FastMCP
answered ``isError: false`` — so a client that reads ``isError`` treated a
failed run as a success, and an agent could not tell a bad argument from a
crash.

Everything the doors share lives here, and nowhere else:

- :data:`ERROR_STATUSES` — the statuses a run reports as an error. The call
  was refused at the binding door (``invalid``), or the run failed after
  starting (``failure``, ``timeout``). A gate's ``tool_not_permitted`` is
  not here: it is the documented answer to a call made while a workflow
  waits, and carries its own code. Door refusals for a job that never
  started (``job_not_found``, ``job_not_accessible``, ``job_not_runnable``,
  ``scope_cancelled``) are not run statuses at all and keep their own
  ``isError: false`` mapping (feature: adapter-result-fidelity, spec R2).
- :func:`wire_status` / :func:`wire_metadata` — moved from
  ``functualize_mcp._tools``, where the per-job door imported them across
  the same boundary they are named for.
- :func:`outcome_envelope` — the shared structured reply for a *finished
  run*: the four fields every door already sent, plus ``error`` with the
  reason when the run ended in an error status. The reason is
  ``str(exception)``, never a traceback — the same text the per-job tools
  and HTTP already sent.

The doors keep their own reply *shapes* (the per-job tools' flat envelope,
``run_job``'s nested ``error`` for refusals); what they no longer keep is a
second opinion about what a failed run is.
"""

from __future__ import annotations

from typing import Any

from functualize._types.enums import RunStatus
from functualize._types.outcome import wire_value

__all__ = [
    "ERROR_STATUSES",
    "is_failed_run",
    "outcome_envelope",
    "wire_metadata",
    "wire_status",
]

#: Run statuses a tool call reports as an error (contracts.md §6): the call
#: was refused at the binding door (``invalid``), or the run failed after
#: starting (``failure``, ``timeout``).
ERROR_STATUSES = frozenset({"invalid", "failure", "timeout"})


def is_failed_run(status: Any) -> bool:
    """Whether a run's (wire) status is one a door reports as an error."""
    return status in ERROR_STATUSES


def wire_status(status: Any) -> str:
    """The wire spelling of a run status: a lowercase string, always.

    Three doors disagreed. ``run_job`` normalized with ``.value``;
    ``_execute_job`` returned the raw ``Enum`` object into a dict that then had
    to survive JSON serialization; and the value itself was ``"Blocked"``
    where every document describing the protocol says ``"blocked"``
    (``docs/guides/mcp.md``).

    That disagreement is settled in ``functualize._types.outcome`` — the single
    authority for how a :class:`~functualize.types.RunStatus` reads at a
    boundary. This surface declares :attr:`~functualize.types.Family.TOOL`: a
    tool response carries a status string, and the caller branches on the
    string. :func:`~functualize.types.wire_value` is the authoritative spelling;
    the string fallback below is only for fakes that hand in a plain ``str``
    (e.g. test doubles), preserving the old defensive behaviour for anything
    that is not yet a ``RunStatus``.

    ``RunStatus`` stays a plain ``Enum`` — it is the shared internal vocabulary
    and its capitalized values reach the CLI's own output. This is a *boundary*
    normalization, which is where a wire format belongs.
    """
    if isinstance(status, RunStatus):
        return wire_value(status)
    return str(status).lower()


def wire_metadata(result: Any) -> dict[str, Any]:
    """``JobResult.metadata``, as a plain dict that is always present.

    The executor builds ``{workflow_scope, workflow_status, blocked_on,
    blocked_reason}`` and every MCP door dropped it, so an agent that blocked a
    workflow received ``"Blocked"`` and had to call ``list_workflows()`` and
    guess which scope was its own. There was no correlation id at all.

    Always a dict, ``{}`` when the job produced none: a caller that must first
    test for the key's presence will eventually forget to.
    """
    return dict(getattr(result, "metadata", None) or {})


def outcome_envelope(result: Any) -> dict[str, Any]:
    """The shared structured reply for a finished run.

    ``status`` (wire spelling), ``return_value``, ``duration_ms`` and
    ``metadata`` — the four fields every door already sent — plus ``error``
    when the run ended in an error status and carries its exception. The
    reason is ``str(result.exception)``, byte-for-byte the per-job tool's
    text and HTTP's ``error`` field; a traceback reaches no caller through
    here.
    """
    envelope: dict[str, Any] = {
        "status": wire_status(result.status),
        "return_value": result.return_value,
        "duration_ms": result.duration_ms,
        "metadata": wire_metadata(result),
    }
    if is_failed_run(envelope["status"]):
        exception = getattr(result, "exception", None)
        if exception is not None:
            envelope["error"] = str(exception)
    return envelope
