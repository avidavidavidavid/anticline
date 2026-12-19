"""The G-code template language used by start, end and layer-change G-code (S9).

Context:
    Printer profiles describe their start/end G-code as templates with
    placeholders, in the Bambu Studio / PrusaSlicer syntax (research:
    docs/research/bambu-a1-mini.md §3). This module renders them. It is a small,
    hand-written parser and evaluator: **no ``eval``/``exec``**, no attribute
    access, no imports, nothing but arithmetic, comparisons and variable lookups
    (security conventions: preset and project files never trigger commands).
    Templates may one day come from user presets, so nesting depth and output size
    are capped.

Syntax supported (research §3.3, "minimal subset"):
    - ``[name]`` and ``[name[index_name]]``: insert a variable (legacy form).
    - ``{expr}``: insert the value of an expression.
    - ``{if expr}`` ... ``{elsif expr}`` ... ``{else}`` ... ``{endif}``: nestable.
    - Expressions: numbers (``.5``, ``12``, ``1e3``), double-quoted strings,
      ``true``/``false``, variables, indexing ``name[expr]``, ``+ - * / %``,
      unary ``+ - !``/``not``, comparisons ``== != <> < > <= >=`` (numbers or
      strings), ``&&``/``and``, ``||``/``or``, ``cond ? a : b``, parentheses and
      the functions ``min max int round floor ceil``.
    - Everything else is copied as is, including ``;`` comments.

Values:
    Variables are ``bool``, ``int``, ``float``, ``str`` or a tuple of those (a
    vector, e.g. per-extruder temperatures). A vector used without an index means
    its first element (Bambu's rule for one extruder; research §3.2, unverified for
    more). Numbers are printed without trailing zeros (``10.4``, ``220``).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

Scalar = bool | int | float | str
Value = Scalar | tuple[Scalar, ...]

MAX_OUTPUT_CHARS: Final = 4_000_000
"""Rendering stops with an error past this size (a runaway user template)."""
MAX_DEPTH: Final = 64
"""Deepest nesting of ``{if}`` blocks or parentheses accepted."""
DECIMALS: Final = 6
"""Digits after the point when printing a non-integer number."""


class TemplateError(ValueError):
    """A template is malformed or refers to something unknown; says where."""


# ---------------------------------------------------------------------------- lexing

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
      | (?P<str>"(?:[^"\\]|\\.)*")
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
      | (?P<op>==|!=|<>|<=|>=|&&|\|\||[-+*/%<>!?:()\[\],])
    )""",
    re.VERBOSE,
)


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str  # "num", "str", "name", "op", "end"
    text: str


def _tokenize(expr: str) -> list[_Token]:
    """Split an expression into tokens, or raise ``TemplateError`` at the bad spot."""
    tokens: list[_Token] = []
    pos = 0
    while pos < len(expr):
        if expr[pos:].strip() == "":
            break
        match = _TOKEN.match(expr, pos)
        if match is None or match.end() == pos:
            raise TemplateError(f"unexpected character {expr[pos : pos + 10]!r} in {{{expr}}}")
        kind = match.lastgroup or "op"
        tokens.append(_Token(kind, match.group(kind)))
        pos = match.end()
    tokens.append(_Token("end", ""))
    return tokens


# ---------------------------------------------------------------------------- evaluation

_FUNCTIONS: Final[dict[str, Callable[..., Scalar]]] = {
    "min": min,
    "max": max,
    "int": lambda x: int(x),
    "round": lambda x: round(x),
    "floor": lambda x: math.floor(x),
    "ceil": lambda x: math.ceil(x),
}


