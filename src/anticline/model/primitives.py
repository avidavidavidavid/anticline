"""Generated anchor surfaces: planes, waves, domes, barrels, saddles and ripples (ADR-0021).

Context:
    A model downloaded as STL never comes with an anchor surface, so without these a
    newcomer needs CAD software before trying non-planar printing (owner,
    2026-12-19). Each shape is a height field z = f(x, y) over a ``width`` x
    ``depth`` rectangle in the body's own frame, centred on the origin, meshed as a
    regular triangle grid. The parameters live in ``SurfaceSpec``; bodies keep it in
    ``Body.generated`` and project files store it instead of a mesh, so a surface
    can be edited after reopening (option B). Values from a project file are
    untrusted: ``SurfaceSpec`` checks every range and the mesh size is capped.

Invariants:
    - Every shape is a single-valued height field (never folds over itself), so it
      is always a valid anchor seen from above; how steep it is, is checked against
      the printer separately (``max_slope_deg``).
    - The mesh's triangles all carry face id 0: the whole surface is one face.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass, replace
from typing import Final

import numpy as np
from numpy.typing import ArrayLike, NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.transform import Transform

MIN_SIZE_MM: Final = 1.0
MAX_SIZE_MM: Final = 1000.0
"""Width and depth limits, mm."""
MAX_SLOPE_PARAM_DEG: Final = 60.0
"""Largest tilt a plane may be given (the printer's own limit is checked separately)."""
MAX_AMPLITUDE_MM: Final = 100.0
"""Largest wave or ripple amplitude, and largest dome, barrel or saddle height, mm."""
MIN_WAVELENGTH_MM: Final = 1.0
MAX_WAVELENGTH_MM: Final = 2000.0
SPACING_MM: Final = 0.5
"""Grid spacing of the mesh, mm (coarser for very large surfaces, see ``MAX_CELLS``)."""
MAX_CELLS: Final = 400
"""Grid cells along each side at most: caps a surface at 320,000 triangles."""
FIT_MARGIN_MM: Final = 5.0
"""How far an auto-fitted surface reaches past the part's footprint on each side, mm."""
DEFAULT_SLOPE_DEG: Final = 7.0
"""Steepest slope of a new surface when the printer's limit is unknown."""
LIMIT_MARGIN_DEG: Final = 0.5
"""A new surface stops this far short of the printer's slope limit (owner, 2026-12-21:
use the printer's full range, just shy of its limit)."""
MESH_MARGIN_DEG: Final = 0.1
"""No mesh triangle of a new surface may come closer than this to the limit."""
SLOPE_SAMPLES: Final = 201
"""Grid samples along each side when finding a surface's steepest slope."""
FLAT_MM: Final = 1e-3
"""A barrel lower than this is flat: its arc radius (span² / 2h) would overflow to
infinity for a microscopic height, which a project file could ask for."""


PARAMETERS: Final = (
    "width_mm",
    "depth_mm",
    "slope_deg",
    "amplitude_mm",
    "wavelength_mm",
    "height_mm",
    "direction_deg",
)
"""The editable numeric fields of a ``SurfaceSpec``."""


class Shape(enum.StrEnum):
    """The generated surface shapes (ADR-0021)."""

    PLANE = "plane"
    WAVE = "wave"
    DOME = "dome"
    BARREL = "barrel"
    SADDLE = "saddle"
    RIPPLE = "ripple"


SHAPE_LABELS: Final = {
    Shape.PLANE: "Tilted plane",
    Shape.WAVE: "Wave",
    Shape.DOME: "Dome",
    Shape.BARREL: "Barrel",
    Shape.SADDLE: "Saddle",
    Shape.RIPPLE: "Ripple",
}
"""Display names, in menu order."""


@dataclass(frozen=True, slots=True)
class SurfaceSpec:
    """One generated surface: its shape and parameters (ADR-0021).

    Attributes:
        shape: Which formula.
        width_mm: Extent along the body's x axis, mm.
        depth_mm: Extent along the body's y axis, mm.
        slope_deg: Plane: tilt, degrees (rising along ``direction``).
        amplitude_mm: Wave and ripple: peak height above the mean, mm.
        wavelength_mm: Wave and ripple: crest to crest, mm.
        height_mm: Dome, barrel and saddle: rise at the centre (negative for a bowl
            or trough; a saddle's ridge), mm.
        direction_deg: Plane, wave, barrel and saddle: which way the feature runs
            in the body's xy plane, degrees from +x.

    Raises:
        ValueError: From ``__post_init__`` for a non-finite or out-of-range value
            (they may come from an untrusted project file), or a barrel taller than
            half its span (the arc would turn vertical).
    """

    shape: Shape
    width_mm: float
    depth_mm: float
    slope_deg: float = 0.0
    amplitude_mm: float = 0.0
    wavelength_mm: float = 20.0
    height_mm: float = 0.0
    direction_deg: float = 0.0

    def __post_init__(self) -> None:
        values = (
            self.width_mm,
            self.depth_mm,
            self.slope_deg,
            self.amplitude_mm,
            self.wavelength_mm,
            self.height_mm,
            self.direction_deg,
        )
        if not all(math.isfinite(v) for v in values):
            raise ValueError("surface parameters must be finite numbers")
        Shape(self.shape)  # raises ValueError for an unknown name
        for name, value in (("width", self.width_mm), ("depth", self.depth_mm)):
            if not MIN_SIZE_MM <= value <= MAX_SIZE_MM:
                raise ValueError(f"surface {name} must be {MIN_SIZE_MM:g} to {MAX_SIZE_MM:g} mm")
        if abs(self.slope_deg) > MAX_SLOPE_PARAM_DEG:
            raise ValueError(f"surface tilt must be at most {MAX_SLOPE_PARAM_DEG:g} deg")
        if abs(self.amplitude_mm) > MAX_AMPLITUDE_MM or abs(self.height_mm) > MAX_AMPLITUDE_MM:
            raise ValueError(f"surface height must be at most {MAX_AMPLITUDE_MM:g} mm")
        if not MIN_WAVELENGTH_MM <= self.wavelength_mm <= MAX_WAVELENGTH_MM:
            raise ValueError(
                f"wavelength must be {MIN_WAVELENGTH_MM:g} to {MAX_WAVELENGTH_MM:g} mm"
            )
        if self.shape is Shape.BARREL and abs(self.height_mm) >= _spans(self)[1]:
            raise ValueError("a barrel must be lower than half its span")

    @property
    def label(self) -> str:
        """The shape's display name."""
        return SHAPE_LABELS[self.shape]

    def height_at(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Height z at each point of the body's own frame, float64 (n,), mm.

        Args:
            xy: Points, float (n, 2), mm, inside the rectangle (outside, the formula
                simply continues).
        """
        q = np.atleast_2d(np.asarray(xy, dtype=np.float64))
        return _field(self, q[:, 0], q[:, 1])[0]

    def max_slope_deg(self) -> float:
        """The steepest slope anywhere on the surface, degrees from horizontal.

        Algorithm:
            The analytic gradient on a ``SLOPE_SAMPLES`` grid that includes the
            edges and corners (where planes, domes, barrels and saddles are
            steepest); waves and ripples reach their peak slope between samples by
            at most a few percent of a degree.
        """
        a, b = self.width_mm / 2.0, self.depth_mm / 2.0
        x, y = np.meshgrid(np.linspace(-a, a, SLOPE_SAMPLES), np.linspace(-b, b, SLOPE_SAMPLES))
        _z, gx, gy = _field(self, x.ravel(), y.ravel())
        if self.shape in (Shape.WAVE, Shape.RIPPLE):
            # Their steepest slope is known exactly when a whole period fits.
            peak = 2.0 * math.pi * abs(self.amplitude_mm) / self.wavelength_mm
            gmax = max(float(np.hypot(gx, gy).max()), peak if _period_fits(self) else 0.0)
        else:
            gmax = float(np.hypot(gx, gy).max())
        return math.degrees(math.atan(gmax))


def _spans(spec: SurfaceSpec) -> tuple[float, float]:
    """(half span along ``direction``, half span across it), mm, over the rectangle."""
    a, b = spec.width_mm / 2.0, spec.depth_mm / 2.0
    t = math.radians(spec.direction_deg)
    c, s = abs(math.cos(t)), abs(math.sin(t))
    return a * c + b * s, a * s + b * c


def _period_fits(spec: SurfaceSpec) -> bool:
    """True if a quarter wavelength fits in the rectangle (a wave reaches its steepest)."""
    if spec.shape is Shape.WAVE:
        return 2.0 * _spans(spec)[0] >= spec.wavelength_mm / 2.0
    a, b = spec.width_mm / 2.0, spec.depth_mm / 2.0
    return math.hypot(a, b) >= spec.wavelength_mm / 4.0


def _field(
    spec: SurfaceSpec, x: NDArray[np.float64], y: NDArray[np.float64]
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """(z, dz/dx, dz/dy) at points of the body's own frame, each float64 (n,)."""
    t = math.radians(spec.direction_deg)
    c, s = math.cos(t), math.sin(t)
    u, v = x * c + y * s, -x * s + y * c  # along and across ``direction``
    a, b = spec.width_mm / 2.0, spec.depth_mm / 2.0
    zero = np.zeros_like(x)
    if spec.shape is Shape.PLANE:
        k = math.tan(math.radians(spec.slope_deg))
        return k * u, zero + k * c, zero + k * s
    if spec.shape is Shape.WAVE:
        w = 2.0 * math.pi / spec.wavelength_mm
        dzdu = spec.amplitude_mm * w * np.cos(w * u)
        return spec.amplitude_mm * np.sin(w * u), dzdu * c, dzdu * s
    if spec.shape is Shape.DOME:
        h = spec.height_mm
        z = h * (1.0 - ((x / a) ** 2 + (y / b) ** 2) / 2.0)
        return z, -h * x / (a * a), -h * y / (b * b)
    if spec.shape is Shape.BARREL:
        h, span = spec.height_mm, _spans(spec)[1]
        if abs(h) < FLAT_MM:
            return zero, zero, zero
        radius = (span * span + h * h) / (2.0 * abs(h))
        root = np.sqrt(np.maximum(radius * radius - v * v, 1e-12))
        z = math.copysign(1.0, h) * (root - (radius - abs(h)))
        dzdv = -math.copysign(1.0, h) * v / root
        return z, dzdv * -s, dzdv * c
    if spec.shape is Shape.SADDLE:
        su, sv = _spans(spec)
        h = spec.height_mm
        z = h * ((u / su) ** 2 - (v / sv) ** 2)
        dzdu, dzdv = 2.0 * h * u / (su * su), -2.0 * h * v / (sv * sv)
        return z, dzdu * c - dzdv * s, dzdu * s + dzdv * c
    # Shape.RIPPLE
    w = 2.0 * math.pi / spec.wavelength_mm
    r = np.hypot(x, y)
    dzdr = -spec.amplitude_mm * w * np.sin(w * r)
    safe = np.where(r > 1e-12, r, 1.0)
    return spec.amplitude_mm * np.cos(w * r), dzdr * x / safe, dzdr * y / safe


def grid_cells(spec: SurfaceSpec, spacing_mm: float = SPACING_MM) -> tuple[int, int]:
    """(cells along x, cells along y) of the surface's mesh, each 1..``MAX_CELLS``.

    Raises:
        ValueError: If ``spacing_mm`` is not positive.
    """
    if not spacing_mm > 0.0:
        raise ValueError("grid spacing must be positive")
    nx = min(max(1, math.ceil(spec.width_mm / spacing_mm)), MAX_CELLS)
    ny = min(max(1, math.ceil(spec.depth_mm / spacing_mm)), MAX_CELLS)
    return nx, ny


def surface_triangle_count(spec: SurfaceSpec, spacing_mm: float = SPACING_MM) -> int:
    """How many triangles ``surface_mesh`` will make, without building it.

    Used to keep a project within its triangle budget before any mesh is built
    (security review, 2026-12-19).
    """
    nx, ny = grid_cells(spec, spacing_mm)
    return 2 * nx * ny


def surface_mesh(spec: SurfaceSpec, spacing_mm: float = SPACING_MM) -> TriMesh:
    """The surface as a triangle grid in the body's own frame, centred on the origin.

    Args:
        spec: The surface.
        spacing_mm: Target grid spacing, mm; larger surfaces use fewer cells so
            neither side has more than ``MAX_CELLS``.

    Returns:
        A mesh with (nx + 1)(ny + 1) vertices and 2 nx ny triangles, facing up
        (counter-clockwise seen from above).

    Complexity:
        O(nx · ny), at most ``MAX_CELLS``² cells.
    """
    nx, ny = grid_cells(spec, spacing_mm)
    a, b = spec.width_mm / 2.0, spec.depth_mm / 2.0
    x, y = np.meshgrid(np.linspace(-a, a, nx + 1), np.linspace(-b, b, ny + 1))
    z = _field(spec, x.ravel(), y.ravel())[0]
    vertices = np.column_stack([x.ravel(), y.ravel(), z])
    i, j = np.meshgrid(np.arange(nx), np.arange(ny))
    p0 = (j * (nx + 1) + i).ravel()
    p1, p2, p3 = p0 + 1, p0 + nx + 2, p0 + nx + 1
    faces = np.concatenate([np.column_stack([p0, p1, p2]), np.column_stack([p0, p2, p3])])
    return TriMesh(vertices=vertices, faces=faces.astype(np.int32))


def surface_body(spec: SurfaceSpec, body_id: str, name: str | None = None) -> Body:
    """A new anchor surface body for ``spec``, at the origin (identity placement)."""
    mesh = surface_mesh(spec)
    body = body_from_mesh(
        body_id,
        name or spec.label,
        mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=np.zeros(len(mesh.faces), dtype=np.int32),
    )
    return replace(body, generated=spec)


def with_parameter(spec: SurfaceSpec, key: str, value: float) -> SurfaceSpec:
    """``spec`` with one numeric field (``PARAMETERS``) changed, re-validated.

    Raises:
        ValueError: For an unknown field, or a value ``SurfaceSpec`` rejects.
    """
    if key not in PARAMETERS:
        raise ValueError(f"{key!r} is not a surface parameter")
    values = {name: float(getattr(spec, name)) for name in PARAMETERS}
    values[key] = float(value)
    return SurfaceSpec(spec.shape, **values)


def with_spec(body: Body, spec: SurfaceSpec) -> Body:
    """``body`` rebuilt for new parameters: same id, name, placement and anchor modes."""
    mesh = surface_mesh(spec)
    return replace(
        body,
        mesh=mesh,
        face_ids=np.zeros(len(mesh.faces), dtype=np.int32),
        generated=spec,
        anchor_faces=frozenset(),
        anchor_triangles=frozenset(),
    )


def default_spec(
    shape: Shape, width_mm: float, depth_mm: float, slope_limit_deg: float | None = None
) -> SurfaceSpec:
    """A new surface of ``shape`` whose steepest slope is just shy of the printer's limit.

    Args:
        shape: Which surface.
        width_mm: Its extent along x, mm.
        depth_mm: Its extent along y, mm.
        slope_limit_deg: The printer's layer-slope limit, or None if unknown. The
            steepest slope is the limit less ``LIMIT_MARGIN_DEG``, or
            ``DEFAULT_SLOPE_DEG`` without a limit.

    Algorithm:
        Each shape's main parameter is set from the target slope with its formula
        (for example a wave's amplitude is tan(target) · wavelength / 2π), then
        scaled down if ``max_slope_deg`` still comes out steeper. With a limit, the
        mesh is checked too: flat triangles over a curve can be a little steeper
        than the curve, so the surface shrinks until every triangle stays
        ``MESH_MARGIN_DEG`` under the limit (the slicer checks the triangles).
    """
    if slope_limit_deg is None:
        return _initial_spec(shape, width_mm, depth_mm, DEFAULT_SLOPE_DEG)
    target = max(slope_limit_deg - LIMIT_MARGIN_DEG, 0.5 * slope_limit_deg)
    spec = _initial_spec(shape, width_mm, depth_mm, target)
    for _ in range(60):
        if mesh_slope_deg(spec) <= slope_limit_deg - MESH_MARGIN_DEG:
            break
        spec = replace(
            spec,
            slope_deg=spec.slope_deg * 0.98,
            height_mm=spec.height_mm * 0.98,
            amplitude_mm=spec.amplitude_mm * 0.98,
        )
    return spec


def mesh_slope_deg(spec: SurfaceSpec) -> float:
    """The steepest triangle of ``surface_mesh(spec)``, degrees from horizontal."""
    mesh = surface_mesh(spec)
    tri = mesh.vertices[mesh.faces]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(normal, axis=1)
    up = normal[:, 2] / np.where(length > 0.0, length, 1.0)
    return math.degrees(math.acos(float(np.clip(up.min(), -1.0, 1.0))))


def _initial_spec(shape: Shape, width_mm: float, depth_mm: float, target: float) -> SurfaceSpec:
    """``shape`` with its main parameter set so its steepest slope is ``target`` degrees."""
    k = math.tan(math.radians(target))
    a, b = width_mm / 2.0, depth_mm / 2.0
    base = SurfaceSpec(shape, width_mm, depth_mm)
    if shape is Shape.PLANE:
        return replace(base, slope_deg=target)
    if shape in (Shape.WAVE, Shape.RIPPLE):
        wavelength = min(max(0.75 * min(width_mm, depth_mm), 10.0), 60.0)
        return _scaled(
            replace(base, wavelength_mm=wavelength, amplitude_mm=k * wavelength / (2 * math.pi)),
            target,
        )
    if shape is Shape.DOME:
        return _scaled(replace(base, height_mm=k / math.hypot(1.0 / a, 1.0 / b)), target)
    if shape is Shape.SADDLE:
        su, sv = _spans(base)
        return _scaled(replace(base, height_mm=k / (2.0 * math.hypot(1.0 / su, 1.0 / sv))), target)
    # Shape.BARREL: a circular arc whose edge slope is k rises s·(sqrt(1 + k²) - 1)/k.
    span = _spans(base)[1]
    height = span * (math.sqrt(1.0 + k * k) - 1.0) / k if k > 0.0 else 0.0
    return _scaled(replace(base, height_mm=min(height, 0.5 * span)), target)


def _scaled(spec: SurfaceSpec, target_deg: float) -> SurfaceSpec:
    """``spec`` with its height or amplitude reduced until the steepest slope <= target."""
    for _ in range(20):
        if spec.max_slope_deg() <= target_deg + 1e-6:
            return spec
        spec = replace(spec, height_mm=spec.height_mm * 0.9, amplitude_mm=spec.amplitude_mm * 0.9)
    return spec


def fit_to_part(
    shape: Shape,
    part: Body,
    slope_limit_deg: float | None = None,
    margin_mm: float = FIT_MARGIN_MM,
) -> tuple[SurfaceSpec, Transform]:
    """A surface sized to cover ``part``'s footprint, and its placement at mid-height.

    Args:
        shape: Which surface.
        part: The selected part (as placed on the bed).
        slope_limit_deg: The printer's slope limit, or None (see ``default_spec``).
        margin_mm: How far it reaches past the footprint on each side, mm.

    Returns:
        (spec, placement): the rectangle is the footprint plus ``margin_mm`` all
        round, centred over the part at the middle of its height.
    """
    lo, hi = part.world_bounds()
    width = min(max(float(hi[0] - lo[0]) + 2.0 * margin_mm, MIN_SIZE_MM), MAX_SIZE_MM)
    depth = min(max(float(hi[1] - lo[1]) + 2.0 * margin_mm, MIN_SIZE_MM), MAX_SIZE_MM)
    centre = (float(lo[0] + hi[0]) / 2.0, float(lo[1] + hi[1]) / 2.0, float(lo[2] + hi[2]) / 2.0)
    spec = default_spec(shape, width, depth, slope_limit_deg)
    return spec, Transform.identity().with_translation(centre)
