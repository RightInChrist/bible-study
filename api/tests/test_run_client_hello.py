"""Reading the server name out of a TLS ClientHello."""
from __future__ import annotations

import pytest

from api.tests.run_support import client_hello
from bible_readings.run.client_hello import (
    MAX_HELLO_BYTES,
    HelloError,
    is_hello_for,
)

HOST = "model.test"


def vector(data: bytes, width: int = 2) -> bytes:
    return len(data).to_bytes(width, "big") + data


def names(*hosts: bytes, kind: bytes = b"\0") -> bytes:
    return vector(b"".join(kind + vector(host) for host in hosts))


def records(message: bytes, size: int = 2**14) -> bytes:
    return b"".join(
        b"\x16\x03\x01" + vector(message[at:at + size])
        for at in range(0, len(message), size)
    )


def message(*extensions: tuple[int, bytes], after: bytes = b"") -> bytes:
    body = (
        b"\x03\x03" + b"r" * 32 + vector(b"", 1) + vector(b"\x13\x01")
        + vector(b"\0", 1)
        + vector(b"".join(
            kind.to_bytes(2, "big") + vector(data) for kind, data in extensions
        ))
        + after
    )
    return b"\x01" + vector(body, 3)


def handmade(*extensions: tuple[int, bytes]) -> bytes:
    return records(message(*extensions))


def refusal(received: bytes) -> str:
    with pytest.raises(HelloError) as caught:
        is_hello_for(HOST, received)
    return str(caught.value)


def test_a_real_hello_for_the_host_is_accepted() -> None:
    assert is_hello_for(HOST, client_hello(HOST))
    assert is_hello_for(HOST, handmade((0, names(b"model.test"))))


@pytest.mark.parametrize("name", [
    "evil.test", "model.test.evil.test", "evil-model.test", "model.tes",
])
def test_a_real_hello_for_another_host_is_refused(name: str) -> None:
    assert refusal(client_hello(name)) == f"TLS server name {name}"


def test_only_the_exact_name_counts() -> None:
    for name in (b"MODEL.test", b"model.test.", b"model.test\0", b""):
        assert refusal(handmade((0, names(name)))).startswith("TLS server name")


def test_a_real_hello_with_no_name_is_refused() -> None:
    assert refusal(client_hello(None)) == "TLS with no server name"


def test_more_than_one_name_is_refused() -> None:
    good = names(b"model.test")
    for hello in (
        handmade((0, names(b"model.test", b"evil.test"))),
        handmade((0, names(b"model.test", b"model.test"))),
        handmade((0, good), (0, names(b"evil.test"))),
        handmade((0, good), (0, good)),
    ):
        assert refusal(hello) == "TLS with more than one server name"
    assert refusal(handmade((0, names(b"model.test", kind=b"\1")))) == (
        "malformed TLS ClientHello"
    )


def test_encrypted_client_hello_is_refused_even_under_the_right_name() -> None:
    """The plain name is only a cover: the edge would follow the hidden one."""
    hello = handmade((0, names(b"model.test")), (0xFE0D, b"\0" + b"x" * 60))
    assert refusal(hello) == "TLS with an encrypted ClientHello"


def test_every_split_of_a_hello_waits_for_the_rest() -> None:
    hello = client_hello(HOST)
    for size in range(len(hello)):
        assert not is_hello_for(HOST, hello[:size]), size


def test_a_hello_split_across_records_is_put_together() -> None:
    split = records(message((0, names(b"model.test"))), size=7)
    assert is_hello_for(HOST, split)
    assert not is_hello_for(HOST, split[:-1])
    other = records(message((0, names(b"evil.test"))), size=7)
    assert refusal(other) == "TLS server name evil.test"


def test_bytes_after_the_hellos_record_are_left_alone() -> None:
    assert is_hello_for(HOST, client_hello(HOST) + b"\x17\x03\x03 early data")


@pytest.mark.parametrize("received", [
    b"GET / HTTP/1.1\r\n\r\n", b"\0", b"SSH-2.0-x\r\n", b"\x80\x2e\x01\x03\x01",
    b"\x15\x03\x01\x00\x02\x02\x28", b"\x16\x02", b"\xff" * 600,
])
def test_anything_but_tls_is_refused(received: bytes) -> None:
    assert refusal(received) == "not TLS"


def test_damaged_hellos_are_refused() -> None:
    good = message((0, names(b"model.test")))
    for damaged in (
        records(b"\x02" + good[1:]),  # A ServerHello.
        records(good + good),  # A second message in the same record.
        b"\x16\x03\x01\x00\x00",  # An empty record.
        b"\x16\x03\x01\xff\xff",  # A record over TLS's limit.
        records(message((0, names(b"model.test")), after=b"x")),
        records(b"\x01" + vector(b"\x03\x03short", 3)),
        handmade((0, names(b"model.test") + b"x")),
        handmade((0, b"")),
        # Its extensions say they are longer than they are.
        records(good.replace(b"\0\0\0\x0f", b"\0\0\0\x1f")),
    ):
        assert refusal(damaged) == "malformed TLS ClientHello"


def test_random_damage_never_raises_anything_else() -> None:
    hello = client_hello(HOST)
    for at in range(len(hello)):
        for value in (0, 1, 0x7F, 0xFF):
            damaged = hello[:at] + bytes([value]) + hello[at + 1:]
            try:
                is_hello_for(HOST, damaged)
            except HelloError:
                pass


def test_an_oversized_hello_is_refused_before_it_is_all_here() -> None:
    big = message((0, names(b"model.test")), (21, b"\0" * MAX_HELLO_BYTES))
    assert refusal(records(big)[:100]) == "oversized TLS ClientHello"
    # Many tiny records cost more than the message they carry.
    tiny = records(message((0, names(b"model.test")), (21, b"\0" * 8000)), size=1)
    assert refusal(tiny[:MAX_HELLO_BYTES]) == "oversized TLS ClientHello"
