"""Functualize Lambda Adapter Plugin — AWS Lambda delivery for FunctualizeApp.

Implements the AdapterPlugin Protocol with adapter_type="lambda".
Supports two deployment patterns:

1. Fat Lambda (internal routing):
   - Single Lambda function handling multiple jobs
   - Event contains {"job": "job_name", "arguments": {...}}
   - Adapter routes to the correct job via app.execute()

2. Thin Lambda (per-job handler):
   - One Lambda function per job, routing handled by infrastructure
   - Use make_handler(job_name) to create a bound handler

Both patterns work with the static wiring fast path for <5ms cold start
when using JobSources(functions=[...]) with fully-explicit config.

Usage (fat Lambda):
    app = FunctualizeApp("my-app", job_sources=JobSources(functions=[deploy, rollback]))
    adapter = LambdaAdapter()
    adapter(app)

    def handler(event, context):
        return adapter.run(event, context)

Usage (thin Lambda):
    app = FunctualizeApp("my-app", job_sources=JobSources(functions=[deploy]))
    adapter = LambdaAdapter()
    handler = adapter.make_handler("deploy")
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from functualize.types import (
    Family,
    JobResult,
    RunRequest,
    RunStatus,
    http_status_for_status,
    json_safe,
    request_from_envelope,
)

if TYPE_CHECKING:
    from functualize.plugin import PluginHost


#: The boundary this surface delivers across (`run-outcome-authority` AC-3).
#:
#: A **constant, not a docstring.** AC-3 says "each delivery surface names its
#: family in one place, and the name is greppable", and T6's gate checked that
#: with `rg -c 'Family.WIRE' <file>` — which the prose paragraph nearby
#: satisfied on its own, while `Family.WIRE` had no code consumer anywhere in
#: the tree. A gate matching its own explanation is `AUDIT.md`'s hazard #1, and
#: an enum member nothing imports is vocabulary, not a mechanism.
#:
#: `tests/types/test_every_surface_declares_its_family.py` reads this and checks
#: it against what the surface actually does with a BLOCKED result, which is the
#: one status the four families disagree about.
OUTCOME_FAMILY = Family.WIRE


#: Every top-level key a Lambda event may carry: ``job`` for fat-Lambda routing,
#: and the four envelope fields :func:`~functualize.types.request_from_envelope`
#: reads. Anything else is refused rather than dropped.
#:
#: Before this set existed, the parser simply never looked at other keys, so the
#: retired ``{"job": "greet", "kwargs": {"name": "Old"}}`` answered ``200
#: Success`` and ran ``greet`` with its *defaults*: a successful run of the wrong
#: call, with nothing in the response to say so. A typo (``"argumnets"``) did
#: the same. The set restates the parser's fields on purpose — HTTP shares that
#: parser and keeps its own grammar — and the drift is loud: a field the parser
#: gains is refused here until it is added, which the envelope round-trip test
#: catches.
_EVENT_KEYS = frozenset(
    {"job", "arguments", "group_option_values", "scope_id", "force"}
)


def _unknown_keys_message(unknown: list[Any], job_name: str) -> str:
    """Name every rejected key, then say where job arguments go."""
    noun = "key" if len(unknown) == 1 else "keys"
    rejected = ", ".join(repr(key) for key in unknown)
    example = f'{{"job": {json.dumps(str(job_name))}, "arguments": {{...}}}}'
    accepted = ", ".join(sorted(_EVENT_KEYS))
    return (
        f"Unknown event {noun} {rejected}. Job arguments go under 'arguments', "
        f"for example {example}. Accepted keys: {accepted}."
    )


def _envelope(payload: dict[str, Any], job_name: str) -> RunRequest:
    """This surface's wire payload, parsed by the one shared contract.

    The envelope's shape, why job arguments are nested, and what breaks if they
    are not, are documented once — on
    :func:`functualize.types.request_from_envelope`. This function existed as a
    byte-identical copy of the Lambda one differing only in the ``surface``
    literal, with the contract's breaking change documented separately in each
    (rre F12). The literal is now the argument.

    Raises:
        ValueError: The event carries a key outside :data:`_EVENT_KEYS`, or an
            envelope field has the wrong JSON type. Both are faults in the
            caller's event, and both are answered ``400 Invalid``.
    """
    if isinstance(payload, Mapping):
        unknown = sorted((key for key in payload if key not in _EVENT_KEYS), key=str)
        if unknown:
            raise ValueError(_unknown_keys_message(unknown, job_name))
        _refuse_non_object_fields(payload)
    return request_from_envelope(payload, job_name=job_name, surface="lambda")


#: The envelope fields that must be JSON objects when they are given.
_OBJECT_FIELDS = ("arguments", "group_option_values")


def _refuse_non_object_fields(payload: Mapping[str, Any]) -> None:
    """Refuse a present ``arguments`` or ``group_option_values`` that is not an object.

    The shared parser reads ``payload.get("arguments") or {}`` and
    ``payload.get("group_option_values") or None`` *before* it checks the
    type, so a falsey wrong type (``[]``, ``0``, ``False``, ``""``) was read as
    "not given": ``{"job": "greet", "arguments": []}`` answered ``200 Success``
    with the job's defaults, the same silent wrong answer the unknown-key check
    exists to stop. The parser is HTTP's too and is left as it is; this door
    checks first, with the parser's own message.

    ``null`` stays "not given", as the parser has always read it (and as it
    reads ``"scope_id": null``). ``scope_id`` needs no check here: the parser
    tests it with ``is not None``, so ``0`` and ``False`` are already refused.
    """
    for field in _OBJECT_FIELDS:
        value = payload.get(field)
        if value is not None and not isinstance(value, dict):
            raise ValueError(f"'{field}' must be a JSON object")


def _deliver(app: PluginHost, event: dict[str, Any], job_name: str) -> dict[str, Any]:
    """Parse one event, run its job, and answer it — for both handler shapes.

    The thin handler and ``_handle_event`` each held their own copy of this
    ``try`` block, and the one ``except`` in each turned a malformed *event*
    into the same ``500`` as a failure inside the *run*. A refused event is now
    answered through :func:`_response` as an ``Invalid`` result, so it has the
    shape the engine's own refusal of an unknown argument already has:
    ``400``, ``status: "Invalid"``, ``body: null`` and an ``error``. Only the
    parser's ``ValueError`` takes that path; an exception from the run itself
    is still a ``500``.
    """
    try:
        try:
            request = _envelope(event, job_name)
        except ValueError as exc:
            return _response(
                JobResult(
                    status=RunStatus.INVALID,
                    return_value=None,
                    duration_ms=0.0,
                    exception=exc,
                    job_name=job_name,
                )
            )
        return _response(app.execute(request))
    except Exception as exc:
        return {"statusCode": 500, "body": str(exc)}


def _response(result: Any) -> dict[str, Any]:
    """Turn a finished run into a Lambda proxy response.

    Both handler shapes -- fat (``_handle_event``) and thin
    (``make_handler``) -- go through here, because two copies is how the two
    drifted from the status table in the first place.

    Before this, every outcome the engine *returned* was reported as
    ``{"statusCode": 200, "body": None}``: ``result.status`` was never read.
    A failure, a refusal, and a workflow paused at a gate were all
    indistinguishable from a job that succeeded and returned nothing. Only an
    exception escaping ``execute()`` became a 500 -- and the engine's whole
    design is that failures do *not* escape, so the one branch that reported
    failure was the branch the engine tries hardest never to take.

    ``status`` and ``error`` are added rather than substituted: a caller
    reading ``body`` on success keeps reading exactly what it read before.

    This surface declares :attr:`~functualize.types.Family.WIRE`: a finished
    run reads as an HTTP status code, and the outcome authority's WIRE table
    renders it -- BLOCKED is 202, resumable rather than an error. The family
    used to be implied by importing the WIRE table's function; naming it
    keeps the surface-to-family map greppable when a status lands.
    """
    status = result.status
    payload: dict[str, Any] = {
        "statusCode": http_status_for_status(status),
        "status": status.value if hasattr(status, "value") else str(status),
        # The shared JSON-safe conversion (functualize.types.json_safe):
        # a returned model arrives as its fields and the proxy response
        # survives json.dumps, instead of raising
        # TypeError: Object of type M is not JSON serializable.
        "body": json_safe(result.return_value),
    }
    exception = getattr(result, "exception", None)
    if exception is not None:
        # A 500 whose body is `null` tells a caller nothing at all.
        payload["error"] = str(exception)
    return payload


class LambdaAdapter:
    """AWS Lambda delivery adapter.

    Satisfies the AdapterPlugin Protocol. Supports fat-Lambda (internal
    routing via event["job"]) and thin-Lambda (per-job handler via
    make_handler()) deployment patterns.

    PluginMetadata attributes:
        name: "functualize-lambda"
        version: "1.0.0"
        description: "AWS Lambda adapter supporting fat and thin Lambda patterns"
    """

    name: str = "functualize-lambda"
    version: str = "1.0.0"
    description: str = "AWS Lambda adapter supporting fat and thin Lambda patterns"
    adapter_type: str = "lambda"

    def __init__(self) -> None:
        self._app: PluginHost | None = None

    def __call__(self, app: PluginHost) -> None:
        """Setup phase — store app reference.

        Args:
            app: The host, as the plugin port. Nothing in this
                adapter reaches past its eleven members — measured,
                by widening the annotation and running mypy.
        """
        self._app = app

    def run(self, *args: Any, **kwargs: Any) -> Any:
        """Fat Lambda entrypoint — route event to the correct job.

        Parses the event to determine which job to execute and with
        what arguments, then delegates to the kernel's execute method.

        Args:
            *args: Expected to be (event, context) where event is a dict
                containing "job" (required) and "arguments" (optional).

        Returns:
            Dict with "statusCode" and "body". A finished run is rendered by
            the WIRE status table; an event with a key outside
            ``_EVENT_KEYS`` or a wrong-typed field is ``400 Invalid`` with an
            "error"; an exception from the run is ``500``.

        Raises:
            RuntimeError: If run() is called before __call__(app).
        """
        if self._app is None:
            raise RuntimeError("LambdaAdapter.run() called before __call__(app)")

        # Extract event and context from positional args
        event: dict[str, Any] = args[0] if args else kwargs.get("event", {})
        # context is available but not used by the adapter itself
        # _context = args[1] if len(args) > 1 else kwargs.get("context")

        return self._handle_event(event)

    def make_handler(self, job_name: str) -> Callable[..., Any]:
        """Create a thin-Lambda handler bound to a specific job.

        Returns a callable with the standard Lambda signature
        (event, context) that always executes the specified job.
        Job arguments can still be provided via event.get("arguments", {}).

        Args:
            job_name: The name of the job this handler will execute.

        Returns:
            A callable(event, context) -> dict suitable as a Lambda handler.

        Raises:
            RuntimeError: If make_handler() is called before __call__(app).
        """
        if self._app is None:
            raise RuntimeError(
                "LambdaAdapter.make_handler() called before __call__(app)"
            )

        app = self._app

        def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
            """Thin Lambda handler for job '{job_name}'."""
            return _deliver(app, event, job_name)

        # Set a useful name for debugging/logging
        handler.__name__ = f"lambda_handler_{job_name}"
        handler.__qualname__ = (
            f"LambdaAdapter.make_handler.<locals>.handler[{job_name}]"
        )

        return handler

    def shutdown(self) -> None:
        """No-op shutdown. Lambda functions are stateless."""
        pass

    def _handle_event(self, event: dict[str, Any]) -> dict[str, Any]:
        """Internal: parse event and execute the job.

        Args:
            event: Lambda event dict with "job" and optional "arguments".

        Returns:
            Dict with "statusCode" and "body".
        """
        assert self._app is not None

        try:
            job_name = event["job"]
        except (KeyError, TypeError) as exc:
            return {
                "statusCode": 400,
                "body": f"Missing required field 'job' in event: {exc}",
            }

        return _deliver(self._app, event, job_name)


__all__ = ["LambdaAdapter"]
