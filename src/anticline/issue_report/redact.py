"""Redaction: remove personal and secret data from text before it leaves the machine.

Context:
    Producer half of ``issue_report`` (ADR-0022). Bug reports carry a description,
    app details and recent log lines. Logs contain home-folder paths, the user and
    computer name, IP addresses of printers and sometimes tokens. ``redact`` replaces
    each with a placeholder so the user's preview shows exactly what will be sent.

Invariants:
    Standard library only; relative imports only (the folder is drop-in, ADR-0022).
"""

from __future__ import annotations

import contextlib
import getpass
import ipaddress
import re
import socket
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

# Redaction is linear in the input, but every pass still costs time, so hostile
# megabyte inputs are cut first. The marker makes the cut visible; cutting an
# already-cut text gives the same text, which keeps ``redact`` idempotent.
MAX_REDACT_CHARS = 500_000
_CUT_MARKER = "\n… (cut)"

# Names shorter than this are ignored: replacing "al" or "pc" everywhere would
# wreck the text and still not protect anything.
MIN_NAME_CHARS = 3

# Placeholders. They are fixed by ADR-0022 (tests and users rely on them).
HOME_PLACEHOLDER = "~"
USER_PLACEHOLDER = "<user>"
HOST_PLACEHOLDER = "<host>"
EMAIL_PLACEHOLDER = "<email>"
IP_PLACEHOLDER = "<ip>"
MAC_PLACEHOLDER = "<mac>"
SECRET_PLACEHOLDER = "<redacted>"  # noqa: S105 - a placeholder, not a credential

# --- patterns -----------------------------------------------------------------
# Rules for every pattern below: quantifiers are bounded, and no two adjacent
# quantified parts can match the same characters, so hostile input cannot make
# the regex engine backtrack catastrophically (checked on 1 MB inputs).

_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+-]{1,64}[@\uff20\ufe6b][A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){1,10}"
)
# Network hardware address: six hex pairs with one kind of separator (: or -).
_MAC_RE = re.compile(r"(?i)\b[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}\b")
_IPV4_RE = re.compile(r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)")
# A syntactic candidate only; ``ipaddress`` decides whether it is a real address,
# so times such as "12:34:56" and C++ scopes such as "std::string" are left alone.
_IPV6_RE = re.compile(
    r"(?<![0-9A-Za-z:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?:%[0-9A-Za-z]{1,16})?"
    r"(?![0-9A-Za-z:])"
)

# A PEM private key: header, base64 body, then the footer if there is one. A key
# whose footer was lost (cut log line) is still redacted to the end of its body.
_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----[A-Za-z0-9+/=\s]{0,20000}"
    r"(?:-----END [A-Z ]{0,30}PRIVATE KEY-----)?"
)
# scheme://user:pass@host  ->  scheme://<redacted>@host   ("<" is excluded from the
# class, so an already redacted URL does not match again: idempotent).
_URL_CREDS_RE = re.compile(r"(\b[A-Za-z][A-Za-z0-9+.-]{0,20}://)[^\s/@\"'<>]{1,300}@")
_AUTH_HEADER_RE = re.compile(r"(?i)\b(authorization\s*[:=]\s*)[^\r\n]{1,500}")
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{8,500}")
# Well-known token formats. Each has a fixed prefix so false positives are rare.
_TOKEN_RES = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,255}"),  # GitHub tokens
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,255}"),  # GitHub fine-grained tokens
    re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA|ANVA|AIPA)[A-Z0-9]{16}\b"),  # AWS key ids
    re.compile(r"\bxox[abprso]-[A-Za-z0-9-]{10,200}"),  # Slack tokens
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,200}"),  # sk-... API keys (OpenAI, Anthropic, ...)
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}"),  # Google API keys
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,2000}\.[A-Za-z0-9_-]{5,2000}\.[A-Za-z0-9_-]{5,2000}"),  # JWT
)
# key=value secrets: password=..., "api_key": "...", GITHUB_TOKEN: ...
# The key may carry a prefix/suffix of 40 name characters (MY_APP_TOKEN_2).
_KV_SECRET_RE = re.compile(
    r"(?i)\b([\w.-]{0,40}?(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|"
    r"access[_-]?key|private[_-]?key)[\w.-]{0,40}[\"']?\s*[:=]\s*)"
    r"(?:\"[^\"\r\n]{1,500}\"|'[^'\r\n]{1,500}'|[^\r\n\"',;&]{1,200})"  # SSIDs contain spaces
)


# Identifying values by key name: wifi_ssid=..., Serial number: ..., printer_mac=...
# Kept apart from the secret keys above because these words are common inside other
# words ("machine" contains "mac"); here the key must end at a word boundary.
# The unquoted value runs to a separator, so an SSID with spaces is covered.
_ID_KV_RE = re.compile(
    r"(?i)\b((?:[\w.-]{0,20}?[_.-])?(?:ssid|serial(?:[_ -]?(?:no|num|number))?|s/n|"
    r"mac(?:[_ -]?addr(?:ess)?)?)[\"']?\s*[:=]\s*)"
    r"(?:\"[^\"\r\n]{1,500}\"|'[^'\r\n]{1,500}'|[^\r\n\"',;&]{1,200})"
)


