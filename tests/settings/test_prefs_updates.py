"""The update check's part of the user preferences (ADR-0028): ``update_prefs``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from anticline.settings.prefs import (
    MAX_UPDATE_VALUE_CHARS,
    UPDATES_KEY,
    UpdatePrefs,
    UserPrefs,
    load_prefs,
    save_prefs,
    update_prefs,
    with_update_prefs,
)

FULL = UpdatePrefs(
    at_startup=False,
    checked_on="2026-12-28",
    found="0.1.0b6",
    quiet_on="2026-12-27",
    ignored="0.1.0b5",
)


def _with(stored: object) -> UserPrefs:
    return UserPrefs(extensions={UPDATES_KEY: stored})


def test_defaults_are_on_and_remember_nothing() -> None:
    expected = UpdatePrefs()
    assert expected.at_startup is True
    assert (expected.checked_on, expected.found, expected.quiet_on, expected.ignored) == ("",) * 4
    assert update_prefs(UserPrefs()) == expected


def test_the_extensions_key_is_updates() -> None:
    assert UPDATES_KEY == "updates"


def test_stored_values_are_read_back() -> None:
    assert update_prefs(with_update_prefs(UserPrefs(), FULL)) == FULL


def test_a_save_and_load_round_trip(tmp_path: Path) -> None:
    save_prefs(with_update_prefs(UserPrefs(), FULL), tmp_path)
    loaded, warnings = load_prefs(tmp_path)
    assert warnings == ()
    assert update_prefs(loaded) == FULL


def test_with_update_prefs_keeps_other_extensions_and_fields() -> None:
    base = UserPrefs(advanced=True, extensions={"other": [1, 2], "anchor": {"x": 1}})
    out = with_update_prefs(base, FULL)
    assert out.extensions["other"] == [1, 2]
    assert out.extensions["anchor"] == {"x": 1}
    assert out.advanced is True
    assert base.extensions == {"other": [1, 2], "anchor": {"x": 1}}  # the original is unchanged


def test_with_update_prefs_replaces_its_own_earlier_value() -> None:
    first = with_update_prefs(UserPrefs(), FULL)
    second = with_update_prefs(first, UpdatePrefs(found="0.2.0"))
    assert update_prefs(second) == UpdatePrefs(found="0.2.0")


@pytest.mark.parametrize("stored", [None, 5, "text", ["a"], True, 1.5])
def test_a_stored_value_that_is_not_a_mapping_counts_as_not_there(stored: object) -> None:
    assert update_prefs(_with(stored)) == UpdatePrefs()


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("at_startup", 1),
        ("at_startup", 0),
        ("at_startup", "false"),
        ("at_startup", None),
        ("checked_on", 20261228),
        ("checked_on", None),
        ("checked_on", ["2026"]),
        ("found", 6),
        ("found", True),
        ("quiet_on", {"a": 1}),
        ("ignored", 1.5),
    ],
)
def test_every_malformed_value_falls_back_on_its_own(field: str, bad: Any) -> None:
    good: dict[str, Any] = {
        "at_startup": False,
        "checked_on": "2026-12-28",
        "found": "0.1.0b6",
        "quiet_on": "2026-12-27",
        "ignored": "0.1.0b5",
    }
    read = update_prefs(_with({**good, field: bad}))
    expected = UpdatePrefs(**{**good, field: getattr(UpdatePrefs(), field)})
    assert read == expected


def test_unknown_keys_are_ignored() -> None:
    assert update_prefs(_with({"found": "0.1.0b6", "command": "calc"})) == UpdatePrefs(
        found="0.1.0b6"
    )


@pytest.mark.parametrize("field", ["checked_on", "found", "quiet_on", "ignored"])
def test_texts_over_the_length_limit_are_dropped(field: str) -> None:
    longest = "9" * MAX_UPDATE_VALUE_CHARS
    assert getattr(update_prefs(_with({field: longest})), field) == longest
    assert getattr(update_prefs(_with({field: longest + "9"})), field) == ""
    assert getattr(update_prefs(_with({field: "x" * 100_000})), field) == ""


def test_one_over_long_text_does_not_cost_the_others() -> None:
    read = update_prefs(_with({"found": "9" * 100, "ignored": "0.1.0b5", "at_startup": False}))
    assert read == UpdatePrefs(at_startup=False, ignored="0.1.0b5")


def test_the_stored_form_is_plain_json_values() -> None:
    stored = with_update_prefs(UserPrefs(), FULL).extensions[UPDATES_KEY]
    assert stored == {
        "at_startup": False,
        "checked_on": "2026-12-28",
        "found": "0.1.0b6",
        "quiet_on": "2026-12-27",
        "ignored": "0.1.0b5",
    }
