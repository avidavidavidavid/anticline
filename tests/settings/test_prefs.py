"""Tests for ``anticline.settings.prefs``: per-user preferences file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from anticline.settings import BUILTIN_CATALOG
from anticline.settings.prefs import (
    MAX_PREFS_BYTES,
    PREFS_FILE,
    PREFS_SCHEMA_VERSION,
    PrefsFileError,
    UserPrefs,
    decode_prefs,
    load_prefs,
    pinned_keys,
    save_prefs,
    selected_presets,
    with_pins,
)

CAT = BUILTIN_CATALOG


def test_defaults() -> None:
    p = UserPrefs()
    assert p.schema_version == PREFS_SCHEMA_VERSION
    assert p.pinned is None
    assert p.advanced is False
    assert p.presets == {}


def test_pinned_none_gives_catalog_defaults() -> None:
    assert pinned_keys(UserPrefs(), CAT) == CAT.default_pins()


def test_explicit_pins_drop_unknown_keys() -> None:
    p = UserPrefs(pinned=("wall_loops", "no_such_setting_xyz"))
    assert pinned_keys(p, CAT) == frozenset({"wall_loops"})


def test_empty_explicit_pins_means_none_pinned() -> None:
    assert pinned_keys(UserPrefs(pinned=()), CAT) == frozenset()


def test_with_pins_sorts_and_keeps_other_fields() -> None:
    base = UserPrefs(advanced=True, presets={"process": "X"})
    out = with_pins(base, frozenset({"wall_loops", "layer_height_mm", "bed_temp_c"}))
    assert out.pinned == ("bed_temp_c", "layer_height_mm", "wall_loops")
    assert out.advanced is True
    assert out.presets == {"process": "X"}
    assert base.pinned is None  # original untouched


def test_selected_presets_is_a_copy() -> None:
    p = UserPrefs(presets={"machine": "M"})
    view = selected_presets(p)
    assert dict(view) == {"machine": "M"}


def test_save_load_round_trip_creates_folder(tmp_path: Path) -> None:
    folder = tmp_path / "a" / "b"
    prefs = UserPrefs(pinned=("wall_loops",), advanced=True, presets={"filament": "Generic PLA"})
    path = save_prefs(prefs, folder)
    assert path == folder / PREFS_FILE
    assert path.is_file()
    loaded, warnings = load_prefs(folder)
    assert warnings == ()
    assert loaded == prefs


def test_save_resets_schema_version(tmp_path: Path) -> None:
    save_prefs(UserPrefs(schema_version=1), tmp_path)
    loaded, _ = load_prefs(tmp_path)
    assert loaded.schema_version == PREFS_SCHEMA_VERSION


def test_load_none_dir_gives_defaults() -> None:
    assert load_prefs(None) == (UserPrefs(), ())


def test_missing_file_gives_defaults_without_warning(tmp_path: Path) -> None:
    assert load_prefs(tmp_path) == (UserPrefs(), ())
    assert load_prefs(tmp_path / "nonexistent") == (UserPrefs(), ())


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"",
        json.dumps({"schema_version": 1, "bogus_field": 1}).encode(),
        json.dumps({"schema_version": PREFS_SCHEMA_VERSION + 1}).encode(),
        json.dumps({"schema_version": 0}).encode(),
        json.dumps({"schema_version": 1, "advanced": "yes"}).encode(),
        b"x" * (MAX_PREFS_BYTES + 1),
        b"[" * 100000,
    ],
    ids=[
        "bad-json",
        "empty",
        "unknown-field",
        "newer-schema",
        "schema-zero",
        "wrong-type",
        "oversize",
        "deeply-nested",
    ],
)
def test_invalid_file_gives_defaults_one_warning_and_is_kept_aside(
    tmp_path: Path, content: bytes
) -> None:
    # SEC-012: the broken file is renamed so the next save cannot overwrite it.
    path = tmp_path / PREFS_FILE
    path.write_bytes(content)
    prefs, warnings = load_prefs(tmp_path)
    assert prefs == UserPrefs()
    assert len(warnings) == 1
    assert "prefs.json.bad" in warnings[0]
    assert not path.exists()
    assert (tmp_path / (PREFS_FILE + ".bad")).read_bytes() == content


def test_decode_prefs_raises_on_bad_data() -> None:
    with pytest.raises(PrefsFileError):
        decode_prefs(b"nope")
    with pytest.raises(PrefsFileError):
        decode_prefs(b"x" * (MAX_PREFS_BYTES + 1))
    with pytest.raises(PrefsFileError):
        decode_prefs(json.dumps({"schema_version": 99}).encode(), source="mem")


def test_decode_prefs_preserves_extensions() -> None:
    p = decode_prefs(json.dumps({"schema_version": 1, "extensions": {"k": [1, 2]}}).encode())
    assert p.extensions == {"k": [1, 2]}


def test_save_into_a_file_path_raises(tmp_path: Path) -> None:
    blocker = tmp_path / "iam_a_file"
    blocker.write_text("x")
    with pytest.raises(PrefsFileError):
        save_prefs(UserPrefs(), blocker)
    assert blocker.read_text() == "x"


def test_save_overwrites_existing(tmp_path: Path) -> None:
    save_prefs(UserPrefs(advanced=True), tmp_path)
    save_prefs(UserPrefs(advanced=False), tmp_path)
    assert load_prefs(tmp_path)[0].advanced is False
