"""Q-12 wave-bead matrix spike. Run: uv run python spikes/q12_wave_matrix/run.py [--out DIR].

Sixteen small ledge coupons on one plate: rows sweep the wave bead height, columns sweep the
ring spacing as a fraction of the bead width. Height, width and spacing are constants in
``anticline.slicing.waves`` (not settings), so each coupon is sliced on its own with those
constants patched inside this process only; ``src/`` is untouched. The sliced toolpaths are
then merged layer by layer (all coupons' layer k, then layer k + 1) so the nozzle never
crosses a tall neighbour, and exported through the normal export gate for two printers:
A1 mini + Generic PLA, and Qidi Plus 4 + Generic ASA.

The patching is spike-only monkeypatching. Nothing here is imported from ``src/`` callers.
"""

from __future__ import annotations

import argparse
import functools
import itertools
import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import drop_to_plate
from anticline.model.project import Plate
from anticline.post.bambu import PostSettings, generate_gcode
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.settings.library import load_preset_library
from anticline.settings.presets import LayerKind
from anticline.settings.session import SettingsSession
from anticline.sim.collision import check_print, machine_cone
from anticline.slicing import waves
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath, ToolpathBuilder

HEIGHTS_MM = (0.20, 0.25, 0.30, 0.40)
"""Wave bead height per matrix row, mm (0.40 is today's constant)."""
SPACING_RATIOS = (0.60, 0.75, 0.90, 1.00)
"""Ring spacing / bead width per matrix column (today's 0.35 / 0.46 is 0.76)."""
BEAD_WIDTH_MM = 0.46
"""Bead width held constant across the matrix (today's constant), mm."""

LEG_X_MM, LEG_Z_MM = 6.0, 4.0
"""The leg the ledge grows from: x extent and height, mm."""
OVERHANG_MM = 5.0
"""Flat overhang beyond the leg, mm (the span the 5 mm wave test carried; SPAN_LIMIT_MM is 5)."""
ARM_Z_MM = 2.0
"""Thickness of the ledge above the underside, mm."""
DEPTH_Y_MM = 10.0
"""Coupon depth along Y, mm."""
PITCH_MM = (20.0, 20.0)
"""Coupon centre-to-centre distance in x and y, mm."""
PLATE_CENTRE = (90.0, 90.0)
"""Plate centre; the grid is centred here on both printers, mm."""

PRINTERS = {
    "a1mini_pla": ("bambu_a1_mini", "Bambu Lab A1 mini 0.4 nozzle", "Generic PLA"),
    "qidi_asa": ("qidi_plus4", "Qidi Plus 4 0.4 nozzle", "Generic ASA"),
}
"""Output name -> (machine id, machine preset, filament preset)."""


@dataclass(frozen=True)
class Coupon:
    """One matrix cell: its place and its bead constants."""

    row: int
    col: int
    height_mm: float
    ratio: float
    x: float
    y: float

    @property
    def spacing_mm(self) -> float:
        """Ring spacing, mm."""
        return round(self.ratio * BEAD_WIDTH_MM, 4)


def layout() -> list[Coupon]:
    """The 4 x 4 grid; row 0 (lowest height) at the front, column 0 (tightest) at the left."""
    out = []
    for r, h in enumerate(HEIGHTS_MM):
        for c, ratio in enumerate(SPACING_RATIOS):
            x = PLATE_CENTRE[0] + (c - 1.5) * PITCH_MM[0]
            y = PLATE_CENTRE[1] + (r - 1.5) * PITCH_MM[1]
            out.append(Coupon(r + 1, c + 1, h, ratio, x, y))
    return out


