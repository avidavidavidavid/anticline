"""Custom start/end/handshake G-code in ``generate_gcode`` (owner, 2026-12-12; SEC-045)."""

from __future__ import annotations

import pytest

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.post.bambu import (
    GcodeTemplates,
    PostError,
    PostSettings,
    generate_gcode,
)
from anticline.toolpath.ir import Toolpath

BUILTIN_START_LINE = "M9833.2"
CUSTOM_START = "; MY_START_MARKER\nG28\nM104 S[nozzle_temperature_initial_layer]\n"


def _gen(toolpath: Toolpath, machine: MachineConfig, **fields: str) -> str:
    return generate_gcode(
        toolpath,
        machine=machine,
        settings=PostSettings.from_values(fields),
        plate_type="textured_pei",
    ).text


def _lines(text: str) -> list[str]:
    return text.splitlines()


def test_default_uses_builtin_start(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    text = _gen(cube_toolpath, a1_mini)
    assert BUILTIN_START_LINE in _lines(text)
    assert "; machine_start_gcode = built-in" in text
    assert "; machine_end_gcode = built-in" in text
    assert "; machine_end_handshake_gcode = built-in" in text
    assert "END_HANDSHAKE" not in text


def test_custom_start_replaces_builtin(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    text = _gen(cube_toolpath, a1_mini, machine_start_gcode=CUSTOM_START)
    assert "; MY_START_MARKER" in _lines(text)
    assert BUILTIN_START_LINE not in _lines(text)
    # The built-in end is untouched.
    assert "G392 S0" in _lines(text)


def test_placeholders_render_in_custom_start(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    settings = PostSettings(machine_start_gcode=CUSTOM_START)
    text = generate_gcode(
        cube_toolpath, machine=a1_mini, settings=settings, plate_type="textured_pei"
    ).text
    temp = f"{settings.nozzle_temp_initial_layer_c:g}"
    assert f"M104 S{temp}" in _lines(text)
    assert "[nozzle_temperature_initial_layer]" not in text


def test_conditional_and_expression_in_custom_text(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    custom = "{if 1 > 2}; NEVER\n{else}; ALWAYS\n{endif}\n; SUM {1 + 2}\n"
    text = _gen(cube_toolpath, a1_mini, machine_start_gcode=custom)
    assert "; ALWAYS" in text
    assert "; NEVER" not in text
    assert "; SUM 3" in text


def test_custom_end_replaces_builtin(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    text = _gen(cube_toolpath, a1_mini, machine_end_gcode="; MY_END_MARKER\nM84\n")
    assert "; MY_END_MARKER" in _lines(text)
    assert "G392 S0" not in _lines(text)
    assert BUILTIN_START_LINE in _lines(text)


@pytest.mark.parametrize("blank", [" ", "\n\n", " \t\r\n "])
def test_blank_text_keeps_builtin(
    cube_toolpath: Toolpath, a1_mini: MachineConfig, blank: str
) -> None:
    default = _gen(cube_toolpath, a1_mini)
    text = _gen(
        cube_toolpath,
        a1_mini,
        machine_start_gcode=blank,
        machine_end_gcode=blank,
        machine_end_handshake_gcode=blank,
    )
    assert BUILTIN_START_LINE in _lines(text)
    assert "END_HANDSHAKE" not in text
    assert "; machine_start_gcode = built-in" in text
    # Only the CONFIG block may differ (it doesn't here: all say built-in).
    assert text == default


def test_handshake_markers_and_order(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    text = _gen(
        cube_toolpath,
        a1_mini,
        machine_end_handshake_gcode="; HANDSHAKE_BODY\nM118 done\n",
        machine_end_gcode="; MY_END_MARKER\n",
    )
    lines = _lines(text)
    begin = lines.index("; END_HANDSHAKE_START")
    end = lines.index("; END_HANDSHAKE_END")
    assert lines[begin + 1 : end] == ["; HANDSHAKE_BODY", "M118 done"]
    assert lines.index("; MY_END_MARKER") < begin
    final = lines.index("M73 P100 R0")
    assert end < final
    assert lines.index("; MACHINE_END_GCODE_START") < begin


def test_handshake_follows_the_tune(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    text = _gen(
        cube_toolpath,
        a1_mini,
        machine_end_handshake_gcode="; HS\n",
        end_tune="37/7 41/7",
    )
    lines = _lines(text)
    tune = next(i for i, ln in enumerate(lines) if ln.startswith("M1006"))
    assert tune < lines.index("; END_HANDSHAKE_START")


def test_config_block_describes_without_the_text(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    text = _gen(
        cube_toolpath,
        a1_mini,
        machine_start_gcode="; SECRET_ONE\nG28\nG29\n",
        machine_end_gcode="; SECRET_TWO\n",
        machine_end_handshake_gcode="; SECRET_THREE\nM118 x\n",
    )
    config = text.split("; CONFIG_BLOCK_START")[1].split("; CONFIG_BLOCK_END")[0]
    assert "; machine_start_gcode = custom, 3 lines" in config
    assert "; machine_end_gcode = custom, 1 lines" in config
    assert "; machine_end_handshake_gcode = custom, 2 lines" in config
    for secret in ("SECRET_ONE", "SECRET_TWO", "SECRET_THREE", "G29"):
        assert secret not in config


def test_bad_expression_in_custom_text_is_a_post_error(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    for field in ("machine_start_gcode", "machine_end_gcode", "machine_end_handshake_gcode"):
        with pytest.raises(PostError):
            _gen(cube_toolpath, a1_mini, **{field: "G1 X{1 +}\n"})


def test_unknown_placeholder_in_custom_text_is_a_post_error(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    with pytest.raises(PostError):
        _gen(cube_toolpath, a1_mini, machine_start_gcode="M104 S[no_such_variable_xyz]\n")


@pytest.mark.parametrize(
    "key", ["machine_start_gcode", "machine_end_gcode", "machine_end_handshake_gcode"]
)
def test_from_values_reads_text(key: str) -> None:
    assert getattr(PostSettings.from_values({key: "G28\n"}), key) == "G28\n"


@pytest.mark.parametrize(
    "key", ["machine_start_gcode", "machine_end_gcode", "machine_end_handshake_gcode"]
)
def test_from_values_rejects_non_text(key: str) -> None:
    with pytest.raises(TypeError):
        PostSettings.from_values({key: 5})


def test_from_values_defaults_are_empty() -> None:
    s = PostSettings.from_values({})
    assert s.machine_start_gcode == s.machine_end_gcode == s.machine_end_handshake_gcode == ""


def test_klipper_still_strips_m73_from_custom_start(cube_toolpath: Toolpath) -> None:
    machine = builtin_machine_configs()["qidi_plus4"]
    text = generate_gcode(
        cube_toolpath,
        machine=machine,
        settings=PostSettings(
            machine_start_gcode="; K_START\nM73 P0 R5\nG28\n",
            machine_end_handshake_gcode="; K_HS\nM73 P50\n",
        ),
        plate_type="textured_pei",
        templates=GcodeTemplates.builtin("qidi_plus4"),
    ).text
    assert "; K_START" in text
    assert "G28" in text
    assert "; K_HS" in text
    # The writer's own progress lines are gone; text the user wrote is left as written.
    assert "M73 P100 R0" not in text
    assert "M73 P0 R5" in text
