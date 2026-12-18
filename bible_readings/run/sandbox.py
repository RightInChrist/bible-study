"""The bare sandbox one harness run happens in (plan §6, premise R5).

Ported from the mini factory's ``src/sandbox.mjs`` (minifac-benchmarks).
Inside there is an empty home, a private ``/tmp``, the system's read-only
programs, whatever the caller mounts read-only, and one writable host
directory at ``/out``. The network is a private namespace whose only way out
is the unix socket of an :class:`~bible_readings.run.proxy.AllowlistProxy`.
A seccomp filter blocks AF_VSOCK, which no network namespace covers.

The environment is built here from nothing and reaches the harness as an
environment, never as arguments: ``systemd-run`` records command lines.
"""
from __future__ import annotations

import math
import os
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Mapping

from bible_readings.run.socket_filter import socket_filter

HOME = "/home/agent"
OUT = "/out"
PROXY_PORT = 3128
PROXY_URL = f"http://127.0.0.1:{PROXY_PORT}"

_HERE = Path(__file__).resolve().parent
_INPUT = "/run/readings/input.md"
_PROXY_SOCKET = "/run/readings/proxy.sock"
_INSIDE = "/opt/readings/inside.py"
_SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib64")
_ETC = ("/etc/ssl/certs", "/etc/alternatives", "/etc/ld.so.cache")
_OWN_ETC = ("passwd", "group", "hosts")
_POLL_SECONDS = 0.2


class SandboxError(Exception):
    """The sandbox can't be used on this machine."""


@dataclass(frozen=True)
class SandboxLimits:
    timeout_seconds: float = 600.0
    memory_bytes: int = 4 * 1024**3
    max_tasks: int = 1000
    max_file_bytes: int = 256 * 1024**2
    max_output_bytes: int = 32 * 1024**2

    def __post_init__(self) -> None:
        # Time never passes a limit of nan or infinity.
        for name, value in vars(self).items():
            if not (math.isfinite(value) and value > 0):
                raise ValueError(f"{name} must be finite and more than 0")


@dataclass(frozen=True)
class SandboxSpec:
    command: tuple[str, ...]
    out_dir: Path
    input_file: Path | None = None
    read_only: tuple[tuple[Path, str], ...] = ()
    # May hold the provider key, so it stays out of repr() and tracebacks.
    env: Mapping[str, str] = field(default_factory=dict, repr=False)
    proxy_socket: Path | None = None


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int
    timed_out: bool
    stopped: bool
    duration_ms: int
    stdout: bytes = field(repr=False)
    stderr: bytes = field(repr=False)


def _bwrap_args(spec: SandboxSpec, filter_fd: int) -> list[str]:
    args = [
        "/usr/bin/bwrap", "--unsetenv", "XDG_RUNTIME_DIR",
        "--unsetenv", "INVOCATION_ID", "--unshare-all", "--die-with-parent",
        "--new-session", "--hostname", "sandbox", "--uid", "1000",
        "--gid", "1000", "--cap-drop", "ALL", "--seccomp", str(filter_fd),
    ]
    for path in (*_SYSTEM, *_ETC):
        if os.path.exists(path):
            args += ["--ro-bind", path, path]
    for name in _OWN_ETC:
        args += ["--ro-bind", str(_HERE / "etc" / name), f"/etc/{name}"]
    args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
             "--dir", HOME, "--dir", "/run/readings",
             "--ro-bind", str(_HERE / "inside.py"), _INSIDE,
             "--bind", str(spec.out_dir.resolve()), OUT]
    for source, target in spec.read_only:
        args += ["--ro-bind", str(source.resolve()), target]
    input_arg = proxy_arg = "-"
    if spec.input_file is not None:
        args += ["--ro-bind", str(spec.input_file.resolve()), _INPUT]
        input_arg = _INPUT
    if spec.proxy_socket is not None:
        args += ["--bind", str(spec.proxy_socket.resolve()), _PROXY_SOCKET]
        proxy_arg = _PROXY_SOCKET
    args += ["--chdir", OUT, "/usr/bin/python3", "-I", _INSIDE,
             str(PROXY_PORT), proxy_arg, input_arg, *spec.command]
    return args


def _limit_args(limits: SandboxLimits) -> list[str]:
    # A cgroup of its own, so a run that grows dies alone. A core limit of
    # 1 byte is the kernel's sign to write no crash dump at all.
    return [
        "/usr/bin/systemd-run", "--user", "--scope", "--quiet",
        "-p", f"MemoryMax={limits.memory_bytes}", "-p", "MemorySwapMax=0",
        "-p", f"TasksMax={limits.max_tasks}", "--",
        "/usr/bin/prlimit", "--core=1:1",
        f"--fsize={limits.max_file_bytes}:{limits.max_file_bytes}",
    ]


def _environment(extra: Mapping[str, str]) -> dict[str, str]:
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": HOME,
        "TMPDIR": "/tmp",
        "LANG": "C.UTF-8",
        "TERM": "dumb",
        "CI": "1",
        **extra,
        # For systemd-run only; bwrap removes it again.
        "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
    }


def _drain(stream: IO[bytes], kept: bytearray, limit: int) -> None:
    # Output stays in memory, so a key a harness prints never lands on disk.
    with stream:
        while chunk := stream.read1(65536):  # type: ignore[attr-defined]
            kept += chunk[: max(0, limit - len(kept))]


def _kill(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run_sandboxed(
    spec: SandboxSpec,
    limits: SandboxLimits = SandboxLimits(),
    *,
    stop: threading.Event | None = None,
) -> SandboxResult:
    """Run one command to its end, its timeout, or ``stop``."""
    started = time.monotonic()
    try:
        with socket_filter() as filter_fd:
            process = subprocess.Popen(
                [*_limit_args(limits), *_bwrap_args(spec, filter_fd)],
                env=_environment(spec.env),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                pass_fds=(filter_fd,),
            )
    except OSError as exc:
        raise SandboxError(f"cannot start the sandbox: {exc}") from None
    assert process.stdout is not None and process.stderr is not None
    out, err = bytearray(), bytearray()
    readers = [
        threading.Thread(
            target=_drain, args=(stream, kept, limits.max_output_bytes),
            daemon=True,
        )
        for stream, kept in ((process.stdout, out), (process.stderr, err))
    ]
    for reader in readers:
        reader.start()
    timed_out = stopped = False
    try:
        while True:
            try:
                process.wait(timeout=_POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                stopped = stop is not None and stop.is_set()
                timed_out = (
                    time.monotonic() - started >= limits.timeout_seconds
                )
                if stopped or timed_out:
                    break
    finally:
        _kill(process)
        exit_code = process.wait()
        for reader in readers:
            reader.join(timeout=10)
    return SandboxResult(
        exit_code=exit_code,
        timed_out=timed_out and not stopped,
        stopped=stopped,
        duration_ms=int((time.monotonic() - started) * 1000),
        stdout=bytes(out),
        stderr=bytes(err),
    )


def sandbox_problem() -> str | None:
    """Why a sandbox can't start here, or None when one just did."""
    with tempfile.TemporaryDirectory(prefix="readings-") as name:
        try:
            result = run_sandboxed(
                SandboxSpec(command=("/bin/true",), out_dir=Path(name)),
                SandboxLimits(timeout_seconds=30),
            )
        except SandboxError as exc:
            return str(exc)
    if result.exit_code == 0 and not result.timed_out:
        return None
    detail = ascii(result.stderr.decode("utf-8", "replace").strip())[1:-1]
    return f"exit code {result.exit_code}: {detail[:300]}"
