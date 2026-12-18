"""What the proxy passes on once it has opened the one allowed tunnel."""
from __future__ import annotations

import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import pytest

from api.tests.run_support import EchoServer, client_hello, short_tmp_dir
from bible_readings.run import proxy as proxy_module
from bible_readings.run.proxy import AllowlistProxy

CONNECT = b"CONNECT model.test:443 HTTP/1.1\r\n\r\n"
ESTABLISHED = b"HTTP/1.1 200 Connection established\r\n\r\n"


@dataclass
class Tunnel:
    path: Path
    proxy: AllowlistProxy
    upstream: EchoServer

    def connect(self, first: bytes = CONNECT) -> socket.socket:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(5)
        client.connect(str(self.path))
        client.sendall(first)
        assert client.recv(4096) == ESTABLISHED
        return client


@pytest.fixture
def tunnel() -> Iterator[Tunnel]:
    upstream = EchoServer("upstream")
    for directory in short_tmp_dir():
        path = directory / "p.sock"
        with AllowlistProxy(path, "model.test", dial=upstream.dial) as proxy:
            yield Tunnel(path, proxy, upstream)
    upstream.close()


def closed(client: socket.socket) -> bool:
    try:
        return client.recv(4096) == b""
    except ConnectionError:
        return True


def test_a_hello_for_the_host_is_relayed_unchanged(tunnel: Tunnel) -> None:
    hello = client_hello("model.test")
    with tunnel.connect() as client:
        client.sendall(hello)
        assert client.recv(4096) == b"upstream answered"
    assert tunnel.upstream.received == [hello]
    assert tunnel.proxy.refused == ()


def test_a_hello_split_across_two_writes_arrives_whole(tunnel: Tunnel) -> None:
    hello = client_hello("model.test")
    with tunnel.connect() as client:
        client.sendall(hello[:40])
        time.sleep(0.1)
        assert tunnel.upstream.received == []
        client.sendall(hello[40:])
        assert client.recv(4096) == b"upstream answered"
    assert tunnel.upstream.received == [hello]


def test_bytes_sent_along_with_the_connect_are_checked_too(
    tunnel: Tunnel,
) -> None:
    hello = client_hello("model.test")
    with tunnel.connect(CONNECT + hello) as client:
        assert client.recv(4096) == b"upstream answered"
    with tunnel.connect(CONNECT + client_hello("evil.test")) as client:
        assert closed(client)
    assert tunnel.upstream.received == [hello]
    assert tunnel.proxy.refused == ("TLS server name evil.test",)


@pytest.mark.parametrize("partial", [b"\x16", b"\x16\x03\x01\x02\x00\x01\x00"])
def test_an_unfinished_hello_is_refused(tunnel: Tunnel, partial: bytes) -> None:
    with tunnel.connect() as client:
        client.sendall(partial)
        client.shutdown(socket.SHUT_WR)
        assert closed(client)
    assert tunnel.upstream.received == []
    assert tunnel.proxy.refused == ("unfinished TLS ClientHello",)


def test_a_slow_hello_is_cut_off_at_one_deadline(
    tunnel: Tunnel, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proxy_module, "_HEADER_TIMEOUT_SECONDS", 0.5)
    started = time.monotonic()
    with tunnel.connect() as client:
        # Each byte comes well inside the limit; all of them together don't.
        try:
            for byte in client_hello("model.test"):
                client.sendall(bytes([byte]))
                time.sleep(0.05)
        except ConnectionError:
            pass
    assert time.monotonic() - started < 3
    assert tunnel.upstream.received == []
    assert tunnel.proxy.refused == ("unfinished TLS ClientHello",)


def test_a_tunnel_opened_and_left_unused_is_not_a_refusal(
    tunnel: Tunnel,
) -> None:
    with tunnel.connect() as client:
        client.shutdown(socket.SHUT_WR)
        assert closed(client)
    assert tunnel.proxy.refused == ()
