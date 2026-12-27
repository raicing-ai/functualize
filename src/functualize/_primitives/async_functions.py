"""Recognize functions the synchronous kernel cannot run.

Calling an ``async def`` function runs none of its body: it returns a coroutine
that somebody must await, and nothing in the kernel does. Unchecked, that reads
as a function that returned normally, so a job that never ran was a success.
"""

from __future__ import annotations

import functools
import inspect
from typing import Any

__all__ = [
    "async_job_message",
    "is_async_function",
    "is_unstarted_async",
    "refuse_async_callback",
]


def is_async_function(function: Any) -> bool:
    """Whether calling ``function`` yields a coroutine or async generator.

    ``__wrapped__`` is deliberately not followed: a synchronous wrapper around
    an async function may run it to completion, which is a valid job.
    """
    while isinstance(function, functools.partial):
        function = function.func
    return any(
        inspect.iscoroutinefunction(candidate) or inspect.isasyncgenfunction(candidate)
        # An instance is called through its class, so `async def __call__`
        # is only visible there.
        for candidate in (
            function,
            inspect.getattr_static(type(function), "__call__", None),
        )
    )


def is_unstarted_async(value: Any) -> bool:
    """Whether ``value`` is a coroutine or async generator nobody has run."""
    return inspect.iscoroutine(value) or inspect.isasyncgen(value)


def async_job_message(job_name: str) -> str:
    """Why an async job is refused, and what to write instead."""
    return (
        f"Job '{job_name}' is an async function, and functualize runs jobs "
        f"synchronously, so its body would never run. Make the job a normal "
        f"`def` and call the async code inside it with `asyncio.run(...)`."
    )


def refuse_async_callback(callback: Any, kind: str) -> None:
    """Raise if ``callback`` is async; ``kind`` names it in the message.

    Raises:
        TypeError: If calling ``callback`` would only create a coroutine.
    """
    if not is_async_function(callback):
        return
    name = getattr(callback, "__qualname__", None) or repr(callback)
    raise TypeError(
        f"{kind} {name!r} is an async function, and functualize calls it "
        f"synchronously, so its body would never run. Make it a normal `def`."
    )
