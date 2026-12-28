"""Keep the intake tests independent of the real home folder (ADR-0026)."""

from __future__ import annotations

from pathlib import Path

import pytest

_INTAKE_MODULES = {"test_intake", "test_intake_trusted", "test_intake_trusted_accounts"}


@pytest.fixture(autouse=True)
def _isolated_home(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``intake.main`` reads a list from ``Path.home()``: give the intake tests an empty one."""
    if request.module.__name__.rsplit(".", 1)[-1] not in _INTAKE_MODULES:
        return
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
