"""Fixtures for the slicing tests: the placed dev models."""

from __future__ import annotations

from pathlib import Path

import pytest

from anticline.model.body import Body
from anticline.ui.startup import load_dev_models


@pytest.fixture(scope="session")
def dev_bodies(models_dir: Path) -> tuple[Body, Body]:
    """The cube (plate 60, 90) and the roof (115, 90), both resting on z = 0."""
    bodies, problems = load_dev_models(models_dir)
    assert not problems
    assert len(bodies) == 2
    return bodies[0], bodies[1]
