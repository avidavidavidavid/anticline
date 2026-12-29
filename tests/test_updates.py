"""Tests for ``anticline.updates``: version numbers, reading the answer, and the HTTPS client.

The client is tested against a small TLS server on 127.0.0.1 inside the test process, with
the test-only certificates in ``tests/data`` (see the README there). Nothing leaves the PC.
"""

from __future__ import annotations

import datetime
import http.client
import itertools
import json
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline import __version__, updates
from anticline.settings.prefs import UpdatePrefs
from anticline.updates import (
    UpdateCheckError,
    Version,
    current_version,
    fetch_releases,
    newest_release,
    version_to_offer,
)

DATA = Path(__file__).parent / "data"
CANARY = "CANARY-TEXT-FROM-THE-SERVER"
TODAY = datetime.date(2026, 12, 28)

versions = st.builds(
    Version,
    st.integers(0, 9999),
    st.integers(0, 9999),
    st.integers(0, 9999),
    st.integers(0, 3),
    st.integers(0, 9999),
).map(lambda v: v if v.stage < 3 else Version(v.major, v.minor, v.patch))


# ------------------------------------------------------------------ Version.parse
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0.1.0", Version(0, 1, 0)),
        ("v0.1.0", Version(0, 1, 0)),
        ("0.1.0a2", Version(0, 1, 0, 0, 2)),
        ("0.1.0b5", Version(0, 1, 0, 1, 5)),
        ("v0.1.0b5", Version(0, 1, 0, 1, 5)),
        ("1.22.333rc4", Version(1, 22, 333, 2, 4)),
        ("9999.9999.9999b9999", Version(9999, 9999, 9999, 1, 9999)),
        ("0.1.0b0", Version(0, 1, 0, 1, 0)),
    ],
)
def test_parse_reads_our_version_forms(text: str, expected: Version) -> None:
    assert Version.parse(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "v",
        "vv0.1.0",
        "V0.1.0",
        "0.1",
        "0.1.0.1",
        "0.1.0b",
        "0.1.0B5",
        "0.1.0-b5",
        "0.1.0post1",
        "0.1.0\n",
        "0.1.0 ",
        " 0.1.0",
        "v0.1.0\n",
        "0.1.0\x00",
        "\u0660.\u0661.\u0662",  # Arabic-Indic digits
        "\uff10.\uff11.\uff10",  # fullwidth digits
        "0.1.0b\u0665",
        "10000.0.0",
        "0.10000.0",
        "0.0.10000",
        "0.1.0b12345",
        "0.1.0/../x",
        "0.1.0?x=1",
        "0.1.0#frag",
        "0.1.0%2f",
        "latest",
        "../0.1.0",
        "-1.0.0",
        "+1.0.0",
    ],
)
def test_parse_refuses_everything_else(text: str) -> None:
    assert Version.parse(text) is None


@given(st.text(max_size=20))
def test_parse_only_accepts_plain_ascii_digit_forms(text: str) -> None:
    parsed = Version.parse(text)
    if parsed is not None:
        assert text.isascii()
        assert text.removeprefix("v") == str(parsed)


def test_finished_is_only_true_without_a_stage() -> None:
    assert Version.parse("0.1.0") is not None
    assert Version.parse("0.1.0").finished  # type: ignore[union-attr]
    for text in ("0.1.0a1", "0.1.0b1", "0.1.0rc1"):
        parsed = Version.parse(text)
        assert parsed is not None
        assert not parsed.finished


@given(versions)
def test_str_round_trips(version: Version) -> None:
    assert Version.parse(str(version)) == version
    assert Version.parse(f"v{version}") == version


@pytest.mark.parametrize("text", ["0.1.0", "0.1.0a1", "0.1.0b5", "0.1.0rc3", "12.0.7b10"])
def test_str_of_parse_is_the_text(text: str) -> None:
    parsed = Version.parse(text)
    assert parsed is not None
    assert str(parsed) == text


@given(versions)
def test_page_is_always_the_fixed_release_address(version: Version) -> None:
    assert version.page == f"https://github.com/avidavidavidavid/anticline/releases/tag/v{version}"
    assert set(version.page) <= set("abcdefghijklmnopqrstuvwxyz0123456789.:/-")


