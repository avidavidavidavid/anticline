"""Build the realistic print heads that Preview shows (ADR-0024).

Usage, from the repository root::

    uv run python tools/head_models/build.py            # write the packaged meshes
    uv run python tools/head_models/build.py --step DIR # also write coloured STEP files

Each head becomes one ``.npz`` in ``src/anticline/ui/assets/heads/``, read by
``anticline.ui.head_look``. Rebuild and commit it after changing a model.

File format:
    ``vertices`` int16 (n, 3) in 1/200 mm; ``normals`` int8 (n, 3) in 1/127;
    ``colors`` uint8 (n, 3) sRGB; ``faces`` uint16 (m, 3); ``glass`` int, how many of the
    faces, counted from the end, belong to see-through covers.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import h2d
import numpy as np
import p1s
from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.XCAFDoc import XCAFDoc_ColorGen, XCAFDoc_DocumentTool
from solids import Part, shade, triangles

OUT = Path(__file__).parents[2] / "src" / "anticline" / "ui" / "assets" / "heads"
HEADS = {"bambu_p1s": p1s.parts, "bambu_h2d": h2d.parts}
GLASS = "front cover"
"""The one see-through piece (H2D)."""
UNITS_PER_MM = 200


def rgb(color: str) -> tuple[int, int, int]:
    """The colour "#rrggbb" as three numbers, 0-255."""
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def write_mesh(parts: list[Part], path: Path) -> None:
    """Join the pieces into one coloured mesh and save it, see-through pieces last."""
    vertices, normals, colors, faces = [], [], [], []
    offset = glass = 0
    for name, solid, color in sorted(parts, key=lambda part: part[0] == GLASS):
        v, f, n = shade(*triangles(solid))
        vertices.append(np.round(v * UNITS_PER_MM).astype(np.int16))
        normals.append(np.round(n * 127).astype(np.int8))
        colors.append(np.tile(np.array(rgb(color), dtype=np.uint8), (len(v), 1)))
        faces.append(f + offset)
        offset += len(v)
        glass += len(f) if name == GLASS else 0
    if offset > np.iinfo(np.uint16).max:
        raise ValueError(f"{path.name}: {offset} vertices don't fit 16-bit indices")
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        path,
        vertices=np.concatenate(vertices),
        normals=np.concatenate(normals),
        colors=np.concatenate(colors),
        faces=np.concatenate(faces).astype(np.uint16),
        glass=np.int64(glass),
    )
    count = sum(map(len, faces))
    print(f"{path.name}: {count} triangles, {path.stat().st_size // 1024} KiB")


def write_step(parts: list[Part], path: Path) -> None:
    """Save the pieces as named, coloured solids."""
    document = TDocStd_Document(TCollection_ExtendedString("head"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    colours = XCAFDoc_DocumentTool.ColorTool_s(document.Main())
    for name, solid, color in parts:
        label = shapes.AddShape(solid, False)
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))
        r, g, b = (c / 255 for c in rgb(color))
        colours.SetColor(label, Quantity_Color(r, g, b, Quantity_TOC_sRGB), XCAFDoc_ColorGen)
    writer = STEPCAFControl_Writer()
    writer.SetColorMode(True)
    writer.SetNameMode(True)
    writer.Transfer(document, STEPControl_AsIs)
    writer.Write(str(path))


def main() -> None:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description="Build the print heads shown in Preview.")
    parser.add_argument("--step", type=Path, help="folder for coloured STEP files")
    args = parser.parse_args()
    for machine_id, build in HEADS.items():
        parts = build()
        write_mesh(parts, OUT / f"{machine_id}.npz")
        if args.step is not None:
            args.step.mkdir(parents=True, exist_ok=True)
            write_step(parts, args.step / f"{machine_id}_head.step")


if __name__ == "__main__":
    main()
