"""Tests for the G-code template engine (``anticline.post.template``)."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.post import template
from anticline.post.template import (
    MAX_DEPTH,
    TemplateError,
    Value,
    evaluate,
    format_value,
    render,
)

DOC = Path(__file__).resolve().parents[2] / "docs" / "research" / "bambu-a1-mini.md"


def _doc_gcode(heading: str) -> str:
    """The first ```gcode fenced block after ``heading`` in the Bambu research doc."""
    text = DOC.read_text(encoding="utf-8")
    after = text[text.index(heading) :]
    match = re.search(r"```gcode\n(.*?)\n```", after, re.DOTALL)
    assert match is not None
    return match.group(1)


# ------------------------------------------------------------------------------ render


def test_render_literal_and_comments_pass_through() -> None:
    """Plain G-code and ``;`` comments are copied verbatim."""
    text = "G28 ; home\n; just a comment\nG1 X10 Y20\n"
    assert render(text, {}) == text


def test_render_docstring_example() -> None:
    """The example from the ``render`` docstring."""
    out = render(
        "M140 S[bed]\n{if t > 200}hot{else}cool{endif} Z{z + 0.4}",
        {"bed": 65, "t": 220, "z": 10},
    )
    assert out == "M140 S65\nhot Z10.4"


def test_render_legacy_variable() -> None:
    """``[name]`` inserts the variable."""
    assert render("S[bed]", {"bed": 65}) == "S65"


def test_render_legacy_indexed_variable() -> None:
    """``[vec[idx]]`` inserts the indexed element."""
    assert render("S[temps[i]]", {"temps": (200, 215, 230), "i": 2}) == "S230"


def test_render_legacy_vector_bare_is_first_element() -> None:
    """A bare vector in ``[name]`` prints its first element."""
    assert render("S[temps]", {"temps": (200, 215)}) == "S200"


def test_render_legacy_unknown_variable_raises() -> None:
    """An unknown ``[name]`` raises."""
    with pytest.raises(TemplateError):
        render("S[nope]", {})


def test_render_legacy_index_out_of_range_raises() -> None:
    """An out-of-range legacy index raises."""
    with pytest.raises(TemplateError):
        render("[v[i]]", {"v": (1, 2), "i": 5})


def test_render_expression_insertion() -> None:
    """``{expr}`` inserts the formatted value."""
    assert render("Z{z + 0.4} E{3 * 2}", {"z": 10}) == "Z10.4 E6"


def test_render_expression_inside_comment_is_evaluated() -> None:
    """A ``{expr}`` inside a ``;`` comment is still evaluated."""
    assert render("; layer {n + 1}", {"n": 4}) == "; layer 5"


@pytest.mark.parametrize(
    ("x", "expected"),
    [(1, "one"), (2, "two"), (3, "other")],
)
def test_render_if_elsif_else_branches(x: int, expected: str) -> None:
    """Exactly the matching branch of an if/elsif/else chain is emitted."""
    tpl = "{if x == 1}one{elsif x == 2}two{else}other{endif}"
    assert render(tpl, {"x": x}) == expected


def test_render_only_first_true_branch_taken() -> None:
    """When several branches are true, only the first is taken."""
    tpl = "{if x > 0}A{elsif x > 1}B{elsif x > 2}C{else}D{endif}"
    assert render(tpl, {"x": 5}) == "A"


def test_render_nested_if() -> None:
    """Nested ifs pick the right leaf."""
    tpl = "{if a}{if b}AB{else}A{endif}{else}{if b}B{else}none{endif}{endif}"
    assert render(tpl, {"a": True, "b": True}) == "AB"
    assert render(tpl, {"a": True, "b": False}) == "A"
    assert render(tpl, {"a": False, "b": True}) == "B"
    assert render(tpl, {"a": False, "b": False}) == "none"


def test_render_nested_if_in_skipped_branch_stays_skipped() -> None:
    """An inner ``{else}`` inside a skipped outer branch must not emit."""
    tpl = "{if false}{if true}A{else}B{endif}{else}C{endif}"
    assert render(tpl, {}) == "C"
    tpl2 = "{if false}{if false}A{else}B{endif}{endif}X"
    assert render(tpl2, {}) == "X"


def test_render_nested_elsif_in_skipped_branch_stays_skipped() -> None:
    """An inner ``{elsif}`` true condition in a skipped outer branch does not emit."""
    tpl = "{if false}{if false}A{elsif true}B{endif}{endif}Z"
    assert render(tpl, {}) == "Z"


def test_render_skipped_branch_expressions_not_evaluated() -> None:
    """Unknown variables in skipped branches are fine."""
    assert render("{if true}ok{else}{missing}{endif}", {}) == "ok"
    assert render("{if false}{missing}{elsif true}ok{endif}", {}) == "ok"
    assert render("{if true}ok{elsif missing}x{endif}", {}) == "ok"
    assert render("{if false}{if missing}x{endif}{endif}ok", {}) == "ok"


def test_render_unknown_variable_in_taken_branch_raises() -> None:
    """An unknown variable in a taken branch raises."""
    with pytest.raises(TemplateError):
        render("{if true}{missing}{endif}", {})


@pytest.mark.parametrize(
    "tpl",
    [
        "abc {x",
        "{endif}",
        "{else}",
        "{elsif true}",
        "{if true}abc",
        "{if true}{if true}x{endif}",
        "{if true}x{endif}{endif}",
    ],
)
def test_render_malformed_structure_raises(tpl: str) -> None:
    """Malformed block structure raises ``TemplateError``."""
    with pytest.raises(TemplateError):
        render(tpl, {"x": 1})


def test_render_depth_limit() -> None:
    """``MAX_DEPTH`` nested ifs are fine, one more raises."""
    ok = "{if true}" * MAX_DEPTH + "x" + "{endif}" * MAX_DEPTH
    assert render(ok, {}) == "x"
    too_deep = "{if true}" * (MAX_DEPTH + 1) + "x" + "{endif}" * (MAX_DEPTH + 1)
    with pytest.raises(TemplateError):
        render(too_deep, {})


def test_render_output_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Output beyond ``MAX_OUTPUT_CHARS`` raises; at the cap it is allowed."""
    monkeypatch.setattr(template, "MAX_OUTPUT_CHARS", 10)
    assert render("0123456789", {}) == "0123456789"
    with pytest.raises(TemplateError):
        render("0123456789A", {})
    with pytest.raises(TemplateError):
        render("{x}{x}{x}", {"x": "abcd"})


def test_render_brace_in_string_literal() -> None:
    """A ``}`` inside a string literal does not end the directive."""
    tpl = '{if s == "}"}yes{else}no{endif}'
    assert render(tpl, {"s": "}"}) == "yes"
    assert render(tpl, {"s": "x"}) == "no"


# --------------------------------------------------------------------------- evaluate


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("1 + 2 * 3", 7),
        ("(1 + 2) * 3", 9),
        ("-2 * 3", -6),
        ("10 % 3", 1),
        ("7 / 2", 3.5),
        ("2 - 3 - 4", -5),
        ("8 / 2 / 2", 2),
        ("+3", 3),
        ("- -3", 3),
    ],
)
def test_evaluate_arithmetic(expr: str, expected: float) -> None:
    """Arithmetic respects precedence and left associativity."""
    assert evaluate(expr, {}) == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("1 < 2", True),
        ("2 < 1", False),
        ("2 <= 2", True),
        ("3 > 2", True),
        ("2 >= 3", False),
        ("2 == 2.0", True),
        ("2 != 3", True),
        ("2 <> 3", True),
        ("2 <> 2", False),
        ('"a" == "a"', True),
        ('"a" != "b"', True),
        ('"a" <> "a"', False),
        ('"a" < "b"', True),
        ('"b" >= "a"', True),
    ],
)
def test_evaluate_comparisons(expr: str, expected: bool) -> None:
    """Comparisons work on numbers and on strings."""
    assert evaluate(expr, {}) is expected


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("true && true", True),
        ("true && false", False),
        ("true and false", False),
        ("false || true", True),
        ("false or false", False),
        ("!true", False),
        ("not false", True),
        ("!0", True),
        ("not not 1", True),
        ("true || false && false", True),
        ("1 < 2 && 2 < 3", True),
    ],
)
def test_evaluate_logic(expr: str, expected: bool) -> None:
    """Boolean operators in symbol and word forms."""
    assert evaluate(expr, {}) is expected


def test_evaluate_ternary() -> None:
    """The ternary picks the right arm, and nests."""
    assert evaluate("1 < 2 ? 10 : 20", {}) == 10
    assert evaluate("1 > 2 ? 10 : 20", {}) == 20
    assert evaluate("false ? 1 : true ? 2 : 3", {}) == 2


def test_evaluate_booleans_literals() -> None:
    """``true`` and ``false`` are boolean literals."""
    assert evaluate("true", {}) is True
    assert evaluate("false", {}) is False


def test_evaluate_numeric_literals() -> None:
    """Leading-dot, exponent and integer literals."""
    assert evaluate(".3742", {}) == pytest.approx(0.3742, abs=1e-12)
    assert evaluate("1e3", {}) == pytest.approx(1000.0, abs=1e-9)
    assert evaluate("1.5e-2", {}) == pytest.approx(0.015, abs=1e-12)
    assert evaluate("12", {}) == 12


def test_evaluate_string_literal_and_concat() -> None:
    """Strings concatenate with ``+``; escaped quotes are unescaped."""
    assert evaluate('"ab" + "cd"', {}) == "abcd"
    assert evaluate(r'"a\"b"', {}) == 'a"b'
    assert evaluate('s + "!"', {"s": "hi"}) == "hi!"


def test_evaluate_indexing_with_expression() -> None:
    """Indexing accepts an arbitrary expression."""
    v: dict[str, Value] = {"v": (10, 20, 30), "i": 1}
    assert evaluate("v[i + 1]", v) == 30
    assert evaluate("v[0]", v) == 10
    assert evaluate("v[1 + 1 - 2]", v) == 10


def test_evaluate_bare_vector_is_first_element() -> None:
    """A vector used without an index is its element 0."""
    v: dict[str, Value] = {"v": (5, 6)}
    assert evaluate("v + 1", v) == 6
    assert evaluate("v", v) in (5, (5, 6))  # bare lookup may keep the tuple
    assert evaluate("v == 5", v) is True


def test_evaluate_functions() -> None:
    """The built-in functions."""
    assert evaluate("min(3, 1, 2)", {}) == 1
    assert evaluate("max(3, 1, 2)", {}) == 3
    assert evaluate("int(3.7)", {}) == 3
    assert evaluate("int(-3.7)", {}) == -3
    assert evaluate("round(2.6)", {}) == 3
    assert evaluate("floor(-1.5)", {}) == -2
    assert evaluate("ceil(1.2)", {}) == 2
    assert evaluate("max(x, 2) + 1", {"x": 5}) == 6


@pytest.mark.parametrize(
    "expr",
    [
        "1 / 0",
        "1 % 0",
        "1 / (2 - 2)",
        "v[2]",
        "v[-1]",
        "v[0.5]",
        "x[0]",
        '"a" * 2',
        '"a" + 1',
        '1 + "a"',
        '-"a"',
        '"a" < 1',
        '1 < "a"',
        "nope",
        "1 + $",
        "@",
        "x.y",
        "1 2",
        "1 +",
        "(1 + 2",
        "1 + 2)",
        "v[0",
        "min(1, 2",
        "1 ? 2",
        "",
    ],
)
def test_evaluate_errors(expr: str) -> None:
    """Bad expressions raise ``TemplateError`` (and nothing else)."""
    with pytest.raises(TemplateError):
        evaluate(expr, {"v": (1, 2), "x": 3})


@pytest.mark.parametrize(
    "expr",
    [
        "__import__",
        "__import__('os')",
        '__import__("os").system("echo hi")',
        "os",
        "__class__",
        "x.__class__",
        "open",
        "eval",
    ],
)
def test_evaluate_security_names_are_only_unknown_variables(expr: str) -> None:
    """Python-looking names are just unknown variables; nothing executes."""
    with pytest.raises(TemplateError):
        evaluate(expr, {"x": 1})


def test_evaluate_security_via_render() -> None:
    """The same holds through ``render``."""
    with pytest.raises(TemplateError):
        render("{__import__('os')}", {})


def test_evaluate_deep_parentheses_raise_cleanly() -> None:
    """Very deep parentheses raise ``TemplateError`` rather than recursing out."""
    with pytest.raises(TemplateError):
        evaluate("(" * (MAX_DEPTH + 5) + "1" + ")" * (MAX_DEPTH + 5), {})


# ------------------------------------------------------------------------ format_value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (220, "220"),
        (-5, "-5"),
        (0, "0"),
        (3.0, "3"),
        (10.4, "10.4"),
        (0.5, "0.5"),
        (0.1 + 0.2, "0.3"),
        (-0.0000001, "0"),
        (-0.0, "0"),
        (1.25, "1.25"),
        (True, "1"),
        (False, "0"),
        ("G28", "G28"),
        ("", ""),
        ((2.5, 3.0), "2.5"),
        ((7,), "7"),
    ],
)
def test_format_value(value: Value, expected: str) -> None:
    """Number, bool, string and vector formatting."""
    assert format_value(value) == expected


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan, (math.nan, 1.0)])
def test_format_value_non_finite_raises(value: Value) -> None:
    """Non-finite floats can't be written into G-code."""
    with pytest.raises(TemplateError):
        format_value(value)


# ------------------------------------------------------------------- Bambu templates


def test_bambu_layer_change_gcode() -> None:
    """The A1 mini ``layer_change_gcode`` renders as expected for layer 4 of 50."""
    tpl = _doc_gcode("### 2.3 layer_change_gcode")
    out = render(tpl, {"layer_num": 4, "total_layer_count": 50})
    assert out.splitlines() == [
        "; layer num/total_layer_count: 5/50",
        "; update layer progress",
        "M73 L5",
        "M991 S0 P4 ;notify layer change",
    ]


def _end_vars(max_layer_z: float) -> dict[str, Value]:
    return {
        "max_layer_z": max_layer_z,
        "first_layer_center_no_wipe_tower": (90.0, 90.0),
        "spiral_mode": False,
        "print_sequence": "by layer",
    }


def test_bambu_machine_end_gcode() -> None:
    """The A1 mini ``machine_end_gcode`` renders and takes the expected branches."""
    tpl = _doc_gcode("### 2.2 machine_end_gcode")
    out = render(tpl, _end_vars(10.0))
    lines = [line.strip() for line in out.splitlines()]
    assert "G1 Z10.4 F900 ; lower z a little" in lines
    assert "G1 X0 Y90 F18000 ; move to safe pos" in lines
    assert "G1 Z110 F600" in lines
    assert "G1 Z108" in lines
    assert "G1 Z180 F600" not in lines
    assert "M622 J1" in lines  # timelapse block taken (not spiral, by layer)
    assert "{" not in out
    assert "}" not in out


def test_bambu_machine_end_gcode_high_z_branch() -> None:
    """With max_layer_z + 100 >= 180 the ``{else}`` branch is used."""
    tpl = _doc_gcode("### 2.2 machine_end_gcode")
    out = render(tpl, _end_vars(90.0))
    lines = [line.strip() for line in out.splitlines()]
    assert "G1 Z180 F600" in lines
    assert not any(line.startswith("G1 Z190") for line in lines)


def test_bambu_machine_end_gcode_spiral_skips_timelapse() -> None:
    """Spiral mode skips the timelapse block."""
    tpl = _doc_gcode("### 2.2 machine_end_gcode")
    vars_ = _end_vars(10.0)
    vars_["spiral_mode"] = True
    out = render(tpl, vars_)
    assert "M622 J1" not in out
    assert "M140 S0 ; turn off bed" in out


# -------------------------------------------------------------------------- properties


@given(st.integers(min_value=-(10**12), max_value=10**12))
def test_property_integer_round_trip(v: int) -> None:
    """Integers render exactly."""
    assert int(render("{x}", {"x": v})) == v


@given(
    st.floats(min_value=1.0, max_value=1e9, allow_nan=False, allow_infinity=False),
    st.sampled_from([1.0, -1.0]),
)
def test_property_float_round_trip(mag: float, sign: float) -> None:
    """Floats (|v| >= 1, 6 decimals) round-trip through ``float()`` to 1e-6 relative."""
    v = sign * mag
    assert float(render("{x}", {"x": v})) == pytest.approx(v, rel=1e-6)


@given(
    st.text(
        alphabet=st.characters(blacklist_characters="{}[", blacklist_categories=["Cs"]),
        max_size=200,
    )
)
def test_property_plain_text_unchanged(text: str) -> None:
    """Text without ``{``, ``}`` or ``[`` renders unchanged."""
    assert render(text, {}) == text
