"""Top-bar icon outlines (24 x 24, stroked), from the signed-off mockup.

Context:
    The settings gear is Lucide's ``settings`` icon (ISC licence, logged in
    THIRD_PARTY.md); the others are simple outlines drawn for the mockup in the
    same style. ``currentColor`` is replaced with the button colour at render time.
"""

from __future__ import annotations

from typing import Final

ICONS: Final[dict[str, str]] = {
    "pin": '<path d="M12 17v5"></path><path d="M8 3h8l-1 6 3 3H6l3-3z" fill="currentColor"></path>',
    "plus": '<path d="M12 5v14M5 12h14"></path>',
    "handles": '<path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"></path>',
    "lay_flat": '<path d="M4 20h16"></path><path d="M7 16l5-9 5 9z"></path>',
    "drop": '<path d="M12 4v11M7 10l5 5 5-5M4 20h16"></path>',
    "anchor": '<circle cx="12" cy="5" r="2"></circle><path d="M12 7v13M8 10h8M5 13c0 4 3 7 7 7s7-3 7-7"></path>',
    "delete": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"></path>',
    "new": (
        '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"></path><path d="M14 3v5h5"></path><path d="M12 11v6M9 14h6"></path>'
    ),
    "open": (
        '<path d="M3 7a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"></path>'
    ),
    "save": (
        '<path d="M5 3h11l3 3v14a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1z"></path><path d="M8 3v5h8V3"></path><path d="M8 21v-6h8v6"></path>'
    ),
    "import_model": (
        '<path d="M12 3v12"></path><path d="M7 10l5 5 5-5"></path><path d="M4 17v3h16v-3"></path>'
    ),
    "settings": (
        '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"></path><circle cx="12" cy="12" r="3"></circle>'
    ),
    "surface": '<path d="M3 14c3-5 6-5 9 0s6 5 9 0"></path><path d="M3 20h18"></path>',
    "plates": '<path d="M3 15l5-9h13l-5 9z"></path><path d="M3 19h13l2.5-4.5"></path>',
    "undo": ('<path d="M9 14L4 9l5-5"></path><path d="M4 9h11a5 5 0 0 1 0 10h-3"></path>'),
    "redo": ('<path d="M15 14l5-5-5-5"></path><path d="M20 9H9a5 5 0 0 0 0 10h3"></path>'),
}


def svg_markup(name: str, color: str, size_px: int = 18) -> bytes:
    """Return a complete SVG document for icon ``name`` drawn in ``color``.

    Raises:
        KeyError: If ``name`` is not in ``ICONS``.
    """
    body = ICONS[name].replace("currentColor", color)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size_px}" height="{size_px}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.5" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    ).encode()
