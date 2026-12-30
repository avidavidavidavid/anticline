"""Balanced parts in project files: round trip, schema 4, hostile entries (ADR-0030)."""

from __future__ import annotations

import base64
import dataclasses
import json
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest

from anticline.io.project_balance import (
    BalanceDoc,
    read_balance,
    write_balance,
)
from anticline.io.project_codec import OpenedProject, open_project_file, save_project_file
from anticline.io.project_file import (
    MAX_MANIFEST_BYTES,
    ONE_PLATE_SCHEMA_VERSION,
    PLATES_SCHEMA_VERSION,
    PROJECT_SCHEMA_VERSION,
    ProjectFileError,
    SettingsDoc,
)
from anticline.io.step_mesh import TriMesh
from anticline.model.balance import (
    MAX_NODES,
    SHARE_DIGITS,
    SHARE_RANGE,
    Balance,
    BalanceGoal,
    WidthField,
)
from anticline.model.body import Body, SourceRef, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate, Project
from anticline.model.transform import Transform

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def box_mesh(sx: float, sy: float, sz: float) -> TriMesh:
    """A closed box from (0, 0, 0) to (sx, sy, sz)."""
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    return TriMesh(corners * (sx, sy, sz), np.array(tris, dtype=np.int32))


Edit = Callable[[dict[str, Any]], None]


# ------------------------------------------------------------------------ builders
SOURCE = "box.stl"


def surface(body_id: str, x: float = 0.0) -> Body:
    """A small box part that comes from a source file (only such parts can be balanced)."""
    body = body_from_mesh(body_id, f"name {body_id}", box_mesh(10.0, 8.0, 6.0))
    return set_position(dataclasses.replace(body, source=SourceRef(SOURCE, 0)), x, 10.0, 0.0)


def sources_of(tmp_path: Path) -> dict[str, Path]:
    """The source file of ``surface`` parts, written once into ``tmp_path``."""
    path = tmp_path / "sources" / SOURCE
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        mesh = box_mesh(10.0, 8.0, 6.0)
        lines = ["solid box"]
        for tri in mesh.faces:
            a, b, c = mesh.vertices[tri]
            n = np.cross(b - a, c - a)
            n = n / np.linalg.norm(n)
            lines.append(f"facet normal {n[0]:.6f} {n[1]:.6f} {n[2]:.6f}\n outer loop")
            lines += [f"  vertex {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}" for v in (a, b, c)]
            lines.append(" endloop\nendfacet")
        lines.append("endsolid box")
        path.write_text("\n".join(lines))
    return {SOURCE: path}


def balance(
    seed: int = 1,
    goal: BalanceGoal = BalanceGoal.EITHER,
    target_g: float | None = None,
    shape: tuple[int, int, int] = (3, 4, 2),
) -> Balance:
    rng = np.random.default_rng(seed)
    shares = np.round(rng.uniform(0.9, 1.4, shape), SHARE_DIGITS)
    direction = np.array([0.0, 0.6, 0.8])
    return Balance(
        home=Transform.from_parts((40.0, 50.0, 0.0), (0.0, 0.0, 33.0)),
        axis_point=np.array([1.5, -2.25, 0.125]),
        axis_direction=direction,
        goal=goal,
        widths=WidthField(np.array([-3.0, -4.5, 0.0]), 5.0, shares),
        target_g=target_g,
        fingerprint="ab12" * 16,
    )


def balanced(body_id: str, which: Balance | None = None, x: float = 0.0) -> Body:
    return dataclasses.replace(surface(body_id, x), balance=which or balance())


def project_of(*bodies: Body) -> Project:
    return Project(plates=(Plate(bodies=bodies),))


def out(tmp_path: Path, name: str = "out") -> Path:
    folder = tmp_path / name
    folder.mkdir()
    return folder


