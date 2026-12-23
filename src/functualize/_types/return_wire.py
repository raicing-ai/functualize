"""The one JSON-safe form of a job's return value, for every wire surface.

A delivery surface answers a caller with JSON (HTTP, Lambda) or a
JSON-structured tool reply (MCP, which FastMCP converts itself). A job may
return anything — a Pydantic model, a dataclass, a ``date``, an ``Enum`` —
and the job is right to do so: the *engine* carries the value whole. What
dropped it was each surface inventing its own conversion: HTTP's
``str(value)`` fallback answered a caller with
``"host='db1' free_gb=42"`` where MCP returned ``{"host": "db1",
"free_gb": 42}`` for the same job, and Lambda put the raw model into a
``json.dumps`` call that raised.

So the rule lives here, beside the other wire vocabulary
(:func:`functualize.types.wire_value`,
:func:`functualize.types.http_status_for_status`): pure data-in/data-out,
stdlib-only, importable by every delivery adapter without a cycle. The
form is defined negatively — *the JSON-safe form MCP already returns for
the same value* — so the surfaces cannot drift apart again: a value this
rule converts must reach MCP and HTTP as the same thing.

What stays out deliberately:

- **A set is not converted.** It falls through to ``str(value)`` like any
  other unconvertible object. Widening the rule beyond what MCP returns
  would make HTTP and MCP disagree — the defect this module exists to
  close.
- **No traceback, ever.** Nothing here reads an exception; the reason text
  is each surface's own reply rule's business.
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
from collections.abc import Callable
from typing import Any

__all__ = ["json_safe"]


def json_safe(value: Any) -> Any:
    """Return the JSON-safe form of ``value``, recursing through containers.

    The rule, matched to what MCP already returns for the same value:

    - ``None``, ``str``, ``int``, ``float``, ``bool`` → unchanged;
    - an ``Enum`` → its value, converted by this rule;
    - a ``datetime``, ``date`` or ``time`` → its ``isoformat()`` string;
    - a ``list`` or ``tuple`` → a list of converted items;
    - a ``dict`` → a dict with ``str(key)`` keys and converted values;
    - a Pydantic v2 model (anything with a callable ``model_dump``) → its
      dumped fields, converted;
    - a dataclass instance → its field dict, converted;
    - anything else → ``str(value)``: today's fallback, so a value the rule
      cannot convert still reaches the caller instead of failing the
      response.

    Note the order: the ``Enum`` branch is checked before the scalar
    branches, so a ``str``- or ``int``-based enum answers with its *value*
    like every other enum rather than leaking a JSON-hostile subclass.
    """
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, enum.Enum):
        return json_safe(value.value)
    if isinstance(value, datetime.datetime | datetime.date | datetime.time):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    dump = getattr(value, "model_dump", None)
    if isinstance(dump, Callable):
        return json_safe(dump())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return json_safe(dataclasses.asdict(value))
    return str(value)
