"""Shared helpers for the readings runner's tests."""
from __future__ import annotations

import functools
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Iterator

import pytest

SENTINEL = "sk-SENTINEL-not-a-real-key-0123456789"


@functools.lru_cache(maxsize=1)
def _host_problem() -> str | None:
    """Ask the host's own tools, not our sandbox: a bug in ours must fail."""
    command = [
        "systemd-run", "--user", "--scope", "--quiet", "--",
        "bwrap", "--unshare-all", "--ro-bind", "/", "/", "/bin/true",
    ]
    env = {**os.environ, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    try:
        result = subprocess.run(
            command, env=env, capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return None if result.returncode == 0 else result.stderr.strip()


def require_sandbox() -> None:
    problem = _host_problem()
    if problem is not None:
        pytest.skip(
            f"bwrap, user namespaces or the systemd user manager: {problem}"
        )


def short_tmp_dir() -> Iterator[Path]:
    """A private directory with a path short enough for a unix socket."""
    path = Path(tempfile.mkdtemp(prefix="rr-", dir="/tmp"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def client_hello(server_name: str | None) -> bytes:
    """The first bytes a real TLS client sends, made by OpenSSL."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    sent = ssl.MemoryBIO()
    client = context.wrap_bio(ssl.MemoryBIO(), sent, server_hostname=server_name)
    with pytest.raises(ssl.SSLWantReadError):
        client.do_handshake()
    return sent.read()


class EchoServer:
    """A loopback TCP server that answers every message with its own name."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.accepted = 0
        self.received: list[bytes] = []
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._listener.accept()
            except OSError:
                return
            self.accepted += 1
            with conn:
                if message := conn.recv(4096):
                    self.received.append(message)
                    conn.sendall(f"{self.name} answered".encode())

    def dial(self) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), timeout=5)

    def close(self) -> None:
        # shutdown wakes the accept() in the serving thread.
        try:
            self._listener.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._listener.close()