def saved_json(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        doc: dict[str, Any] = json.loads(archive.read("project.json"))
    return doc


def save(tmp_path: Path, project: Project, name: str = "p.anticline") -> Path:
    path = tmp_path / name
    assert save_project_file(path, project, sources_of(tmp_path), SettingsDoc()) == []
    return path


def roundtrip(tmp_path: Path, project: Project) -> OpenedProject:
    return open_project_file(save(tmp_path, project), out(tmp_path))


def tampered(tmp_path: Path, edit: Edit, project: Project | None = None) -> Path:
    path = save(
        tmp_path, project or project_of(balanced("a"), surface("b", 50.0)), "good.anticline"
    )
    raw = saved_json(path)
    edit(raw)
    bad = tmp_path / "bad.anticline"
    with zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", msgspec.json.encode(raw))
        with zipfile.ZipFile(path) as good:
            for name in good.namelist():
                if name != "project.json":
                    archive.writestr(name, good.read(name))
    return bad


def opened_bodies(opened: OpenedProject) -> dict[str, Body]:
    return {b.id: b for plate in opened.project.plates for b in plate.bodies}


# ----------------------------------------------------------------------- the round trip
def test_a_balance_survives_a_save_and_open_exactly(tmp_path: Path) -> None:
    original = balance()
    opened = roundtrip(tmp_path, project_of(balanced("a", original)))
    assert opened.warnings == ()
    again = opened_bodies(opened)["a"].balance
    assert again is not None
    assert again == original
    assert again.home == original.home
    assert again.goal is original.goal
    assert again.fingerprint == original.fingerprint
    assert again.widths.shares == pytest.approx(original.widths.shares, abs=0.0)
    assert again.widths.origin == pytest.approx(original.widths.origin, abs=0.0)
    assert again.widths.cell_mm == original.widths.cell_mm
    assert again.axis_direction == pytest.approx(original.axis_direction, abs=0.0)


@pytest.mark.parametrize(
    ("goal", "target"),
    [
        (BalanceGoal.EITHER, None),
        (BalanceGoal.ADD, None),
        (BalanceGoal.REMOVE, None),
        (BalanceGoal.WEIGHT, 12.5),
    ],
)
def test_every_goal_round_trips(tmp_path: Path, goal: BalanceGoal, target: float | None) -> None:
    original = balance(goal=goal, target_g=target)
    again = opened_bodies(roundtrip(tmp_path, project_of(balanced("a", original))))["a"].balance
    assert again is not None
    assert again.goal is goal
    assert again.target_g == target
    assert again == original


def test_a_second_round_trip_gives_the_same_file_contents(tmp_path: Path) -> None:
    first = roundtrip(tmp_path, project_of(balanced("a")))
    second_path = tmp_path / "second.anticline"
    save_project_file(second_path, first.project, first.sources, SettingsDoc())
    assert saved_json(second_path)["balances"] == saved_json(tmp_path / "p.anticline")["balances"]


def test_the_share_numbers_are_exact_to_the_digits_that_are_kept() -> None:
    shares = np.array([0.8751, 1.0, 1.4999, 1.0001, 0.9999, 1.2345, 1.5, 1.0]).reshape(2, 2, 2)
    original = dataclasses.replace(balance(), widths=WidthField(np.zeros(3), 5.0, shares))
    again = read_balance(write_balance(original), original.home)
    assert again.widths.shares == pytest.approx(shares, abs=0.5 * 10.0**-SHARE_DIGITS)
    assert again.widths.shares == pytest.approx(np.round(shares, SHARE_DIGITS), abs=1e-12)


def test_copies_of_a_part_share_one_entry(tmp_path: Path) -> None:
    shared = balance()
    other = balance(seed=7)
    project = project_of(
        balanced("a", shared, 0.0),
        balanced("b", shared, 40.0),
        balanced("c", other, 80.0),
        surface("d", 120.0),
    )
    path = save(tmp_path, project)
    raw = saved_json(path)
    assert len(raw["balances"]) == 2
    indexes = {b["id"]: b.get("balance") for b in raw["bodies"]}
    assert indexes == {"a": 0, "b": 0, "c": 1, "d": None}
    opened = open_project_file(path, out(tmp_path))
    bodies = opened_bodies(opened)
    assert bodies["a"].balance is bodies["b"].balance  # one object, as one entry
    assert bodies["a"].balance == shared
    assert bodies["c"].balance == other
    assert bodies["d"].balance is None


def test_balances_on_several_plates_round_trip(tmp_path: Path) -> None:
    project = Project(
        plates=(
            Plate(bodies=(balanced("a"),), name="One"),
            Plate(bodies=(surface("b"), balanced("c", balance(seed=3))), name="Two"),
        ),
        active=1,
    )
    opened = roundtrip(tmp_path, project)
    assert opened.warnings == ()
    assert [[b.id for b in p.bodies] for p in opened.project.plates] == [["a"], ["b", "c"]]
    assert opened.project.plates[0].bodies[0].balance == balance()
    assert opened.project.plates[1].bodies[0].balance is None
    assert opened.project.plates[1].bodies[1].balance == balance(seed=3)


def test_the_balance_of_a_moved_part_keeps_where_it_was_balanced(tmp_path: Path) -> None:
    body = balanced("a")
    moved = body.with_transform(Transform.from_parts((90.0, 20.0, 0.0), (0.0, 0.0, 120.0)))
    again = opened_bodies(roundtrip(tmp_path, project_of(moved)))["a"]
    assert again.transform == moved.transform
    assert again.balance is not None
    assert again.balance.home == body.balance.home  # type: ignore[union-attr]


# --------------------------------------------------------------------------- schema
def test_a_project_with_a_balanced_part_is_schema_4(tmp_path: Path) -> None:
    raw = saved_json(save(tmp_path, project_of(balanced("a"))))
    assert raw["schema_version"] == PROJECT_SCHEMA_VERSION == 4
    assert len(raw["balances"]) == 1
    assert raw["bodies"][0]["balance"] == 0
    assert "plates" in raw  # written the way several plates are


def test_one_unbalanced_plate_stays_schema_2_without_new_keys(tmp_path: Path) -> None:
    raw = saved_json(save(tmp_path, project_of(surface("a"))))
    assert raw["schema_version"] == ONE_PLATE_SCHEMA_VERSION == 2
    assert "balances" not in raw
    assert all("balance" not in body for body in raw["bodies"])


def test_several_plates_without_a_balanced_part_stay_schema_3(tmp_path: Path) -> None:
    project = Project(plates=(Plate(bodies=(surface("a"),), name="x"), Plate(plate_type="cool")))
    raw = saved_json(save(tmp_path, project))
    assert raw["schema_version"] == PLATES_SCHEMA_VERSION == 3
    assert "balances" not in raw
    assert all("balance" not in body for body in raw["bodies"])


def test_removing_the_balance_gives_the_old_versions_back(tmp_path: Path) -> None:
    body = balanced("a")
    plain = dataclasses.replace(body, balance=None)
    assert saved_json(save(tmp_path, project_of(plain)))["schema_version"] == 2


def test_a_balance_in_a_schema_3_file_is_refused(tmp_path: Path) -> None:
    def old(raw: dict[str, Any]) -> None:
        raw["schema_version"] = 3

    with pytest.raises(ProjectFileError, match="schema 4"):
        open_project_file(tampered(tmp_path, old), out(tmp_path, "o"))


def test_a_balance_in_a_schema_2_file_is_refused(tmp_path: Path) -> None:
    def old(raw: dict[str, Any]) -> None:
        raw["schema_version"] = 2

    with pytest.raises(ProjectFileError):
        open_project_file(tampered(tmp_path, old), out(tmp_path, "o"))


def test_a_newer_schema_is_refused(tmp_path: Path) -> None:
    def newer(raw: dict[str, Any]) -> None:
        raw["schema_version"] = 5

    with pytest.raises(ProjectFileError, match="newer Anticline"):
        open_project_file(tampered(tmp_path, newer), out(tmp_path, "o"))


# ---------------------------------------------------------------- hostile entries
def entry(raw: dict[str, Any]) -> dict[str, Any]:
    first: dict[str, Any] = raw["balances"][0]
    return first


def set_shares(raw: dict[str, Any], shares: np.ndarray[Any, Any]) -> None:
    entry(raw)["shares"] = base64.b64encode(shares.astype("<u2").tobytes()).decode()


def not_restored(opened: OpenedProject) -> None:
    """The part opened without a balance, and the user was told."""
    bodies = opened_bodies(opened)
    assert set(bodies) == {"a", "b"}
    assert bodies["a"].balance is None
    assert any("balance" in w for w in opened.warnings)
    assert bodies["b"].balance is None


def truncated(raw: dict[str, Any]) -> None:
    entry(raw)["shares"] = entry(raw)["shares"][:-8]


def too_long(raw: dict[str, Any]) -> None:
    entry(raw)["shares"] += "AAAAAAAA"


def too_many_points(raw: dict[str, Any]) -> None:
    n = int(np.ceil((MAX_NODES + 1) ** 0.5))
    entry(raw)["grid_size"] = [n, n, 2] if n * n * 2 > MAX_NODES else [n, n, 3]
    set_shares(raw, np.full(entry(raw)["grid_size"], 10000))


def shares_too_small(raw: dict[str, Any]) -> None:
    set_shares(raw, np.full((3, 4, 2), int(SHARE_RANGE[0] * 10_000) - 1))


def shares_too_large(raw: dict[str, Any]) -> None:
    set_shares(raw, np.full((3, 4, 2), int(SHARE_RANGE[1] * 10_000) + 1))


def shares_zero(raw: dict[str, Any]) -> None:
    set_shares(raw, np.zeros((3, 4, 2)))


def axis_without_direction(raw: dict[str, Any]) -> None:
    entry(raw)["axis_direction"] = [0.0, 0.0, 0.0]


def axis_not_unit(raw: dict[str, Any]) -> None:
    entry(raw)["axis_direction"] = [0.0, 0.0, 2.0]


def weight_missing(raw: dict[str, Any]) -> None:
    entry(raw).update(goal="weight", target_g=None)


def weight_without_goal(raw: dict[str, Any]) -> None:
    entry(raw).update(goal="either", target_g=5.0)


def axis_point_huge(raw: dict[str, Any]) -> None:
    entry(raw)["axis_point"] = [1e12, 0.0, 0.0]


def origin_huge(raw: dict[str, Any]) -> None:
    entry(raw)["grid_origin"] = [0.0, -1e12, 0.0]


WARNED = [
    truncated,
    too_long,
    too_many_points,
    shares_too_small,
    shares_too_large,
    shares_zero,
    axis_without_direction,
    axis_not_unit,
    weight_missing,
    weight_without_goal,
    axis_point_huge,
    origin_huge,
]


@pytest.mark.parametrize("edit", WARNED, ids=lambda f: f.__name__)
def test_a_bad_entry_is_refused_or_the_part_opens_without_it(tmp_path: Path, edit: Edit) -> None:
    path = tampered(tmp_path, edit)
    try:
        opened = open_project_file(path, out(tmp_path, "o"))
    except ProjectFileError:
        return  # refusing the whole file is allowed for a structurally bad entry
    not_restored(opened)


@pytest.mark.parametrize(
    "edit",
    [
        truncated,
        too_long,
        shares_too_small,
        shares_too_large,
        shares_zero,
        axis_without_direction,
        weight_missing,
        axis_point_huge,
    ],
    ids=lambda f: f.__name__,
)
def test_these_bad_entries_leave_the_part_open_with_a_warning(tmp_path: Path, edit: Edit) -> None:
    opened = open_project_file(tampered(tmp_path, edit), out(tmp_path, "o"))
    not_restored(opened)


def test_a_warning_names_the_part_and_says_to_balance_again(tmp_path: Path) -> None:
    opened = open_project_file(tampered(tmp_path, truncated), out(tmp_path, "o"))
    (warning,) = opened.warnings
    assert "name a" in warning
    assert "balance" in warning


def test_one_bad_entry_does_not_spoil_the_good_ones(tmp_path: Path) -> None:
    project = project_of(balanced("a", balance(1)), balanced("b", balance(2), 50.0))
    opened = open_project_file(tampered(tmp_path, truncated, project), out(tmp_path, "o"))
    bodies = opened_bodies(opened)
    assert bodies["a"].balance is None
    assert bodies["b"].balance == balance(2)
    assert len(opened.warnings) == 1


def test_all_the_copies_of_a_bad_entry_are_without_a_balance_and_there_is_one_warning(
    tmp_path: Path,
) -> None:
    shared = balance()
    project = project_of(balanced("a", shared), balanced("b", shared, 50.0))
    opened = open_project_file(tampered(tmp_path, truncated, project), out(tmp_path, "o"))
    assert all(b.balance is None for b in opened_bodies(opened).values())
    (warning,) = opened.warnings
    assert "name a" in warning
    assert "name b" in warning
    assert "their balances were not restored" in warning
    assert "balance them again" in warning


def test_many_copies_of_a_bad_entry_are_named_five_and_then_counted(tmp_path: Path) -> None:
    shared = balance()
    bodies = [balanced(f"p{i}", shared, 20.0 * i) for i in range(8)]
    opened = open_project_file(
        tampered(tmp_path, truncated, project_of(*bodies)), out(tmp_path, "o")
    )
    (warning,) = opened.warnings
    for i in range(5):
        assert f"name p{i}" in warning
    for i in range(5, 8):
        assert f"name p{i}" not in warning
    assert "and 3 more" in warning


def test_one_part_with_a_bad_entry_has_the_single_part_sentence(tmp_path: Path) -> None:
    opened = open_project_file(tampered(tmp_path, truncated), out(tmp_path, "o"))
    (warning,) = opened.warnings
    assert warning.startswith("name a: its balance was not restored (")
    assert warning.endswith("); balance it again")


def test_a_good_entry_shared_by_copies_opens_as_one_object(tmp_path: Path) -> None:
    shared = balance()
    project = project_of(*(balanced(f"p{i}", shared, 20.0 * i) for i in range(4)))
    opened = roundtrip(tmp_path, project)
    found = [b.balance for b in opened_bodies(opened).values()]
    assert all(f is found[0] for f in found)


@pytest.mark.parametrize(
    "edit",
    [
        lambda raw: raw["bodies"][0].__setitem__("balance", 1),
        lambda raw: raw["bodies"][0].__setitem__("balance", -1),
        lambda raw: raw["bodies"][0].__setitem__("balance", 10**9),
        lambda raw: raw["bodies"][0].__setitem__("balance", "0"),
        lambda raw: raw.__setitem__("balances", []),
        lambda raw: raw.pop("balances"),
    ],
    ids=["past the end", "negative", "huge", "text", "no entries", "list missing"],
)
def test_an_index_out_of_range_is_refused(tmp_path: Path, edit: Edit) -> None:
    with pytest.raises(ProjectFileError):
        open_project_file(tampered(tmp_path, edit), out(tmp_path, "o"))


def test_an_index_that_does_not_exist_says_so(tmp_path: Path) -> None:
    def past(raw: dict[str, Any]) -> None:
        raw["bodies"][0]["balance"] = 5

    with pytest.raises(ProjectFileError, match="doesn't exist"):
        open_project_file(tampered(tmp_path, past), out(tmp_path, "o"))


@pytest.mark.parametrize(
    "edit",
    [
        lambda raw: entry(raw).__setitem__("shares", "not base64 !!!"),
        lambda raw: entry(raw).__setitem__("shares", 5),
        lambda raw: entry(raw).__setitem__("shares", None),
        lambda raw: entry(raw).__setitem__("grid_size", [1, 3, 3]),
        lambda raw: entry(raw).__setitem__("grid_size", [2, 3]),
        lambda raw: entry(raw).__setitem__("grid_size", [2, 3, MAX_NODES + 1]),
        lambda raw: entry(raw).__setitem__("grid_size", [-2, 3, 3]),
        lambda raw: entry(raw).__setitem__("grid_cell_mm", 0.0),
        lambda raw: entry(raw).__setitem__("grid_cell_mm", -5.0),
        lambda raw: entry(raw).__setitem__("grid_cell_mm", 1e9),
        lambda raw: entry(raw).__setitem__("goal", "all"),
        lambda raw: entry(raw).__setitem__("target_g", -3.0),
        lambda raw: entry(raw).__setitem__("target_g", 1e12),
        lambda raw: entry(raw).__setitem__("fingerprint", "XYZ"),
        lambda raw: entry(raw).__setitem__("fingerprint", "a" * 65),
        lambda raw: entry(raw).__setitem__("fingerprint", "ab\n"),
        lambda raw: entry(raw).__setitem__("home", [1.0] * 15),
        lambda raw: entry(raw).__setitem__("axis_point", [0.0, 0.0]),
        lambda raw: entry(raw).__setitem__("extra", 1),
        lambda raw: entry(raw).pop("shares"),
        lambda raw: entry(raw).pop("goal"),
        lambda raw: raw.__setitem__("balances", [None]),
    ],
    ids=[
        "bad base64",
        "number as shares",
        "null shares",
        "grid of 1",
        "grid of 2 numbers",
        "grid too long",
        "negative grid",
        "cell 0",
        "negative cell",
        "huge cell",
        "unknown goal",
        "negative weight",
        "huge weight",
        "fingerprint not hex",
        "fingerprint too long",
        "fingerprint with newline",
        "home too short",
        "axis point too short",
        "extra key",
        "no shares",
        "no goal",
        "null entry",
    ],
)
def test_malformed_entries_are_refused_or_leave_the_part_open_without_it(
    tmp_path: Path, edit: Edit
) -> None:
    try:
        opened = open_project_file(tampered(tmp_path, edit), out(tmp_path, "o"))
    except ProjectFileError:
        return
    not_restored(opened)


def test_numbers_that_are_not_numbers_never_become_a_balance(tmp_path: Path) -> None:
    path = save(tmp_path, project_of(balanced("a")), "good.anticline")
    text = bytes(zipfile.ZipFile(path).read("project.json")).decode()
    for bad in ("NaN", "Infinity", "-Infinity"):
        edited = text.replace('"grid_cell_mm": 5.0', f'"grid_cell_mm": {bad}')
        assert edited != text
        target = tmp_path / f"{bad}.anticline"
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr("project.json", edited)
            with zipfile.ZipFile(path) as good:
                for name in good.namelist():
                    if name != "project.json":
                        archive.writestr(name, good.read(name))
        try:
            opened = open_project_file(target, out(tmp_path, f"o{bad}"))
        except ProjectFileError:
            continue
        not_restored(opened)


def test_a_balance_with_a_nan_axis_is_refused_by_the_reader() -> None:
    doc = write_balance(balance())
    bad = msgspec.structs.replace(doc, axis_point=(float("nan"), 0.0, 0.0))
    with pytest.raises(ValueError, match="range"):
        read_balance(bad, balance().home)
    bad = msgspec.structs.replace(doc, grid_origin=(0.0, float("inf"), 0.0))
    with pytest.raises(ValueError, match="range"):
        read_balance(bad, balance().home)


def test_the_reader_refuses_what_does_not_fit_together() -> None:
    doc = write_balance(balance())
    home = balance().home
    cases: list[BalanceDoc] = [
        msgspec.structs.replace(doc, grid_size=(3, 4, 3)),
        msgspec.structs.replace(doc, shares=doc.shares[:-2]),
        msgspec.structs.replace(doc, shares=doc.shares + b"\x00\x00"),
        msgspec.structs.replace(doc, shares=b"\x00\x00" * 24),
        msgspec.structs.replace(doc, shares=b"\xff\xff" * 24),
        msgspec.structs.replace(doc, axis_direction=(0.0, 0.0, 0.0)),
        msgspec.structs.replace(doc, axis_direction=(0.0, 0.0, 1.5)),
        msgspec.structs.replace(doc, goal="weight", target_g=None),
        msgspec.structs.replace(doc, goal="add", target_g=3.0),
    ]
    for bad in cases:
        with pytest.raises(ValueError):  # noqa: PT011 (any of its messages is fine)
            read_balance(bad, home)


def test_the_reader_accepts_the_widest_shares_that_are_allowed() -> None:
    doc = write_balance(balance())
    low = int(SHARE_RANGE[0] * 10_000)
    high = int(SHARE_RANGE[1] * 10_000)
    ends = np.array([low, high] * 12, dtype="<u2").tobytes()
    out_ = read_balance(msgspec.structs.replace(doc, shares=ends), balance().home)
    assert out_.widths.shares.min() == pytest.approx(SHARE_RANGE[0])
    assert out_.widths.shares.max() == pytest.approx(SHARE_RANGE[1])


def test_the_reader_uses_the_home_it_is_given() -> None:
    doc = write_balance(balance())
    elsewhere = Transform.from_parts((1.0, 2.0, 3.0))
    assert read_balance(doc, elsewhere).home == elsewhere


# ---------------------------------------------------------------------- the size limit
def test_a_manifest_over_the_limit_is_refused_on_save_and_the_old_file_stays(
    tmp_path: Path,
) -> None:
    path = save(tmp_path, project_of(surface("a")))
    before = path.read_bytes()
    # Many different balances, each with a long grid, make project.json too large.
    big = (50, 50, 20)
    bodies = tuple(balanced(f"b{i}", balance(seed=i, shape=big), float(i)) for i in range(40))
    with pytest.raises(ProjectFileError, match="too large"):
        save_project_file(path, project_of(*bodies), sources_of(tmp_path), SettingsDoc())
    assert path.read_bytes() == before
    assert list(tmp_path.glob("*.tmp")) == []
    assert [p.name for p in tmp_path.iterdir() if p.is_file()] == ["p.anticline"]
    assert MAX_MANIFEST_BYTES == 4 << 20


def test_a_balanced_project_just_under_the_limit_is_saved(tmp_path: Path) -> None:
    bodies = tuple(
        balanced(f"b{i}", balance(seed=i, shape=(10, 10, 10)), float(i)) for i in range(5)
    )
    path = tmp_path / "ok.anticline"
    assert save_project_file(path, project_of(*bodies), sources_of(tmp_path), SettingsDoc()) == []
    assert len(zipfile.ZipFile(path).read("project.json")) < MAX_MANIFEST_BYTES
    opened = open_project_file(path, out(tmp_path))
    assert [b.balance for b in opened_bodies(opened).values()] == [b.balance for b in bodies]
