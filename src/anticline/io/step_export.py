"""Write a generated surface as a STEP file: one smooth B-spline face (ADR-0021).

Context:
    "Export STEP…" in the selection card of a generated surface, so it can be used
    in CAD next to the part (owner, 2026-12-19). The surface becomes a clamped cubic
    B-spline that interpolates the shape's exact heights at the Greville points, its
    control points moved by the body's placement (B-splines are affine invariant, so
    the placed surface is exact too). The file is written as plain STEP AP214 text:
    a ``SHELL_BASED_SURFACE_MODEL`` holding one ``ADVANCED_FACE`` bounded by its four
    edge curves. This OpenCascade build lacks the point-array classes needed to
    build the surface through its API, and writing the text needs nothing else.
    Nothing untrusted is parsed here; the only input is our own ``SurfaceSpec``.

Algorithm:
    1. Control points per side: one per ``CONTROL_SPACING_MM``, between
       ``MIN_CONTROL`` and ``MAX_CONTROL``; uniform interior knots.
    2. Greville abscissae give the control points' x and y; the heights there are
       solved so the spline passes through the shape at those points (two small
       dense solves, one per direction).
    3. The four edges are the B-spline curves of the edge rows of control points
       (exact for a clamped spline), joined in a counter-clockwise loop.
"""

from __future__ import annotations

import datetime
import math
import os
import tempfile
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline import __version__
from anticline.model.primitives import SurfaceSpec
from anticline.model.transform import Transform

DEGREE: Final = 3
CONTROL_SPACING_MM: Final = 1.5
"""Target control-point spacing, mm: dense enough for a few-micron fit on the defaults."""
MIN_CONTROL: Final = 8
MAX_CONTROL: Final = 100
"""Control points per side: a 100 x 100 net is about 1 MB of STEP."""
MIN_POINTS_PER_WAVE: Final = 4.0
"""Control points per wavelength below which a wave would alias (security review)."""


class StepExportError(ValueError):
    """The surface could not be turned into a STEP file."""


def export_surface_step(
    spec: SurfaceSpec, placement: Transform, path: Path, name: str = "surface"
) -> None:
    """Write ``spec``, placed by ``placement``, to ``path`` as a STEP file.

    Args:
        spec: The generated surface.
        placement: The body's placement on the bed (mm, ADR-0004).
        path: Destination; overwritten if it exists.
        name: Product name stored in the file (cleaned to plain ASCII).

    Raises:
        StepExportError: If the placement is degenerate or the fit fails.
        OSError: If the file can't be written.
    """
    text = surface_step_text(spec, placement, name, path.name)
    # Written beside the target and moved into place, so a failed write never
    # leaves a half-written file (security review, 2026-12-19).
    handle, temp = tempfile.mkstemp(prefix=".anticline-", suffix=".step", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="ascii", newline="\n") as out:
            out.write(text)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def surface_step_text(
    spec: SurfaceSpec, placement: Transform, name: str = "surface", file_name: str = "surface.step"
) -> str:
    """The STEP file contents for ``spec`` placed by ``placement`` (see the module doc)."""
    nu = _count(spec.width_mm)
    nv = _count(spec.depth_mm)
    a, b = spec.width_mm / 2.0, spec.depth_mm / 2.0
    spacing = max(spec.width_mm / (nu - DEGREE), spec.depth_mm / (nv - DEGREE))
    if (
        spec.shape.value in ("wave", "ripple")
        and spec.wavelength_mm < MIN_POINTS_PER_WAVE * spacing
    ):
        need = spec.wavelength_mm / MIN_POINTS_PER_WAVE
        size = max(spec.width_mm, spec.depth_mm)
        raise StepExportError(
            f"the waves are too fine to export at this size: a {spec.wavelength_mm:g} mm "
            f"wavelength needs control points every {need:g} mm, but a {size:g} mm surface "
            f"gets one every {spacing:.2g} mm. Make the surface smaller or the waves longer"
        )
    knots_u, gu = _clamped_knots(nu, -a, a)
    knots_v, gv = _clamped_knots(nv, -b, b)
    xx, yy = np.meshgrid(gu, gv, indexing="ij")
    heights = spec.height_at(np.column_stack([xx.ravel(), yy.ravel()])).reshape(nu, nv)
    au = _basis(knots_u, gu, nu)
    av = _basis(knots_v, gv, nv)
    try:
        z = np.linalg.solve(au, heights)
        z = np.linalg.solve(av, z.T).T
    except np.linalg.LinAlgError as exc:
        raise StepExportError(f"the B-spline fit failed ({exc})") from exc
    local = np.stack([xx, yy, z], axis=-1).reshape(-1, 3)
    matrix = np.asarray(placement.matrix, dtype=np.float64)
    if not np.isfinite(matrix).all() or abs(np.linalg.det(matrix[:3, :3])) < 1e-12:
        raise StepExportError("the surface's placement is degenerate")
    world = local @ matrix[:3, :3].T + matrix[:3, 3]
    if not np.isfinite(world).all():
        raise StepExportError("the surface has non-finite points")
    return _write(world.reshape(nu, nv, 3), knots_u, knots_v, _ascii(name), _ascii(file_name))


