"""Multi-line text settings (machine start/end G-code): limits, refusals, catalog entries."""

from __future__ import annotations

import pytest

from anticline.settings.catalog import BUILTIN_CATALOG, GCODE_TEXT_PATTERN, MACHINE_GCODE_KEYS
from anticline.settings.schema import (
    MAX_MULTILINE_CHARS,
    Group,
    Scope,
    SettingDef,
    SettingError,
)

KEYS = ("machine_start_gcode", "machine_end_gcode", "machine_end_handshake_gcode")


def _def(**kw: object) -> SettingDef:
    base: dict[str, object] = {
        "key": "demo_text",
        "label": "Demo",
        "help": "Demo text.",
        "group": Group.MACHINE_GCODE,
        "scope": Scope.MACHINE,
        "default": "",
        "pattern": GCODE_TEXT_PATTERN,
        "multiline": True,
    }
    base.update(kw)
    return SettingDef(**base)  # type: ignore[arg-type]


def test_accepts_a_long_gcode_with_tabs_and_crlf() -> None:
    text = "\r\n".join(f"G1 X{i % 10}\tY1" for i in range(5000))
    assert len(text) < MAX_MULTILINE_CHARS
    assert _def().coerce(text) == text


def test_accepts_lf_and_empty() -> None:
    d = _def()
    assert d.coerce("") == ""
    assert d.coerce("G28\nM104 S200\n") == "G28\nM104 S200\n"


def test_limit_is_exact() -> None:
    d = _def()
    assert d.coerce("a" * MAX_MULTILINE_CHARS) == "a" * MAX_MULTILINE_CHARS
    with pytest.raises(SettingError):
        d.coerce("a" * (MAX_MULTILINE_CHARS + 1))
    assert MAX_MULTILINE_CHARS == 65536


@pytest.mark.parametrize("bad", ["G28\x1b[31m", "G28\x00", "G28\x7f", "G28\x08"])
def test_control_characters_are_refused(bad: str) -> None:
    with pytest.raises(SettingError):
        _def().coerce(bad)


def test_non_text_is_refused() -> None:
    with pytest.raises(SettingError):
        _def().coerce(5)


@pytest.mark.parametrize("secret", ["SECRETGCODE\x1b[31m", "SECRETGCODE\x00", "x" * 65537])
def test_error_never_echoes_the_value(secret: str) -> None:
    with pytest.raises(SettingError) as info:
        _def().coerce(secret)
    assert "SECRETGCODE" not in str(info.value)
    assert "SECRETGCODE" not in info.value.message
    assert "x" * 50 not in info.value.message
    assert "\x1b" not in info.value.message


def test_single_line_text_still_limited_to_400() -> None:
    d = _def(multiline=False)
    with pytest.raises(SettingError):
        d.coerce("a" * 401)


@pytest.mark.parametrize("kw", [{"pattern": ""}, {"default": 1, "pattern": ""}, {"default": 1}])
def test_multiline_needs_free_text(kw: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="setting"):
        _def(**kw)


def test_multiline_with_choices_is_refused() -> None:
    with pytest.raises(ValueError, match="setting"):
        _def(pattern="", choices=("a", "b"), default="a")


def test_gcode_pattern_allows_tab_lf_cr_only() -> None:
    import re

    assert re.fullmatch(GCODE_TEXT_PATTERN, "a\tb\nc\rd")
    for code in (0x00, 0x1B, 0x7F, 0x0B, 0x0C):
        assert not re.fullmatch(GCODE_TEXT_PATTERN, f"a{chr(code)}b")


def test_machine_gcode_keys() -> None:
    assert frozenset(KEYS) == MACHINE_GCODE_KEYS


@pytest.mark.parametrize("key", KEYS)
def test_catalog_entries(key: str) -> None:
    d = BUILTIN_CATALOG[key]
    assert d.scope is Scope.MACHINE
    assert d.group is Group.MACHINE_GCODE
    assert d.default == ""
    assert d.multiline
    assert d.value_type is str
