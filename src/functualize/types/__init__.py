"""Public types directory — shared vocabulary for functualize users.

This module re-exports frozen dataclasses and enums that form the shared
type vocabulary for job authors, plugin authors, and app constructors.

Usage::

    from functualize.types import JobResult, JobDescriptor, RunStatus
"""

# `_engine`'s own error, published because a delivery boundary has to catch it:
# `app/adapters/click_params.py` turns it into a usage exit. The adapters may not
# import `_engine` (surface-request-parity/T4), and an error nobody outside the
# engine can name is an error nobody outside the engine can handle.
from functualize._engine.missing_value import MissingValueError
from functualize._primitives.tag_query import TagQueryError
from functualize._types import (
    CacheInfo,
    ConfigFileInfo,
    FieldDescriptor,
    JobDescriptor,
    JobResult,
    Secret,
)
from functualize._types.enums import (
    ConfigFileRole,
    EnvironmentSource,
    JobPhase,
    RenderSurface,
    RunStatus,
    RunType,
)
from functualize._types.errors import JobFailedError, RunStopped
from functualize._types.exit_codes import ExitCode, exit_code_for_status
from functualize._types.flag_grammar import (
    GLOBAL_BOOL_FLAGS,
    GLOBAL_OPTIONS_ALWAYS_VALUE,
    GLOBAL_OPTIONS_WITH_VALUE,
    OPTIONAL_VALUE_VALID_SET,
    # Deprecated (PD-2): compatibility wrappers over accepted_spellings; retained for external callers.
    flag_aliases,
    match_group_flag,
    negative_aliases,
    negative_flag_for,
)
from functualize._types.http_status import http_status_for_status
from functualize._types.naming import CommandPath
from functualize._types.outcome import (
    Family,
    is_failure,
    report_line,
    status_from_wire,
    wire_value,
)
from functualize._types.return_wire import json_safe
from functualize._types.run_request import (
    RUN_SURFACES,
    RunRequest,
    RunSurface,
    request_from_envelope,
)
from functualize._types.tags import RunTagError, quote_tag

__all__ = [
    "ExitCode",
    "exit_code_for_status",
    "Family",
    "is_failure",
    "report_line",
    "status_from_wire",
    "wire_value",
    # Raised by JobResult.raise_for_status(), the checked lane for a
    # child a parent invoked; public beside the result it carries.
    "JobFailedError",
    "MissingValueError",
    # The error of a `where` query, and the helper that puts any text into one.
    "TagQueryError",
    "quote_tag",
    # Raised by `rc.tag`, and for a start tag that is not valid.
    "RunStopped",
    "RunTagError",
    "RUN_SURFACES",
    "RunRequest",
    "request_from_envelope",
    "RunSurface",
    "JobResult",
    "JobDescriptor",
    "CommandPath",
    "FieldDescriptor",
    "RunStatus",
    "RenderSurface",
    "RunType",
    "JobPhase",
    "CacheInfo",
    "ConfigFileInfo",
    "ConfigFileRole",
    "EnvironmentSource",
    "Secret",
    # Every delivery surface that answers over HTTP maps a terminal RunStatus
    # to a status code. Exported here, beside RunStatus itself, so a trigger
    # plugin consumes the one table instead of writing a second opinion.
    "http_status_for_status",
    # The one JSON-safe form of a job's return value, shared by every wire
    # surface: models and dataclasses as fields, dates as ISO strings,
    # enums as values, recursing through containers.
    "json_safe",
    "GLOBAL_OPTIONS_ALWAYS_VALUE",
    "OPTIONAL_VALUE_VALID_SET",
    "GLOBAL_OPTIONS_WITH_VALUE",
    "GLOBAL_BOOL_FLAGS",
    "flag_aliases",
    "negative_aliases",
    "match_group_flag",
    "negative_flag_for",
]
