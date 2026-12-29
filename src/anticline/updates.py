"""Is there a newer version of Anticline? The app's only use of the network (ADR-0028).

Context:
    Betas come out every few days and testers keep running old ones. The app asks
    GitHub's public list of releases for the newest version when it starts, at most
    once a day, unless that is switched off in Preferences. It only tells: nothing is
    ever downloaded or installed, and the browser opens the release page only when the
    user asks for it.

    This module is headless and is used by the window alone. Nothing else may use the
    network without the user asking for it; another exception needs its own decision
    (docs/conventions/security.md).

Security:
    What leaves the PC is one HTTPS request with the app's name and version. The answer
    is untrusted: one fixed address, the certificate is checked, redirects are not
    followed (``http.client`` never does), time and size are capped, and all that is
    taken from it is a version number that fits ``_VERSION``. The page to open is built
    from our own address and that number. No text from the answer is shown or logged.
"""

from __future__ import annotations

import contextlib
import datetime
import http.client
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

import msgspec

from anticline import __version__
from anticline.settings.prefs import UpdatePrefs

API_HOST: Final = "api.github.com"
API_PATH: Final = "/repos/avidavidavidavid/anticline/releases?per_page=30"
RELEASE_PAGE: Final = "https://github.com/avidavidavidavid/anticline/releases/tag/v"
"""The page of one release, before its version number."""
SOCKET_TIMEOUT_S: Final = 5.0
"""Longest wait for the connection or for the next piece of the answer."""
TOTAL_TIMEOUT_S: Final = 15.0
"""Longest time for the whole answer, so a server that drips can't hold the thread."""
MAX_ANSWER_BYTES: Final = 4 << 20
"""Largest answer read (30 releases with their notes are about 200 KB)."""
_CHUNK: Final = 1 << 16
_TRY_LATER: Final = (http.HTTPStatus.FORBIDDEN, http.HTTPStatus.TOO_MANY_REQUESTS)
"""What GitHub answers when an address (an office, say) has asked too often."""
_VERSION: Final = re.compile(r"([0-9]{1,4})\.([0-9]{1,4})\.([0-9]{1,4})(?:(a|b|rc)([0-9]{1,4}))?")
_STAGES: Final = {"a": 0, "b": 1, "rc": 2, "": 3}


class UpdateCheckError(Exception):
    """The newest version couldn't be found out; ``str()`` is safe to show.

    Attributes:
        answered: True if GitHub did answer, only not usefully. That counts as the
            day's check. Without a connection, or if GitHub is down, slow or turns this
            address away for now, the next start may try again.
    """

    def __init__(self, message: str, *, answered: bool = True) -> None:
        super().__init__(message)
        self.answered = answered


@dataclass(frozen=True, slots=True, order=True)
class Version:
    """A version number of ours, such as 0.1.0b5; ordered the way they come out.

    Attributes:
        major: First number.
        minor: Second number.
        patch: Third number.
        stage: 0 alpha, 1 beta, 2 release candidate, 3 a finished version.
        number: The number after the stage's letters, 0 for a finished version.
    """

    major: int
    minor: int
    patch: int
    stage: int = 3
    number: int = 0

    @classmethod
    def parse(cls, text: str) -> Version | None:
        """Read "0.1.0b5" (or a tag, "v0.1.0b5"); None if it isn't exactly that form."""
        match = _VERSION.fullmatch(text.removeprefix("v"))
        if match is None:
            return None
        major, minor, patch, letters, number = match.groups()
        return cls(int(major), int(minor), int(patch), _STAGES[letters or ""], int(number or 0))

    @property
    def finished(self) -> bool:
        """True for a version that isn't an alpha, beta or release candidate."""
        return self.stage == _STAGES[""]

    def __str__(self) -> str:
        letters = next(text for text, stage in _STAGES.items() if stage == self.stage)
        return f"{self.major}.{self.minor}.{self.patch}{letters}{self.number if letters else ''}"

    @property
    def page(self) -> str:
        """The address of this version's release page."""
        return f"{RELEASE_PAGE}{self}"


class _Release(msgspec.Struct, frozen=True):
    """The one field of a GitHub release that is used; the others are skipped."""

    tag_name: str


_DECODER: Final = msgspec.json.Decoder(tuple[_Release, ...])


