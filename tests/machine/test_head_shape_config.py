"""Head shapes in machine configs: validation on load, ``head_shape``, built-ins (ADR-0023)."""

from __future__ import annotations

import copy
import json
from typing import Any

import msgspec
import numpy as np
import pytest

from anticline.machine.config import ExtruderToolhead, HeadPart, MachineConfig
from anticline.machine.configfile import (
    MAX_SHAPE_POINTS,
    ConfigFileError,
    builtin_machine_configs,
    decode_machine_config,
    head_shape,
    validate_machine_config,
)

Doc = dict[str, Any]


def _base_doc() -> Doc:
    """A fresh dict of the A1 mini config with its toolhead's shape emptied."""
    doc: Doc = json.loads(msgspec.json.encode(builtin_machine_configs()["bambu_a1_mini"]))
    doc["toolheads"][0]["shape"] = []
    return doc


def _block_points(x0: float = 0.0, size: float = 4.0, z: float = 2.0) -> list[list[float]]:
    return [[x0 + dx, dy, z + dz] for dx in (0.0, size) for dy in (0.0, size) for dz in (0.0, size)]


def _part(name: str = "duct", points: list[list[float]] | None = None) -> Doc:
    return {"name": name, "points_mm": _block_points() if points is None else points}


def _with_shape(*parts: Doc) -> Doc:
    doc = _base_doc()
    doc["toolheads"][0]["shape"] = list(parts)
    return doc


def _decode(doc: Doc) -> MachineConfig:
    return decode_machine_config(json.dumps(doc).encode())


def _cloud(count: int, seed: int = 7) -> list[list[float]]:
    """``count`` random points in a 20 mm box, 1-21 mm above the tip (a solid)."""
    rng = np.random.default_rng(seed)
    pts = rng.uniform([-10.0, -10.0, 1.0], [10.0, 10.0, 21.0], size=(count, 3))
    return [[round(float(v), 3) for v in p] for p in pts]


def _heavy(parts: int, points: int, head_name: str = "T0") -> Doc:
    """A toolhead dict with ``parts`` solids of ``points`` points each."""
    head: Doc = copy.deepcopy(_base_doc()["toolheads"][0])
    head["name"] = head_name
    head["shape"] = [_part(f"part_{i}", _cloud(points, seed=i)) for i in range(parts)]
    return head


# ---------------------------------------------------------------- refusals on load


def test_a_flat_part_is_refused_with_its_json_path() -> None:
    """Points in one plane: the message names ``$.toolheads[0].shape[1]``."""
    flat = _part("flat", [[0, 0, 3], [4, 0, 3], [4, 4, 3], [0, 4, 3]])
    with pytest.raises(ConfigFileError, match=r"\$\.toolheads\[0\]\.shape\[1\]"):
        _decode(_with_shape(_part("solid"), flat))


def test_a_flat_part_on_a_second_toolhead_names_that_toolhead() -> None:
    """The path carries the toolhead's index."""
    doc = _base_doc()
    head = _heavy(0, 0, "T1")
    head["shape"] = [_part("flat", [[0, 0, 3], [4, 0, 3], [4, 4, 3], [0, 4, 3]])]
    doc["toolheads"].append(head)
    with pytest.raises(ConfigFileError, match=r"\$\.toolheads\[1\]\.shape\[0\]"):
        _decode(doc)


def test_duplicate_part_names_are_refused() -> None:
    """Two parts with one name in the same head are an error that names the duplicate."""
    with pytest.raises(ConfigFileError, match=r"shape\[1\]\.name.*duplicate.*'duct'"):
        _decode(_with_shape(_part("duct"), _part("duct")))


def test_the_same_part_name_on_different_toolheads_is_fine() -> None:
    """Names only have to be unique inside one head."""
    doc = _with_shape(_part("duct"))
    other = _heavy(0, 0, "T1")
    other["shape"] = [_part("duct")]
    doc["toolheads"].append(other)
    assert len(_decode(doc).toolheads) == 2


def test_exactly_the_most_points_in_total_is_accepted() -> None:
    """One head of 32 parts x 64 points is the largest allowed shape."""
    doc = _base_doc()
    doc["toolheads"][0] = _heavy(32, 64)
    assert MAX_SHAPE_POINTS == 32 * 64
    cfg = _decode(doc)
    assert sum(len(p.points_mm) for p in cfg.toolheads[0].shape) == MAX_SHAPE_POINTS


def test_the_most_points_over_two_toolheads_is_accepted() -> None:
    """The limit counts all toolheads together: 16 x 64 on each of two makes the maximum."""
    doc = _base_doc()
    doc["toolheads"] = [_heavy(16, 64, "T0"), _heavy(16, 64, "T1")]
    cfg = _decode(doc)
    total = sum(len(p.points_mm) for h in cfg.toolheads for p in h.shape)
    assert total == MAX_SHAPE_POINTS


