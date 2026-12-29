"""The printer's web address (ADR-0029): what is accepted, what it belongs to, where it is kept."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.settings.prefs import UserPrefs, load_prefs, save_prefs
from anticline.settings.printer_address import (
    MAX_ADDRESS_CHARS,
    MAX_PRINTERS,
    PRINTER_ADDRESSES_KEY,
    PrinterAddressError,
    origin,
    printer_address,
    printer_url,
    with_printer_address,
)


# ------------------------------------------------------------------ printer_url
@pytest.mark.parametrize(
    ("text", "url"),
    [
        ("192.0.2.5", "http://192.0.2.5/"),
        ("printer.local", "http://printer.local/"),
        ("192.0.2.5:7125", "http://192.0.2.5:7125/"),
        ("printer.local:80", "http://printer.local:80/"),
        ("http://192.0.2.5", "http://192.0.2.5/"),
        ("https://printer.local", "https://printer.local/"),
        ("https://printer.local:8443/", "https://printer.local:8443/"),
        ("http://printer.local/#/settings?x=1", "http://printer.local/"),
        ("http://printer.local/?theme=dark", "http://printer.local/"),
        ("http://printer.local/fluidd/", "http://printer.local/fluidd/"),
        ("http://printer.local/a/b_c-d.e~f", "http://printer.local/a/b_c-d.e~f"),
        ("  192.0.2.5  ", "http://192.0.2.5/"),
        ("\t192.0.2.5\n", "http://192.0.2.5/"),
        ("http://[2001:db8::1]:7125/", "http://[2001:db8::1]:7125/"),
        ("[2001:DB8:0:0::1]", "http://[2001:db8::1]/"),
        ("http://[2001:db8:0:0:0:0:0:1]/", "http://[2001:db8::1]/"),
        ("HTTP://PRINTER.Local/", "http://printer.local/"),
        ("Printer.LOCAL", "http://printer.local/"),
        ("printer", "http://printer/"),
        ("my_printer-2.example", "http://my_printer-2.example/"),
        ("printer.local.", "http://printer.local./"),
    ],
)
def test_printer_url_accepts_what_people_type_or_copy(text: str, url: str) -> None:
    assert printer_url(text) == url


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "\n\t",
        "x" * (MAX_ADDRESS_CHARS + 1),
        "ftp://192.0.2.5/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "data:text/html,<b>x</b>",
        "mailto:a@example.org",
        "http://user:pw@192.0.2.5/",
        "http://user@192.0.2.5/",
        "http://192.0.2.5@evil.example/",
        "http://192.0.2.5:80@evil.example/",
        "user:pw@192.0.2.5",
        "http://192.0.2.5\\@evil.example/",
        "http://printer.local\\x",
        "http://printer.local/\x00",
        "http://printer.local/\x1b[31m",
        "http://print\ter.local/",
        "http://print er.local/",
        "http://printer.local/a b",
        "http://printer.l\u00f6cal/",
        "http://\uff11\uff19\uff12.0.2.5/",
        "http://192.0.2.5:0/",
        "http://192.0.2.5:65536/",
        "http://192.0.2.5:-1/",
        "http://192.0.2.5:abc/",
        "192.0.2.5:99999",
        "http://printer.local:/",
        "printer.local:",
        "..",
        "http://../",
        "http://./",
        "http://-bad.example/",
        "http://bad name/",
        "http://bad$name/",
        "http://printer.local/../x",
        "http://printer.local/a/../b",
        "http://printer.local/%2e%2e/",
        "http://printer.local/a%20b",
        "http://[2001:db8::1/",
        "http://[not-an-address]/",
        "http:///path",
        "http://",
        "://printer.local",
    ],
)
def test_printer_url_refuses_with_a_reason(text: str) -> None:
    with pytest.raises(PrinterAddressError) as info:
        printer_url(text)
    assert str(info.value)


def test_the_longest_allowed_address_is_accepted() -> None:
    name = "a" * 60
    text = f"http://{name}.example/" + "p" * (MAX_ADDRESS_CHARS - len(f"http://{name}.example/"))
    assert len(text) == MAX_ADDRESS_CHARS
    assert printer_url(text).startswith("http://")


def test_the_error_is_a_value_error_with_text_for_the_user() -> None:
    assert issubclass(PrinterAddressError, ValueError)
    with pytest.raises(PrinterAddressError, match="IP address"):
        printer_url("")


@pytest.mark.parametrize(
    "text",
    [
        "192.0.2.5",
        "http://printer.local/#/x?y=1",
        "[2001:DB8::1]:7125",
        "HTTPS://Printer.Local/a/b",
    ],
)
def test_printer_url_is_idempotent(text: str) -> None:
    once = printer_url(text)
    assert printer_url(once) == once


@given(st.text(max_size=300))
def test_any_text_is_refused_cleanly_or_gives_a_plain_web_address(text: str) -> None:
    try:
        url = printer_url(text)
    except PrinterAddressError:
        return
    assert url.startswith(("http://", "https://"))
    assert "@" not in url
    assert "?" not in url
    assert "#" not in url
    assert not any(ch.isspace() for ch in url)
    assert origin(url) is not None
    assert printer_url(url) == url


@given(
    st.sampled_from(["http", "https"]),
    st.sampled_from(["192.0.2.7", "printer.local", "10.0.0.2", "[2001:db8::5]"]),
    st.integers(1, 65535),
    st.sampled_from(["", "/", "/fluidd/"]),
)
def test_well_formed_addresses_keep_their_parts(
    scheme: str, host: str, port: int, path: str
) -> None:
    url = printer_url(f"{scheme}://{host}:{port}{path}")
    assert url == f"{scheme}://{host}:{port}{path or '/'}"


# ------------------------------------------------------------------------ origin
def test_default_ports_equal_explicit_ones() -> None:
    assert origin("http://printer.local/") == origin("http://printer.local:80/")
    assert origin("https://printer.local/") == origin("https://printer.local:443/x")
    assert origin("http://printer.local/") == ("http", "printer.local", 80)
    assert origin("https://printer.local") == ("https", "printer.local", 443)


def test_the_path_and_case_do_not_matter() -> None:
    assert origin("http://printer.local/a") == origin("http://printer.local/b/c")
    assert origin("http://PRINTER.local/") == origin("http://printer.local/")


def test_a_trailing_dot_on_the_host_is_the_same_host() -> None:
    assert origin("http://printer.local./") == origin("http://printer.local/")


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("http://192.0.2.5/", "https://192.0.2.5/"),
        ("http://192.0.2.5/", "http://192.0.2.50/"),
        ("http://192.0.2.5/", "http://192.0.2.6/"),
        ("http://printer.local/", "http://printer.local.evil.example/"),
        ("http://printer.local/", "http://xprinter.local/"),
        ("http://printer.local/", "http://printer.local:8080/"),
        ("https://printer.local/", "https://printer.local:80/"),
        ("http://192.0.2.5/", "http://192.0.2.5.evil.example/"),
    ],
)
def test_look_alikes_differ(a: str, b: str) -> None:
    assert origin(a) != origin(b)
    assert origin(a) is not None
    assert origin(b) is not None


@pytest.mark.parametrize(
    "url",
    [
        "mailto:someone@example.org",
        "file:///C:/x",
        "about:blank",
        "javascript:alert(1)",
        "ftp://printer.local/",
        "",
        "garbage",
        "//printer.local/",
        "http://",
        "http:///x",
        "http://printer.local:99999/",
        "http://printer.local:abc/",
        "http://[bad/",
    ],
)
def test_non_web_addresses_have_no_origin(url: str) -> None:
    assert origin(url) is None


# ------------------------------------------------------------ prefs: kept by printer
def _table(prefs: UserPrefs) -> dict[str, str]:
    table = prefs.extensions[PRINTER_ADDRESSES_KEY]
    assert isinstance(table, dict)
    return table


def test_no_address_by_default() -> None:
    assert printer_address(UserPrefs(), "qidi_plus4") == ""


def test_an_address_round_trips_per_printer() -> None:
    prefs = with_printer_address(UserPrefs(), "qidi_plus4", "192.0.2.5:7125")
    prefs = with_printer_address(prefs, "voron", "printer.local")
    assert printer_address(prefs, "qidi_plus4") == "http://192.0.2.5:7125/"
    assert printer_address(prefs, "voron") == "http://printer.local/"
    assert printer_address(prefs, "a1_mini") == ""


def test_setting_one_printer_replaces_only_its_address() -> None:
    prefs = with_printer_address(UserPrefs(), "a", "192.0.2.1")
    prefs = with_printer_address(prefs, "b", "192.0.2.2")
    prefs = with_printer_address(prefs, "a", "192.0.2.3")
    assert printer_address(prefs, "a") == "http://192.0.2.3/"
    assert printer_address(prefs, "b") == "http://192.0.2.2/"


def test_an_empty_address_removes_it() -> None:
    prefs = with_printer_address(UserPrefs(), "a", "192.0.2.1")
    prefs = with_printer_address(prefs, "b", "192.0.2.2")
    prefs = with_printer_address(prefs, "a", "")
    assert printer_address(prefs, "a") == ""
    assert printer_address(prefs, "b") == "http://192.0.2.2/"
    assert _table(prefs) == {"b": "http://192.0.2.2/"}


def test_removing_what_is_not_there_is_fine() -> None:
    assert printer_address(with_printer_address(UserPrefs(), "a", ""), "a") == ""


def test_other_extensions_and_fields_are_kept() -> None:
    base = UserPrefs(advanced=True, extensions={"updates": {"found": "1"}, "other": [1]})
    prefs = with_printer_address(base, "a", "192.0.2.1")
    assert prefs.extensions["updates"] == {"found": "1"}
    assert prefs.extensions["other"] == [1]
    assert prefs.advanced is True
    assert PRINTER_ADDRESSES_KEY not in base.extensions  # the original is unchanged


def test_an_invalid_address_is_refused_and_changes_nothing() -> None:
    base = with_printer_address(UserPrefs(), "a", "192.0.2.1")
    with pytest.raises(PrinterAddressError):
        with_printer_address(base, "a", "ftp://x")
    assert printer_address(base, "a") == "http://192.0.2.1/"


@pytest.mark.parametrize(
    "stored",
    [None, 5, "text", ["a"], True, {"a": 5}, {"a": None}, {"a": ["x"]}, {"a": "ftp://x"}],
)
def test_broken_stored_data_gives_no_address(stored: object) -> None:
    prefs = UserPrefs(extensions={PRINTER_ADDRESSES_KEY: stored})
    assert printer_address(prefs, "a") == ""


def test_a_hand_edited_address_is_checked_again_on_reading() -> None:
    prefs = UserPrefs(
        extensions={
            PRINTER_ADDRESSES_KEY: {"a": "http://192.0.2.5@evil.example/", "b": "192.0.2.9"}
        }
    )
    assert printer_address(prefs, "a") == ""
    assert printer_address(prefs, "b") == "http://192.0.2.9/"


def test_broken_entries_are_dropped_when_one_is_set() -> None:
    prefs = UserPrefs(extensions={PRINTER_ADDRESSES_KEY: {"x": 5, "y": "192.0.2.4"}})
    out = with_printer_address(prefs, "a", "192.0.2.1")
    assert set(_table(out)) == {"y", "a"}


def test_never_more_than_max_printers() -> None:
    prefs = UserPrefs()
    for i in range(MAX_PRINTERS + 25):
        prefs = with_printer_address(prefs, f"printer-{i}", "192.0.2.1")
    stored = _table(prefs)
    assert len(stored) == MAX_PRINTERS
    assert f"printer-{MAX_PRINTERS + 24}" in stored  # the newest is kept
    assert "printer-0" not in stored
    assert printer_address(prefs, f"printer-{MAX_PRINTERS + 24}") == "http://192.0.2.1/"


def test_a_file_with_too_many_entries_is_cut_down_on_the_next_set() -> None:
    many = {f"p{i}": "http://192.0.2.1/" for i in range(MAX_PRINTERS * 3)}
    out = with_printer_address(
        UserPrefs(extensions={PRINTER_ADDRESSES_KEY: many}), "new", "10.0.0.2"
    )
    assert len(_table(out)) == MAX_PRINTERS
    assert "new" in _table(out)


def test_addresses_survive_a_save_and_load(tmp_path: Path) -> None:
    prefs = with_printer_address(UserPrefs(), "qidi_plus4", "http://192.0.2.5:7125/#/x")
    save_prefs(prefs, tmp_path)
    loaded, warnings = load_prefs(tmp_path)
    assert warnings == ()
    assert printer_address(loaded, "qidi_plus4") == "http://192.0.2.5:7125/"
    assert loaded.extensions == prefs.extensions


@pytest.mark.parametrize(
    "text",
    [
        "127.1",
        "0x7f.0.0.1",
        "2130706433",
        "1.1.1",
        "010.0.0.1",
        "printer.12",
        "printer.0x1",
        "192.0.2.5.",
        "-printer.local",
        "printer-.local",
        "[fe80::1%eth0]",
        "printer%2elocal",
    ],
)
def test_names_a_browser_would_read_differently_are_refused(text: str) -> None:
    with pytest.raises(PrinterAddressError):
        printer_url(text)


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example\\@192.0.2.5/",
        "http://evil.example%5C@192.0.2.5/",
        "http://user@192.0.2.5/",
        "http://192.0.2.5\\.evil.example/",
        "http://192.0.2.5/a\\b",
    ],
)
def test_an_address_that_programs_read_differently_belongs_to_nobody(url: str) -> None:
    assert origin(url) is None
