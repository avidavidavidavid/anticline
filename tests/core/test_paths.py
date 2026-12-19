"""Tests for ``anticline.core.paths.user_data_dir``."""

from __future__ import annotations

from pathlib import Path

import pytest

from anticline.core.paths import ENV_OVERRIDE, user_data_dir


def test_override_constant() -> None:
    assert ENV_OVERRIDE == "ANTICLINE_HOME"


@pytest.mark.parametrize("windows", [True, False])
def test_override_wins(windows: bool) -> None:
    env = {
        "ANTICLINE_HOME": "/custom/home",
        "APPDATA": "/appdata",
        "XDG_CONFIG_HOME": "/xdg",
    }
    assert user_data_dir(environ=env, windows=windows) == Path("/custom/home").resolve()


def test_relative_override_is_made_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    got = user_data_dir(environ={"ANTICLINE_HOME": "rel"}, windows=True)
    assert got.is_absolute()
    assert got == (tmp_path / "rel").resolve()


@pytest.mark.parametrize("windows", [True, False])
def test_empty_override_ignored(windows: bool) -> None:
    env = {"ANTICLINE_HOME": "", "APPDATA": "/appdata", "XDG_CONFIG_HOME": "/xdg"}
    expected = Path("/appdata") / "Anticline" if windows else Path("/xdg") / "anticline"
    assert user_data_dir(environ=env, windows=windows) == expected


def test_windows_appdata() -> None:
    assert user_data_dir(environ={"APPDATA": "/roaming"}, windows=True) == (
        Path("/roaming") / "Anticline"
    )


def test_windows_without_appdata_falls_back_under_home() -> None:
    result = user_data_dir(environ={}, windows=True)
    assert result.name == "Anticline"
    assert result.is_relative_to(Path.home())


def test_windows_empty_appdata_falls_back() -> None:
    result = user_data_dir(environ={"APPDATA": ""}, windows=True)
    assert result.is_relative_to(Path.home())
    assert result.name == "Anticline"


def test_windows_ignores_xdg() -> None:
    env = {"XDG_CONFIG_HOME": "/xdg", "APPDATA": "/roaming"}
    assert user_data_dir(environ=env, windows=True) == Path("/roaming") / "Anticline"


def test_posix_xdg() -> None:
    assert user_data_dir(environ={"XDG_CONFIG_HOME": "/xdg"}, windows=False) == (
        Path("/xdg") / "anticline"
    )


def test_posix_default_is_dot_config() -> None:
    assert user_data_dir(environ={}, windows=False) == Path.home() / ".config" / "anticline"


def test_posix_ignores_appdata() -> None:
    result = user_data_dir(environ={"APPDATA": "/roaming"}, windows=False)
    assert result == Path.home() / ".config" / "anticline"


def test_does_not_create_folder(tmp_path: Path) -> None:
    target = tmp_path / "not_yet"
    result = user_data_dir(environ={"ANTICLINE_HOME": str(target)}, windows=False)
    assert result == target
    assert not target.exists()


def test_defaults_use_real_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ANTICLINE_HOME", str(tmp_path))
    assert user_data_dir() == tmp_path
