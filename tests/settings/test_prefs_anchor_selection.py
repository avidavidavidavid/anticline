"""Tests for the anchor selection preferences stored in UserPrefs.extensions (2026-12-20)."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.settings.prefs import (
    ANCHOR_EXPAND_KEY,
    ANCHOR_SPREAD_KEY,
    AnchorSelectionPrefs,
    UserPrefs,
    anchor_selection_prefs,
    load_prefs,
    save_prefs,
    with_anchor_selection,
)


def test_defaults_expand_with_the_printer_limit() -> None:
    assert anchor_selection_prefs(UserPrefs()) == AnchorSelectionPrefs(
        expand=True, spread_limit_deg=None
    )


def test_stored_values_are_read_back() -> None:
    prefs = with_anchor_selection(
        UserPrefs(), AnchorSelectionPrefs(expand=False, spread_limit_deg=7.5)
    )
    assert prefs.extensions[ANCHOR_EXPAND_KEY] is False
    assert prefs.extensions[ANCHOR_SPREAD_KEY] == 7.5
    assert anchor_selection_prefs(prefs) == AnchorSelectionPrefs(expand=False, spread_limit_deg=7.5)


def test_other_extensions_are_kept() -> None:
    prefs = UserPrefs(extensions={"celebrated_first_nonplanar_slice": True})
    stored = with_anchor_selection(prefs, AnchorSelectionPrefs())
    assert stored.extensions["celebrated_first_nonplanar_slice"] is True


def test_round_trip_through_the_file(tmp_path: Path) -> None:
    prefs = with_anchor_selection(
        UserPrefs(), AnchorSelectionPrefs(expand=False, spread_limit_deg=4.0)
    )
    save_prefs(prefs, tmp_path)
    loaded, warnings = load_prefs(tmp_path)
    assert warnings == ()
    assert anchor_selection_prefs(loaded) == AnchorSelectionPrefs(
        expand=False, spread_limit_deg=4.0
    )


@pytest.mark.parametrize(
    ("expand", "spread"),
    [("yes", "10"), (1, True), (None, -3.0), ([], 0.0), ({}, 91.0), (0, float("nan"))],
)
def test_values_of_the_wrong_type_fall_back_to_defaults(expand: object, spread: object) -> None:
    prefs = UserPrefs(extensions={ANCHOR_EXPAND_KEY: expand, ANCHOR_SPREAD_KEY: spread})
    assert anchor_selection_prefs(prefs) == AnchorSelectionPrefs()


def test_an_out_of_range_limit_is_stored_as_none() -> None:
    prefs = with_anchor_selection(UserPrefs(), AnchorSelectionPrefs(spread_limit_deg=0.0))
    assert prefs.extensions[ANCHOR_SPREAD_KEY] is None


@given(expand=st.booleans(), limit=st.none() | st.floats(0.1, 90.0))
def test_any_valid_selection_round_trips(expand: bool, limit: float | None) -> None:
    selection = AnchorSelectionPrefs(expand=expand, spread_limit_deg=limit)
    assert anchor_selection_prefs(with_anchor_selection(UserPrefs(), selection)) == selection
