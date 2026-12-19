"""Tests for ``anticline.settings.schema``: definitions and value coercion."""

from __future__ import annotations

import copy
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.settings import Group, Scope, SettingDef, SettingError


def make(default: object, **kw: object) -> SettingDef:
    """Build a SettingDef with boilerplate filled in."""
    args: dict[str, object] = {
        "key": "thing_mm",
        "label": "Thing",
        "help": "Help text.",
        "group": Group.QUALITY,
        "scope": Scope.PROCESS,
        "default": default,
    }
    args.update(kw)
    return SettingDef(**args)  # type: ignore[arg-type]


class TestDefinitionValidation:
    @pytest.mark.parametrize(
        "key", ["", "Thing", "1thing", "thing__mm", "thing_", "_thing", "thing-mm", "thing mm"]
    )
    def test_bad_key(self, key: str) -> None:
        with pytest.raises(ValueError, match="snake_case"):
            make(1.0, key=key)

    @pytest.mark.parametrize("key", ["a", "wall_loops", "a1_b2", "z_hop_mm"])
    def test_good_key(self, key: str) -> None:
        assert make(1.0, key=key).key == key

    def test_blank_label_or_help(self) -> None:
        with pytest.raises(ValueError, match="label and help"):
            make(1.0, label="")
        with pytest.raises(ValueError, match="label and help"):
            make(1.0, help="")

    def test_bounds_on_bool(self) -> None:
        with pytest.raises(ValueError, match="numeric"):
            make(True, minimum=0.0)

    def test_bounds_on_text(self) -> None:
        with pytest.raises(ValueError, match="numeric"):
            make("a", choices=("a",), maximum=1.0)

    def test_min_greater_than_max(self) -> None:
        with pytest.raises(ValueError, match="minimum"):
            make(1.0, minimum=2.0, maximum=1.0)

    def test_min_equal_max_allowed(self) -> None:
        d = make(1.0, minimum=1.0, maximum=1.0)
        assert d.coerce(1.0) == 1.0

    def test_text_without_choices(self) -> None:
        with pytest.raises(ValueError, match="choices"):
            make("a")

    @pytest.mark.parametrize("default", [1, 1.0, True])
    def test_choices_on_non_text(self, default: object) -> None:
        with pytest.raises(ValueError, match="choices"):
            make(default, choices=("a",))

    def test_default_below_minimum(self) -> None:
        with pytest.raises(SettingError, match="at least"):
            make(0.5, minimum=1.0)

    def test_default_above_maximum(self) -> None:
        with pytest.raises(SettingError, match="at most"):
            make(5, maximum=4)

    def test_default_not_in_choices(self) -> None:
        with pytest.raises(SettingError, match="one of"):
            make("c", choices=("a", "b"))

    def test_default_on_bound_allowed(self) -> None:
        make(1.0, minimum=1.0, maximum=1.0)

    def test_frozen(self) -> None:
        d = make(1.0)
        with pytest.raises(AttributeError):
            d.key = "other"  # type: ignore[misc]

    @pytest.mark.parametrize(
        ("default", "expected"),
        [(True, bool), (3, int), (3.0, float)],
    )
    def test_value_type(self, default: object, expected: type) -> None:
        assert make(default).value_type is expected

    def test_value_type_text(self) -> None:
        assert make("a", choices=("a",)).value_type is str


