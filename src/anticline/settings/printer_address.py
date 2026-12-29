"""The address of a printer's own web page (Fluidd or Mainsail), typed by the user.

Context:
    ADR-0029: the Printers tab shows the page the printer itself serves. The address says
    where a machine that can move and heat is found on the user's network, so it stays in
    the user's preferences, by printer. It is never written to a project or a preset, which
    people share, nor to the log or a bug report.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Final
from urllib.parse import urlsplit

import msgspec

from anticline.settings.prefs import UserPrefs

PRINTER_ADDRESSES_KEY: Final = "printer_addresses"
"""``UserPrefs.extensions`` key: address by machine config id."""
MAX_ADDRESS_CHARS: Final = 200
MAX_PRINTERS: Final = 200
"""Most addresses kept; a file with more is not ours."""

_NAME: Final = re.compile(
    r"(?=.{1,253}\Z)(?:[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?(?:\.(?=.)|\.?\Z))+\Z"
)
_NUMBER: Final = re.compile(r"(?:\d+|0[xX][0-9A-Fa-f]*)\Z")
"""A last part like this makes browsers read the whole name as an IPv4 address."""
_PATH: Final = re.compile(r"[A-Za-z0-9/._~-]*\Z")


class PrinterAddressError(ValueError):
    """What the user typed is not an address a printer's page can have; the text says why."""


def printer_url(text: str) -> str:
    """The web address for what the user typed.

    Args:
        text: An IP address or name, with or without a port, or an address copied from
            the browser: "192.168.1.50", "qidi.local:7125", "http://192.168.1.50/#/".

    Returns:
        ``http://`` or ``https://``, host, port if given, and path. Anything after "?" or
        "#" is dropped: it is the page's own state, not where it is.

    Raises:
        PrinterAddressError: Empty, too long, another scheme, a user name or password in
            it, or not a valid host, port or path.
    """
    text = text.strip()
    if not text:
        raise PrinterAddressError("Enter the printer's IP address, for example 192.168.1.50.")
    if len(text) > MAX_ADDRESS_CHARS:
        raise PrinterAddressError("That is too long for an address.")
    if not text.isascii() or not text.isprintable() or " " in text or "\\" in text:
        raise PrinterAddressError("An address has no spaces or special characters.")
    try:
        parts = urlsplit(text if "://" in text else f"http://{text}")
        host, port = parts.hostname or "", parts.port
    except ValueError:
        raise PrinterAddressError("That is not a valid address.") from None
    if parts.scheme not in ("http", "https"):
        raise PrinterAddressError("Only http and https addresses can be shown.")
    if "@" in parts.netloc or "%" in parts.netloc:
        raise PrinterAddressError("Leave out the user name, the password and any % sign.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # Not "127.1" or "010.0.0.1" either: a browser turns those into other addresses.
        if not _NAME.match(host) or _NUMBER.match(host.rstrip(".").rpartition(".")[2]):
            raise PrinterAddressError("That is not a valid IP address or name.") from None
    else:
        if isinstance(address, ipaddress.IPv6Address):
            host = f"[{address.compressed}]"
    if port == 0 or parts.netloc.endswith(":"):
        raise PrinterAddressError("The port after the colon is missing or not valid.")
    if not _PATH.match(parts.path) or ".." in parts.path:
        raise PrinterAddressError("That is not a valid address.")
    where = host if port is None else f"{host}:{port}"
    return f"{parts.scheme}://{where}{parts.path or '/'}"


def origin(url: str) -> tuple[str, str, int] | None:
    """Scheme, host and port of a web address; None for anything else.

    Two addresses belong to the same printer page only if these are equal. An address
    with a user name or a backslash has none: Python, Qt and browsers disagree on which
    part of it is the host.
    """
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    default = {"http": 80, "https": 443}.get(parts.scheme)
    if default is None or not host or "@" in parts.netloc or "\\" in url:
        return None
    return parts.scheme, host.rstrip("."), port if port is not None else default


def printer_address(prefs: UserPrefs, machine_id: str) -> str:
    """The stored address of a printer, or "" if there is none that can be used.

    The file can be edited by hand, so the address is checked again.
    """
    stored = prefs.extensions.get(PRINTER_ADDRESSES_KEY)
    text = stored.get(machine_id) if isinstance(stored, dict) else None
    if not isinstance(text, str):
        return ""
    try:
        return printer_url(text)
    except PrinterAddressError:
        return ""


def with_printer_address(prefs: UserPrefs, machine_id: str, url: str) -> UserPrefs:
    """Return ``prefs`` with a printer's address set, or taken out if ``url`` is "".

    Args:
        prefs: The preferences; every other entry is kept.
        machine_id: The machine config's id.
        url: From ``printer_url``, or "".

    Raises:
        PrinterAddressError: If ``url`` isn't valid.
    """
    stored = prefs.extensions.get(PRINTER_ADDRESSES_KEY)
    kept = {
        key: value
        for key, value in (stored.items() if isinstance(stored, dict) else ())
        if isinstance(value, str) and key != machine_id
    }
    if url:
        kept = dict(list(kept.items())[-(MAX_PRINTERS - 1) :])
        kept[machine_id] = printer_url(url)
    extensions = {**prefs.extensions, PRINTER_ADDRESSES_KEY: kept}
    return msgspec.structs.replace(prefs, extensions=extensions)
