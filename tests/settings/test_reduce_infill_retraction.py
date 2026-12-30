"""``reduce_infill_retraction``: a filament setting, on by default, kept in user presets."""

from __future__ import annotations

from pathlib import Path

import pytest

from anticline.post.bambu import PostSettings
from anticline.settings import BUILTIN_CATALOG, PRESET_SCHEMA_VERSION, LayerKind, Preset
from anticline.settings.library import load_preset_library, save_user_preset
from anticline.settings.schema import Group, Scope, SettingError
from anticline.settings.session import SettingsSession
from anticline.slicing.planner import SliceSettings

KEY = "reduce_infill_retraction"


def preset(name: str, **values: bool | int | float | str) -> Preset:
    return Preset(
        schema_version=PRESET_SCHEMA_VERSION,
        name=name,
        kind=LayerKind.FILAMENT,
        inherits="Generic PLA",
        values=dict(values),
    )


def test_the_setting_is_a_filament_setting_in_the_retraction_group_on_by_default() -> None:
    definition = BUILTIN_CATALOG[KEY]
    assert definition.scope is Scope.FILAMENT
    assert definition.group is Group.RETRACTION
    assert definition.default is True
    assert definition.label
    assert "PETG" in definition.help


def test_a_fresh_session_has_it_on_for_both_users_of_it() -> None:
    session = SettingsSession(BUILTIN_CATALOG, load_preset_library(BUILTIN_CATALOG, None))
    values = session.resolved().values
    assert values[KEY] is True
    assert SliceSettings.from_values(values).reduce_infill_retraction is True
    assert PostSettings.from_values(values).reduce_infill_retraction is True


@pytest.mark.parametrize("name", ["Generic PLA", "Generic ASA"])
def test_the_built_in_filaments_have_it_on(name: str) -> None:
    session = SettingsSession(BUILTIN_CATALOG, load_preset_library(BUILTIN_CATALOG, None))
    session.select(LayerKind.FILAMENT, name)
    assert session.resolved().values[KEY] is True


def test_off_in_a_saved_user_preset_survives_a_round_trip(tmp_path: Path) -> None:
    library = load_preset_library(BUILTIN_CATALOG, tmp_path)
    save_user_preset(preset("My PETG", **{KEY: False}), tmp_path, BUILTIN_CATALOG, library)
    again = load_preset_library(BUILTIN_CATALOG, tmp_path)
    assert again.errors == ()
    assert again.flattened(LayerKind.FILAMENT, "My PETG").values[KEY] is False
    assert again.flattened(LayerKind.FILAMENT, "Generic PLA").values.get(KEY, True) is True
    session = SettingsSession(BUILTIN_CATALOG, again)
    session.select(LayerKind.FILAMENT, "My PETG")
    values = session.resolved().values
    assert values[KEY] is False
    assert SliceSettings.from_values(values).reduce_infill_retraction is False
    assert PostSettings.from_values(values).reduce_infill_retraction is False


def test_a_preset_made_from_a_session_with_it_off_keeps_it_off(tmp_path: Path) -> None:
    library = load_preset_library(BUILTIN_CATALOG, tmp_path)
    session = SettingsSession(BUILTIN_CATALOG, library)
    session.set_value(KEY, False)
    saved = session.as_preset(LayerKind.FILAMENT, "No hops")
    assert saved.values[KEY] is False
    save_user_preset(saved, tmp_path, BUILTIN_CATALOG, library)
    reloaded = load_preset_library(BUILTIN_CATALOG, tmp_path)
    assert reloaded.flattened(LayerKind.FILAMENT, "No hops").values[KEY] is False


def test_a_number_is_not_accepted_as_the_value(tmp_path: Path) -> None:
    library = load_preset_library(BUILTIN_CATALOG, tmp_path)
    with pytest.raises(SettingError):
        save_user_preset(preset("Odd", **{KEY: 1}), tmp_path, BUILTIN_CATALOG, library)


def test_it_does_not_belong_in_a_process_preset(tmp_path: Path) -> None:
    library = load_preset_library(BUILTIN_CATALOG, tmp_path)
    wrong = Preset(
        schema_version=PRESET_SCHEMA_VERSION,
        name="Wrong place",
        kind=LayerKind.PROCESS,
        values={KEY: False},
    )
    with pytest.raises(SettingError):
        save_user_preset(wrong, tmp_path, BUILTIN_CATALOG, library)
