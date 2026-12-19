"""Tests for ``apply_settings``: a project's saved presets and edits onto a session."""

from __future__ import annotations

import pytest

from anticline.io.project_codec import apply_settings
from anticline.io.project_file import SettingsDoc
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.settings.library import PRESET_KINDS, load_preset_library
from anticline.settings.presets import LayerKind
from anticline.settings.session import SettingsSession

ESC = "\x1b[31m"
BIDI = "‮"


@pytest.fixture
def session() -> SettingsSession:
    """A session over the built-in presets only (never the user's folder)."""
    return SettingsSession(BUILTIN_CATALOG, load_preset_library(BUILTIN_CATALOG, None))


def _all_edits(session: SettingsSession) -> dict[LayerKind, dict[str, object]]:
    return {kind: dict(session.edits(kind)) for kind in PRESET_KINDS}


def test_empty_document_changes_nothing(session: SettingsSession) -> None:
    before = session.resolved().values
    assert apply_settings(session, SettingsDoc()) == []
    assert session.resolved().values == before


def test_known_preset_and_valid_edit_apply_without_messages(session: SettingsSession) -> None:
    doc = SettingsDoc(
        presets={"process": "0.20mm Standard", "filament": "Generic PLA"},
        edits={"process": {"wall_loops": 3, "layer_height_mm": 0.16}},
    )
    assert apply_settings(session, doc) == []
    assert session.selected(LayerKind.PROCESS) == "0.20mm Standard"
    assert session.value("wall_loops") == 3
    assert session.value("layer_height_mm") == pytest.approx(0.16, abs=1e-9)


def test_existing_edits_are_dropped_first(session: SettingsSession) -> None:
    session.set_value("wall_loops", 7)
    session.set_value("layer_height_mm", 0.3)
    session.set_value("wipe", False)
    assert any(_all_edits(session).values())
    apply_settings(session, SettingsDoc(edits={"process": {"wall_loops": 3}}))
    # Only the project's own edit is left.
    assert session.value("wall_loops") == 3
    assert session.value("layer_height_mm") == pytest.approx(0.2, abs=1e-9)
    assert session.value("wipe") == session.preset_value("wipe")
    assert not session.is_modified("layer_height_mm")


def test_unknown_preset_is_reported_and_the_current_one_kept(session: SettingsSession) -> None:
    before = session.selected(LayerKind.PROCESS)
    problems = apply_settings(session, SettingsDoc(presets={"process": "No Such Preset"}))
    assert len(problems) == 1
    assert "No Such Preset" in problems[0]
    assert "not installed" in problems[0]
    assert session.selected(LayerKind.PROCESS) == before


def test_unknown_setting_key_is_reported_and_skipped(session: SettingsSession) -> None:
    problems = apply_settings(
        session, SettingsDoc(edits={"process": {"no_such_key": 1, "wall_loops": 4}})
    )
    assert len(problems) == 1
    assert "no_such_key" in problems[0]
    assert session.value("wall_loops") == 4  # the valid edit still applied


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("wall_loops", -1),  # below the minimum
        ("wall_loops", 10_000),  # above the maximum
        ("wall_loops", "many"),  # wrong type
        ("layer_height_mm", 99.0),
        ("sparse_infill_pattern", "spiral"),  # not one of the choices
    ],
)
def test_invalid_values_are_reported_and_leave_the_setting_alone(
    session: SettingsSession, key: str, value: bool | int | float | str
) -> None:
    before = session.value(key)
    problems = apply_settings(session, SettingsDoc(edits={"process": {key: value}}))
    assert len(problems) == 1
    assert key in problems[0]
    assert "not restored" in problems[0]
    assert session.value(key) == before


def test_one_bad_entry_does_not_stop_the_rest(session: SettingsSession) -> None:
    doc = SettingsDoc(
        presets={"process": "Gone", "filament": "Generic PLA"},
        edits={"process": {"bogus": 1, "wall_loops": -5, "layer_height_mm": 0.12}},
    )
    problems = apply_settings(session, doc)
    assert len(problems) == 3
    assert session.value("layer_height_mm") == pytest.approx(0.12, abs=1e-9)


def test_names_in_messages_are_cleaned(session: SettingsSession) -> None:
    doc = SettingsDoc(
        presets={"process": f"{ESC}Evil{BIDI}Preset"},
        edits={"process": {f"{ESC}bad{BIDI}key": 1}},
    )
    problems = apply_settings(session, doc)
    assert len(problems) == 2
    for message in problems:
        assert "\x1b" not in message
        assert BIDI not in message
        assert all(ch.isprintable() for ch in message)


def test_applying_twice_gives_the_same_result(session: SettingsSession) -> None:
    doc = SettingsDoc(edits={"process": {"wall_loops": 3}})
    apply_settings(session, doc)
    first = session.resolved().values
    apply_settings(session, doc)
    assert session.resolved().values == first
