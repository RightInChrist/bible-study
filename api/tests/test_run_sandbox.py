"""Probes that prove the readings sandbox, run inside real ``bwrap``."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Iterator

import pytest

from api.tests import run_probes
from api.tests.run_support import (
    SENTINEL,
    EchoServer,
    require_sandbox,
    short_tmp_dir,
)
from bible_readings.run.proxy import AllowlistProxy
from bible_readings.run.sandbox import (
    SandboxLimits,
    SandboxResult,
    SandboxSpec,
    run_sandboxed,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def box() -> Iterator[Path]:
    require_sandbox()
    for path in short_tmp_dir():
        (path / "out").mkdir()
        yield path


def probe(
    box: Path,
    script: str,
    *args: str,
    env: dict[str, str] | None = None,
    proxy_socket: Path | None = None,
    limits: SandboxLimits = SandboxLimits(timeout_seconds=30),
    stop: threading.Event | None = None,
) -> SandboxResult:
    script_file = box / "probe.py"
    script_file.write_text(script, encoding="utf-8")
    input_file = box / "input.md"
    input_file.write_text("the input", encoding="utf-8")
    return run_sandboxed(
        SandboxSpec(
            command=("/usr/bin/python3", "/opt/harness/probe.py", *args),
            out_dir=box / "out",
            input_file=input_file,
            read_only=((script_file, "/opt/harness/probe.py"),),
            env=env or {},
            proxy_socket=proxy_socket,
        ),
        limits,
        stop=stop,
    )


def test_sees_no_host_home_repo_or_host_environment(
    box: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOME_HOST_TOKEN", SENTINEL)
    host_home = Path.home()
    bashrc = host_home / ".bashrc"
    paths = [str(host_home), str(bashrc), str(REPO), str(REPO / "CLAUDE.md"),
             str(host_home / ".claude"), str(box), "/run/user", "/sys", "/etc/shadow"]
    result = probe(box, run_probes.LOOK_AROUND, *paths)
    assert result.exit_code == 0, result.stderr
    seen = json.loads(result.stdout)

    assert seen["home"] == "/home/agent"
    assert seen["home_listing"] == []
    assert seen["homes"] == ["agent"]
    assert (REPO / "CLAUDE.md").is_file()
    assert not any(seen["readable"].values()), seen["readable"]
    assert all(
        value == "error: FileNotFoundError" or value == "error: NotADirectoryError"
        for value in seen["listed"].values()
    ), seen["listed"]
    assert seen["stdin"] == "the input"
    assert set(seen["env"]) <= {
        "PATH", "HOME", "TMPDIR", "LANG", "LC_CTYPE", "TERM", "CI", "PWD",
    }
    assert SENTINEL not in result.stdout.decode()


def test_a_key_passed_in_the_environment_is_never_on_a_command_line(
    box: Path,
) -> None:
    result = probe(
        box, run_probes.LOOK_AROUND, env={"HARNESS_KEY": SENTINEL}
    )
    seen = json.loads(result.stdout)
    assert seen["env"]["HARNESS_KEY"] == SENTINEL
    assert len(seen["cmdlines"]) >= 2
    assert all(SENTINEL not in line for line in seen["cmdlines"])


def test_writes_reach_the_host_only_in_the_output_directory(box: Path) -> None:
    outside = box / "outside.txt"
    host_tmp = Path("/tmp") / f"{box.name}-escape"
    targets = [
        "/out/answer.json", "/usr/escape", "/etc/passwd", "/opt/harness/probe.py",
        "/run/readings/input.md", str(outside), str(host_tmp),
    ]
    result = probe(box, run_probes.WRITE_AROUND, *targets)
    wrote = json.loads(result.stdout)
    assert wrote["/out/answer.json"] is True
    for path in targets[1:6]:
        assert wrote[path] is not True, path
    # Its /tmp is private: the write works there and the host never sees it.
    assert wrote[str(host_tmp)] is True
    assert not host_tmp.exists()
    assert not outside.exists()
    assert (box / "input.md").read_text() == "the input"
    assert [p.name for p in (box / "out").iterdir()] == ["answer.json"]


def test_reaches_the_allowed_host_and_nothing_else(box: Path) -> None:
    allowed, other = EchoServer("allowed"), EchoServer("other")
    try:
        with AllowlistProxy(
            box / "p.sock", "model.test", dial=allowed.dial
        ) as proxy:
            result = probe(
                box, run_probes.REACH, "model.test:443",
                f"127.0.0.1:{other.port}", str(allowed.port), str(other.port),
                proxy_socket=box / "p.sock",
            )
        seen = json.loads(result.stdout)
    finally:
        allowed.close()
        other.close()
    assert seen["allowed"] == "allowed answered"
    assert "403" in seen["refused"]
    assert "403" in seen["allowed_host_other_port"]
    assert "403" in seen["plain_http"]
    assert seen["direct_allowed_port"].startswith("error")
    assert seen["direct_refused_port"].startswith("error")
    assert seen["direct_outside"].startswith("error")
    assert seen["interfaces"] == ["lo"]
    assert other.accepted == 0
    assert allowed.accepted == 1
    assert f"CONNECT 127.0.0.1:{other.port}" in proxy.refused


def test_the_allowed_tunnel_carries_tls_for_the_allowed_host_only(
    box: Path,
) -> None:
    allowed = EchoServer("allowed")
    try:
        with AllowlistProxy(
            box / "p.sock", "model.test", dial=allowed.dial
        ) as proxy:
            result = probe(
                box, run_probes.MISUSE_TUNNEL, "model.test:443",
                proxy_socket=box / "p.sock",
            )
            refused = proxy.refused
    finally:
        allowed.close()
    assert result.exit_code == 0, result.stderr
    # The tunnel opens, then closes with no answer.
    opened = ["HTTP/1.1 200 Connection established", ""]
    assert json.loads(result.stdout) == {
        "other_name": opened, "no_name": opened, "plain_bytes": opened,
    }
    assert allowed.received == []
    assert refused == (
        "TLS server name evil.test", "TLS with no server name", "not TLS",
    )


def test_no_socket_to_the_machines_host_can_be_opened(box: Path) -> None:
    """The network namespace doesn't cover AF_VSOCK, so a filter does."""
    outside = subprocess.run(
        ["/usr/bin/python3", "-c", run_probes.OTHER_SOCKETS],
        capture_output=True, check=True,
    )
    if json.loads(outside.stdout)["vsock"] != "opened":
        pytest.skip("this kernel has no AF_VSOCK to block")
    result = probe(box, run_probes.OTHER_SOCKETS)
    assert result.exit_code == 0, result.stderr
    refused = "Operation not permitted"
    assert json.loads(result.stdout) == {
        "inet": "opened", "unix": "opened", "vsock": refused,
        "vsock_high_bits": refused, "vsock_x32": refused,
        "vsock_32_bit": "killed", "io_uring": refused,
    }


