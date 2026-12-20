"""Tests for the application entry point's argument parser (``anticline.ui.app``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from anticline.ui.app import parse_args

pytestmark = pytest.mark.gui


def test_help_points_to_the_command_line_slicer(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        parse_args(["--help"])
    assert info.value.code == 0
    assert "anticline slice --help" in capsys.readouterr().out


def test_defaults_and_options() -> None:
    ns = parse_args([])
    assert not ns.no_models
    assert ns.smoke is None
    assert ns.screenshot is None
    ns = parse_args(["--no-models", "--smoke", "2.5", "--screenshot", "s.png"])
    assert ns.no_models
    assert ns.smoke == pytest.approx(2.5, abs=1e-9)
    assert ns.screenshot == Path("s.png")


def test_a_project_path_can_be_passed() -> None:
    """Windows opens a double-clicked .anticline file as ``Anticline.exe "<path>"``."""
    assert parse_args([]).project is None
    ns = parse_args(["--no-models", "C:/prints/roof.anticline"])
    assert ns.project == Path("C:/prints/roof.anticline")
    assert ns.no_models


def test_a_path_after_double_dash_is_never_an_option() -> None:
    """The installer registers ``Anticline.exe -- "%1"``: ``--smoke`` there stays a path."""
    ns = parse_args(["--no-models", "--", "--smoke"])
    assert ns.project == Path("--smoke")
    assert ns.smoke is None
