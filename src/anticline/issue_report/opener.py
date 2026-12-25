"""Opening the issue URL in the user's browser, and only if it is a GitHub issue URL.

Context:
    ADR-0022 decision 1. The one place the producer reaches outside the process.
    The check is deliberately strict and runs on every URL, so a bug in URL building
    can never open another site, a local file or a ``javascript:`` URL.

Invariants:
    Standard library only; relative imports only.
"""

from __future__ import annotations

import re
import webbrowser
from collections.abc import Callable
from urllib.parse import urlsplit

_PATH_RE = re.compile(
    r"/[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.{1,2}/)[A-Za-z0-9._-]{1,100}/issues/new"
)
_HOST = "github.com"


def is_issue_url(url: str) -> bool:
    r"""Whether ``url`` is exactly a ``https://github.com/OWNER/REPO/issues/new`` URL.

    Context:
        Python's URL parser silently drops tabs and newlines and browsers treat ``\``
        like ``/``, so such characters are rejected before parsing. The host must be
        exactly ``github.com``: no user info (``github.com@evil.com``), no port, no
        other case, no sub-domain.

    Args:
        url: Any string.

    Returns:
        True only for the shape above (a query and a fragment are allowed).
    """
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    if any(ord(ch) <= 0x20 or ord(ch) >= 0x7F or ch == "\\" for ch in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.netloc == _HOST
        and _PATH_RE.fullmatch(parts.path) is not None
    )


def open_issue(url: str, *, opener: Callable[[str], bool] = webbrowser.open) -> bool:
    """Open ``url`` with ``opener`` after checking it.

    Args:
        url: The issue URL (see ``is_issue_url``).
        opener: Opens a URL and returns whether it worked. The app passes Qt's
            ``QDesktopServices.openUrl``; tests pass a fake.

    Returns:
        What ``opener`` returned.

    Raises:
        ValueError: If ``url`` is not a GitHub new-issue URL. Nothing is opened.
    """
    if not is_issue_url(url):
        raise ValueError("refusing to open a URL that is not a github.com issue page")
    return opener(url)
