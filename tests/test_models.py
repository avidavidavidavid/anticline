"""The owner's CAD test models load and have the geometry the plan relies on.

These guard the fixtures themselves: if a model in ``3d_models/`` is edited or
re-exported, the numbers PLAN §2 and the stage exit criteria depend on (bounding
boxes, the 5° roof, the 20° collision valley) are re-checked here.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import trimesh
from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_ShapeEnum, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Shape
from pytest_benchmark.fixture import BenchmarkFixture

TAN5 = math.tan(math.radians(5.0))
TAN20 = math.tan(math.radians(20.0))

# (file, solids, faces, (xmin, xmax, ymin, ymax, zmin, zmax)) in mm, as exported.
STEP_CASES = [
    ("10mm_Orientation_Test_Cube.STEP", 1, 9, (-5, 5, -5, 5, 0, 10)),
    ("Sloped_roof_test_piece.STEP", 1, 6, (-5, 5, -5, 5, -2.5, 2.5)),
    ("angled_surface.STEP", 0, 1, (-10, 10, -10, 10, -10 * TAN5, 10 * TAN5)),
    ("wave_surface.STEP", 0, 2, (-10, 10, -10, 10, -10 * TAN5, 0)),
    ("collision_surface_test.STEP", 0, 2, (-10, 10, -10, 10, 0, 10 * TAN20)),
]


def read_step(path: Path) -> TopoDS_Shape:
    """Read a STEP file into one OCCT shape (test helper, not the app importer)."""
    reader = STEPControl_Reader()
    assert reader.ReadFile(str(path)) == IFSelect_RetDone, f"STEP read failed: {path}"
    reader.TransferRoots()
    return reader.OneShape()


def count(shape: TopoDS_Shape, kind: TopAbs_ShapeEnum) -> int:
    explorer = TopExp_Explorer(shape, kind)
    n = 0
    while explorer.More():
        n += 1
        explorer.Next()
    return n


def tight_bbox(shape: TopoDS_Shape) -> tuple[float, float, float, float, float, float]:
    """Exact geometric bounding box (no tolerance padding)."""
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    lo, hi = box.CornerMin(), box.CornerMax()
    return (lo.X(), hi.X(), lo.Y(), hi.Y(), lo.Z(), hi.Z())


@pytest.mark.parametrize(("name", "solids", "faces", "bbox"), STEP_CASES)
def test_step_model_geometry(
    models_dir: Path,
    name: str,
    solids: int,
    faces: int,
    bbox: tuple[float, ...],
) -> None:
    shape = read_step(models_dir / name)
    assert count(shape, TopAbs_SOLID) == solids
    assert count(shape, TopAbs_FACE) == faces
    assert tight_bbox(shape) == pytest.approx(bbox, abs=1e-3)


def planar_faces(shape: TopoDS_Shape) -> tuple[list[tuple[float, float]], int]:
    """Tilt and +Y slope of every planar face, measured from the face's own plane.

    Returns:
        ([(tilt_deg, slope_y), ...] for planar faces, number of non-planar faces).
        tilt_deg is the angle between the face normal and Z (0 = horizontal,
        90 = vertical); slope_y is dz/dy of the plane (NaN for vertical faces).
        Both are independent of the face's orientation flag.
    """
    planes: list[tuple[float, float]] = []
    other = 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        surface = BRepAdaptor_Surface(TopoDS.Face(explorer.Current()))
        if surface.GetType() == GeomAbs_Plane:
            n = surface.Plane().Axis().Direction()
            tilt = math.degrees(math.acos(min(1.0, abs(n.Z()))))
            slope_y = -n.Y() / n.Z() if abs(n.Z()) > 1e-9 else math.nan
            planes.append((tilt, slope_y))
        else:
            other += 1
        explorer.Next()
    return planes, other


def test_roof_face_is_5_degrees_rising_along_plus_y(models_dir: Path) -> None:
    # PLAN §2.1: after lay-flat the roof runs z 4.125 -> 5.000 mm across y -5 -> +5.
    planes, other = planar_faces(read_step(models_dir / "Sloped_roof_test_piece.STEP"))
    assert other == 0
    assert sorted(t for t, _ in planes) == pytest.approx([0, 5, 90, 90, 90, 90], abs=1e-4)
    roof = [s for t, s in planes if 1 < t < 89]
    assert roof == pytest.approx([TAN5], abs=1e-6)


def test_angled_surface_is_5_degrees_rising_along_plus_y(models_dir: Path) -> None:
    planes, other = planar_faces(read_step(models_dir / "angled_surface.STEP"))
    assert other == 0
    assert len(planes) == 1
    assert planes[0] == pytest.approx((5.0, TAN5), abs=1e-6)


def test_collision_surface_is_a_20_degree_v_valley(models_dir: Path) -> None:
    planes, other = planar_faces(read_step(models_dir / "collision_surface_test.STEP"))
    assert other == 0
    down, up = sorted(planes, key=lambda p: p[1])
    assert down == pytest.approx((20.0, -TAN20), abs=1e-6)
    assert up == pytest.approx((20.0, TAN20), abs=1e-6)


def test_wave_surface_is_two_freeform_patches(models_dir: Path) -> None:
    planes, other = planar_faces(read_step(models_dir / "wave_surface.STEP"))
    assert (planes, other) == ([], 2)


def test_orientation_cube_notch_position(models_dir: Path) -> None:
    # The cube is 10 mm with a 5 mm notch removed at x 0..5, y 0..5, z 5..10. Volume and
    # centre of mass pin its orientation: any mirror or rotation about Z moves the COM.
    # Exact values: V = 1000 - 125 = 875; COM = (-5/14, -5/14, 65/14) mm.
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(read_step(models_dir / "10mm_Orientation_Test_Cube.STEP"), props)
    com = props.CentreOfMass()
    assert props.Mass() == pytest.approx(875.0, rel=1e-9)
    assert (com.X(), com.Y(), com.Z()) == pytest.approx((-5 / 14, -5 / 14, 65 / 14), abs=1e-9)


def test_cube_stl_matches_step_shape(models_dir: Path) -> None:
    # SolidWorks exported the STL translated into positive space (x/y/z 0..10), while the STEP
    # keeps the model origin (x/y -5..5). Compare size and volume, not absolute position;
    # importers must not assume STL and STEP of the same part share a frame (S5).
    mesh = trimesh.load_mesh(models_dir / "10mm_Orientation_Test_Cube.STL")
    assert isinstance(mesh, trimesh.Trimesh)
    assert mesh.is_watertight

    shape = read_step(models_dir / "10mm_Orientation_Test_Cube.STEP")
    x0, x1, y0, y1, z0, z1 = tight_bbox(shape)
    assert mesh.extents == pytest.approx((x1 - x0, y1 - y0, z1 - z0), abs=1e-3)

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    assert mesh.volume == pytest.approx(props.Mass(), rel=1e-4)


def test_bench_step_import(benchmark: BenchmarkFixture, models_dir: Path) -> None:
    shape = benchmark(read_step, models_dir / "10mm_Orientation_Test_Cube.STEP")
    assert count(shape, TopAbs_SOLID) == 1
