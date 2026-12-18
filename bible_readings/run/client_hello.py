"""Which site a TLS client asks for, read from its first message.

A ClientHello is the one part of a TLS connection sent in the clear. The
bytes are hostile: anything unexpected is a refusal, never a guess.
"""
from __future__ import annotations

MAX_HELLO_BYTES = 16 * 1024
_MAX_RECORD_BYTES = 2**14
_HANDSHAKE_RECORD = b"\x16"
_TLS_MAJOR = b"\x03"
_CLIENT_HELLO = 0x01
_SERVER_NAME = 0
_ENCRYPTED_CLIENT_HELLO = 0xFE0D


class HelloError(Exception):
    """The connection must be refused. The text goes in the run's report."""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._at = 0

    @property
    def done(self) -> bool:
        return self._at == len(self._data)

    def take(self, size: int) -> bytes:
        taken = self._data[self._at:self._at + size]
        if len(taken) != size:
            raise HelloError("malformed TLS ClientHello")
        self._at += size
        return taken

    def number(self, width: int) -> int:
        return int.from_bytes(self.take(width), "big")

    def vector(self, width: int) -> bytes:
        """Bytes that follow their own length, which is ``width`` bytes long."""
        return self.take(self.number(width))

    def finish(self) -> None:
        if not self.done:
            raise HelloError("malformed TLS ClientHello")


def _body(received: bytes) -> bytes | None:
    """The ClientHello's body, joined across records; None until all is here."""
    message = b""
    at = 0
    while True:
        header = received[at:at + 5]
        if (
            header[:1] not in (b"", _HANDSHAKE_RECORD)
            or header[1:2] not in (b"", _TLS_MAJOR)
        ):
            raise HelloError("not TLS")
        if len(header) < 5:
            return None
        length = int.from_bytes(header[3:], "big")
        if not 0 < length <= _MAX_RECORD_BYTES:
            raise HelloError("malformed TLS ClientHello")
        fragment = received[at + 5:at + 5 + length]
        message += fragment
        at += 5 + length
        if message and message[0] != _CLIENT_HELLO:
            raise HelloError("malformed TLS ClientHello")
        if len(message) >= 4:
            size = 4 + int.from_bytes(message[1:4], "big")
            if size > MAX_HELLO_BYTES:
                raise HelloError("oversized TLS ClientHello")
            if len(message) > size:
                raise HelloError("malformed TLS ClientHello")
            if len(message) == size and len(fragment) == length:
                return message[4:]
        if len(fragment) < length:
            return None


def _extensions(body: bytes) -> list[tuple[int, bytes]]:
    hello = _Reader(body)
    hello.take(2 + 32)  # Version and random.
    hello.vector(1)  # Session id.
    hello.vector(2)  # Cipher suites.
    hello.vector(1)  # Compression methods.
    if hello.done:
        return []
    block = _Reader(hello.vector(2))
    hello.finish()
    found: list[tuple[int, bytes]] = []
    while not block.done:
        found.append((block.number(2), block.vector(2)))
    return found


def _names(extension: bytes) -> list[bytes]:
    outer = _Reader(extension)
    entries = _Reader(outer.vector(2))
    outer.finish()
    names: list[bytes] = []
    while not entries.done:
        if entries.number(1) != 0:  # The only kind there is: a host name.
            raise HelloError("malformed TLS ClientHello")
        names.append(entries.vector(2))
    return names


def is_hello_for(host: str, received: bytes) -> bool:
    """True for a ClientHello that names ``host`` and nothing else.

    False means it is fine so far and more bytes are needed. Anything else is
    a HelloError. Bytes after the ClientHello's last record are not looked at.
    """
    body = _body(received)
    if body is None:
        if len(received) >= MAX_HELLO_BYTES:
            raise HelloError("oversized TLS ClientHello")
        return False
    extensions = _extensions(body)
    if any(kind == _ENCRYPTED_CLIENT_HELLO for kind, _ in extensions):
        # It hides a second name, which the server follows instead.
        raise HelloError("TLS with an encrypted ClientHello")
    names = [
        name for kind, data in extensions if kind == _SERVER_NAME
        for name in _names(data)
    ]
    if not names:
        raise HelloError("TLS with no server name")
    if len(names) > 1:
        raise HelloError("TLS with more than one server name")
    if names[0] != host.encode("ascii"):
        raise HelloError(f"TLS server name {names[0].decode('latin-1')}")
    return True
