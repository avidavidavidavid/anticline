"""The guard in ``tests/conftest.py`` that keeps the tests off the network (ADR-0028)."""

from __future__ import annotations

import http.client
import re
import socket
from collections.abc import Iterator

import pytest


@pytest.fixture
def listener() -> Iterator[socket.socket]:
    sock = socket.create_server(("127.0.0.1", 0))
    yield sock
    sock.close()


@pytest.mark.parametrize("host", ["example.com", "api.github.com", "203.0.113.7", "127.0.0.2"])
def test_a_connection_to_another_host_fails_the_test(host: str) -> None:
    for make in (http.client.HTTPConnection, http.client.HTTPSConnection):
        connection = make(host, timeout=0.2)
        with pytest.raises(pytest.fail.Exception, match=re.escape(host)):
            connection.connect()
        connection.close()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_this_pc_is_fine(listener: socket.socket, host: str) -> None:
    connection = http.client.HTTPConnection(host, listener.getsockname()[1], timeout=2.0)
    try:
        connection.connect()
        assert connection.sock is not None
    finally:
        connection.close()


def test_the_https_connection_is_guarded_too() -> None:
    """HTTPSConnection.connect goes through HTTPConnection.connect, where the guard is."""
    connection = http.client.HTTPSConnection("api.github.com", timeout=0.2)
    with pytest.raises(pytest.fail.Exception, match=re.escape("api.github.com")):
        connection.connect()
    connection.close()