def current_version() -> Version | None:
    """The running version, or None for a build whose number isn't a release's."""
    return Version.parse(__version__)


def fetch_releases() -> bytes:
    """Ask GitHub for the list of releases (the only network access; see the module).

    Returns:
        The answer's body, at most ``MAX_ANSWER_BYTES``.

    Raises:
        UpdateCheckError: If there is no connection, the server can't be trusted, or it
            answers with anything but a list of a normal size in reasonable time.
    """
    deadline = time.monotonic() + TOTAL_TIMEOUT_S
    connection: http.client.HTTPSConnection | None = None
    watchdog: threading.Timer | None = None
    try:
        connection = http.client.HTTPSConnection(
            API_HOST, timeout=SOCKET_TIMEOUT_S, context=ssl.create_default_context()
        )
        connection.connect()
        # Every read may wait SOCKET_TIMEOUT_S, and the answer's headers are read line by
        # line, so only cutting the line from outside bounds the whole.
        watchdog = threading.Timer(deadline - time.monotonic(), _cut, [connection.sock])
        watchdog.daemon = True
        watchdog.start()
        connection.request(
            "GET",
            API_PATH,
            headers={
                "User-Agent": f"Anticline/{__version__}",
                "Accept": "application/vnd.github+json",
                "Connection": "close",
            },
        )
        response = connection.getresponse()
        status = int(response.status)
        if status != http.HTTPStatus.OK:  # redirects too: they aren't followed
            busy = status in _TRY_LATER or status >= http.HTTPStatus.INTERNAL_SERVER_ERROR
            raise UpdateCheckError(f"GitHub answered with status {status}", answered=not busy)
        body = bytearray()
        while piece := response.read1(_CHUNK):
            body += piece
            if len(body) > MAX_ANSWER_BYTES:
                raise UpdateCheckError("GitHub's answer is too long")
        if time.monotonic() >= deadline:  # cut off, so the answer isn't complete
            raise UpdateCheckError("GitHub took too long to answer", answered=False)
        if response.length:  # what is missing of the promised length; read1 doesn't check
            raise UpdateCheckError("GitHub's answer broke off", answered=False)
        return bytes(body)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        if time.monotonic() >= deadline:
            raise UpdateCheckError("GitHub took too long to answer", answered=False) from exc
        # The type only: the text may quote the network's or the server's words.
        raise UpdateCheckError(
            f"GitHub can't be reached ({type(exc).__name__})", answered=False
        ) from exc
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if connection is not None:
            connection.close()


def _cut(line: socket.socket) -> None:
    """End a connection that another thread is reading from; its read then returns."""
    with contextlib.suppress(OSError):  # already closed
        # The plain socket's shutdown: the TLS one also takes the reader's state away.
        socket.socket.shutdown(line, socket.SHUT_RDWR)


def newest_release(current: Version, fetch: Callable[[], bytes] = fetch_releases) -> Version | None:
    """The newest version that is newer than ``current``, or None if there is none.

    Args:
        current: The running version. Alphas, betas and release candidates are only
            offered to someone who already runs one.
        fetch: Gets the list of releases; replaced in tests.

    Raises:
        UpdateCheckError: If the list can't be fetched or read.
    """
    data = fetch()
    try:
        releases = _DECODER.decode(data)
    except (msgspec.MsgspecError, ValueError, RecursionError) as exc:
        raise UpdateCheckError("GitHub's answer can't be read") from exc
    versions = [v for v in (Version.parse(r.tag_name) for r in releases) if v is not None]
    offered = [v for v in versions if v > current and (v.finished or not current.finished)]
    return max(offered, default=None)


def version_to_offer(known: UpdatePrefs, today: datetime.date) -> Version | None:
    """The version to tell the user about, or None if there is nothing to say.

    Args:
        known: What the last check found and what the user answered to it.
        today: The user's date.

    Returns:
        The version found, unless it isn't newer than the running one (it was installed
        since), the user ignored it or a later one, or said "Not today" today.
    """
    current, found = current_version(), Version.parse(known.found)
    if current is None or found is None or found <= current:
        return None
    ignored = Version.parse(known.ignored)
    if ignored is not None and found <= ignored:
        return None
    return None if known.quiet_on == today.isoformat() else found
