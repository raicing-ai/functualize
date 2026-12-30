"""Old input never reaches a screen; new input always can."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from functualize.ui._session.input_gate import QUIET, InputGate, Kind

F2 = b"\x1bOQ"
START = b"\x1b[200~"
END = b"\x1b[201~"


class Typist:
    """Feeds a gate, whole or byte by byte, with a clock of its own."""

    def __init__(self, by_byte: bool = False) -> None:
        self.gate = InputGate()
        self.now = 100.0
        self.by_byte = by_byte
        self.out = b""
        self.kinds: list[Kind] = []

    def _take(self, tokens) -> None:
        for token in tokens:
            self.out += token.data
            if token.kind is not Kind.PASS:
                self.kinds.append(token.kind)

    def send(self, data: bytes) -> Typist:
        parts = [bytes([b]) for b in data] if self.by_byte else [data]
        for part in parts:
            self.now += 0.0001
            self._take(self.gate.feed(part, self.now))
        return self

    def wait(self, seconds: float = QUIET * 2) -> Typist:
        self.now += seconds
        self._take(self.gate.tick(self.now))
        return self

    def type(self, *keys: bytes) -> Typist:
        """Keys from a person: one at a time."""
        for key in keys:
            self.wait().send(key).wait()
        return self

    def gap(self, data: bytes = b"") -> Typist:
        self.gate.begin_gap()
        self.send(data)
        return self

    def ready(self) -> Typist:
        self.gate.screen_ready()
        return self


@pytest.fixture(params=[False, True], ids=["whole", "byte-by-byte"])
def typist(request) -> Typist:
    return Typist(request.param)


class TestNothingArrived:
    def test_a_key_passes_at_once(self, typist):
        typist.gap().ready().send(b"y")
        assert not typist.gate.locked
        assert typist.out == b"y"

    @pytest.mark.parametrize(
        "data",
        [
            b"yes\r",
            "é日😀".encode(),
            b"\x1b[A\x1bOP\x1b[1;5C\x1b[3~\x1b[[A",
            START + b"a\x03b\x14c" + END + b"\r",
            b"\x1b[<0;3;4M\x1b[?2026;1$y",
            F2 + b"x",
        ],
    )
    def test_everything_passes_unchanged(self, typist, data):
        assert typist.send(data).wait().out == data
        assert typist.kinds == []

    def test_escape_alone_passes_after_a_moment(self, typist):
        typist.send(b"\x1b")
        assert typist.out == b""
        assert typist.wait().out == b"\x1b"


class TestKeysInTheGap:
    @pytest.mark.parametrize("data", [b"y", b"yes\r", F2, F2 + b"yes\r", b"\x1b[A"])
    def test_are_dropped_and_lock(self, typist, data):
        typist.gap(data).ready()
        assert typist.gate.locked
        assert typist.wait(3).send(b"no\r").out == b""
        typist.send(F2)
        assert not typist.gate.locked
        assert typist.send(b"yes\r").out == b"yes\r"

    def test_time_never_unlocks(self, typist):
        assert typist.gap(b"y").ready().wait(10_000).gate.locked

    @pytest.mark.parametrize(
        "f2",
        [
            F2,
            b"\x1b[12~",
            b"\x1b[[B",
            b"\x1b[Q",
            b"\x1b[1Q",
            b"\x1b[1;1Q",
            b"\x1b[1;1:1Q",
        ],
    )
    def test_every_form_of_the_unlock_key(self, typist, f2):
        assert not typist.gap(b"y").ready().send(f2).gate.locked

    def test_a_second_change_keeps_the_lock(self, typist):
        assert typist.gap(b"y").ready().gap().ready().gate.locked

    def test_the_screen_key_does_nothing_while_locked(self, typist):
        assert typist.gap(b"y").ready().send(b"\x14").kinds == []


class TestReplies:
    REPLIES = (
        b"\x1b[?2026;1$y",
        b"\x1b[12;40R",
        b"\x1b[?62;22c",
        b"\x1b[?1u",
        b"\x1b[I",
        b"\x1b[<0;3;4M",
    )

    @pytest.mark.parametrize("reply", REPLIES)
    def test_never_lock(self, typist, reply):
        typist.gap(reply).ready()
        assert not typist.gate.locked
        assert typist.out == b""

    @pytest.mark.parametrize("reply", REPLIES)
    def test_between_two_halves_of_an_old_key(self, reply):
        typist = Typist().gap(b"\x1b[").ready()
        assert typist.send(reply).gate.locked
        typist.send(b"A")
        assert not typist.gate.locked
        assert typist.out in (b"", reply)

    def test_an_old_half_reply_unlocks_when_it_ends(self, typist):
        typist.gap(b"\x1b[?20").ready()
        assert typist.gate.locked
        assert not typist.send(b"26;1$y").gate.locked

    def test_a_click_does_nothing_while_locked(self, typist):
        assert typist.gap(b"y").ready().send(b"\x1b[<0;3;4M").out == b""


class TestPastes:
    @pytest.mark.parametrize("pause", [0.0, 3.0])
    @pytest.mark.parametrize("cut", range(1, 6 + 4 + 6))
    def test_a_cut_paste_unlocks_at_its_end(self, typist, pause, cut):
        paste = START + b"yes\r" + END
        typist.gap(paste[:cut]).ready()
        assert typist.gate.locked
        typist.wait(pause).send(paste[cut:])
        assert not typist.gate.locked
        assert typist.out == b""
        assert typist.send(b"y").out == b"y"

    def test_a_whole_paste_locks(self, typist):
        typist.gap(START + b"yes\r" + END).ready()
        assert typist.gate.locked
        assert not typist.send(F2).gate.locked

    def test_keys_before_a_cut_paste_need_the_key(self, typist):
        typist.gap(b"y" + START + b"es").ready().send(b"\r" + END)
        assert typist.gate.locked
        assert not typist.send(F2).gate.locked

    def test_a_paste_that_began_before_the_gap(self, typist):
        typist.send(START + b"ye").gap().ready()
        assert typist.gate.locked
        typist.send(b"s\r" + END)
        assert typist.out == START + b"ye"

    def test_the_rest_after_the_unlock_key_is_dropped(self, typist):
        typist.gap(START + b"ye").ready().type(F2)
        assert not typist.gate.locked
        assert typist.wait(3).send(b"s\r" + END).wait().out == b""
        assert typist.send(b"yes\r").out == b"yes\r"

    def test_a_rest_that_pauses_is_dropped_too(self, typist):
        typist.gap(START + b"ye").ready().type(F2)
        typist.send(b"s, all of it\r").wait(1).send(b"yes\r" + END)
        assert typist.wait().out == b""

    def test_a_paste_that_never_ends(self, typist):
        typist.gap(START + b"ye").ready().type(F2, b"y", b"e", b"s", b"\r")
        assert typist.out == b"yes\r"

    def test_a_new_paste_after_one_that_never_ended(self, typist):
        typist.gap(START + b"ye").ready().type(F2)
        new = START + b"new" + END
        assert typist.send(new).out == new

    def test_a_second_change_after_the_unlock_key(self, typist):
        typist.gap(START + b"ye").ready().type(F2)
        typist.gap(b"y").wait().ready()
        assert typist.gate.locked
        typist.type(F2)
        assert not typist.gate.locked
        assert typist.type(b"n").out == b"n"


class TestHalfKeys:
    @pytest.mark.parametrize(
        ("half", "rest"),
        [
            (b"\x1b", b"[A"),
            (b"\x1b[", b"A"),
            (b"\xe6\x97", b"\xa5"),
            (b"\x1b[1;5", b"C"),
        ],
    )
    def test_unlock_when_they_end(self, typist, half, rest):
        typist.gap(half).ready()
        assert typist.gate.locked
        assert not typist.wait(3).send(rest).gate.locked
        assert typist.out == b""
        assert typist.send(b"y").out == b"y"

    def test_the_unlock_key_after_half_a_key(self, typist):
        assert not typist.gap(b"\x1b[").ready().send(F2).gate.locked


class TestInterrupt:
    @pytest.mark.parametrize("press", [b"\x03", b"\x1b[99;5u", b"\x1b[99;69u"])
    def test_counts_everywhere(self, typist, press):
        typist.send(press).gap(press).ready().send(press)
        assert typist.kinds == [Kind.INTERRUPT] * 3
        assert not typist.gate.locked
        typist.gap(b"y").ready().send(press)
        assert len(typist.kinds) == 4
        assert typist.gate.locked

    def test_counts_every_press_of_a_held_key(self, typist):
        assert typist.send(b"\x03" * 5).kinds == [Kind.INTERRUPT] * 5

    def test_does_not_count_in_a_paste(self, typist):
        typist.send(START + b"\x03" + END).gap(START + b"\x03").ready()
        assert typist.send(b"\x03" + END).kinds == []

    def test_counts_after_half_a_key(self, typist):
        assert typist.gap(b"\x1b[").ready().send(b"\x03").kinds == [Kind.INTERRUPT]

    def test_counts_after_the_unlock_key_in_a_paste(self, typist):
        typist.gap(START + b"y").ready().type(F2).send(b"\x03")
        assert typist.kinds == [Kind.INTERRUPT]


@pytest.mark.parametrize("press", [b"\x14", b"\x1b[116;5u", b"\x1b[116;133u"])
def test_the_screen_key(typist, press):
    assert typist.send(b"a" + press + b"b").kinds == [Kind.SWITCH]
    assert typist.out == b"a"
    assert typist.ready().gate.locked


PIECES = st.sampled_from(
    [b"y", b"\r", START, END, b"\x1b", b"[", b"\x1b[", b"\xe6", b"\x97", F2, b"\x03"]
    + [b"\x1b[?1u", b"\x1b[<0;1;1M", b"2", b"~", b"\x14"]
)


@settings(max_examples=600, deadline=None)
@given(before=st.lists(PIECES), by_byte=st.booleans())
def test_no_old_byte_comes_out_and_a_new_key_does(before, by_byte):
    typist = Typist(by_byte).gap(b"".join(before)).wait().ready().wait(5)
    assert typist.out == b""
    typist.type(F2)
    if typist.gate.locked:  # it ended half an old key
        typist.type(F2)
    typist.out = b""
    assert not typist.gate.locked
    assert typist.type(b"y").out == b"y"


@settings(max_examples=600, deadline=None)
@given(old=st.binary(max_size=30).filter(lambda b: b"\x1b" not in b), data=st.data())
def test_no_byte_of_a_cut_paste_comes_out(old, data):
    paste = START + old + END
    cut = data.draw(st.integers(1, len(paste) - 1))
    typist = Typist(data.draw(st.booleans())).gap(paste[:cut]).ready()
    typist.send(paste[cut:])
    assert typist.out == b""
    assert typist.type(b"y").out == b"y"