def test_the_release_page_prefix_is_ours() -> None:
    assert updates.RELEASE_PAGE == "https://github.com/avidavidavidavid/anticline/releases/tag/v"
    assert updates.API_HOST == "api.github.com"


@given(a=versions, b=versions)
def test_ordering_follows_the_numbers_then_the_stage(a: Version, b: Version) -> None:
    key = (a.major, a.minor, a.patch, a.stage, a.number)
    other = (b.major, b.minor, b.patch, b.stage, b.number)
    assert (a < b) == (key < other)
    assert (a == b) == (key == other)


@given(versions)
def test_alpha_beta_candidate_and_finished_come_in_that_order(base: Version) -> None:
    def at(stage: int) -> Version:
        return Version(base.major, base.minor, base.patch, stage, 0 if stage == 3 else 1)

    a, b, rc, final = at(0), at(1), at(2), at(3)
    assert a < b < rc < final


def test_beta_10_is_newer_than_beta_9() -> None:
    v10, v9 = Version.parse("0.1.0b10"), Version.parse("0.1.0b9")
    assert v10 is not None
    assert v9 is not None
    assert v10 > v9
    assert Version.parse("0.1.1b1") > Version.parse("0.1.0")  # type: ignore[operator]


def test_current_version_is_the_apps_own_or_none(monkeypatch: pytest.MonkeyPatch) -> None:
    assert current_version() == Version.parse(__version__)
    monkeypatch.setattr(updates, "__version__", "0.0.0+dev")
    assert current_version() is None


# ---------------------------------------------------------------- newest_release
def _answer(*tags: object) -> Callable[[], bytes]:
    body = json.dumps([{"tag_name": tag, "name": "x", "body": "notes"} for tag in tags]).encode()
    return lambda: body


CURRENT_BETA = Version.parse("0.1.0b5")
CURRENT_FINAL = Version.parse("0.1.0")


def test_newest_is_the_biggest_in_any_order() -> None:
    tags = ["v0.1.0b6", "v0.1.0b10", "v0.1.0b9", "v0.1.0rc1", "v0.1.0b7"]
    assert CURRENT_BETA is not None
    expected = Version.parse("0.1.0rc1")
    for order in itertools.permutations(tags):
        assert newest_release(CURRENT_BETA, _answer(*order)) == expected


def test_a_finished_release_beats_its_betas() -> None:
    assert CURRENT_BETA is not None
    got = newest_release(CURRENT_BETA, _answer("v0.1.0b9", "v0.1.0", "v0.1.0rc2"))
    assert got == Version(0, 1, 0)


def test_none_if_up_to_date_or_ahead() -> None:
    assert CURRENT_BETA is not None
    assert newest_release(CURRENT_BETA, _answer("v0.1.0b5")) is None
    assert newest_release(CURRENT_BETA, _answer("v0.1.0b4", "v0.0.9", "v0.1.0a9")) is None
    assert newest_release(CURRENT_BETA, _answer()) is None


def test_prereleases_are_only_offered_to_someone_running_one() -> None:
    assert CURRENT_FINAL is not None
    assert newest_release(CURRENT_FINAL, _answer("v0.2.0b1", "v0.1.1rc1", "v0.1.1a1")) is None
    assert newest_release(CURRENT_FINAL, _answer("v0.2.0b1", "v0.1.1")) == Version(0, 1, 1)
    assert CURRENT_BETA is not None
    assert newest_release(CURRENT_BETA, _answer("v0.2.0b1")) == Version.parse("0.2.0b1")


def test_a_release_without_the_v_prefix_counts() -> None:
    assert CURRENT_BETA is not None
    assert newest_release(CURRENT_BETA, _answer("0.1.0b6")) == Version.parse("0.1.0b6")


def test_unreadable_tags_are_skipped_not_fatal() -> None:
    assert CURRENT_BETA is not None
    tags: list[object] = [
        "latest",
        "v1.2",
        "v0.1.0b99\n",
        "nightly",
        "v\u0660.\u0661.\u0662",
        "",
        "v0.1.0b6",
    ]
    assert newest_release(CURRENT_BETA, _answer(*tags)) == Version.parse("0.1.0b6")
    assert newest_release(CURRENT_BETA, _answer("latest", "x")) is None


