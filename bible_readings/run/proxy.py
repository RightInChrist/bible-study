"""The sandbox's only network route: TLS to exactly one named host, port 443.

Ported from the mini factory's ``src/proxy.mjs`` (minifac-benchmarks). It
listens on a unix socket that is mounted into the sandbox. Everything but a
CONNECT to the one allowed host and port gets a 403 and is recorded.

Many sites can share the allowed host's address, so the CONNECT name alone
doesn't say who is reached. Inside the tunnel nothing is passed on until the
client has sent a TLS ClientHello whose only server name is the allowed host;
anything else closes the tunnel and is recorded. So two things are
guaranteed: the TCP destination, and the server name TLS starts with. An
encrypted ClientHello is refused whatever its plain name says, because the
server would follow the hidden one.

Everything after that is encrypted. The proxy can't see a request whose inner
Host header names another site, or a later ClientHello on the same
connection; what happens to those is up to the provider's edge.
"""
from __future__ import annotations

import re
import socket
import threading
import time
from pathlib import Path
from types import TracebackType
from typing import Callable

from bible_readings.run.client_hello import HelloError, is_hello_for

_MAX_HEADER_BYTES = 8 * 1024
_MAX_REFUSED = 50
_MAX_CONNECTIONS = 64
_HEADER_TIMEOUT_SECONDS = 30.0
_DIAL_TIMEOUT_SECONDS = 30.0
_REQUEST_LINE_RE = re.compile(r"([A-Z]{1,16}) (\S+) HTTP/1\.[01]")
_FORBIDDEN = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"
_BAD_GATEWAY = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n"
_ESTABLISHED = b"HTTP/1.1 200 Connection established\r\n\r\n"


def _close(sock: socket.socket) -> None:
    # shutdown first: it wakes any thread blocked in accept() or recv().
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()


def _pump(source: socket.socket, sink: socket.socket) -> None:
    try:
        while chunk := source.recv(65536):
            sink.sendall(chunk)
    except OSError:
        pass
    try:
        sink.shutdown(socket.SHUT_WR)
    except OSError:
        pass


class AllowlistProxy:
    """Serves one sandbox. ``dial`` is replaced only by tests."""

    def __init__(
        self,
        socket_path: Path,
        allowed_host: str,
        *,
        dial: Callable[[], socket.socket] | None = None,
    ) -> None:
        self._socket_path = socket_path
        self._allowed_host = allowed_host
        self._allowed_target = f"{allowed_host}:443"
        self._dial = dial or (
            lambda: socket.create_connection(
                (allowed_host, 443), timeout=_DIAL_TIMEOUT_SECONDS
            )
        )
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._lock = threading.Lock()
        self._open: set[socket.socket] = set()
        self._refused: list[str] = []
        self._closed = False

    @property
    def refused(self) -> tuple[str, ...]:
        """What the sandbox asked for and was refused, first 50, in ASCII."""
        with self._lock:
            return tuple(self._refused)

    def __enter__(self) -> "AllowlistProxy":
        self._listener.bind(str(self._socket_path))
        self._listener.listen(_MAX_CONNECTIONS)
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        with self._lock:
            self._closed = True
            sockets = list(self._open)
        _close(self._listener)
        for sock in sockets:
            _close(sock)

    def _track(self, sock: socket.socket) -> bool:
        with self._lock:
            if self._closed or len(self._open) >= 2 * _MAX_CONNECTIONS:
                return False
            self._open.add(sock)
            return True

    def _untrack(self, sock: socket.socket) -> None:
        with self._lock:
            self._open.discard(sock)
        _close(sock)

    def _record(self, what: str) -> None:
        with self._lock:
            if len(self._refused) < _MAX_REFUSED:
                self._refused.append(ascii(what)[1:-1][:200])

    def _refuse(self, client: socket.socket, what: str) -> None:
        self._record(what)
        client.sendall(_FORBIDDEN)

    def _allowed_hello(
        self, client: socket.socket, received: bytes
    ) -> bytes | None:
        """What the client has sent, once it is a hello for the allowed host.

        None means close the tunnel. ``received`` came with the CONNECT.
        """
        deadline = time.monotonic() + _HEADER_TIMEOUT_SECONDS
        try:
            while not is_hello_for(self._allowed_host, received):
                left = deadline - time.monotonic()
                if left <= 0:
                    raise HelloError("unfinished TLS ClientHello")
                client.settimeout(left)
                try:
                    chunk = client.recv(4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    if not received:
                        return None  # Opened and never used.
                    raise HelloError("unfinished TLS ClientHello")
                received += chunk
        except HelloError as exc:
            self._record(str(exc))
            return None
        return received

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            if not self._track(client):
                _close(client)
                continue
            threading.Thread(
                target=self._serve, args=(client,), daemon=True
            ).start()

    def _serve(self, client: socket.socket) -> None:
        try:
            self._handle(client)
        except OSError:
            pass
        finally:
            self._untrack(client)

    def _handle(self, client: socket.socket) -> None:
        client.settimeout(_HEADER_TIMEOUT_SECONDS)
        received = b""
        while b"\r\n\r\n" not in received:
            if len(received) > _MAX_HEADER_BYTES:
                self._refuse(client, "oversized request header")
                return
            chunk = client.recv(4096)
            if not chunk:
                return
            received += chunk
        header, _, early = received.partition(b"\r\n\r\n")
        line = header.split(b"\r\n", 1)[0].decode("latin-1")
        match = _REQUEST_LINE_RE.fullmatch(line)
        if match is None:
            self._refuse(client, f"malformed request: {line}")
            return
        method, target = match.groups()
        if method != "CONNECT" or target != self._allowed_target:
            self._refuse(client, f"{method} {target}")
            return
        try:
            upstream = self._dial()
        except OSError:
            client.sendall(_BAD_GATEWAY)
            return
        if not self._track(upstream):
            _close(upstream)
            return
        try:
            client.sendall(_ESTABLISHED)
            hello = self._allowed_hello(client, early)
            if hello is None:
                return
            client.settimeout(None)
            upstream.settimeout(None)
            upstream.sendall(hello)
            back = threading.Thread(
                target=_pump, args=(upstream, client), daemon=True
            )
            back.start()
            _pump(client, upstream)
            back.join()
        finally:
            self._untrack(upstream)
