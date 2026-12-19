"""``apply_settings`` never loads printer G-code from a project file (SEC-045)."""

from __future__ import annotations

import pytest

from anticline.io.project_codec import apply_settings
from anticline.io.project_file import SettingsDoc
from anticline.settings.catalog import BUILTIN_CATALOG, MACHINE_GCODE_KEYS
from anticline.settings.library import load_preset_library
from anticline.settings.session import SettingsSession


@pytest.fixture
def session() -> SettingsSession:
    """A session over the built-in presets only."""
    return SettingsSession(BUILTIN_CATALOG, load_preset_library(BUILTIN_CATALOG, None))


@pytest.mark.parametrize("key", sorted(MACHINE_GCODE_KEYS))
def test_machine_gcode_edit_is_skipped_with_one_message(session: SettingsSession, key: str) -> None:
    doc = SettingsDoc(edits={"machine": {key: "M104 S300\n", "end_tune": "37/7"}})
    problems = apply_settings(session, doc)
    assert len(problems) == 1
    assert key in problems[0]
    assert session.value(key) == ""
    assert not session.is_modified(key)
    assert session.value("end_tune") == "37/7"  # the other edit still applied


def test_skipped_even_if_the_value_is_not_text(session: SettingsSession) -> None:
    problems = apply_settings(session, SettingsDoc(edits={"machine": {"machine_start_gcode": 5}}))
    assert len(problems) == 1
    assert session.value("machine_start_gcode") == ""


def test_message_does_not_echo_the_gcode(session: SettingsSession) -> None:
    doc = SettingsDoc(edits={"machine": {"machine_end_gcode": "SECRETGCODE\nM112"}})
    assert "SECRETGCODE" not in apply_settings(session, doc)[0]