def test_other_fields_and_extra_releases_are_ignored() -> None:
    body = json.dumps(
        [{"tag_name": "v0.1.0b6", "draft": False, "assets": [{"a": 1}], "html_url": "https://x"}]
    ).encode()
    assert CURRENT_BETA is not None
    assert newest_release(CURRENT_BETA, lambda: body) == Version.parse("0.1.0b6")


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"\xff\xfe",
        b"{}",
        b'{"tag_name": "v0.1.0b6"}',
        b"[1, 2]",
        b'["v0.1.0b6"]',
        b"[{}]",
        b'[{"name": "x"}]',
        b'[{"tag_name": 5}]',
        b'[{"tag_name": null}]',
        b"[" * 100_000,
        b'{"a":' * 50_000,
        b"[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[]]]]]]]]]]]]]]",
        b"null",
    ],
)
def test_unreadable_answers_are_an_error_that_counts_as_answered(body: bytes) -> None:
    assert CURRENT_BETA is not None
    with pytest.raises(UpdateCheckError) as info:
        newest_release(CURRENT_BETA, lambda: body)
    assert info.value.answered is True


def test_the_error_does_not_quote_the_answer() -> None:
    assert CURRENT_BETA is not None
    body = f'[{{"name": "{CANARY}"}}]'.encode()
    with pytest.raises(UpdateCheckError) as info:
        newest_release(CURRENT_BETA, lambda: body)
    assert CANARY not in str(info.value)
    with pytest.raises(UpdateCheckError) as info:
        newest_release(CURRENT_BETA, lambda: CANARY.encode())
    assert CANARY not in str(info.value)


def test_a_failing_fetch_passes_its_error_on_unchanged() -> None:
    def fetch() -> bytes:
        raise UpdateCheckError("offline", answered=False)

    assert CURRENT_BETA is not None
    with pytest.raises(UpdateCheckError) as info:
        newest_release(CURRENT_BETA, fetch)
    assert info.value.answered is False
    assert str(info.value) == "offline"


def test_update_check_error_defaults_to_answered() -> None:
    assert UpdateCheckError("x").answered is True
    assert UpdateCheckError("x", answered=False).answered is False


# -------------------------------------------------------------- version_to_offer
@pytest.fixture
def running_b5(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "__version__", "0.1.0b5")


def test_a_newer_found_version_is_offered(running_b5: None) -> None:
    assert version_to_offer(UpdatePrefs(found="0.1.0b6"), TODAY) == Version.parse("0.1.0b6")


@pytest.mark.parametrize("found", ["0.1.0b5", "0.1.0b4", "0.0.1", ""])
def test_nothing_if_found_is_not_newer_than_the_installed_one(running_b5: None, found: str) -> None:
    assert version_to_offer(UpdatePrefs(found=found), TODAY) is None


def test_an_ignored_version_is_not_offered_but_an_even_newer_one_is(running_b5: None) -> None:
    assert version_to_offer(UpdatePrefs(found="0.1.0b6", ignored="0.1.0b6"), TODAY) is None
    assert version_to_offer(UpdatePrefs(found="0.1.0b6", ignored="0.1.0b9"), TODAY) is None
    assert version_to_offer(UpdatePrefs(found="0.1.0b7", ignored="0.1.0b6"), TODAY) == (
        Version.parse("0.1.0b7")
    )
    assert version_to_offer(UpdatePrefs(found="0.1.0b7", ignored="0.0.1"), TODAY) == (
        Version.parse("0.1.0b7")
    )


def test_not_today_is_quiet_today_and_over_tomorrow(running_b5: None) -> None:
    quiet = UpdatePrefs(found="0.1.0b6", quiet_on=TODAY.isoformat())
    assert version_to_offer(quiet, TODAY) is None
    yesterday = UpdatePrefs(found="0.1.0b6", quiet_on=(TODAY - datetime.timedelta(1)).isoformat())
    assert version_to_offer(yesterday, TODAY) == Version.parse("0.1.0b6")
    assert version_to_offer(quiet, TODAY + datetime.timedelta(1)) == Version.parse("0.1.0b6")