def ledge_body(cx: float, cy: float, name: str) -> Body:
    """An L-shaped prism: a leg with a flat ledge overhanging OVERHANG_MM on its +x side."""
    top = LEG_Z_MM + ARM_Z_MM
    far = LEG_X_MM + OVERHANG_MM
    prof = [(0, 0), (LEG_X_MM, 0), (LEG_X_MM, LEG_Z_MM), (far, LEG_Z_MM), (far, top), (0, top)]
    n = len(prof)
    x0 = cx - far / 2.0
    y0, y1 = cy - DEPTH_Y_MM / 2.0, cy + DEPTH_Y_MM / 2.0
    verts = np.array([[x0 + x, y, z] for y in (y0, y1) for x, z in prof], dtype=np.float64)
    faces: list[list[int]] = []
    # Side walls: quad per profile edge (front ring 0..n-1, back ring n..2n-1).
    for i in range(n):
        j = (i + 1) % n
        faces += [[i, j, n + j], [i, n + j, n + i]]
    # Caps: fan-triangulate the concave profile by ear clipping (small, so the O(n^3) is fine).
    tris = _ear_clip(prof)
    faces += [[a, c, b] for a, b, c in tris]  # front cap
    faces += [[n + a, n + b, n + c] for a, b, c in tris]  # back cap
    mesh = TriMesh(verts, np.array(faces, dtype=np.int64))
    # Make the winding outward: flip everything if the signed volume is negative.
    tri = verts[mesh.faces]
    volume = float(np.einsum("ij,ij->", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])) / 6.0)
    if volume < 0:
        mesh = TriMesh(verts, mesh.faces[:, ::-1].copy())
    return drop_to_plate(body_from_mesh(name, name, mesh))


def _ear_clip(poly: list[tuple[float, float]]) -> list[tuple[int, int, int]]:
    """Triangulate a simple CCW polygon (indices into ``poly``) by ear clipping."""
    pts = np.array(poly, dtype=np.float64)
    area = 0.5 * float(
        np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1])
    )
    idx = list(range(len(poly))) if area > 0 else list(range(len(poly)))[::-1]
    out: list[tuple[int, int, int]] = []

    def cross(a: int, b: int, c: int) -> float:
        return float(
            (pts[b, 0] - pts[a, 0]) * (pts[c, 1] - pts[a, 1])
            - (pts[b, 1] - pts[a, 1]) * (pts[c, 0] - pts[a, 0])
        )

    while len(idx) > 3:
        for k in range(len(idx)):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            if cross(a, b, c) <= 1e-12:
                continue
            inside = any(
                cross(a, b, p) >= 0 and cross(b, c, p) >= 0 and cross(c, a, p) >= 0
                for p in idx
                if p not in (a, b, c)
            )
            if not inside:
                out.append((a, b, c))
                idx.pop(k)
                break
        else:
            raise RuntimeError("ear clipping failed")
    out.append((idx[0], idx[1], idx[2]))
    return out


@contextmanager
def patched_waves(height_mm: float, spacing_mm: float) -> Iterator[None]:
    """Patch the wave constants for one slice; restore them afterwards.

    ``wave_band`` takes the spacing as a default argument bound at definition, so
    patching ``RING_SPACING_MM`` would do nothing: the function itself is wrapped.
    """
    saved = (waves.BEAD_HEIGHT_MM, waves.BEAD_WIDTH_MM, waves.wave_band)
    original = waves.wave_band
    waves.BEAD_HEIGHT_MM = height_mm
    waves.BEAD_WIDTH_MM = BEAD_WIDTH_MM
    waves.wave_band = functools.partial(original, spacing_mm=spacing_mm)  # type: ignore[assignment]
    try:
        yield
    finally:
        waves.BEAD_HEIGHT_MM, waves.BEAD_WIDTH_MM, waves.wave_band = saved  # type: ignore[misc]


def resolved_values(machine_preset: str, filament_preset: str) -> dict[str, object]:
    """The catalog values for a built-in machine / filament / 0.20mm Standard combination."""
    library = load_preset_library(BUILTIN_CATALOG, None)
    session = SettingsSession(
        BUILTIN_CATALOG,
        library,
        {
            LayerKind.MACHINE.value: machine_preset,
            LayerKind.FILAMENT.value: filament_preset,
            LayerKind.PROCESS.value: "0.20mm Standard",
        },
    )
    resolved = session.resolved()
    return {key: resolved[key] for key in BUILTIN_CATALOG}


def slice_coupon(
    coupon: Coupon, values: dict[str, object], limit: float | None, min_h: float
) -> Toolpath:
    """Slice one coupon with its patched wave constants."""
    settings = SliceSettings.from_values(values).with_machine_limits(min_h)
    body = ledge_body(coupon.x, coupon.y, f"c{coupon.row}{coupon.col}")
    plate = Plate(bodies=(body,), plate_type="textured_pei")
    with patched_waves(coupon.height_mm, coupon.spacing_mm):
        return slice_plate(plate, settings, slope_limit_deg=limit).toolpath


