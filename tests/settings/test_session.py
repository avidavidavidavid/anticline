"""Tests for ``anticline.settings.session``: selected presets plus unsaved edits."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from anticline.settings import BUILTIN_CATALOG, LayerKind, Scope, SettingError
from anticline.settings.library import (
    PresetLibrary,
    load_preset_library,
    save_user_preset,
)
from anticline.settings.session import KIND_FOR_SCOPE, SettingsSession

CAT = BUILTIN_CATALOG
M, F, P = LayerKind.MACHINE, LayerKind.FILAMENT, LayerKind.PROCESS
# The initial selection is session.DEFAULT_PRESETS (A1 mini / Generic PLA), not the
# first name: "Generic ASA" sorts before "Generic PLA" since the Qidi Plus 4 work.
BUILTIN_NAMES = {
    "machine": "Bambu Lab A1 mini 0.4 nozzle",
    "filament": "Generic PLA",
    "process": "0.20mm Standard",
}
# One key per scope (all with a default that differs from the test values).
K_M, K_F, K_P = "z_hop_mm", "nozzle_temp_c", "wall_loops"


def add_user_preset(user: Path, kind: str, name: str, values: dict[str, object]) -> None:
    folder = user / "presets" / kind
    folder.mkdir(parents=True, exist_ok=True)
    doc = {"schema_version": 1, "name": name, "kind": kind, "values": values}
    (folder / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture
def lib() -> PresetLibrary:
    return load_preset_library(CAT, None)


@pytest.fixture
def s(lib: PresetLibrary) -> SettingsSession:
    return SettingsSession(CAT, lib)


def test_kind_for_scope() -> None:
    assert KIND_FOR_SCOPE[Scope.MACHINE] is M
    assert KIND_FOR_SCOPE[Scope.FILAMENT] is F
    assert KIND_FOR_SCOPE[Scope.PROCESS] is P


def test_initial_selection_is_builtins(s: SettingsSession) -> None:
    assert s.selected_names() == BUILTIN_NAMES
    for kind in (M, F, P):
        assert s.selected(kind) == BUILTIN_NAMES[kind.value]
        assert s.edits(kind) == {}


def test_initial_selection_remembered_names(tmp_path: Path) -> None:
    add_user_preset(tmp_path, "filament", "Mine", {K_F: 210.0})
    lib = load_preset_library(CAT, tmp_path)
    sess = SettingsSession(CAT, lib, {"filament": "Mine"})
    assert sess.selected(F) == "Mine"
    assert sess.value(K_F) == 210.0
    assert sess.preset_value(K_F) == 210.0
    assert not sess.is_modified(K_F)


def test_unknown_remembered_names_fall_back(lib: PresetLibrary) -> None:
    sess = SettingsSession(CAT, lib, {"filament": "Gone", "process": "Nope", "bogus": "x"})
    assert sess.selected_names() == BUILTIN_NAMES


def test_remembered_name_of_wrong_kind_falls_back(tmp_path: Path) -> None:
    add_user_preset(tmp_path, "filament", "Mine", {})
    lib = load_preset_library(CAT, tmp_path)
    sess = SettingsSession(CAT, lib, {"process": "Mine"})
    assert sess.selected(P) == "0.20mm Standard"


def test_resolved_covers_catalog_with_defaults(s: SettingsSession) -> None:
    # Generic PLA carries the catalog defaults; Generic ASA overrides several of them.
    s.select(F, "Generic PLA")
    r = s.resolved()
    assert set(r.values) == set(CAT)
    for key, default in CAT.defaults().items():
        assert r[key] == default


def test_set_value_coerces_int_to_float(s: SettingsSession) -> None:
    out = s.set_value(K_F, 215)
    assert out == 215.0
    assert isinstance(out, float)
    assert isinstance(s.value(K_F), float)
    assert s.is_modified(K_F)
    assert s.edits(F) == {K_F: 215.0}


@pytest.mark.parametrize(("key", "val", "kind"), [(K_M, 0.6, M), (K_F, 230.0, F), (K_P, 4, P)])
def test_is_modified_per_scope(s: SettingsSession, key: str, val: object, kind: LayerKind) -> None:
    assert not s.is_modified(key)
    s.set_value(key, val)
    assert s.is_modified(key)
    assert s.value(key) == val
    assert s.edits(kind) == {key: val}
    for other in (M, F, P):
        if other is not kind:
            assert s.edits(other) == {}


def test_setting_back_to_preset_value_clears_edit(s: SettingsSession) -> None:
    default = s.preset_value(K_F)
    s.set_value(K_F, 200.0)
    assert s.is_modified(K_F)
    s.set_value(K_F, default)
    assert not s.is_modified(K_F)
    assert s.edits(F) == {}
    assert s.value(K_F) == default


def test_setting_preset_value_without_prior_edit_records_nothing(s: SettingsSession) -> None:
    s.set_value(K_P, s.preset_value(K_P))
    assert s.edits(P) == {}
    assert not s.is_modified(K_P)


def test_reset_returns_preset_value(s: SettingsSession) -> None:
    default = s.preset_value(K_P)
    s.set_value(K_P, 7)
    assert s.reset(K_P) == default
    assert s.value(K_P) == default
    assert not s.is_modified(K_P)
    # reset of an unedited key is harmless
    assert s.reset(K_P) == default


def test_invalid_value_raises_and_changes_nothing(s: SettingsSession) -> None:
    s.set_value(K_P, 3)
    for bad in (-1, 10_000, "abc", None, 2.5):
        with pytest.raises(SettingError):
            s.set_value(K_P, bad)
    assert s.value(K_P) == 3
    assert s.edits(P) == {K_P: 3}
    with pytest.raises(SettingError):
        s.set_value(K_F, 9999.0)
    assert s.edits(F) == {}


def test_unknown_key_raises_keyerror(s: SettingsSession) -> None:
    with pytest.raises(KeyError):
        s.set_value("no_such_key", 1)


def test_preset_value_unaffected_by_edits(s: SettingsSession) -> None:
    before = dict(s.preset_resolved().values)
    s.set_value(K_F, 201.0)
    s.set_value(K_P, 9)
    assert dict(s.preset_resolved().values) == before
    assert s.preset_value(K_F) == before[K_F]


def test_invariant_is_modified_iff_differs(s: SettingsSession) -> None:
    s.set_value(K_F, 201.0)
    s.set_value(K_M, 1.0)
    s.set_value(K_P, s.preset_value(K_P))
    for key in CAT:
        assert s.is_modified(key) == (s.value(key) != s.preset_value(key))


def test_edits_view_is_read_only(s: SettingsSession) -> None:
    s.set_value(K_P, 5)
    view = s.edits(P)
    with pytest.raises(TypeError):
        view[K_P] = 6  # type: ignore[index]


def test_select_discards_only_that_kind(tmp_path: Path) -> None:
    add_user_preset(tmp_path, "filament", "Other", {K_F: 205.0})
    sess = SettingsSession(CAT, load_preset_library(CAT, tmp_path))
    sess.set_value(K_F, 200.0)
    sess.set_value(K_P, 6)
    sess.set_value(K_M, 1.0)
    sess.select(F, "Other")
    assert sess.selected(F) == "Other"
    assert sess.edits(F) == {}
    assert sess.value(K_F) == 205.0
    assert not sess.is_modified(K_F)
    assert sess.edits(P) == {K_P: 6}
    assert sess.edits(M) == {K_M: 1.0}
    assert sess.value(K_P) == 6


def test_select_changes_reset_target(tmp_path: Path) -> None:
    add_user_preset(tmp_path, "process", "Thick", {K_P: 8})
    sess = SettingsSession(CAT, load_preset_library(CAT, tmp_path))
    sess.select(P, "Thick")
    assert sess.preset_value(K_P) == 8
    sess.set_value(K_P, 2)
    assert sess.reset(K_P) == 8


def test_select_unknown_raises_and_keeps_state(s: SettingsSession) -> None:
    s.set_value(K_P, 6)
    with pytest.raises(KeyError):
        s.select(P, "nope")
    assert s.selected(P) == "0.20mm Standard"
    assert s.edits(P) == {K_P: 6}


def test_as_preset(s: SettingsSession) -> None:
    s.set_value(K_P, 6)
    s.set_value(K_F, 201.0)
    p = s.as_preset(P, "New")
    assert p.name == "New"
    assert p.kind is P
    assert p.inherits == "0.20mm Standard"
    assert p.values == {K_P: 6}
    assert s.as_preset(M, "Empty").values == {}


def test_as_preset_values_are_a_copy(s: SettingsSession) -> None:
    s.set_value(K_P, 6)
    p = s.as_preset(P, "New")
    s.set_value(K_P, 7)
    assert p.values == {K_P: 6}


def test_full_save_flow(tmp_path: Path) -> None:
    lib = load_preset_library(CAT, tmp_path)
    sess = SettingsSession(CAT, lib)
    sess.set_value(K_P, 5)
    sess.set_value("sparse_infill_density_pct", 40)
    preset = sess.as_preset(P, "My Process")
    save_user_preset(preset, tmp_path, CAT, lib)

    lib2 = load_preset_library(CAT, tmp_path)
    assert lib2.errors == ()
    sess.set_library(lib2)
    sess.select(P, "My Process")
    assert sess.value(K_P) == 5
    assert sess.value("sparse_infill_density_pct") == 40.0
    assert sess.preset_value(K_P) == 5
    assert not sess.is_modified(K_P)
    assert not sess.is_modified("sparse_infill_density_pct")
    assert sess.edits(P) == {}
    # inheriting: untouched settings still the built-in defaults
    assert sess.value("top_shell_layers") == CAT.defaults()["top_shell_layers"]
    assert sess.selected_names()["process"] == "My Process"


def test_set_library_keeps_existing_selection(tmp_path: Path) -> None:
    add_user_preset(tmp_path, "process", "Keep", {K_P: 4})
    lib = load_preset_library(CAT, tmp_path)
    sess = SettingsSession(CAT, lib, {"process": "Keep"})
    sess.set_value(K_F, 202.0)
    sess.set_library(load_preset_library(CAT, tmp_path))
    assert sess.selected(P) == "Keep"
    assert sess.value(K_P) == 4
    assert sess.edits(F) == {K_F: 202.0}
    assert sess.value(K_F) == 202.0


def test_set_library_falls_back_when_selection_gone(tmp_path: Path) -> None:
    add_user_preset(tmp_path, "process", "Doomed", {K_P: 4})
    sess = SettingsSession(CAT, load_preset_library(CAT, tmp_path), {"process": "Doomed"})
    assert sess.value(K_P) == 4
    sess.set_library(load_preset_library(CAT, None))
    assert sess.selected(P) == "0.20mm Standard"
    assert sess.value(K_P) == CAT.defaults()[K_P]
    assert sess.preset_value(K_P) == CAT.defaults()[K_P]


def test_set_library_refreshes_changed_preset_values(tmp_path: Path) -> None:
    add_user_preset(tmp_path, "process", "Live", {K_P: 4})
    sess = SettingsSession(CAT, load_preset_library(CAT, tmp_path), {"process": "Live"})
    assert sess.value(K_P) == 4
    add_user_preset(tmp_path, "process", "Live", {K_P: 9})
    sess.set_library(load_preset_library(CAT, tmp_path))
    assert sess.value(K_P) == 9
    assert sess.preset_value(K_P) == 9
