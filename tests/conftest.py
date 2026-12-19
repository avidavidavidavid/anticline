"""Shared pytest configuration and fixtures for the Anticline test suite.

Context:
    Loaded by pytest before any test module. It:
    - forces Qt to render offscreen (overriding any QT_QPA_PLATFORM), so GUI tests
      never open windows on the desktop, including in the pre-commit hook;
    - registers Hypothesis profiles: ``dev`` (local default, fast) and ``ci``
      (Hypothesis's built-in CI profile, which is derandomized, has no database
      and prints repro blobs, raised to 500 examples). Choose one with
      ``HYPOTHESIS_PROFILE``; ``ci`` is the default when ``CI`` is set;
    - exposes paths to the owner's CAD test models in ``3d_models/``.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from hypothesis import settings

# Must be set before any QApplication exists (pytest-qt creates it lazily).
os.environ["QT_QPA_PLATFORM"] = "offscreen"

settings.register_profile("dev", max_examples=50)
settings.register_profile("ci", settings.get_profile("ci"), max_examples=500)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci" if os.environ.get("CI") else "dev"))

REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = REPO_ROOT / "3d_models"


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Absolute path of the repository root."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def models_dir() -> Path:
    """Absolute path of the CAD test models folder (``3d_models/``)."""
    assert MODELS_DIR.is_dir(), f"missing test models folder: {MODELS_DIR}"
    return MODELS_DIR
