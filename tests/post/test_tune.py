"""Tests for ``anticline.post.tune``: parsing and M1006 generation of the end-of-print tune."""

from __future__ import annotations

import re

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from anticline.post.tune import (
    DEFAULT_END_TUNE,
    TuneError,
    TuneStep,
    parse_tune,
    tune_gcode,
)

ALLOWED = set("0123456789+/ ")
LINE_RE = re.compile(r"^M1006 A\d+ B\d+ L100 C\d+ D\d+ M100 E\d+ F\d+ N100$")


class TestParse:
    def test_default_tune(self) -> None:
        assert parse_tune(DEFAULT_END_TUNE) == [
            TuneStep((37,), 7),
            TuneStep((41,), 7),
            TuneStep((44,), 7),
            TuneStep((49, 44, 41), 28),
        ]

    @pytest.mark.parametrize("text", ["", " ", "   ", "\t"])
    def test_empty_or_whitespace(self, text: str) -> None:
        assert parse_tune(text) == []

    def test_chords_and_rests(self) -> None:
        assert parse_tune("0/5 10+20/6 1+2+3/7") == [
            TuneStep((0,), 5),
            TuneStep((10, 20), 6),
            TuneStep((1, 2, 3), 7),
        ]

    def test_boundaries_ok(self) -> None:
        assert parse_tune("127/200 0/1") == [TuneStep((127,), 200), TuneStep((0,), 1)]
        assert len(parse_tune(" ".join(["37/7"] * 64))) == 64

    @pytest.mark.parametrize(
        "text",
        [
            "128/7",
            "37+128/7",
            "37/0",
            "37/201",
            "1+2+3+4/7",
            " ".join(["37/7"] * 65),
            "C4/7",
            "a",
            "37/7\n41/7",
            "37/7\nG28",
            "37/7;",
            "G1 X0",
            "37/7  41/7",
            "-5/7",
            "37/-7",
            "37",
            "/7",
            "37/",
        ],
    )
    def test_rejects(self, text: str) -> None:
        with pytest.raises(TuneError):
            parse_tune(text)

    def test_non_ascii_digits_refused(self) -> None:
        """Arabic-Indic digits are not in the documented digits-only notation."""
        with pytest.raises(TuneError):
            parse_tune(chr(0x663) + chr(0x667) + "/" + chr(0x667))

    def test_surrounding_whitespace_stripped(self) -> None:
        assert parse_tune("  37/7 \n") == [TuneStep((37,), 7)]

    def test_tune_error_is_value_error(self) -> None:
        assert issubclass(TuneError, ValueError)

    @settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(st.text(alphabet="0123456789+/ ", max_size=120))
    def test_accepted_text_is_in_range(self, text: str) -> None:
        try:
            steps = parse_tune(text)
        except TuneError:
            return
        assert set(text) <= ALLOWED
        assert len(steps) <= 64
        for s in steps:
            assert 1 <= len(s.notes) <= 3
            assert all(0 <= n <= 127 for n in s.notes)
            assert 1 <= s.duration <= 200

    @settings(deadline=None)
    @given(st.text(max_size=60), st.text(min_size=1, max_size=1), st.text(max_size=20))
    def test_foreign_character_refused(self, head: str, ch: str, tail: str) -> None:
        text = head + ch + tail
        # str.strip() removes edge whitespace, so only judge text whose stripped form
        # still contains a disallowed character.
        if set(text.strip()) <= ALLOWED:
            return
        with pytest.raises(TuneError):
            parse_tune(text)


class TestGcode:
    def test_empty(self) -> None:
        assert tune_gcode([]) == []

    def test_frame_and_line_count(self) -> None:
        steps = parse_tune(DEFAULT_END_TUNE)
        lines = tune_gcode(steps)
        m = [ln for ln in lines if ln.startswith("M1006")]
        assert m[0] == "M1006 S1"
        assert m[-1] == "M1006 W"
        assert len(m) == len(steps) + 2

    def test_voices(self) -> None:
        lines = tune_gcode([TuneStep((5,), 7), TuneStep((5, 6), 8), TuneStep((5, 6, 7), 9)])
        notes = [ln for ln in lines if ln.startswith("M1006 A")]
        assert notes[0] == "M1006 A0 B7 L100 C5 D7 M100 E5 F7 N100"
        assert notes[1] == "M1006 A5 B8 L100 C6 D8 M100 E0 F8 N100"
        assert notes[2] == "M1006 A5 B9 L100 C6 D9 M100 E7 F9 N100"

    @settings(deadline=None)
    @given(
        st.lists(
            st.builds(
                TuneStep,
                st.lists(st.integers(0, 127), min_size=1, max_size=3).map(tuple),
                st.integers(1, 200),
            ),
            min_size=1,
            max_size=64,
        )
    )
    def test_only_strict_m1006_lines(self, steps: list[TuneStep]) -> None:
        lines = tune_gcode(steps)
        for ln in lines:
            if ln.startswith(";"):
                assert "\n" not in ln
                continue
            # The fixed wrapper (motors on, wait, start ... play, wait, motors off).
            fixed = ("M17", "M400 S1", "M1006 S1", "M1006 W", "M18 X Y Z")
            assert ln in fixed or LINE_RE.match(ln), ln
        assert sum(bool(LINE_RE.match(ln)) for ln in lines) == len(steps)