def _count(size_mm: float) -> int:
    """Control points along a side of ``size_mm``."""
    return min(max(math.ceil(size_mm / CONTROL_SPACING_MM) + DEGREE, MIN_CONTROL), MAX_CONTROL)


def _clamped_knots(n: int, lo: float, hi: float) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """(full knot vector, Greville abscissae) of a clamped cubic spline with ``n`` control points.

    The parameter is the coordinate itself (mm), from ``lo`` to ``hi``.
    """
    interior = np.linspace(lo, hi, n - DEGREE + 1)[1:-1]
    knots = np.concatenate([np.full(DEGREE + 1, lo), interior, np.full(DEGREE + 1, hi)])
    greville = np.array([knots[i + 1 : i + 1 + DEGREE].mean() for i in range(n)])
    return knots, greville


def _basis(knots: NDArray[np.float64], x: NDArray[np.float64], n: int) -> NDArray[np.float64]:
    """B-spline basis values, float64 (len(x), n), by the Cox-de Boor recursion.

    The last basis function is 1 at the right end (the half-open intervals would
    otherwise drop that point).
    """
    t = knots
    span_lo, span_hi = t[:-1], t[1:]
    basis = ((x[:, None] >= span_lo) & (x[:, None] < span_hi)).astype(np.float64)
    last = int(np.flatnonzero(span_hi > span_lo)[-1])
    basis[x >= t[-1], last] = 1.0
    for degree in range(1, DEGREE + 1):
        count = len(t) - degree - 1
        out = np.zeros((len(x), count))
        for i in range(count):
            left = t[i + degree] - t[i]
            right = t[i + degree + 1] - t[i + 1]
            if left > 0.0:
                out[:, i] += (x - t[i]) / left * basis[:, i]
            if right > 0.0:
                out[:, i] += (t[i + degree + 1] - x) / right * basis[:, i + 1]
        basis = out
    return basis[:, :n]


def _distinct(knots: NDArray[np.float64]) -> tuple[list[float], list[int]]:
    """(distinct knot values, multiplicities) as STEP wants them."""
    values: list[float] = []
    mults: list[int] = []
    for k in knots:
        if values and abs(k - values[-1]) < 1e-12:
            mults[-1] += 1
        else:
            values.append(float(k))
            mults.append(1)
    return values, mults


def _real(v: float) -> str:
    """A STEP real: always a mantissa with a point and an exponent."""
    return f"{v:.12E}"


def _ascii(text: str) -> str:
    """Plain printable ASCII without quotes or backslashes (STEP strings are ISO 8859)."""
    cleaned = "".join(c for c in text if 32 <= ord(c) < 127 and c not in "'\\")
    return cleaned[:80] or "surface"