def test_one_point_more_than_the_most_over_all_toolheads_is_refused() -> None:
    """2,048 points on T0 plus one more part on T1 is too many, wherever they are."""
    doc = _base_doc()
    extra = _heavy(1, 4, "T1")
    doc["toolheads"] = [_heavy(32, 64, "T0"), extra]
    with pytest.raises(ConfigFileError, match=str(MAX_SHAPE_POINTS)):
        _decode(doc)


def test_the_point_limit_is_also_checked_for_configs_built_in_python() -> None:
    """``validate_machine_config`` refuses an over-sized shape that skipped decoding."""
    doc = _base_doc()
    doc["toolheads"] = [_heavy(32, 64, "T0"), _heavy(1, 4, "T1")]
    cfg = msgspec.convert(doc, MachineConfig)  # msgspec has no per-file limit
    with pytest.raises(ConfigFileError, match="points"):
        validate_machine_config(cfg)


@pytest.mark.parametrize(
    "point",
    [
        [250.01, 0, 5],
        [-250.01, 0, 5],
        [0, 250.01, 5],
        [0, -250.01, 5],
        [0, 0, 0.0],
        [0, 0, -1.0],
        [0, 0, 500.01],
        [1e9, 0, 5],
        [0, 0, 1e9],
    ],
)
def test_out_of_range_coordinates_are_refused(point: list[float]) -> None:
    """Sideways offsets must be within 250 mm and heights within (0, 500] mm."""
    pts = _block_points()
    pts[0] = point
    with pytest.raises(ConfigFileError, match=r"shape"):
        _decode(_with_shape(_part("duct", pts)))


@pytest.mark.parametrize("point", [[250.0, -250.0, 500.0], [-250.0, 250.0, 0.001]])
def test_coordinates_at_the_limits_are_accepted(point: list[float]) -> None:
    """The bounds themselves are allowed (the height's lower one is exclusive)."""
    pts: list[list[float]] = [[0, 0, 1], [10, 0, 1], [0, 10, 1], point]
    assert _decode(_with_shape(_part("duct", pts))).toolheads[0].shape[0].name == "duct"


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_coordinates_are_refused(bad: str) -> None:
    """NaN and infinities in a point are not allowed (they are not even valid JSON)."""
    text = json.dumps(_with_shape(_part("duct"))).replace("[0.0, 0.0, 2.0]", f"[{bad}, 0.0, 2.0]")
    assert bad in text
    with pytest.raises(ConfigFileError):
        decode_machine_config(text.encode())


def test_a_nan_point_built_in_python_is_refused_by_validation() -> None:
    """A config built in Python with a NaN corner is not a solid and is refused."""
    nan_part = HeadPart(
        name="duct",
        points_mm=(
            (float("nan"), 0.0, 1.0),
            (1.0, 0.0, 1.0),
            (0.0, 1.0, 1.0),
            (0.0, 0.0, 2.0),
        ),
    )
    cfg = msgspec.convert(_base_doc(), MachineConfig)
    head = msgspec.structs.replace(cfg.toolheads[0], shape=(nan_part,))
    cfg = msgspec.structs.replace(cfg, toolheads=(head,))
    with pytest.raises(ConfigFileError, match=r"shape\[0\]"):
        validate_machine_config(cfg)


def test_more_than_32_parts_are_refused() -> None:
    """A head has at most 32 parts."""
    doc = _base_doc()
    doc["toolheads"][0]["shape"] = [_part(f"p{i}") for i in range(33)]
    with pytest.raises(ConfigFileError, match="shape"):
        _decode(doc)


def test_exactly_32_parts_are_accepted() -> None:
    """The 32-part limit is inclusive."""
    doc = _base_doc()
    doc["toolheads"][0]["shape"] = [_part(f"p{i}") for i in range(32)]
    assert len(_decode(doc).toolheads[0].shape) == 32


def test_more_than_64_points_in_a_part_are_refused() -> None:
    """A part has at most 64 points."""
    with pytest.raises(ConfigFileError, match="points_mm"):
        _decode(_with_shape(_part("duct", _cloud(65))))


def test_exactly_64_points_in_a_part_are_accepted() -> None:
    """The 64-point limit is inclusive."""
    assert (
        len(_decode(_with_shape(_part("duct", _cloud(64)))).toolheads[0].shape[0].points_mm) == 64
    )


def test_fewer_than_four_points_in_a_part_are_refused() -> None:
    """Three points can't make a solid."""
    with pytest.raises(ConfigFileError, match="points_mm"):
        _decode(_with_shape(_part("duct", _block_points()[:3])))


@pytest.mark.parametrize("name", ["duct\n", "duct\r\n", "Duct", "1duct", "", "du ct", "duct\x00"])
def test_a_bad_part_name_is_refused(name: str) -> None:
    """Names are snake_case ids; a trailing newline is not allowed to slip by."""
    with pytest.raises(ConfigFileError, match="name"):
        _decode(_with_shape(_part(name)))


