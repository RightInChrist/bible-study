"""A seccomp filter that stops the sandbox opening an AF_VSOCK socket.

AF_VSOCK reaches the machine's own host (Windows, under WSL2) without any
network interface, so the private network namespace doesn't cover it. The
filter also closes the two ways round itself: io_uring, which can open a
socket without calling socket(), and the 32-bit and x32 system call tables,
where socket() has another number.
"""
from __future__ import annotations

import os
import platform
import struct
from collections.abc import Iterator
from contextlib import contextmanager

# linux/audit.h, asm/unistd_64.h and linux/socket.h.
_AUDIT_ARCH_X86_64 = 0xC000003E
_X32_BIT = 0x40000000
_SYS_SOCKET = 41
_SYS_IO_URING_SETUP = 425
_AF_VSOCK = 40

# linux/bpf_common.h and linux/seccomp.h.
_LOAD, _IF_EQUAL, _IF_AT_LEAST, _RETURN = 0x20, 0x15, 0x35, 0x06
_ALLOW, _KILL, _REFUSE = 0x7FFF0000, 0x80000000, 0x00050001  # errno EPERM.
# Offsets in struct seccomp_data. The kernel reads socket()'s first argument
# as 32 bits, so only its low half is compared.
_NUMBER, _ARCH, _FIRST_ARGUMENT = 0, 4, 16


def _program() -> bytes:
    # Operation, instructions to skip if true, if false, operand.
    return b"".join(struct.pack("<HBBI", *line) for line in (
        (_LOAD, 0, 0, _ARCH),
        (_IF_EQUAL, 1, 0, _AUDIT_ARCH_X86_64),
        (_RETURN, 0, 0, _KILL),
        (_LOAD, 0, 0, _NUMBER),
        (_IF_AT_LEAST, 5, 0, _X32_BIT),
        (_IF_EQUAL, 4, 0, _SYS_IO_URING_SETUP),
        (_IF_EQUAL, 0, 2, _SYS_SOCKET),
        (_LOAD, 0, 0, _FIRST_ARGUMENT),
        (_IF_EQUAL, 1, 0, _AF_VSOCK),
        (_RETURN, 0, 0, _ALLOW),
        (_RETURN, 0, 0, _REFUSE),
    ))


@contextmanager
def socket_filter() -> Iterator[int]:
    """A file descriptor for ``bwrap --seccomp``. The child must inherit it."""
    if platform.machine() != "x86_64":
        raise OSError(f"no socket filter for {platform.machine()}")
    reader, writer = os.pipe()
    try:
        # Far smaller than a pipe's buffer, so this can't block.
        with os.fdopen(writer, "wb") as stream:
            stream.write(_program())
        yield reader
    finally:
        os.close(reader)
