"""Spike: talk to a Klipper/Moonraker printer with the API key from Windows Credential Manager.

Context:
    Printer-control groundwork (2026-12-11): a proof of concept that homes a
    Qidi Plus 4 over Moonraker (docs/research/qidi-plus4.md). Moonraker should
    require its API key. The key lives only in Windows Credential Manager
    (CLAUDE.md: printer credentials go in the OS credential store), under the
    generic target ``anticline/qidi-plus4/moonraker``. This script reads it with
    the Win32 ``CredReadW`` call and sends it as ``X-Api-Key``. The key is never
    printed, logged or put on a command line.

    Throwaway: the real client will be a headless ``anticline`` module with tests,
    a security review and a confirm-before-motion step.

Usage:
    uv run python spikes/qidi_control/moonraker.py HOST GET /printer/info
    uv run python spikes/qidi_control/moonraker.py HOST POST "/printer/gcode/script?script=G28"
    uv run python spikes/qidi_control/moonraker.py HOST SNAPSHOT out/qidi/snapshot.jpg
    uv run python spikes/qidi_control/moonraker.py HOST UPLOAD local.gcode remote_name.gcode

    HOST is the printer's base URL, for example ``http://<printer address>``. It is
    passed in rather than stored here, so the address stays out of the repository.
"""

from __future__ import annotations

import ctypes
import json
import sys
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

TARGET = "anticline/qidi-plus4/moonraker"
"""Credential Manager target name of the Moonraker API key."""
CRED_TYPE_GENERIC = 1
TIMEOUT_S = 180.0
"""Long enough for blocking G-code such as G28 (41 s on the Qidi Plus 4)."""


class _Credential(ctypes.Structure):
    _fields_ = [  # noqa: RUF012 (ctypes layout, Win32 CREDENTIALW)
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def api_key(target: str = TARGET) -> str:
    """Read the API key from Windows Credential Manager (never printed).

    ``cmdkey`` stores the password as UTF-16LE, so the blob is decoded that way.

    Raises:
        RuntimeError: If the credential doesn't exist or this isn't Windows.
    """
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.POINTER(_Credential)()
    if not advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
        raise RuntimeError(f"no credential {target!r} in Credential Manager")
    try:
        cred = pointer.contents
        blob = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
        return blob.decode("utf-16-le")
    finally:
        advapi32.CredFree(pointer)


def request(host: str, method: str, path: str) -> bytes:
    """One authenticated request; returns the response body."""
    req = urllib.request.Request(  # noqa: S310 (the owner's own printer, http on a direct link)
        host.rstrip("/") + path, method=method, headers={"X-Api-Key": api_key()}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as response:  # noqa: S310
        return bytes(response.read())


def upload(host: str, local: Path, remote_name: str) -> bytes:
    """Upload a G-code file to the printer's ``gcodes`` folder (multipart form)."""
    boundary = "----anticline" + "0123456789abcdef"
    data = local.read_bytes()
    body = b"".join(
        [
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"root\"\r\n\r\ngcodes\r\n".encode(),
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                f"filename=\"{remote_name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
            ).encode(),
            data,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    req = urllib.request.Request(  # noqa: S310 (the owner's own printer)
        host.rstrip("/") + "/server/files/upload",
        data=body,
        method="POST",
        headers={"X-Api-Key": api_key(), "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as response:  # noqa: S310
        return bytes(response.read())


def main(argv: list[str]) -> int:
    """Run one command; see the module docstring."""
    if len(argv) == 4 and argv[1].upper() == "UPLOAD":
        print(upload(argv[0], Path(argv[2]), argv[3]).decode("utf-8", "replace")[:500])
        return 0
    if len(argv) != 3 or argv[1].upper() not in {"GET", "POST", "SNAPSHOT"}:
        print(__doc__)
        return 2
    host, method, arg = argv[0], argv[1].upper(), argv[2]
    try:
        if method == "SNAPSHOT":
            data = request(host, "GET", "/webcam/?action=snapshot")
            Path(arg).parent.mkdir(parents=True, exist_ok=True)
            Path(arg).write_bytes(data)
            print(f"saved {len(data)} bytes to {arg}")
            return 0
        body = request(host, method, arg)
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.reason}")
        return 1
    try:
        print(json.dumps(json.loads(body), indent=1)[:4000])
    except ValueError:
        print(body[:2000].decode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