@pytest.mark.parametrize("garbage", ["abc", "0.1", "v0.1.0b6\n", "\u0660.\u0661.\u0662", "x" * 40])
def test_garbage_in_the_found_text_offers_nothing(running_b5: None, garbage: str) -> None:
    assert version_to_offer(UpdatePrefs(found=garbage), TODAY) is None


@pytest.mark.parametrize("garbage", ["abc", "", "0.1", "9" * 30])
def test_garbage_in_ignored_or_quiet_texts_does_not_hide_the_offer(
    running_b5: None, garbage: str
) -> None:
    got = version_to_offer(UpdatePrefs(found="0.1.0b6", ignored=garbage, quiet_on=garbage), TODAY)
    assert got == Version.parse("0.1.0b6")


def test_nothing_is_offered_by_a_build_without_a_release_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(updates, "__version__", "0.0.0+dev")
    assert version_to_offer(UpdatePrefs(found="9.9.9"), TODAY) is None


# ------------------------------------------------------------- fetch_releases
class _Server:
    """A TLS server on 127.0.0.1 whose answer is a function of the test."""

    def __init__(self, cert: str, key: str) -> None:
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(DATA / cert, DATA / key)
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(0.1)
        self.port: int = self.listener.getsockname()[1]
        self.requests: list[bytes] = []
        self.connections = 0
        self.stop = threading.Event()
        self.hang_up = False
        self.script: Callable[[ssl.SSLSocket, _Server], None] = _ok(b"[]")
        threading.Thread(target=self._accept, name="test-server", daemon=True).start()

    def _accept(self) -> None:
        while not self.stop.is_set():
            try:
                conn, _addr = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        try:
            if self.hang_up:
                return
            conn.settimeout(10.0)
            tls = self.context.wrap_socket(conn, server_side=True)
            try:
                data = b""
                while b"\r\n\r\n" not in data and len(data) < 65536:
                    piece = tls.recv(4096)
                    if not piece:
                        return
                    data += piece
                self.requests.append(data)
                self.script(tls, self)
            finally:
                tls.close()
        except (OSError, ssl.SSLError):
            pass  # the client went away, or refused our certificate: expected here
        finally:
            conn.close()

    def close(self) -> None:
        self.stop.set()
        self.listener.close()


def _response(status: int, body: bytes = b"", reason: str = "OK", extra: str = "") -> bytes:
    head = f"HTTP/1.1 {status} {reason}\r\nContent-Length: {len(body)}\r\n{extra}\r\n"
    return head.encode() + body


def _ok(body: bytes) -> Callable[[ssl.SSLSocket, _Server], None]:
    return lambda tls, _srv: tls.sendall(_response(200, body))


def _status(status: int, reason: str = "Whatever") -> Callable[[ssl.SSLSocket, _Server], None]:
    def script(tls: ssl.SSLSocket, _srv: _Server) -> None:
        extra = "Location: http://evil.invalid/steal\r\n" if 300 <= status < 400 else ""
        tls.sendall(_response(status, CANARY.encode(), f"{reason} {CANARY}", extra))

    return script


@pytest.fixture
def server() -> Iterator[_Server]:
    srv = _Server("test-only-localhost-cert.pem", "test-only-localhost-key.pem")
    yield srv
    srv.close()


@pytest.fixture
def other_server() -> Iterator[_Server]:
    srv = _Server("test-only-othername-cert.pem", "test-only-othername-key.pem")
    yield srv
    srv.close()


def _use(monkeypatch: pytest.MonkeyPatch, srv: _Server, trusted: str | None) -> None:
    """Point ``fetch_releases`` at ``srv`` (host 127.0.0.1, which the certificate names).

    ``trusted`` is the certificate file the client trusts; None leaves the normal trust store.
    """
    monkeypatch.setattr(updates, "API_HOST", "127.0.0.1")
    monkeypatch.setattr(http.client.HTTPSConnection, "default_port", srv.port)
    if trusted is not None:
        real = ssl.create_default_context
        monkeypatch.setattr(ssl, "create_default_context", lambda: real(cafile=str(DATA / trusted)))


