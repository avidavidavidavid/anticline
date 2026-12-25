"""The drop-in rules of ``anticline.issue_report`` (ADR-0022): standard library and
relative imports only, so the folder can be copied into another project unchanged."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

import anticline.issue_report as package

PACKAGE_DIR = Path(package.__file__).resolve().parent
SOURCES = sorted(PACKAGE_DIR.glob("*.py"))


def _imports(path: Path) -> list[tuple[int, str | None, int]]:
    """Every import in ``path`` as ``(line, top-level module or None, relative level)``."""
    found: list[tuple[int, str | None, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name.split(".")[0], 0) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            top = node.module.split(".")[0] if node.module else None
            found.append((node.lineno, top, node.level))
    return found


def test_package_has_sources() -> None:
    names = {p.name for p in SOURCES}
    assert {
        "__init__.py",
        "redact.py",
        "sanitize.py",
        "issue.py",
        "opener.py",
        "intake.py",
    } <= names


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_imports_are_relative_or_standard_library(path: Path) -> None:
    for line, top, level in _imports(path):
        if level > 0:
            # ``from . import x`` and ``from .mod import x`` stay inside the package;
            # ``from .. import x`` would reach outside it.
            assert level == 1, f"{path.name}:{line}: relative import leaves the package"
            continue
        assert top is not None
        assert top != "anticline", f"{path.name}:{line}: absolute import of the host project"
        assert top in sys.stdlib_module_names, (
            f"{path.name}:{line}: {top!r} is not standard library"
        )


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_dynamic_code_or_processes(path: Path) -> None:
    banned = {"eval", "exec", "compile", "__import__"}
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in banned, f"{path.name}:{node.lineno}: {node.func.id}()"
    for _line, top, _level in _imports(path):
        assert top not in {"subprocess", "pickle", "marshal", "os", "shelve"}, path.name


def test_query_file_ships_with_the_package() -> None:
    assert "timelineItems" in (PACKAGE_DIR / "issue_query.graphql").read_text(encoding="utf-8")