def layer_runs(tp: Toolpath) -> list[tuple[float, Toolpath]]:
    """Split a toolpath into contiguous runs of one layer label (NaN joins the run before)."""
    label = tp.layer.copy()
    for i in range(len(label)):  # forward-fill NaN (a few thousand rows at most per label change)
        if math.isnan(float(label[i])):
            label[i] = label[i - 1] if i else 0.0
    cuts = [0, *(np.flatnonzero(label[1:] != label[:-1]) + 1).tolist(), len(tp)]
    runs = []
    for a, b in itertools.pairwise(cuts):
        mask: NDArray[np.bool_] = np.zeros(len(tp), dtype=bool)
        mask[a:b] = True
        part = Toolpath(
            pos=tp.pos[mask], tool_axis=tp.tool_axis[mask], width=tp.width[mask],
            height=tp.height[mask], feed=tp.feed[mask], feature=tp.feature[mask],
            tool_id=tp.tool_id[mask], region_id=tp.region_id[mask], layer=tp.layer[mask],
        )  # fmt: skip
        runs.append((float(label[a]), part))
    return runs


def merge_by_layer(parts: list[Toolpath], hop_mm: float, travel_feed: float) -> Toolpath:
    """Interleave coupons: every coupon's layer k, then layer k + 1, with a Z-hop between."""
    grouped: dict[float, list[Toolpath]] = {}
    for part in parts:
        for label, run in layer_runs(part):
            grouped.setdefault(label, []).append(run)
    pieces: list[Toolpath] = []
    here: NDArray[np.float64] | None = None
    for label in sorted(grouped):
        for run in grouped[label]:
            if here is not None:
                start = run.pos[0]
                safe = max(float(here[2]), float(run.pos[:, 2].max())) + hop_mm
                hopper = ToolpathBuilder()
                hopper.travel_to(
                    [[here[0], here[1], safe], [start[0], start[1], safe], start],
                    feed=travel_feed, layer=label,
                )  # fmt: skip
                pieces.append(hopper.build())
            pieces.append(run)
            here = run.pos[-1]
    return Toolpath.concat(pieces)


def build(name: str, out_dir: Path) -> tuple[Path, float]:
    """Slice, merge, gate and write one printer's plate. Returns (path, time_s)."""
    machine_id, machine_preset, filament = PRINTERS[name]
    machine = builtin_machine_configs()[machine_id]
    values = resolved_values(machine_preset, filament)
    cone = machine_cone(machine)
    limit = cone.max_layer_slope_deg if cone is not None else None
    coupons = layout()
    parts = [slice_coupon(c, values, limit, machine.layer_height.min_mm) for c in coupons]
    settings = SliceSettings.from_values(values)
    merged = merge_by_layer(parts, settings.z_hop_mm, 40.0)
    report = check_print(merged, machine)
    if not report.ok:
        raise SystemExit(
            f"export gate: {report.violations[0].reason} at {report.violations[0].position}"
        )
    post = PostSettings.from_values(values)
    result = generate_gcode(merged, machine=machine, settings=post, plate_type="textured_pei")
    header = [f"; Q-12 wave matrix, {machine_preset}, {filament}, bead width {BEAD_WIDTH_MM} mm"]
    header += [
        f"; COUPON {c.row},{c.col} height={c.height_mm:.2f} spacing={c.spacing_mm:.3f} "
        f"ratio={c.ratio:.2f} x={c.x:.1f} y={c.y:.1f}"
        for c in coupons
    ]
    path = out_dir / f"q12_wave_matrix_{name}.gcode"
    path.write_text("\n".join(header) + "\n" + result.text, encoding="utf-8", newline="\n")
    seconds = result.estimated_time_s
    return path, seconds


def main() -> int:
    """Write both plates and print what was written."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("out/test-prints"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name in PRINTERS:
        path, seconds = build(name, args.out)
        print(path, f"estimated time {seconds / 60:.1f} min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
