"""Sanitizing: make text safe to put in an issue or in front of an agent.

Context:
    Both halves of ``issue_report`` use this (ADR-0022 decision 3). The producer
    cleans what the app writes into an issue; the intake cleans what an agent reads.
    The main threat is text that looks harmless to a person but is not: invisible
    characters (including the Unicode "tag" block, which can spell a hidden message),
    bidirectional controls that reorder text, hidden HTML comments, and Markdown
    that breaks out of a code block.

Invariants:
    Standard library only; relative imports only.
"""

from __future__ import annotations

import re
import unicodedata

CUT_MARKER = "\n… (cut)"  # 8 characters; ends every text that was cut to a limit

# Unicode categories removed outright: Cf (format: zero-width, bidi, tags, soft
# hyphen), Co (private use) and Cs (surrogates). Cc (control) is removed too, except
# newline and tab, which are handled in ``strip_invisible``.
_REMOVED_CATEGORIES = frozenset({"Cf", "Co", "Cs", "Cc"})
# Variation selectors are category Mn (they modify the previous character), so they
# are listed by range. Supplementary ones can hide data in an emoji.
_VARIATION_SELECTORS = frozenset(list(range(0xFE00, 0xFE10)) + list(range(0xE0100, 0xE01F0)))

_TAG_BLOCK = (0xE0000, 0xE007F)  # Unicode tags: can spell a hidden ASCII message

# Fast path: printable ASCII plus newline and tab needs no per-character work.
_PLAIN_ASCII_RE = re.compile(r"[\x20-\x7e\n\t]*")
_BACKTICK_RUN_RE = re.compile(r"`{3,}")
_WHITESPACE_RE = re.compile(r"\s+")
_INFO_RE = re.compile(r"[A-Za-z0-9_+-]{1,20}")


def _is_removed(ch: str) -> bool:
    """Whether ``ch`` is an invisible or control character that must go."""
    if ch in "\n\t":
        return False
    code = ord(ch)
    # The whole tag block goes whatever the running Python's Unicode data calls its
    # unassigned slots (category Cn): they must not survive to be assigned later.
    # Other unassigned code points stay: removing them would also delete characters
    # assigned in newer Unicode versions than this Python knows.
    if _TAG_BLOCK[0] <= code <= _TAG_BLOCK[1]:
        return True
    return unicodedata.category(ch) in _REMOVED_CATEGORIES or code in _VARIATION_SELECTORS


def strip_invisible(text: str) -> tuple[str, int]:
    r"""Remove invisible and control characters; normalise line endings.

    Context:
        The first step of every cleaning pipeline. Run it *before* redaction or
        scanning, otherwise a zero-width character inside a token or a phrase hides
        it from the pattern and is only joined up afterwards.

    Args:
        text: Any text.

    Returns:
        ``(clean, removed)``. Removed: control characters except ``\n`` and ``\t``,
        all format characters (zero-width, bidi controls, Unicode tags, soft hyphen),
        private-use and surrogate code points, and variation selectors U+FE00-FE0F
        and U+E0100-E01EF. ``\r\n`` and ``\r`` become ``\n``. ``removed`` counts
        removed characters, not line-ending changes.

    Complexity:
        O(len(text)); ASCII-only text takes a single regex pass.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u2028", "\n").replace("\u2029", "\n")  # line/paragraph separators
    if _PLAIN_ASCII_RE.fullmatch(text):
        return text, 0
    kept = [ch for ch in text if not _is_removed(ch)]
    return "".join(kept), len(text) - len(kept)


def clean_text(text: str, *, max_chars: int) -> str:
    r"""Strip invisible characters, normalise to NFC and cut to ``max_chars``.

    Args:
        text: Any text.
        max_chars: Longest result before the cut marker, characters (>= 0).

    Returns:
        The cleaned text. If it was longer than ``max_chars`` it is cut and ends
        with ``"\n… (cut)"``, so the result is at most ``max_chars + 8`` long.
        Cleaning an already cleaned text changes nothing.

    Raises:
        ValueError: If ``max_chars`` is negative.
    """
    if max_chars < 0:
        raise ValueError(f"max_chars must be >= 0, got {max_chars}")
    cleaned = unicodedata.normalize("NFC", strip_invisible(text)[0])
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars] + CUT_MARKER
    return cleaned


def clean_title(text: str, *, max_chars: int = 100) -> str:
    """One clean line: invisible characters gone, whitespace collapsed, cut and trimmed.

    Args:
        text: Any text (may contain newlines).
        max_chars: Longest result, characters.

    Returns:
        A single line of at most ``max_chars`` characters, no leading or trailing
        space (possibly empty).
    """
    one_line = _WHITESPACE_RE.sub(" ", strip_invisible(text)[0]).strip()
    one_line = unicodedata.normalize("NFC", one_line)
    return one_line[: max(max_chars, 0)].rstrip()


def escape_html_comments(text: str) -> str:
    """Escape ``<!--`` so GitHub shows the text instead of hiding it.

    Context:
        GitHub does not render HTML comments, so a comment is the classic place to
        hide instructions for an agent from the people reading the issue.
    """
    return text.replace("<!--", "&lt;!--")


def break_fences(text: str) -> str:
    """Break every run of three or more backticks, so text can't close a code block.

    Each backtick of such a run becomes U+02CB (a modifier letter grave accent).
    """
    return _BACKTICK_RUN_RE.sub(lambda m: "\u02cb" * len(m.group(0)), text)


def code_block(text: str, info: str = "text") -> str:
    """Wrap ``text`` in a fenced code block that the text itself cannot close.

    Args:
        text: The code or log text.
        info: Language tag after the opening fence; anything but letters, digits
            and ``_+-`` (max 20 characters) is replaced by ``text``.

    Returns:
        A block whose backtick fence is longer than the longest backtick run inside
        the text (minimum three).
    """
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    tag = info if _INFO_RE.fullmatch(info) else "text"
    body = text if text.endswith("\n") or not text else text + "\n"
    return f"{fence}{tag}\n{body}{fence}" if body else f"{fence}{tag}\n{fence}"
