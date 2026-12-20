"""Build ``packaging/anticline.ico`` from the app icon PNG (run when the icon changes).

Usage (from the repo root):

    uv run python packaging/make_icon.py

Windows wants a multi-size ``.ico`` for the exe, the installer and the uninstaller.
Qt scales the PNG to each size and this writes the ICO container itself: a small
header and directory, then each size as embedded PNG data (supported since Windows
Vista), so no image tool beyond PySide6 is needed.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6 import QtCore, QtGui  # noqa: TID251 - a build tool, not part of the package

SIZES = (16, 24, 32, 48, 64, 128, 256)
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "anticline" / "ui" / "assets" / "app_icon.png"
TARGET = ROOT / "packaging" / "anticline.ico"


def png_bytes(image: QtGui.QImage, size: int) -> bytes:
    """``image`` scaled to ``size`` x ``size`` (aspect kept, centred), as PNG bytes."""
    scaled = image.scaled(
        size,
        size,
        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
        QtCore.Qt.TransformationMode.SmoothTransformation,
    )
    canvas = QtGui.QImage(size, size, QtGui.QImage.Format.Format_ARGB32)
    canvas.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(canvas)
    painter.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    painter.end()
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    canvas.save(buffer, "PNG")
    return bytes(buffer.data().data())


def ico_bytes(images: list[tuple[int, bytes]]) -> bytes:
    """An ICO file holding PNG-compressed images, as (size, png bytes) pairs."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        side = 0 if size >= 256 else size  # 0 means 256 in an ICO directory
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return header + entries + blobs


def main() -> int:
    """Write ``TARGET`` from ``SOURCE``; returns the exit code."""
    app = QtGui.QGuiApplication(sys.argv[:1])  # noqa: F841 - Qt image plugins need it
    image = QtGui.QImage(str(SOURCE))
    if image.isNull():
        print(f"cannot read {SOURCE}")
        return 1
    TARGET.write_bytes(ico_bytes([(s, png_bytes(image, s)) for s in SIZES]))
    print(f"wrote {TARGET} ({TARGET.stat().st_size // 1024} KB, sizes {SIZES})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
