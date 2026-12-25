"""Producer: turn a bug report into a pre-filled "new issue" URL on github.com.

Context:
    ADR-0022 decisions 1-4. The app never talks to GitHub and holds no token: it
    builds a redacted, sanitized ``IssueDraft``, shows the user a preview, and hands
    a ``https://github.com/OWNER/REPO/issues/new?...`` URL to the user's browser. The
    user presses Submit on GitHub themselves. The URL fills the fields of the
    repository's issue form (``.github/ISSUE_TEMPLATE/bug_report.yml``) by field id.

Invariants:
    Standard library only; relative imports only.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import quote

from .redact import RedactionRules, redact
from .sanitize import (
    CUT_MARKER,
    break_fences,
    clean_text,
    clean_title,
    escape_html_comments,
    strip_invisible,
)

# Field ids of the issue form; the form (bug_report.yml) and these must agree.
FIELD_WHAT = "what-happened"
FIELD_ENV = "environment"
FIELD_LOG = "log"

# GitHub accepts long URLs but browsers, proxies and servers truncate or refuse past
# a few thousand characters. 7,000 is safely under the common 8 KB limits.
MAX_URL_CHARS = 7000

# Per-item caps that keep one huge log line or setting from filling the URL.
MAX_ENV_KEY_CHARS = 60
MAX_ENV_VALUE_CHARS = 300
MAX_LOG_LINE_CHARS = 400
MAX_TITLE_CHARS = 100
DESCRIPTION_CUT_FACTOR = 4  # raw description is cut to this many times the limit before redaction
DEFAULT_TITLE = "Bug report"

_OWNER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_REPO_RE = re.compile(r"[A-Za-z0-9._-]{1,100}")
_TEMPLATE_RE = re.compile(r"[A-Za-z0-9._-]{1,100}\.ya?ml")


@dataclass(frozen=True)
class IssueTarget:
    """The repository and issue form a report goes to.

    Context:
        Validated at construction, so a bad name can never turn the URL into
        something that is not a github.com issue page.

    Attributes:
        owner: GitHub user or organization.
        repo: Repository name.
        template: File name of the issue form in ``.github/ISSUE_TEMPLATE/``.

    Raises:
        ValueError: If a name does not have the shape GitHub allows.
    """

    owner: str
    repo: str
    template: str = "bug_report.yml"

    def __post_init__(self) -> None:
        """Reject names that are not plain GitHub names (``fullmatch``: no trailing newline)."""
        if not _OWNER_RE.fullmatch(self.owner):
            raise ValueError(f"invalid GitHub owner name: {self.owner!r}")
        if not _REPO_RE.fullmatch(self.repo) or self.repo in {".", ".."}:
            raise ValueError(f"invalid GitHub repository name: {self.repo!r}")
        if not _TEMPLATE_RE.fullmatch(self.template):
            raise ValueError(f"invalid issue template file name: {self.template!r}")


@dataclass(frozen=True)
class BugReport:
    """What the app knows about a bug, before redaction.

    Attributes:
        title: The user's title; may be empty (then the first description line is used).
        description: What the user wrote.
        environment: Ordered ``(key, value)`` app details (GPU, machine, project...).
        log_lines: Recent debug log lines, oldest first.
    """

    title: str
    description: str
    environment: tuple[tuple[str, str], ...]
    log_lines: tuple[str, ...]


@dataclass(frozen=True)
class IssueDraft:
    """A redacted, sanitized issue, ready to preview and turn into a URL.

    Attributes:
        title: One-line title.
        fields: ``(field id, value)`` in form order: what-happened, environment and,
            if present, log.
    """

    title: str
    fields: tuple[tuple[str, str], ...]

    def preview(self) -> str:
        """The plain text the user reviews before the browser opens.

        Returns:
            The title and every field, labelled. This is exactly the data in the URL
            (before percent-encoding and any shortening to fit ``MAX_URL_CHARS``).
        """
        parts = [f"Title: {self.title}"]
        for name, value in self.fields:
            parts.append(f"\n[{name}]\n{value}")
        return "\n".join(parts) + "\n"


def _one_line(text: str, max_chars: int) -> str:
    """Invisible characters out, whitespace collapsed, cut to ``max_chars``."""
    return clean_title(text, max_chars=max_chars)


def _first_line(text: str) -> str:
    """The first non-blank line of ``text`` ('' if none)."""
    for line in strip_invisible(text)[0].split("\n"):
        if line.strip():
            return line
    return ""


def build_draft(
    report: BugReport,
    rules: RedactionRules,
    *,
    include_log: bool = True,
    max_log_lines: int = 40,
    max_description: int = 4000,
) -> IssueDraft:
    """Redact and sanitize a bug report into an ``IssueDraft``.

    Context:
        Order matters. Invisible characters are removed *before* redaction: otherwise
        a zero-width character inside a token or e-mail address would hide it from
        the patterns and only be glued back together afterwards. (ADR-0022 lists
        redact then clean; doing both, in this order, is strictly safer.)

    Args:
        report: The raw report.
        rules: What to redact (see ``machine_rules``).
        include_log: Whether to include the log field.
        max_log_lines: Keep only this many of the most recent log lines (>= 0).
        max_description: Longest description, characters, before the cut marker.

    Returns:
        A draft: title (from the title, else the first description line, else
        "Bug report"); what-happened (redacted, cleaned, HTML comments escaped);
        environment as ``key: value`` lines (one line each, backtick runs broken);
        and, unless ``include_log`` is false or there are no lines, the log.
    """
    raw_title = report.title if report.title.strip() else _first_line(report.description)
    # Cut long input before the (linear but not free) redaction: only 100 / 4000
    # characters are kept anyway. The cut is generous, so a redacted text that shrinks
    # still fills its limit.
    raw_title = raw_title[: 10 * MAX_TITLE_CHARS]
    title = clean_title(redact(strip_invisible(raw_title)[0], rules), max_chars=MAX_TITLE_CHARS)
    title = title or DEFAULT_TITLE

    description = strip_invisible(report.description)[0][: DESCRIPTION_CUT_FACTOR * max_description]
    what = escape_html_comments(clean_text(redact(description, rules), max_chars=max_description))

    env_lines = []
    for key, value in report.environment:
        # Redact the joined line, so "password: hunter2" is seen as a pair.
        pair = f"{_one_line(key, MAX_ENV_KEY_CHARS)}: {_one_line(value, MAX_ENV_VALUE_CHARS)}"
        env_lines.append(
            _one_line(redact(pair, rules), MAX_ENV_KEY_CHARS + MAX_ENV_VALUE_CHARS + 2)
        )
    fields = [(FIELD_WHAT, what), (FIELD_ENV, break_fences("\n".join(env_lines)))]

    if include_log and max_log_lines > 0 and report.log_lines:
        # Redact the whole log before taking the tail: a private key body cut in the
        # middle would no longer be recognisable.
        joined = strip_invisible("\n".join(report.log_lines))[0]
        lines = redact(joined, rules).split("\n")
        tail = [_log_line(line) for line in lines[-max_log_lines:]]
        log = break_fences("\n".join(tail)).strip("\n")
        if log.strip():
            fields.append((FIELD_LOG, log))
    return IssueDraft(title=title, fields=tuple(fields))


def _log_line(line: str) -> str:
    """Cut one log line to ``MAX_LOG_LINE_CHARS`` (a visible ellipsis marks the cut)."""
    line = line.rstrip()
    if len(line) > MAX_LOG_LINE_CHARS:
        return line[:MAX_LOG_LINE_CHARS] + "…"
    return line


def _build_url(target: IssueTarget, title: str, fields: Sequence[tuple[str, str]]) -> str:
    """Assemble the URL; empty fields are left out. Everything is percent-encoded."""
    query = [("template", target.template), ("title", title)]
    query += [(name, value) for name, value in fields if value]
    encoded = "&".join(f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in query)
    return f"https://github.com/{target.owner}/{target.repo}/issues/new?{encoded}"


def issue_url(target: IssueTarget, draft: IssueDraft, *, max_chars: int = MAX_URL_CHARS) -> str:
    """Build the pre-filled "new issue" URL, shortened if needed to fit.

    Context:
        Browsers and servers refuse very long URLs, and a log can be long. The most
        useful part is the description, so the log gives way first (oldest lines
        first), then the description, then the environment and the title.

    Args:
        target: Repository and issue form.
        draft: The draft to send.
        max_chars: Longest URL, characters (>= the bare URL's length).

    Returns:
        An ``https://github.com/{owner}/{repo}/issues/new?template=...&title=...``
        URL, percent-encoded, at most ``max_chars`` long. When log lines are dropped
        the first remaining log line is ``(N earlier lines cut)``.

    Raises:
        ValueError: If even the bare URL (no title, no fields) is longer than
            ``max_chars``.

    Complexity:
        O(L log L) in the URL length L (binary searches over what to keep).
    """
    fields = dict(draft.fields)
    what = fields.get(FIELD_WHAT, "")
    env = fields.get(FIELD_ENV, "")
    log_text = fields.get(FIELD_LOG, "")
    log_lines = log_text.split("\n") if log_text else []

    def build(title: str, what_: str, env_: str, log_: str) -> str:
        return _build_url(
            target, title, [(FIELD_WHAT, what_), (FIELD_ENV, env_), (FIELD_LOG, log_)]
        )

    def log_with(dropped: int) -> str:
        """The log after dropping the oldest ``dropped`` lines (with a notice)."""
        if dropped <= 0:
            return log_text
        kept = log_lines[dropped:]
        return "\n".join([f"({dropped} earlier lines cut)", *kept])

    title = draft.title
    if len(build(title, what, env, log_text)) <= max_chars:
        return build(title, what, env, log_text)
    if len(build("", "", "", "")) > max_chars:
        raise ValueError(f"max_chars={max_chars} is shorter than the bare issue URL")

    # 1. Drop log lines from the oldest. Dropping more never makes the URL longer,
    #    so binary-search the fewest lines to drop; dropping all of them removes the log.
    if log_lines:
        lo, hi = 1, len(log_lines)  # hi = drop everything = no log field at all
        while lo < hi:
            mid = (lo + hi) // 2
            if len(build(title, what, env, log_with(mid))) <= max_chars:
                hi = mid
            else:
                lo = mid + 1
        log_final = "" if lo >= len(log_lines) else log_with(lo)
        url = build(title, what, env, log_final)
        if len(url) <= max_chars:
            return url
    else:
        log_final = ""

    # 2. Shorten the description (keeping a visible cut marker).
    def what_cut(n: int) -> str:
        return what[:n].rstrip() + CUT_MARKER if n < len(what) else what

    lo, hi = 0, len(what)
    while lo < hi:  # find the longest prefix that fits
        mid = (lo + hi + 1) // 2
        if len(build(title, what_cut(mid), env, log_final)) <= max_chars:
            lo = mid
        else:
            hi = mid - 1
    candidate = build(title, what_cut(lo), env, log_final)
    if len(candidate) <= max_chars:
        return candidate

    # 3. Even an empty description does not fit: drop it, then shorten the environment.
    def env_cut(n: int) -> str:
        return env[:n] if n < len(env) else env

    lo, hi = 0, len(env)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(build(title, "", env_cut(mid), log_final)) <= max_chars:
            lo = mid
        else:
            hi = mid - 1
    candidate = build(title, "", env_cut(lo), log_final)
    if len(candidate) <= max_chars:
        return candidate

    # 4. Last resort: shorten the title. (The bare URL fits, so n = 0 always works.)
    lo, hi = 0, len(title)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(build(title[:mid], "", "", "")) <= max_chars:
            lo = mid
        else:
            hi = mid - 1
    return build(title[:lo], "", "", "")