@pytest.fixture
def trusting(server: _Server, monkeypatch: pytest.MonkeyPatch) -> _Server:
    _use(monkeypatch, server, "test-only-localhost-cert.pem")
    return server


def _timers() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if isinstance(t, threading.Timer) and t.is_alive()]


@pytest.fixture(autouse=True)
def _no_timer_is_left_behind() -> Iterator[None]:
    yield
    deadline = time.monotonic() + 2.0
    while _timers() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert _timers() == []


def test_the_request_is_exactly_ours(trusting: _Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    trusting.script = _ok(b'[{"tag_name": "v0.1.0b6"}]')
    assert fetch_releases() == b'[{"tag_name": "v0.1.0b6"}]'
    (raw,) = trusting.requests
    lines = raw.decode("ascii").split("\r\n")
    assert lines[0] == "GET /repos/avidavidavidavid/anticline/releases?per_page=30 HTTP/1.1"
    headers = dict(line.split(": ", 1) for line in lines[1:] if line)
    assert set(headers) == {"Host", "Accept-Encoding", "User-Agent", "Accept", "Connection"}
    assert headers["User-Agent"] == f"Anticline/{__version__}"
    assert headers["Accept"] == "application/vnd.github+json"
    assert headers["Connection"] == "close"
    assert headers["Host"].startswith("127.0.0.1")
    assert trusting.connections == 1  # the proxy was never tried


def test_a_good_answer_is_returned_as_it_came(trusting: _Server) -> None:
    body = json.dumps([{"tag_name": "v1.0.0"}] * 30).encode()
    trusting.script = _ok(body)
    assert fetch_releases() == body


def test_an_empty_good_answer_is_returned(trusting: _Server) -> None:
    trusting.script = _ok(b"")
    assert fetch_releases() == b""


def test_fetch_and_find_work_together(trusting: _Server) -> None:
    trusting.script = _ok(b'[{"tag_name": "v9.9.9"}, {"tag_name": "v0.0.1"}]')
    assert newest_release(Version(0, 1, 0)) == Version(9, 9, 9)


@pytest.mark.parametrize("status", [301, 302, 307, 404, 410, 400, 401, 422])
def test_other_statuses_are_an_answer_and_redirects_are_not_followed(
    trusting: _Server, status: int
) -> None:
    trusting.script = _status(status)
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is True
    assert str(status) in str(info.value)
    assert CANARY not in str(info.value)
    assert "evil" not in str(info.value)
    assert len(trusting.requests) == 1


@pytest.mark.parametrize("status", [403, 429, 500, 502, 503, 504])
def test_busy_or_refusing_servers_mean_try_again_at_the_next_start(
    trusting: _Server, status: int
) -> None:
    trusting.script = _status(status)
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is False
    assert CANARY not in str(info.value)


def test_a_body_over_the_cap_is_refused(trusting: _Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "MAX_ANSWER_BYTES", 1000)
    trusting.script = _ok(b"x" * 5000)
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is True
    assert "x" * 20 not in str(info.value)


def test_a_body_exactly_at_the_cap_is_fine(
    trusting: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "MAX_ANSWER_BYTES", 1000)
    trusting.script = _ok(b"y" * 1000)
    assert fetch_releases() == b"y" * 1000


def test_a_body_without_a_length_that_never_ends_stops_at_the_cap(
    trusting: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "MAX_ANSWER_BYTES", 10_000)

    def endless(tls: ssl.SSLSocket, srv: _Server) -> None:
        tls.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        while not srv.stop.is_set():
            tls.sendall(b"z" * 4096)

    trusting.script = endless
    with pytest.raises(UpdateCheckError):
        fetch_releases()


def test_an_untrusted_certificate_is_refused(
    server: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, server, None)  # the normal trust store knows nothing of our test key
    server.script = _ok(b"[]")
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is False
    assert server.requests == []  # nothing was sent over the untrusted line
    assert "SSL" in str(info.value) or "Error" in str(info.value)


def test_a_certificate_for_another_host_name_is_refused(
    other_server: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(
        monkeypatch, other_server, "test-only-othername-cert.pem"
    )  # trusted, but not for this name
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is False
    assert other_server.requests == []


def test_a_server_that_hangs_up_at_once_is_an_error(trusting: _Server) -> None:
    trusting.hang_up = True
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is False


@pytest.mark.slow  # Windows takes about 2 s to report a refused connection
def test_nothing_listening_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = socket.create_server(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    monkeypatch.setattr(updates, "API_HOST", "127.0.0.1")
    monkeypatch.setattr(http.client.HTTPSConnection, "default_port", port)
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is False


def test_the_answer_ending_early_is_an_error(trusting: _Server) -> None:
    def short(tls: ssl.SSLSocket, _srv: _Server) -> None:
        tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n[{")

    trusting.script = short
    with pytest.raises(UpdateCheckError, match="broke off") as info:
        fetch_releases()
    assert info.value.answered is False  # the next start may try again


def test_garbage_instead_of_http_is_an_error_without_its_text(trusting: _Server) -> None:
    trusting.script = lambda tls, _srv: tls.sendall(f"{CANARY}\r\n\r\n".encode())
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert CANARY not in str(info.value)


# the three ways a server can hold the thread: they all end near TOTAL_TIMEOUT_S
def _slow_headers(tls: ssl.SSLSocket, srv: _Server) -> None:
    tls.sendall(b"HTTP/1.1 200 OK\r\n")
    while not srv.stop.is_set():
        tls.sendall(b"X-Slow: a\r\n")
        time.sleep(0.05)


def _continue_flood(tls: ssl.SSLSocket, srv: _Server) -> None:
    while not srv.stop.is_set():
        tls.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")


def _slow_body(tls: ssl.SSLSocket, srv: _Server) -> None:
    tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
    while not srv.stop.is_set():
        tls.sendall(b"[")
        time.sleep(0.05)


@pytest.mark.parametrize("script", [_slow_headers, _continue_flood, _slow_body])
def test_a_server_that_drips_is_cut_off_near_the_total_timeout(
    trusting: _Server, monkeypatch: pytest.MonkeyPatch, script: Callable[..., None]
) -> None:
    monkeypatch.setattr(updates, "TOTAL_TIMEOUT_S", 0.5)
    trusting.script = script
    started = time.monotonic()
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    took = time.monotonic() - started
    assert took < 3.0
    assert info.value.answered is False
    assert CANARY not in str(info.value)


@pytest.mark.slow  # waits for the socket timeout: the watchdog doesn't wake a blocked read
def test_a_server_that_says_nothing_is_cut_off_too(
    trusting: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updates, "TOTAL_TIMEOUT_S", 0.5)
    monkeypatch.setattr(updates, "SOCKET_TIMEOUT_S", 1.0)

    def silent(_tls: ssl.SSLSocket, srv: _Server) -> None:
        srv.stop.wait(10)

    trusting.script = silent
    started = time.monotonic()
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert time.monotonic() - started < 3.0
    assert info.value.answered is False


@pytest.mark.parametrize(
    "error", [ssl.SSLError("boom " + CANARY), OSError(CANARY), ValueError(CANARY)]
)
def test_a_failing_ssl_context_is_an_update_error(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fail() -> ssl.SSLContext:
        raise error

    monkeypatch.setattr(ssl, "create_default_context", fail)
    with pytest.raises(UpdateCheckError) as info:
        fetch_releases()
    assert info.value.answered is False
    assert CANARY not in str(info.value)


def test_error_messages_never_contain_text_from_the_network(
    trusting: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    messages: list[str] = []
    for script in (_status(404), _status(503), _status(302), _ok(CANARY.encode() * 1000)):
        trusting.script = script
        monkeypatch.setattr(updates, "MAX_ANSWER_BYTES", 100)
        with pytest.raises(UpdateCheckError) as info:
            fetch_releases()
        messages.append(str(info.value))
    assert not any(CANARY in message for message in messages)


def test_the_real_limits_are_modest() -> None:
    assert updates.SOCKET_TIMEOUT_S <= 10
    assert updates.TOTAL_TIMEOUT_S <= 30
    assert updates.SOCKET_TIMEOUT_S <= updates.TOTAL_TIMEOUT_S
    assert updates.MAX_ANSWER_BYTES <= 8 << 20