@pytest.mark.parametrize("machine_id", ["my_printer\n", "my_printer\r\n", "My_Printer", ""])
def test_a_bad_machine_id_is_refused(machine_id: str) -> None:
    """The machine id has the same pattern; a trailing newline is refused too."""
    doc = _base_doc()
    doc["id"] = machine_id
    with pytest.raises(ConfigFileError, match="id"):
        _decode(doc)


def test_unknown_part_fields_are_refused() -> None:
    """A part has a name and points only."""
    part = _part("duct")
    part["colour"] = "red"
    with pytest.raises(ConfigFileError):
        _decode(_with_shape(part))


# ---------------------------------------------------------------- head_shape


def _machine(
    base: str | None, shape: tuple[HeadPart, ...] = (), source: str = "bambu_p1s"
) -> MachineConfig:
    """A user copy of ``source`` with the given ``based_on`` and shape."""
    original = builtin_machine_configs()[source]
    head: ExtruderToolhead = msgspec.structs.replace(original.toolheads[0], shape=shape)
    return msgspec.structs.replace(
        original, id="my_copy", based_on=base, toolheads=(head, *original.toolheads[1:])
    )


MINE = HeadPart(name="mine", points_mm=tuple((p[0], p[1], p[2]) for p in _block_points()))


def test_a_shape_of_its_own_wins_over_the_base() -> None:
    """A copy with its own parts keeps them, whatever it is based on."""
    assert head_shape(_machine("bambu_p1s", (MINE,))) == (MINE,)
    assert head_shape(_machine(None, (MINE,))) == (MINE,)


def test_a_copy_without_a_shape_gets_the_base_printers() -> None:
    """``based_on`` and an empty shape: the built-in's parts."""
    p1s = builtin_machine_configs()["bambu_p1s"]
    assert p1s.toolheads[0].shape
    assert head_shape(_machine("bambu_p1s")) == p1s.toolheads[0].shape
    h2d = builtin_machine_configs()["bambu_h2d"]
    assert head_shape(_machine("bambu_h2d", source="bambu_h2d")) == h2d.toolheads[0].shape


def test_an_unknown_base_gives_no_shape() -> None:
    """A ``based_on`` that names no built-in printer gives no parts."""
    assert head_shape(_machine("no_such_printer")) == ()


def test_no_base_and_no_shape_gives_no_shape() -> None:
    """A config from scratch without parts has none."""
    assert head_shape(_machine(None)) == ()


def test_a_base_without_a_shape_gives_no_shape() -> None:
    """A copy of the A1 mini (no measured parts) has none either."""
    assert builtin_machine_configs()["bambu_a1_mini"].toolheads[0].shape == ()
    assert head_shape(_machine("bambu_a1_mini", source="bambu_a1_mini")) == ()


def test_the_builtins_own_shape_is_returned_as_is() -> None:
    """Built-in P1S: ``head_shape`` is its toolhead's shape."""
    p1s = builtin_machine_configs()["bambu_p1s"]
    assert head_shape(p1s) == p1s.toolheads[0].shape


# ---------------------------------------------------------------- built-in configs


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d"])
def test_builtin_heads_have_unique_part_names_above_the_tip(machine_id: str) -> None:
    """Built-in shapes: several parts, unique names, every point above z = 0."""
    shape = builtin_machine_configs()[machine_id].toolheads[0].shape
    assert len(shape) >= 4
    names = [p.name for p in shape]
    assert len(set(names)) == len(names)
    for part in shape:
        assert min(p[2] for p in part.points_mm) > 0.0, part.name


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d"])
def test_builtin_heads_are_within_the_limits(machine_id: str) -> None:
    """The shipped shapes respect the same limits as a user file."""
    cfg = builtin_machine_configs()[machine_id]
    total = sum(len(p.points_mm) for h in cfg.toolheads for p in h.shape)
    assert 0 < total <= MAX_SHAPE_POINTS


def test_p1s_has_its_right_fan_duct() -> None:
    """The P1S's part list includes the duct the collision check exists for."""
    names = {p.name for p in builtin_machine_configs()["bambu_p1s"].toolheads[0].shape}
    assert "right_fan_duct" in names


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d", "bambu_a1_mini"])
def test_encode_and_decode_keep_the_shape(machine_id: str) -> None:
    """Config -> JSON -> config gives the same parts."""
    cfg = builtin_machine_configs()[machine_id]
    again = decode_machine_config(msgspec.json.encode(cfg))
    assert again == cfg
    assert again.toolheads[0].shape == cfg.toolheads[0].shape


def test_a_decoded_shape_is_immutable() -> None:
    """Parts and the shape are tuples of frozen structs."""
    shape = _decode(_with_shape(_part("duct"))).toolheads[0].shape
    assert isinstance(shape, tuple)
    with pytest.raises(AttributeError):
        shape[0].name = "other"  # type: ignore[misc]
