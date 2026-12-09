"""``StdinCollector`` answers through the shared presenter and table (S1, AC-3).

Driven with scripted streams: each intent's value and source come from the one
answer table, questions go to the collector's own output stream, and there is
no process-wide collector to inherit a stream from.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
from collections.abc import Iterator
from typing import IO

import pytest

from functualize._engine.capabilities import stdin_collector
from functualize._engine.capabilities.stdin_collector import StdinCollector
from functualize._types.interactivity import (
    PromptChoice,
    PromptCollector,
    PromptIntent,
    PromptRequest,
    Surface,
)

PI = PromptIntent
posix_only = pytest.mark.skipif(os.name != "posix", reason="pipe read is POSIX")

CHOICES = [
    PromptChoice(value="eu", label="EU"),
    PromptChoice(value="us", label="US"),
    PromptChoice(value="ap", label="AP", disabled=True),
]


@pytest.fixture
def pipe() -> Iterator[tuple[IO[str], int]]:
    r, w = os.pipe()
    reader = os.fdopen(r, "r")
    try:
        yield reader, w
    finally:
        reader.close()
        with contextlib.suppress(OSError):
            os.close(w)


def req(intent: PromptIntent, default: object = None, **kw: object) -> PromptRequest:
    return PromptRequest(question="Q?", intent=intent, default=default, **kw)  # type: ignore[arg-type]


@posix_only
@pytest.mark.parametrize(
    ("request_", "typed", "value", "source"),
    [
        (req(PI.CONFIRM_NEUTRAL), "n\n", False, "user"),
        (req(PI.CONFIRM_NEUTRAL), "Y\n", True, "user"),
        (req(PI.CONFIRM_NEUTRAL, default=False), "\n", False, "default"),
        (req(PI.CONFIRM_PROCEED), "\n", True, "user"),
        (req(PI.CONFIRM_DESTRUCTIVE), "y\n", False, "user"),
        (req(PI.CONFIRM_DESTRUCTIVE), "y e s\n", True, "user"),
        (req(PI.CONFIRM_DESTRUCTIVE, default=True), "\n", False, "user"),
        (req(PI.SELECT, choices=CHOICES), "2\n", "us", "user"),
        (req(PI.SELECT, choices=CHOICES), "3\n9\nx\n1\n", "eu", "user"),
        (req(PI.SELECT, default="us", choices=CHOICES), "\n", "us", "default"),
        (req(PI.MULTI_SELECT, choices=CHOICES), "2,1,3\n", ["eu", "us"], "user"),
        (
            req(PI.MULTI_SELECT, default=["us"], choices=CHOICES),
            "\n",
            ["us"],
            "default",
        ),
        (req(PI.MULTI_SELECT, default=["us"], choices=CHOICES), "-\n", [], "user"),
        (req(PI.TEXT_INPUT), "hello\n", "hello", "user"),
        (req(PI.TEXT_INPUT, default="d"), "\n", "d", "default"),
        (req(PI.SECRET_INPUT), "s3cret\n", "s3cret", "user"),
        (req(PI.ACKNOWLEDGE), "whatever\n", True, "user"),
    ],
)
def test_each_intent_answers_from_the_shared_table(
    pipe: tuple[IO[str], int],
    request_: PromptRequest,
    typed: str,
    value: object,
    source: str,
) -> None:
    reader, w = pipe
    os.write(w, typed.encode())
    out = io.StringIO()
    response = StdinCollector(reader, out).collect(request_)
    assert response.value == value
    assert response.source == source
    assert "s3cret" not in out.getvalue()


@posix_only
@pytest.mark.parametrize("default", [None, "eu"])
def test_end_of_input_is_cancelled_even_with_a_default(
    pipe: tuple[IO[str], int], default: str | None
) -> None:
    reader, w = pipe
    os.close(w)
    response = StdinCollector(reader, io.StringIO()).collect(
        req(PI.SELECT, default=default, choices=CHOICES)
    )
    assert response.value is None
    assert response.source == "cancelled"


@posix_only
def test_timeout_returns_the_default_labelled_timeout(
    pipe: tuple[IO[str], int],
) -> None:
    reader, _ = pipe
    response = StdinCollector(reader, io.StringIO()).collect(
        req(PI.SELECT, default="us", choices=CHOICES, timeout=0.1)
    )
    assert response.value == "us"
    assert response.source == "timeout"


def test_questions_go_to_the_collectors_own_output_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stdout, stderr = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdout", stdout)
    collector = StdinCollector(io.StringIO("y\n"), stderr)
    assert collector.prompt_output is stderr
    assert collector.collect(req(PI.CONFIRM_NEUTRAL)).value is True
    assert "Q? [Y/n]" in stderr.getvalue()
    assert stdout.getvalue() == ""


def test_an_invalid_default_raises_before_anything_is_asked() -> None:
    stdin, out = io.StringIO("1\n"), io.StringIO()
    with pytest.raises(ValueError, match="not an enabled choice"):
        StdinCollector(stdin, out).collect(req(PI.SELECT, "ap", choices=CHOICES))
    assert out.getvalue() == ""
    assert stdin.read() == "1\n"


def test_is_a_collector_and_not_a_surface() -> None:
    collector = StdinCollector()
    assert isinstance(collector, PromptCollector)
    assert not isinstance(collector, Surface)


def test_no_process_wide_collector_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(StdinCollector, "is_available", staticmethod(lambda: True))
    first = stdin_collector.get_stdin_collector()
    second = stdin_collector.get_stdin_collector()
    assert first is not None and second is not None
    assert first is not second
    assert not hasattr(stdin_collector, "_STDIN_COLLECTOR")
