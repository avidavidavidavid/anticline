"""Package-level invariants: version metadata and architectural boundaries.

The core/UI boundary (PLAN §4.1, principle 1) is enforced twice:
- statically, by ruff's TID251 banned-api rule (catches any import statement,
  including ones inside functions), configured in pyproject.toml;
- at runtime, here, by importing every core module in a fresh interpreter and
  checking that no UI library was pulled in through some other package.
"""

from __future__ import annotations

import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import anticline

# Top-level modules that belong to the UI/viewport layer only.
UI_ONLY_ROOTS = (
    "PySide6",
    "shiboken6",
    "pygfx",
    "wgpu",
    "rendercanvas",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "tkinter",
    "pyglet",
)

PACKAGE_DIR = Path(anticline.__file__).resolve().parent

# Imports the modules named in argv, then prints any UI root found in sys.modules.
_PROBE = f"""
import importlib, sys
for name in sys.argv[1:]:
    importlib.import_module(name)
bad = sorted({{m.split(".")[0] for m in sys.modules}} & set({UI_ONLY_ROOTS!r}))
print(",".join(bad))
"""


def core_module_names() -> list[str]:
    """Every importable module under src/anticline except anticline.ui and its children.

    Built from files on disk (not pkgutil), so folders without __init__.py are
    included and ``anticline.ui``'s own __init__ is never imported.
    """
    names: list[str] = []
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        parts = list(path.relative_to(PACKAGE_DIR.parent).with_suffix("").parts)
        if parts[-1] == "__main__":
            continue
        if parts[-1] == "__init__":
            parts = parts[:-1]
        name = ".".join(parts)
        if name == "anticline.ui" or name.startswith("anticline.ui."):
            continue
        names.append(name)
    return names


def test_version_matches_installed_metadata() -> None:
    assert anticline.__version__ == version("anticline")


def test_module_discovery_finds_the_package() -> None:
    assert "anticline" in core_module_names()


def test_headless_core_never_imports_ui_libraries() -> None:
    result = subprocess.run(  # noqa: S603 (fixed argv, our own interpreter)
        [sys.executable, "-I", "-c", _PROBE, *core_module_names()],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"probe crashed:\n{result.stderr}"
    assert result.stdout.strip() == "", f"core imports UI libraries: {result.stdout.strip()}"
