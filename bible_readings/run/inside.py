"""Runs inside the sandbox, with the system Python (3.7 or later).

Opens 127.0.0.1:<port> and relays it to the mounted unix socket of the
host's allowlist proxy, then runs the harness with the input file as its
standard input and exits with its code. Ported from the mini factory's
``src/inside.mjs`` (minifac-benchmarks).

Usage: python3 -I inside.py <port> <socket or -> <input file or -> <command> [args...]
"""
import socket
import subprocess
import sys
import threading


def _pump(source: socket.socket, sink: socket.socket) -> None:
    try:
        while True:
            chunk = source.recv(65536)
            if not chunk:
                break
            sink.sendall(chunk)
    except OSError:
        pass
    try:
        sink.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def _relay(client: socket.socket, path: str) -> None:
    upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        upstream.connect(path)
        back = threading.Thread(target=_pump, args=(upstream, client), daemon=True)
        back.start()
        _pump(client, upstream)
        back.join()
    except OSError:
        pass
    finally:
        client.close()
        upstream.close()


def _serve(listener: socket.socket, path: str) -> None:
    while True:
        client, _ = listener.accept()
        threading.Thread(target=_relay, args=(client, path), daemon=True).start()


def main() -> int:
    port, proxy_socket, input_file = sys.argv[1:4]
    command = sys.argv[4:]
    if proxy_socket != "-":
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", int(port)))
        listener.listen(64)
        threading.Thread(
            target=_serve, args=(listener, proxy_socket), daemon=True
        ).start()
    stdin = subprocess.DEVNULL if input_file == "-" else open(input_file, "rb")
    try:
        code = subprocess.call(command, stdin=stdin)
    except OSError as exc:
        print("inside: cannot start the harness: %s" % exc, file=sys.stderr)
        return 127
    return 128 - code if code < 0 else code


if __name__ == "__main__":
    sys.exit(main())
