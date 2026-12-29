"""Only ``anticline.updates`` (ADR-0028) and ``ui.web_view`` (ADR-0029) use the network.

Context:
    The update check is the app's only exception to "no network access without an explicit
    user action". Another one needs its own decision, so any other module that imports a
    network library fails here. The few harmless uses that exist are listed by name, so
    a new one has to be looked at.
"""

from __future__ import annotations

import ast
from pathlib import Path

import anticline

PACKAGE_DIR = Path(anticline.__file__).resolve().parent
NETWORK_ROOTS = frozenset(
    {
        "http",
        "urllib",
        "urllib3",
        "socket",
        "socketserver",
        "ssl",
        "requests",
        "httpx",
        "aiohttp",
        "asyncio",
        "ftplib",
        "smtplib",
        "imaplib",
        "poplib",
        "telnetlib",
        "xmlrpc",
        "websocket",
        "websockets",
        "QtNetwork",
        "QtWebSockets",
        "QtWebEngineCore",
        "QtWebEngineWidgets",
        "QtWebChannel",
        "QtWebView",
        "QtWebViewQuick",
    }
)
ALLOWED = {
    # Pure text handling of web addresses; nothing is fetched.
    ("issue_report/issue.py", "urllib.parse"),
    ("issue_report/opener.py", "urllib.parse"),
    ("issue_report/redact.py", "urllib.parse"),
    # The PC's own name, to redact it from bug reports.
    ("issue_report/redact.py", "socket"),
    ("settings/printer_address.py", "urllib.parse"),
    # The Printers tab, for the address the user typed (ADR-0029).
    ("ui/web_view.py", "PySide6.QtWebView"),
}
THE_CLIENT = "updates.py"


def _imports(path: Path) -> list[tuple[str, int]]:
    """Every module named by an import in the file, with its line (also inside functions)."""
    found: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.module, node.lineno))
            # ``from PySide6 import QtNetwork`` names the module in the imported names.
            found += [(f"{node.module}.{alias.name}", node.lineno) for alias in node.names]
    return found


def _is_network(module: str) -> bool:
    return any(part in NETWORK_ROOTS for part in module.split("."))


def _uses() -> list[tuple[str, str, int]]:
    uses: list[tuple[str, str, int]] = []
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        relative = path.relative_to(PACKAGE_DIR).as_posix()
        for module, line in _imports(path):
            if _is_network(module):
                uses.append((relative, module, line))
    return uses


def test_only_the_update_check_imports_a_network_library() -> None:
    unexpected = [
        f"{where}:{line} imports {module}"
        for where, module, line in _uses()
        if where != THE_CLIENT
        and not any(where == w and (module == m or module.startswith(f"{m}.")) for w, m in ALLOWED)
    ]
    assert unexpected == []


def test_the_update_check_does_use_the_network_so_this_test_can_see_it() -> None:
    modules = {module for where, module, _line in _uses() if where == THE_CLIENT}
    assert {"http.client", "ssl", "socket"} <= modules


def test_every_allowed_exception_is_still_in_use() -> None:
    used = [(where, module) for where, module, _line in _uses()]
    for where, module in ALLOWED:
        assert any(w == where and (m == module or m.startswith(f"{module}.")) for w, m in used), (
            f"{where} no longer imports {module}: remove it from ALLOWED"
        )


def test_the_allowed_socket_use_is_only_the_computers_name() -> None:
    tree = ast.parse((PACKAGE_DIR / "issue_report" / "redact.py").read_text(encoding="utf-8"))
    attributes = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "socket"
    }
    assert attributes == {"gethostname"}


def test_the_allowed_urllib_use_is_only_parse_helpers() -> None:
    files = [PACKAGE_DIR / "issue_report" / n for n in ("issue.py", "opener.py", "redact.py")]
    files.append(PACKAGE_DIR / "settings" / "printer_address.py")
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("urllib")
            ):
                assert node.module == "urllib.parse"
                assert {a.name for a in node.names} <= {"quote", "urlsplit"}