@dataclass(frozen=True)
class RedactionRules:
    r"""What ``redact`` removes. Defaults remove everything generic; add machine data.

    Attributes:
        home_dirs: Home folders, each replaced by ``~`` (case-insensitive; ``\`` and
            ``/`` count as the same separator).
        usernames: User names, whole word, case-insensitive, replaced by ``<user>``.
            Names shorter than 3 characters are ignored.
        hostnames: Computer names, whole word, case-insensitive, replaced by
            ``<host>``. Names shorter than 3 characters are ignored.
        literals: ``(text, replacement)`` pairs, case-sensitive, applied first (for
            example the open project's file name -> ``<project>``).
        emails: Replace e-mail addresses with ``<email>``.
        ips: Replace IPv4 and IPv6 addresses with ``<ip>``.
        secrets: Replace tokens, ``key=value`` secrets, URL credentials, private
            keys, and values of ``ssid`` / ``serial`` / ``s/n`` / ``mac`` keys with
            ``<redacted>``.
        macs: Replace MAC addresses (``aa:bb:cc:dd:ee:ff``) with ``<mac>``.
    """

    home_dirs: tuple[str, ...] = ()
    usernames: tuple[str, ...] = ()
    hostnames: tuple[str, ...] = ()
    literals: tuple[tuple[str, str], ...] = ()
    emails: bool = True
    ips: bool = True
    secrets: bool = True
    macs: bool = True


def _short_windows_path(path: str) -> str:
    r"""The 8.3 short form of ``path`` on Windows (``C:\Users\DAVIDD~1``), else ''.

    Context:
        Windows can show a long folder name in its short form, which contains
        neither the name nor the full path. Standard library only (``ctypes``);
        does nothing on other systems or if the lookup fails.
    """
    if sys.platform != "win32":
        return ""
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(1024)
        size = ctypes.windll.kernel32.GetShortPathNameW(path, buffer, len(buffer))
    except (OSError, AttributeError, ValueError):
        return ""
    return buffer.value if 0 < size < len(buffer) else ""


def machine_rules(*, extra_literals: tuple[tuple[str, str], ...] = ()) -> RedactionRules:
    """Rules for this computer: its home folder, user name and host name.

    Context:
        The app builds its rules with this, plus the open project's file name as an
        extra literal. Any lookup that fails is skipped rather than raising, because
        a missing name must never block a bug report.

    Args:
        extra_literals: ``(text, replacement)`` pairs added to ``literals``.

    Returns:
        Rules using ``Path.home()``, ``getpass.getuser()`` and ``socket.gethostname()``.
    """
    homes: list[str] = []
    users: list[str] = []
    hosts: list[str] = []
    # A failed lookup is skipped: a missing name must never block a bug report.
    with contextlib.suppress(RuntimeError, OSError):  # no home folder known
        home = str(Path.home())
        homes.append(home)
        short = _short_windows_path(home)
        if short and short.lower() != home.lower():
            homes.append(short)  # C:\Users\DAVIDD~1 shows up in temp paths and tracebacks
    with contextlib.suppress(OSError, KeyError, ImportError):  # no user entry (containers)
        users.append(getpass.getuser())
    with contextlib.suppress(OSError):
        hosts.append(socket.gethostname())
    return RedactionRules(
        home_dirs=tuple(homes),
        usernames=tuple(users),
        hostnames=tuple(hosts),
        literals=extra_literals,
    )


def _replace_outside(text: str, placeholder: str, fn: Callable[[str], str]) -> str:
    """Apply ``fn`` to the parts of ``text`` that are not already ``placeholder``.

    Context:
        A user called "host" would turn ``<host>`` into ``<<host>>`` on a second pass.
        Splitting on the placeholder first keeps ``redact`` idempotent.
    """
    if placeholder not in text:
        return fn(text)
    return placeholder.join(fn(part) for part in text.split(placeholder))


def _replace_literal_outside(text: str, literal: str, replacement: str) -> str:
    """Replace ``literal`` by ``replacement`` except inside existing replacements."""
    return replacement.join(part.replace(literal, replacement) for part in text.split(replacement))


def _word_re(names: tuple[str, ...]) -> re.Pattern[str] | None:
    """A case-insensitive whole-word pattern for the usable names, or None.

    Word boundaries here are letters and digits only (not ``_``), so ``david_slicing``
    and ``david-pc`` are still caught: a safer reading of "whole word" for file names.
    """
    usable = sorted({n for n in names if len(n) >= MIN_NAME_CHARS}, key=len, reverse=True)
    if not usable:
        return None
    alternatives = "|".join(re.escape(n) for n in usable)
    # "%5CDavid" (a URL-encoded path) must count as a whole word although the "C" of
    # the escape touches the name, so an escape sequence also counts as a boundary.
    return re.compile(
        rf"(?:(?<![A-Za-z0-9])|(?<=%[0-9A-Fa-f]{{2}}))(?:{alternatives})(?![A-Za-z0-9])",
        re.IGNORECASE,
    )


