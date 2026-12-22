"""The plain prompt presentation (spec B4, B5; Q2 → b bounded read).

Every test feeds a real pipe pair, so the POSIX ``select`` read path is the one
exercised; the ``StringIO`` cases pin the unbounded fallback.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import time
from collections.abc import Iterator
from typing import IO

import pytest

from functualize._primitives.plain_prompt import NO_TIMEOUT_NOTE, PlainPrompter
from functualize._types.interactivity import (
    PromptChoice,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)

PI = PromptIntent
posix_only = pytest.mark.skipif(os.name != "posix", reason="bounded read is POSIX")

CHOICES = [
    PromptChoice(value="eu", label="Europe"),
    PromptChoice(value="us", disabled=True),
    PromptChoice(value="ap"),
]


@pytest.fixture
def pipe() -> Iterator[tuple[IO[str], int]]:
    """An open pipe: (reader stream, writer fd). Nothing is written unless a test does."""
    r, w = os.pipe()
    reader = os.fdopen(r, "r")
    try:
        yield reader, w
    finally:
        reader.close()
        with contextlib.suppress(OSError):
            os.close(w)


def ask(
    pipe: tuple[IO[str], int], request: PromptRequest, typed: str | None
) -> tuple[PromptResponse, str]:
    reader, w = pipe
    if typed is not None:
        os.write(w, typed.encode())
    out = io.StringIO()
    return PlainPrompter(stdin=reader, stdout=out).ask(request), out.getvalue()


def req(intent: PromptIntent, default: object = None, **kw: object) -> PromptRequest:
    return PromptRequest(question="Q?", intent=intent, default=default, **kw)  # type: ignore[arg-type]


@posix_only
@pytest.mark.parametrize(
    ("request_", "typed", "expected"),
    [
        (req(PI.CONFIRM_DESTRUCTIVE), "YES\n", (True, "user")),
        (req(PI.CONFIRM_DESTRUCTIVE), "y\n", (False, "user")),
        (req(PI.CONFIRM_NEUTRAL), "\n", (True, "user")),
        (req(PI.CONFIRM_NEUTRAL, default=False), "\n", (False, "default")),
        (req(PI.CONFIRM_PROCEED), "n\n", (False, "user")),
        (req(PI.SELECT, choices=CHOICES), "3\n", ("ap", "user")),
        (req(PI.SELECT, default="eu", choices=CHOICES), "\n", ("eu", "default")),
        (req(PI.MULTI_SELECT, choices=CHOICES), "3, 1, 2\n", (["eu", "ap"], "user")),
        (req(PI.MULTI_SELECT, choices=CHOICES), "\n", ([], "user")),
        (req(PI.TEXT_INPUT), "hello\n", ("hello", "user")),
        (req(PI.TEXT_INPUT, default="d"), "\n", ("d", "default")),
        (req(PI.SECRET_INPUT, default="d"), "\n", ("d", "default")),
        (req(PI.ACKNOWLEDGE), "\n", (True, "user")),
    ],
)
def test_per_intent(
    pipe: tuple[IO[str], int],
    request_: PromptRequest,
    typed: str,
    expected: tuple[object, str],
) -> None:
    response, _ = ask(pipe, request_, typed)
    assert response == PromptResponse(*expected)


@posix_only
def test_wording_matches_the_stdin_collector(pipe: tuple[IO[str], int]) -> None:
    _, out = ask(pipe, req(PI.SELECT, choices=CHOICES, context_message="ctx"), "1\n")
    assert out.splitlines() == [
        "  ctx",
        "Q?",
        "  1. Europe",
        "  2. us [disabled]",
        "  3. ap",
        "Select (number): ",
    ]


@posix_only
def test_disabled_choice_by_number_re_asks_never_returns_it(
    pipe: tuple[IO[str], int],
) -> None:
    response, out = ask(pipe, req(PI.SELECT, choices=CHOICES), "2\n9\n1\n")
    assert response == PromptResponse("eu", "user")
    assert "That option is disabled." in out
    assert out.count("Select (number): ") == 3


@posix_only
def test_lines_after_the_answer_are_left_for_the_next_prompt(
    pipe: tuple[IO[str], int],
) -> None:
    reader, w = pipe
    os.write(w, b"first\nsecond\n")
    prompter = PlainPrompter(stdin=reader, stdout=io.StringIO())
    assert prompter.ask(req(PI.TEXT_INPUT)).value == "first"
    assert prompter.ask(req(PI.TEXT_INPUT)).value == "second"


@posix_only
def test_timeout_on_an_open_unwritten_pipe(pipe: tuple[IO[str], int]) -> None:
    started = time.monotonic()
    response, _ = ask(
        pipe, req(PI.SELECT, default="eu", choices=CHOICES, timeout=0.2), None
    )
    assert response == PromptResponse("eu", "timeout")
    assert time.monotonic() - started < 1.0


@posix_only
def test_eof_mid_prompt_is_cancelled(pipe: tuple[IO[str], int]) -> None:
    reader, w = pipe
    os.close(w)
    response = PlainPrompter(stdin=reader, stdout=io.StringIO()).ask(
        req(PI.TEXT_INPUT, default="d")
    )
    assert response == PromptResponse(None, "cancelled")


def test_ctrl_c_mid_prompt_is_cancelled() -> None:
    class Interrupting(io.StringIO):
        def readline(self, size: int = -1) -> str:
            raise KeyboardInterrupt

    response = PlainPrompter(stdin=Interrupting(), stdout=io.StringIO()).ask(
        req(PI.CONFIRM_NEUTRAL, default=True)
    )
    assert response == PromptResponse(None, "cancelled")


@posix_only
def test_secret_is_never_written_to_the_output(pipe: tuple[IO[str], int]) -> None:
    response, out = ask(
        pipe, req(PI.SECRET_INPUT, default="fallback-secret"), "s3cret\n"
    )
    assert response == PromptResponse("s3cret", "user")
    assert "s3cret" not in out
    assert "fallback-secret" not in out


def test_unbounded_stream_says_so_on_a_timed_prompt() -> None:
    out = io.StringIO()
    response = PlainPrompter(stdin=io.StringIO("x\n"), stdout=out).ask(
        req(PI.TEXT_INPUT, timeout=5)
    )
    assert response == PromptResponse("x", "user")
    assert NO_TIMEOUT_NOTE in out.getvalue()


def test_streams_default_to_sys_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    monkeypatch.setattr(sys, "stdout", out)
    assert PlainPrompter().ask(req(PI.CONFIRM_NEUTRAL)).value is True
    assert "Q? [Y/n]: " in out.getvalue()