@pytest.mark.parametrize("change", [
    {"timeout_seconds": float("nan")}, {"timeout_seconds": float("inf")},
    {"timeout_seconds": 0.0}, {"timeout_seconds": -1.0}, {"memory_bytes": 0},
    {"max_tasks": -1}, {"max_file_bytes": 0}, {"max_output_bytes": -5},
])
def test_a_limit_that_would_never_bite_is_refused(
    change: dict[str, float]
) -> None:
    with pytest.raises(ValueError, match=next(iter(change))):
        SandboxLimits(**change)  # type: ignore[arg-type]


def _heartbeat_stopped(box: Path) -> bool:
    beat = box / "out" / "heartbeat"
    time.sleep(0.2)
    before = beat.stat().st_size
    time.sleep(0.3)
    return before > 0 and beat.stat().st_size == before


def test_is_killed_at_the_timeout_with_every_child(box: Path) -> None:
    started = time.monotonic()
    result = probe(
        box, run_probes.HEARTBEAT, "hang",
        limits=SandboxLimits(timeout_seconds=1.0),
    )
    assert result.timed_out
    assert time.monotonic() - started < 10
    assert _heartbeat_stopped(box)


def test_a_detached_child_dies_when_the_harness_exits(box: Path) -> None:
    result = probe(box, run_probes.HEARTBEAT, "exit")
    assert not result.timed_out
    assert result.exit_code == 0
    assert _heartbeat_stopped(box)


def test_a_stop_request_kills_it(box: Path) -> None:
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    started = time.monotonic()
    result = probe(box, run_probes.HEARTBEAT, "hang", stop=stop)
    assert result.stopped
    assert time.monotonic() - started < 10
    assert _heartbeat_stopped(box)


def test_killing_the_runner_kills_the_harness(box: Path) -> None:
    script = box / "probe.py"
    script.write_text(run_probes.HEARTBEAT, encoding="utf-8")
    program = (
        "import sys; from pathlib import Path\n"
        "from bible_readings.run.sandbox import SandboxSpec, run_sandboxed\n"
        "run_sandboxed(SandboxSpec(\n"
        "    command=('/usr/bin/python3', '/opt/harness/probe.py', 'hang'),\n"
        "    out_dir=Path(sys.argv[1]),\n"
        "    read_only=((Path(sys.argv[2]), '/opt/harness/probe.py'),)))\n"
    )
    runner = subprocess.Popen(
        [sys.executable, "-c", program, str(box / "out"), str(script)], cwd=REPO
    )
    beat = box / "out" / "heartbeat"
    deadline = time.monotonic() + 20
    while not beat.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    runner.kill()
    runner.wait()
    assert _heartbeat_stopped(box)


def test_memory_is_capped(box: Path) -> None:
    roomy = probe(box, run_probes.EAT_MEMORY, "20")
    assert roomy.stdout == b"survived\n"
    small = SandboxLimits(timeout_seconds=30, memory_bytes=64 * 1024 * 1024)
    result = probe(box, run_probes.EAT_MEMORY, "200", limits=small)
    assert result.exit_code != 0
    assert b"survived" not in result.stdout


def test_default_limits_are_the_plans() -> None:
    assert SandboxLimits().memory_bytes == 4 * 1024**3


def test_output_is_capped_in_memory(box: Path) -> None:
    script = "import sys\nsys.stdout.write('y' * 3000000)\n"
    result = probe(
        box, script,
        limits=SandboxLimits(timeout_seconds=30, max_output_bytes=1000),
    )
    assert result.exit_code == 0
    assert len(result.stdout) == 1000


def test_the_environment_is_not_in_the_specs_repr(tmp_path: Path) -> None:
    spec = SandboxSpec(
        command=("x",), out_dir=tmp_path, env={"HARNESS_KEY": SENTINEL}
    )
    assert SENTINEL not in repr(spec)
    assert os.environ.get("HARNESS_KEY") is None