def _home_re(dirs: tuple[str, ...]) -> re.Pattern[str] | None:
    r"""A pattern matching each home folder, also as a URL-encoded path.

    Context:
        Any run of ``\`` or ``/`` (or their encodings ``%5C`` and ``%2F``) counts as
        a separator, and each part may be written plain or percent-encoded
        (``C%3A``, ``David%20Smith``). The match must end at the end of a folder
        name: a trailing lookahead keeps ``C:\Users\David`` from eating the front
        of ``C:\Users\Davidson`` or ``C:\Users\DAVIDD~1`` and leaving a fragment.
        A space is allowed after the folder, since text often continues there.
    """
    sep = r"(?:[\\/]|%5C|%2F)"
    forms: list[str] = []
    for home in dirs:
        parts = [p for p in re.split(r"[\\/]+", home.strip()) if p]
        if not parts:  # "/" or "" would match nothing useful and wreck the text
            continue
        prefix = sep + "+" if home.strip()[:1] in "\\/" else ""
        body = (sep + "+").join(
            "(?:" + re.escape(p) + "|" + re.escape(quote(p, safe="")) + ")" for p in parts
        )
        forms.append(prefix + body)
    if not forms:
        return None
    forms.sort(key=len, reverse=True)
    return re.compile("(?:" + "|".join(forms) + ")(?![A-Za-z0-9_~])", re.IGNORECASE)


def _redact_ipv6(match: re.Match[str]) -> str:
    """Replace an IPv6 candidate only if it really parses as an address."""
    candidate = match.group(0)
    try:
        ipaddress.IPv6Address(candidate.split("%", 1)[0])
    except ValueError:
        return candidate
    return IP_PLACEHOLDER


def _redact_secrets(text: str) -> str:
    """Replace credentials of every supported kind with ``<redacted>``."""
    text = _PRIVATE_KEY_RE.sub(SECRET_PLACEHOLDER, text)
    text = _URL_CREDS_RE.sub(rf"\1{SECRET_PLACEHOLDER}@", text)
    text = _AUTH_HEADER_RE.sub(rf"\1{SECRET_PLACEHOLDER}", text)
    text = _BEARER_RE.sub(rf"\1{SECRET_PLACEHOLDER}", text)
    for pattern in _TOKEN_RES:
        text = pattern.sub(SECRET_PLACEHOLDER, text)
    text = _KV_SECRET_RE.sub(rf"\1{SECRET_PLACEHOLDER}", text)
    return _ID_KV_RE.sub(rf"\1{SECRET_PLACEHOLDER}", text)


def redact(text: str, rules: RedactionRules) -> str:
    """Return ``text`` with everything ``rules`` names replaced by placeholders.

    Context:
        Called on every piece of text that goes into an issue draft (description,
        app details, log). See ADR-0022 decision 2.

    Args:
        text: Any text. Longer than ``MAX_REDACT_CHARS`` it is cut first.
        rules: What to remove.

    Returns:
        The redacted text. Idempotent: ``redact(redact(t, r), r) == redact(t, r)``.
        Afterwards no configured home folder, user name or host name (3+ characters)
        occurs in it, case-insensitively, as a whole word.

    Algorithm:
        Literals first (they are the most specific), then secrets (so a URL password
        is not mistaken for an e-mail address), home folders, e-mails, MAC and IP
        addresses, then host names, and last user names.

    Complexity:
        O(len(text)) per rule; all patterns are bounded against backtracking.
    """
    if len(text) > MAX_REDACT_CHARS:
        text = text[:MAX_REDACT_CHARS] + _CUT_MARKER
    # Longest first, so "demo.apr" is replaced before "demo".
    for literal, replacement in sorted(rules.literals, key=lambda p: len(p[0]), reverse=True):
        if not literal:
            continue
        if literal in replacement:  # e.g. project "project" -> "<project>": stay idempotent
            text = _replace_literal_outside(text, literal, replacement)
        else:
            text = text.replace(literal, replacement)
    if rules.secrets:
        text = _redact_secrets(text)
    home = _home_re(rules.home_dirs)
    if home is not None:
        text = home.sub(HOME_PLACEHOLDER, text)
    if rules.emails:
        text = _EMAIL_RE.sub(EMAIL_PLACEHOLDER, text)
    if rules.macs:
        text = _MAC_RE.sub(MAC_PLACEHOLDER, text)
    if rules.ips:
        text = _IPV6_RE.sub(_redact_ipv6, text)
        text = _IPV4_RE.sub(IP_PLACEHOLDER, text)
    # Host names before user names: "DAVID-PC" must become "<host>", not "<user>-PC".
    host = _word_re(rules.hostnames)
    if host is not None:
        text = _replace_outside(text, HOST_PLACEHOLDER, lambda t: host.sub(HOST_PLACEHOLDER, t))
    user = _word_re(rules.usernames)
    if user is not None:
        text = _replace_outside(text, USER_PLACEHOLDER, lambda t: user.sub(USER_PLACEHOLDER, t))
    return text
