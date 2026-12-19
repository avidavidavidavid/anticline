"""Tests for pattern-limited free-text settings and the ``end_tune`` setting."""

from __future__ import annotations

import pytest

from anticline.post.tune import DEFAULT_END_TUNE, TUNE_PATTERN
from anticline.settings import BUILTIN_CATALOG, Group, LayerKind, Scope, SettingDef, SettingError
from anticline.settings.presets import validate_values
from anticline.settings.schema import MAX_TEXT_CHARS


def _def(**kw: object) -> SettingDef:
    args: dict[str, object] = {
        "key": "note_text",
        "label": "Note",
        "help": "Help.",
        "group": Group.QUALITY,
        "scope": Scope.PROCESS,
        "default": "abc",
    }
    args.update(kw)
    return SettingDef(**args)  # type: ignore[arg-type]


class TestDefinition:
    def test_pattern_alone_is_valid(self) -> None:
        assert _def(pattern=r"[a-z]+").pattern == r"[a-z]+"

    def test_neither_choices_nor_pattern(self) -> None:
        with pytest.raises(ValueError, match="pattern"):
            _def()

    def test_both_choices_and_pattern(self) -> None:
        with pytest.raises(ValueError, match="not both"):
            _def(choices=("abc",), pattern=r"[a-z]+")


class TestCoerce:
    def test_matching_value(self) -> None:
        assert _def(pattern=r"[a-z]+").coerce("hello") == "hello"

    @pytest.mark.parametrize("bad", ["HELLO", "", "abc1", "abc\n"])
    def test_non_matching(self, bad: str) -> None:
        with pytest.raises(SettingError):
            _def(pattern=r"[a-z]+").coerce(bad)

    @pytest.mark.parametrize("bad", [5, 1.5, True, None, ["abc"]])
    def test_non_str(self, bad: object) -> None:
        with pytest.raises(SettingError):
            _def(pattern=r"[a-z]+").coerce(bad)

    def test_over_length_cap(self) -> None:
        d = _def(pattern=r"a*", default="a")
        assert d.coerce("a" * MAX_TEXT_CHARS) == "a" * MAX_TEXT_CHARS
        with pytest.raises(SettingError):
            d.coerce("a" * (MAX_TEXT_CHARS + 1))

    def test_error_carries_json_path(self) -> None:
        with pytest.raises(SettingError) as ei:
            _def(pattern=r"[a-z]+").coerce("1", json_path="$.values.note_text")
        assert ei.value.json_path == "$.values.note_text"


class TestEndTune:
    def test_in_catalog_with_machine_scope(self) -> None:
        d = BUILTIN_CATALOG["end_tune"]
        assert d.scope is Scope.MACHINE
        assert d.value_type is str
        assert d.pattern == TUNE_PATTERN
        assert d.default == DEFAULT_END_TUNE

    @pytest.mark.parametrize("tune", ["", "37/7", DEFAULT_END_TUNE, "1+2+3/4 0/9"])
    def test_good_tunes_accepted(self, tune: str) -> None:
        got = validate_values(LayerKind.MACHINE, {"end_tune": tune}, BUILTIN_CATALOG)
        assert got == {"end_tune": tune}

    @pytest.mark.parametrize(
        "bad", ["37/7\nG28", "M112", "37/7;G28", "37/7\n", "37/7  41/7", "1+2+3+4/5", 5]
    )
    def test_malicious_tunes_refused(self, bad: object) -> None:
        with pytest.raises(SettingError) as ei:
            validate_values(LayerKind.MACHINE, {"end_tune": bad}, BUILTIN_CATALOG)
        assert ei.value.json_path == "$.values.end_tune"

    def test_not_allowed_in_process_preset(self) -> None:
        with pytest.raises(SettingError):
            validate_values(LayerKind.PROCESS, {"end_tune": "37/7"}, BUILTIN_CATALOG)
