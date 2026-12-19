"""The owner's logo artwork, packaged with the UI (``anticline/ui/assets/``).

Context:
    Owner decision (2026-12-05): the full-colour mark is the application icon
    (window, taskbar, later the exe); the single-colour mark is the top-bar logo,
    tinted to the theme because the bar is dark; the three ascending bars are the
    future loading indicator. All are 256 x 256 PNGs with transparent backgrounds.

    Owner wishlist (2026-12-06): the top-bar logo is ``anticline_black_icon``, and
    while a background job runs it cycles through the one-, two- and three-stripe
    marks (``LOADING_FRAMES``).
"""

from __future__ import annotations

from importlib import resources
from typing import Final

from PySide6 import QtCore, QtGui

APP_ICON: Final = "app_icon.png"
MARK: Final = "mark.png"
LOADING_MARK: Final = "loading_mark.png"
TOP_BAR_LOGO: Final = "anticline_black_icon.png"
"""The top bar's logo while idle."""
LOADING_FRAMES: Final = (
    "anticline_a_one_stripe_black_icon.png",
    MARK,
    "anticline_a_three_stripe_black_icon.png",
)
"""The top bar's logo while busy, one frame after another (owner, 2026-12-06)."""


def asset_bytes(name: str) -> bytes:
    """Raw bytes of a packaged asset.

    Raises:
        FileNotFoundError: If there is no such asset.
    """
    return (resources.files("anticline.ui") / "assets" / name).read_bytes()


def load_image(name: str) -> QtGui.QImage:
    """Decode a packaged PNG.

    Raises:
        ValueError: If the asset is not a readable image.
    """
    image = QtGui.QImage()
    if not image.loadFromData(QtCore.QByteArray(asset_bytes(name))) or image.isNull():
        raise ValueError(f"asset {name!r} is not a readable PNG")
    return image


def app_icon() -> QtGui.QIcon:
    """The full-colour application icon."""
    return QtGui.QIcon(QtGui.QPixmap.fromImage(load_image(APP_ICON)))


def tinted(name: str, color: str, size_px: int, device_pixel_ratio: float = 2.0) -> QtGui.QPixmap:
    """A single-colour asset recoloured to ``color`` (alpha kept), scaled to ``size_px``.

    Args:
        name: Asset file name (a transparent PNG).
        color: Any colour Qt understands, e.g. "#E6E8EB".
        size_px: Logical size of the square result.
        device_pixel_ratio: Screen scaling to render for (sharp at 250 %).

    Returns:
        A pixmap whose opaque pixels are ``color``.
    """
    physical = max(1, round(size_px * device_pixel_ratio))
    source = load_image(name).scaled(
        physical,
        physical,
        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
        QtCore.Qt.TransformationMode.SmoothTransformation,
    )
    out = QtGui.QImage(source.size(), QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(out)
    p.drawImage(0, 0, source)
    p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QtGui.QColor(color))
    p.end()
    pixmap = QtGui.QPixmap.fromImage(out)
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    return pixmap