class _Evaluator:
    """Recursive-descent evaluator for one ``{...}`` expression.

    Grammar (lowest precedence first)::

        ternary := or ("?" ternary ":" ternary)?
        or      := and (("||" | "or") and)*
        and     := not (("&&" | "and") not)*
        not     := ("!" | "not") not | compare
        compare := sum (("=="|"!="|"<>"|"<"|">"|"<="|">=") sum)?
        sum     := product (("+" | "-") product)*
        product := unary (("*" | "/" | "%") unary)*
        unary   := ("-" | "+") unary | primary
        primary := number | string | true | false | "(" ternary ")"
                 | function "(" ternary ("," ternary)* ")" | name ("[" ternary "]")?
    """

    def __init__(self, expr: str, variables: Mapping[str, Value]) -> None:
        self.expr = expr
        self.tokens = _tokenize(expr)
        self.pos = 0
        self.variables = variables
        self.depth = 0

    def run(self) -> Value:
        value = self.ternary()
        if self.peek().kind != "end":
            raise self.error(f"unexpected {self.peek().text!r}")
        return value

    # -- helpers
    def peek(self) -> _Token:
        return self.tokens[self.pos]

    def take(self) -> _Token:
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def accept(self, *texts: str) -> str | None:
        token = self.peek()
        if token.kind in ("op", "name") and token.text in texts:
            self.pos += 1
            return token.text
        return None

    def expect(self, text: str) -> None:
        if self.accept(text) is None:
            raise self.error(f"expected {text!r}, found {self.peek().text or 'the end'!r}")

    def error(self, message: str) -> TemplateError:
        return TemplateError(f"{message} in {{{self.expr}}}")

    # -- grammar
    def ternary(self) -> Value:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise self.error("expression nested too deeply")
        condition = self.or_()
        if self.accept("?"):
            yes = self.ternary()
            self.expect(":")
            no = self.ternary()
            condition = yes if _truthy(condition) else no
        self.depth -= 1
        return condition

    def or_(self) -> Value:
        value = self.and_()
        while self.accept("||", "or"):
            right = self.and_()
            value = _truthy(value) or _truthy(right)
        return value

    def and_(self) -> Value:
        value = self.not_()
        while self.accept("&&", "and"):
            right = self.not_()
            value = _truthy(value) and _truthy(right)
        return value

    def not_(self) -> Value:
        if self.accept("!", "not"):
            return not _truthy(self.not_())
        return self.compare()

    def compare(self) -> Value:
        left = self.sum_()
        op = self.accept("==", "!=", "<>", "<=", ">=", "<", ">")
        if op is None:
            return left
        right = self.sum_()
        a, b = _scalar(left), _scalar(right)
        if op in ("==", "!=", "<>"):
            equal = a == b if isinstance(a, str) == isinstance(b, str) else False
            return equal if op == "==" else not equal
        if isinstance(a, str) or isinstance(b, str):
            if not (isinstance(a, str) and isinstance(b, str)):
                raise self.error(f"can't compare {a!r} {op} {b!r}")
            return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
        x, y = _number(a, self), _number(b, self)
        return {"<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]

    def sum_(self) -> Value:
        value = self.product()
        while (op := self.accept("+", "-")) is not None:
            right = self.product()
            a, b = _scalar(value), _scalar(right)
            if op == "+" and isinstance(a, str) and isinstance(b, str):
                value = a + b
            elif op == "+":
                value = _number(a, self) + _number(b, self)
            else:
                value = _number(a, self) - _number(b, self)
        return value

    def product(self) -> Value:
        value = self.unary()
        while (op := self.accept("*", "/", "%")) is not None:
            a, b = _number(_scalar(value), self), _number(_scalar(self.unary()), self)
            if op == "*":
                value = a * b
            elif b == 0:
                raise self.error("division by zero")
            elif op == "/":
                value = a / b
            else:
                value = math.fmod(a, b)
        return value

    def unary(self) -> Value:
        if self.accept("-"):
            return -_number(_scalar(self.unary()), self)
        if self.accept("+"):
            return _number(_scalar(self.unary()), self)
        return self.primary()

    def primary(self) -> Value:
        token = self.take()
        if token.kind == "num":
            number = float(token.text)
            return int(number) if number.is_integer() and "." not in token.text else number
        if token.kind == "str":
            return _unquote(token.text)
        if token.kind == "op" and token.text == "(":
            value = self.ternary()
            self.expect(")")
            return value
        if token.kind == "name":
            if token.text in ("true", "false"):
                return token.text == "true"
            if token.text in _FUNCTIONS and self.accept("("):
                args = [_number(_scalar(self.ternary()), self)]
                while self.accept(","):
                    args.append(_number(_scalar(self.ternary()), self))
                self.expect(")")
                try:
                    return _FUNCTIONS[token.text](*args)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise self.error(f"{token.text}() failed: {exc}") from exc
            value = _lookup(self.variables, token.text, self)
            if self.accept("["):
                index = self.ternary()
                self.expect("]")
                return _index(token.text, value, index, self)
            return value
        raise self.error(f"unexpected {token.text or 'end of expression'!r}")


def _unquote(text: str) -> str:
    r"""A double-quoted literal's content, with ``\"`` and ``\\`` unescaped."""
    return re.sub(r"\\(.)", r"\1", text[1:-1])


def _lookup(variables: Mapping[str, Value], name: str, ev: _Evaluator) -> Value:
    if name not in variables:
        raise ev.error(f"unknown variable {name!r}")
    return variables[name]


def _index(name: str, value: Value, index: Value, ev: _Evaluator) -> Scalar:
    if not isinstance(value, tuple):
        raise ev.error(f"{name} is not a vector, so it can't be indexed")
    i = _number(_scalar(index), ev)
    if not float(i).is_integer() or not 0 <= int(i) < len(value):
        raise ev.error(f"index {i!r} is out of range for {name} (size {len(value)})")
    return value[int(i)]


def _scalar(value: Value) -> Scalar:
    """A vector used without an index means its first element (research §3.2)."""
    if isinstance(value, tuple):
        if not value:
            raise TemplateError("an empty vector has no value")
        return value[0]
    return value


def _number(value: Scalar, ev: _Evaluator) -> float:
    if isinstance(value, str):
        raise ev.error(f"{value!r} is text, not a number")
    return float(value) if isinstance(value, bool) else value


def _truthy(value: Value) -> bool:
    scalar = _scalar(value)
    if isinstance(scalar, str):
        return scalar != ""
    return bool(scalar)


def format_value(value: Value) -> str:
    """How a value is written into G-code.

    Integers (and floats with no fraction) print without a point; other floats
    with up to ``DECIMALS`` decimals and no trailing zeros; booleans as 1/0;
    strings as they are. A vector prints its first element.

    Examples:
        >>> format_value(220), format_value(10.4), format_value(0.1 + 0.2), format_value(True)
        ('220', '10.4', '0.3', '1')
    """
    scalar = _scalar(value)
    if isinstance(scalar, bool):
        return "1" if scalar else "0"
    if isinstance(scalar, int):
        return str(scalar)
    if isinstance(scalar, float):
        if not math.isfinite(scalar):
            raise TemplateError(f"can't write {scalar} into G-code")
        if scalar.is_integer() and abs(scalar) < 1e15:
            return str(int(scalar))
        text = f"{scalar:.{DECIMALS}f}".rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text
    return scalar


def evaluate(expr: str, variables: Mapping[str, Value]) -> Value:
    """Evaluate one expression (the inside of ``{...}``).

    Raises:
        TemplateError: For bad syntax, unknown variables, type mismatches,
            division by zero or an out-of-range index.
    """
    return _Evaluator(expr, variables).run()


# ---------------------------------------------------------------------------- templates

_LEGACY = re.compile(r"\[([A-Za-z_][A-Za-z0-9_]*)(?:\[([A-Za-z_][A-Za-z0-9_]*)\])?\]")


@dataclass(frozen=True, slots=True)
class _Piece:
    """One piece of a split template: literal text or a ``{...}`` directive."""

    literal: str | None = None
    directive: str | None = None


def _split(template: str) -> list[_Piece]:
    """Split into literal text and ``{...}`` directives (legacy ``[..]`` stays literal).

    Braces don't nest inside a directive, except inside string literals.
    """
    pieces: list[_Piece] = []
    text: list[str] = []
    i = 0
    while i < len(template):
        ch = template[i]
        if ch != "{":
            text.append(ch)
            i += 1
            continue
        end = i + 1
        in_string = False
        while end < len(template) and (in_string or template[end] != "}"):
            if template[end] == '"' and template[end - 1] != "\\":
                in_string = not in_string
            end += 1
        if end >= len(template):
            raise TemplateError(f"unclosed {{ at character {i}")
        if text:
            pieces.append(_Piece(literal="".join(text)))
            text = []
        pieces.append(_Piece(directive=template[i + 1 : end].strip()))
        i = end + 1
    if text:
        pieces.append(_Piece(literal="".join(text)))
    return pieces


def _expand_legacy(text: str, variables: Mapping[str, Value]) -> str:
    """Replace ``[name]`` and ``[name[index_name]]`` in literal text."""

    def replace(match: re.Match[str]) -> str:
        name, index_name = match.group(1), match.group(2)
        if name not in variables:
            raise TemplateError(f"unknown variable {name!r} in {match.group(0)}")
        value = variables[name]
        if index_name is None:
            return format_value(value)
        if index_name not in variables:
            raise TemplateError(f"unknown variable {index_name!r} in {match.group(0)}")
        ev = _Evaluator("0", variables)
        return format_value(_index(name, value, variables[index_name], ev))

    return _LEGACY.sub(replace, text)


def render(template: str, variables: Mapping[str, Value]) -> str:
    r"""Fill in a G-code template.

    Args:
        template: Template text (start, end or layer-change G-code).
        variables: Placeholder name -> value.

    Returns:
        The G-code text.

    Raises:
        TemplateError: For a malformed template (unbalanced ``{if}``, unknown
            directive, bad expression), an unknown variable, too deep nesting, or
            output larger than ``MAX_OUTPUT_CHARS``.

    Algorithm:
        Split into literal text and ``{...}`` directives, then walk them keeping a
        stack of conditional frames ``[taking, any_branch_taken]``. Literal text
        and ``{expr}`` output are emitted only while every frame is taking; an
        ``elsif``/``else`` branch is taken only if no earlier branch of its block
        was. Expressions in skipped branches are not evaluated (their variables
        may not exist), but their structure still has to be well formed.

    Example:
        >>> render("M140 S[bed]\n{if t > 200}hot{else}cool{endif} Z{z + 0.4}",
        ...        {"bed": 65, "t": 220, "z": 10})
        'M140 S65\nhot Z10.4'
    """
    out: list[str] = []
    size = 0
    frames: list[list[bool]] = []  # [taking this branch, some branch already taken]

    def active() -> bool:
        return all(frame[0] for frame in frames)

    for piece in _split(template):
        if piece.literal is not None:
            if active():
                chunk = _expand_legacy(piece.literal, variables)
                out.append(chunk)
                size += len(chunk)
        else:
            directive = piece.directive or ""
            word = directive.split(None, 1)[0] if directive else ""
            rest = directive[len(word) :].strip()
            if word == "if":
                if len(frames) >= MAX_DEPTH:
                    raise TemplateError("{if} blocks nested too deeply")
                parent = active()
                take = parent and _truthy(evaluate(rest, variables))
                frames.append([take, take or not parent])
            elif word == "elsif":
                if not frames:
                    raise TemplateError("{elsif} without {if}")
                frame = frames.pop()
                take = not frame[1] and active() and _truthy(evaluate(rest, variables))
                frames.append([take, frame[1] or take])
            elif word == "else" and not rest:
                if not frames:
                    raise TemplateError("{else} without {if}")
                frame = frames.pop()
                frames.append([not frame[1], True])
            elif word == "endif" and not rest:
                if not frames:
                    raise TemplateError("{endif} without {if}")
                frames.pop()
            elif active():
                chunk = format_value(evaluate(directive, variables))
                out.append(chunk)
                size += len(chunk)
        if size > MAX_OUTPUT_CHARS:
            raise TemplateError(f"the template produced more than {MAX_OUTPUT_CHARS} characters")
    if frames:
        raise TemplateError(f"{len(frames)} {{if}} block(s) not closed with {{endif}}")
    return "".join(out)


def check_variables(names: Sequence[str], variables: Mapping[str, Value]) -> list[str]:
    """The names in ``names`` that ``variables`` doesn't define (for diagnostics)."""
    return [n for n in names if n not in variables]