class TestCoerce:
    def test_bool_accepts_bool_only(self) -> None:
        d = make(True)
        assert d.coerce(False) is False
        for bad in (0, 1, "true", None, 1.0):
            with pytest.raises(SettingError):
                d.coerce(bad)

    @pytest.mark.parametrize("default", [1, 1.0])
    def test_bool_never_a_number(self, default: object) -> None:
        d = make(default)
        for bad in (True, False):
            with pytest.raises(SettingError):
                d.coerce(bad)

    def test_int_accepted_for_float_and_converted(self) -> None:
        out = make(1.0).coerce(3)
        assert out == 3.0
        assert isinstance(out, float)
        assert not isinstance(out, bool)

    def test_float_rejected_for_int(self) -> None:
        d = make(1)
        for bad in (2.0, 2.5):
            with pytest.raises(SettingError):
                d.coerce(bad)

    def test_int_returned_for_int(self) -> None:
        out = make(1).coerce(7)
        assert out == 7
        assert type(out) is int

    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
    def test_non_finite_rejected(self, bad: float) -> None:
        with pytest.raises(SettingError):
            make(1.0).coerce(bad)

    @pytest.mark.parametrize("bad", ["1", None, [1], {"a": 1}, b"1"])
    def test_non_number_rejected(self, bad: object) -> None:
        for d in (make(1.0), make(1)):
            with pytest.raises(SettingError):
                d.coerce(bad)

    def test_bounds_inclusive(self) -> None:
        d = make(1.0, minimum=0.5, maximum=2.0)
        assert d.coerce(0.5) == 0.5
        assert d.coerce(2.0) == 2.0
        assert d.coerce(2) == 2.0
        with pytest.raises(SettingError):
            d.coerce(0.4999)
        with pytest.raises(SettingError):
            d.coerce(2.0001)

    def test_int_bounds_inclusive(self) -> None:
        d = make(2, minimum=0, maximum=4)
        assert d.coerce(0) == 0
        assert d.coerce(4) == 4
        with pytest.raises(SettingError):
            d.coerce(-1)
        with pytest.raises(SettingError):
            d.coerce(5)

    def test_one_sided_bounds(self) -> None:
        d = make(1.0, minimum=0.0)
        assert d.coerce(1e12) == 1e12
        with pytest.raises(SettingError):
            d.coerce(-1e-9)
        e = make(1.0, maximum=5.0)
        assert e.coerce(-1e12) == -1e12

    def test_choices_enforced(self) -> None:
        d = make("a", choices=("a", "b"))
        assert d.coerce("b") == "b"
        for bad in ("c", "A", "", 1, None, True):
            with pytest.raises(SettingError):
                d.coerce(bad)

    def test_json_path_in_error(self) -> None:
        d = make(1.0, minimum=0.0)
        with pytest.raises(SettingError) as ei:
            d.coerce(-1.0, json_path="$.values.thing_mm")
        assert ei.value.json_path == "$.values.thing_mm"
        assert "$.values.thing_mm" in str(ei.value)

    def test_default_json_path(self) -> None:
        with pytest.raises(SettingError) as ei:
            make(1.0).coerce("x")
        assert ei.value.json_path == "$"

    def test_setting_error_is_value_error(self) -> None:
        assert issubclass(SettingError, ValueError)

    def test_huge_int_for_float_setting_is_setting_error(self) -> None:
        # An integer beyond float range must be reported as a SettingError, not leak
        # an OverflowError from the float conversion (SEC-006).
        with pytest.raises(SettingError, match="finite"):
            make(1.0).coerce(10**400)

    def test_int_too_long_to_print_is_setting_error(self) -> None:
        # repr() of an int over Python's 4300-digit limit raises ValueError; the
        # error message must summarize it instead (SEC-006).
        with pytest.raises(SettingError, match="digits"):
            make(1, minimum=0, maximum=10).coerce(10**5000)
        with pytest.raises(SettingError, match="digits"):
            make(1.0).coerce(10**5000)

    def test_long_bad_string_is_truncated_in_message(self) -> None:
        with pytest.raises(SettingError) as info:
            make("a", choices=("a", "b")).coerce("x" * 100_000)
        assert len(str(info.value)) < 300

    @given(st.floats(allow_nan=False, allow_infinity=False, min_value=-1e6, max_value=1e6))
    def test_idempotent_float(self, v: float) -> None:
        d = make(1.0, minimum=-1e5, maximum=1e5)
        try:
            once = d.coerce(v)
        except SettingError:
            return
        assert d.coerce(once) == once
        assert type(d.coerce(once)) is type(once)

    @given(st.integers(min_value=-(10**6), max_value=10**6))
    def test_idempotent_int_and_float_setting(self, v: int) -> None:
        di = make(0, minimum=-1000, maximum=1000)
        df = make(0.0, minimum=-1000.0, maximum=1000.0)
        for d in (di, df):
            try:
                once = d.coerce(v)
            except SettingError:
                continue
            assert d.coerce(once) == once

    @given(st.sampled_from(["a", "b", "c"]))
    def test_idempotent_choice(self, v: str) -> None:
        d = make("a", choices=("a", "b"))
        try:
            once = d.coerce(v)
        except SettingError:
            return
        assert d.coerce(once) == once


class TestChoiceLabels:
    def test_label_for_uses_labels(self) -> None:
        d = make(
            "blend_to_flat",
            choices=("blend_to_flat", "continue"),
            choice_labels=("Blend to flat", "Continue"),
        )
        assert d.label_for("blend_to_flat") == "Blend to flat"
        assert d.label_for("continue") == "Continue"

    def test_label_for_without_labels_shows_value(self) -> None:
        assert make("a", choices=("a", "b")).label_for("b") == "b"

    def test_label_for_unknown_choice(self) -> None:
        with pytest.raises(KeyError):
            make("a", choices=("a", "b")).label_for("c")

    @pytest.mark.parametrize("labels", [("A",), ("A", "B", "C"), ("A", "")])
    def test_labels_must_match_choices(self, labels: tuple[str, ...]) -> None:
        with pytest.raises(ValueError, match="choice_labels"):
            make("a", choices=("a", "b"), choice_labels=labels)

    def test_duplicate_choices_rejected(self) -> None:
        with pytest.raises(ValueError, match="duplicate"):
            make("a", choices=("a", "a"))


class TestErrorCopy:
    def test_setting_error_survives_copy(self) -> None:
        # copy uses the same __reduce__ hook that multiprocessing's pickling uses.
        err = SettingError("$.values.wall_loops", "bad")
        for clone in (copy.copy(err), copy.deepcopy(err)):
            assert isinstance(clone, SettingError)
            assert (clone.json_path, clone.message, str(clone)) == (err.json_path, "bad", str(err))