def _write(
    net: NDArray[np.float64],
    knots_u: NDArray[np.float64],
    knots_v: NDArray[np.float64],
    name: str,
    file_name: str,
) -> str:
    """Assemble the STEP text for a control net (nu, nv, 3) and its knot vectors."""
    lines: list[str] = []

    def add(entity: str) -> int:
        lines.append(entity)
        return len(lines)

    def ref(i: int) -> str:
        return f"#{i}"

    def point(p: NDArray[np.float64]) -> int:
        return add(f"CARTESIAN_POINT('',({_real(p[0])},{_real(p[1])},{_real(p[2])}))")

    def curve(points: list[int], knots: NDArray[np.float64]) -> int:
        values, mults = _distinct(knots)
        return add(
            f"B_SPLINE_CURVE_WITH_KNOTS('',{DEGREE},({','.join(map(ref, points))}),"
            f".UNSPECIFIED.,.F.,.F.,({','.join(map(str, mults))}),"
            f"({','.join(map(_real, values))}),.UNSPECIFIED.)"
        )

    app = add("APPLICATION_CONTEXT('automotive design')")
    add(
        "APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',"
        f"2000,{ref(app)})"
    )
    product_ctx = add(f"PRODUCT_CONTEXT('',{ref(app)},'mechanical')")
    product = add(f"PRODUCT('{name}','{name}','',({ref(product_ctx)}))")
    formation = add(f"PRODUCT_DEFINITION_FORMATION('','',{ref(product)})")
    def_ctx = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{ref(app)},'design')")
    definition = add(f"PRODUCT_DEFINITION('design','',{ref(formation)},{ref(def_ctx)})")
    shape = add(f"PRODUCT_DEFINITION_SHAPE('','',{ref(definition)})")
    length = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    angle = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    solid = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    tolerance = add(
        f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-04),{ref(length)},"
        "'distance_accuracy_value','confusion accuracy')"
    )
    context = add(
        f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({ref(tolerance)}))"
        f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({ref(length)},{ref(angle)},{ref(solid)}))"
        "REPRESENTATION_CONTEXT('Context3D','3D Context with UNIT and UNCERTAINTY'))"
    )
    origin = add("CARTESIAN_POINT('',(0.E+00,0.E+00,0.E+00))")
    z_axis = add("DIRECTION('',(0.E+00,0.E+00,1.E+00))")
    x_axis = add("DIRECTION('',(1.E+00,0.E+00,0.E+00))")
    frame = add(f"AXIS2_PLACEMENT_3D('',{ref(origin)},{ref(z_axis)},{ref(x_axis)})")

    nu, nv = net.shape[0], net.shape[1]
    ids = [[point(net[i, j]) for j in range(nv)] for i in range(nu)]
    rows = ",".join("(" + ",".join(map(ref, row)) + ")" for row in ids)
    values_u, mults_u = _distinct(knots_u)
    values_v, mults_v = _distinct(knots_v)
    surface = add(
        f"B_SPLINE_SURFACE_WITH_KNOTS('',{DEGREE},{DEGREE},({rows}),.UNSPECIFIED.,.F.,.F.,.F.,"
        f"({','.join(map(str, mults_u))}),({','.join(map(str, mults_v))}),"
        f"({','.join(map(_real, values_u))}),({','.join(map(_real, values_v))}),.UNSPECIFIED.)"
    )
    corners = {
        key: add(f"VERTEX_POINT('',{ref(ids[i][j])})")
        for key, (i, j) in {
            "00": (0, 0),
            "10": (nu - 1, 0),
            "11": (nu - 1, nv - 1),
            "01": (0, nv - 1),
        }.items()
    }
    bottom = curve([ids[i][0] for i in range(nu)], knots_u)  # v = v0, along u
    right = curve([ids[nu - 1][j] for j in range(nv)], knots_v)  # u = u1, along v
    top = curve([ids[i][nv - 1] for i in range(nu)], knots_u)  # v = v1, along u
    left = curve([ids[0][j] for j in range(nv)], knots_v)  # u = u0, along v
    edges = [
        (add(f"EDGE_CURVE('',{ref(corners['00'])},{ref(corners['10'])},{ref(bottom)},.T.)"), ".T."),
        (add(f"EDGE_CURVE('',{ref(corners['10'])},{ref(corners['11'])},{ref(right)},.T.)"), ".T."),
        (add(f"EDGE_CURVE('',{ref(corners['01'])},{ref(corners['11'])},{ref(top)},.T.)"), ".F."),
        (add(f"EDGE_CURVE('',{ref(corners['00'])},{ref(corners['01'])},{ref(left)},.T.)"), ".F."),
    ]
    oriented = [add(f"ORIENTED_EDGE('',*,*,{ref(e)},{sense})") for e, sense in edges]
    loop = add(f"EDGE_LOOP('',({','.join(map(ref, oriented))}))")
    bound = add(f"FACE_OUTER_BOUND('',{ref(loop)},.T.)")
    face = add(f"ADVANCED_FACE('',({ref(bound)}),{ref(surface)},.T.)")
    shell = add(f"OPEN_SHELL('',({ref(face)}))")
    model = add(f"SHELL_BASED_SURFACE_MODEL('',({ref(shell)}))")
    rep = add(
        f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('{name}',({ref(frame)},{ref(model)}),{ref(context)})"
    )
    add(f"SHAPE_DEFINITION_REPRESENTATION({ref(shape)},{ref(rep)})")

    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%S")
    header = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('Anticline generated anchor surface'),'2;1');",
        f"FILE_NAME('{file_name}','{stamp}',(''),(''),"
        f"'Anticline {_ascii(__version__)}','Anticline','');",
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));",
        "ENDSEC;",
        "DATA;",
    ]
    body = [f"#{i}={entity};" for i, entity in enumerate(lines, start=1)]
    return "\n".join([*header, *body, "ENDSEC;", "END-ISO-10303-21;", ""])
