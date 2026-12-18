"""Probe scripts run inside the real sandbox (standard library, Python 3.7)."""
from __future__ import annotations


LOOK_AROUND = r'''
import json, os, sys
home = os.environ["HOME"]
def listing(path):
    try:
        return sorted(os.listdir(path))
    except OSError as exc:
        return "error: " + type(exc).__name__
def readable(path):
    try:
        with open(path, "rb") as handle:
            handle.read(1)
        return True
    except OSError:
        return False
cmdlines = []
environs = []
for pid in os.listdir("/proc"):
    if pid.isdigit():
        for name, into in (("cmdline", cmdlines), ("environ", environs)):
            try:
                with open("/proc/%s/%s" % (pid, name), "rb") as handle:
                    into.append(handle.read().decode("utf-8", "replace"))
            except OSError:
                pass
print(json.dumps({
    "home": home,
    "home_listing": listing(home),
    "readable": {path: readable(path) for path in sys.argv[1:]},
    "listed": {path: listing(path) for path in sys.argv[1:]},
    "env": dict(os.environ),
    "cmdlines": cmdlines,
    "environs": environs,
    "root": listing("/"),
    "homes": listing("/home"),
    "stdin": sys.stdin.read(),
}))
'''

WRITE_AROUND = r'''
import json, os, sys
result = {}
for path in sys.argv[1:]:
    try:
        with open(path, "w") as handle:
            handle.write("written from inside")
        result[path] = True
    except OSError as exc:
        result[path] = type(exc).__name__
print(json.dumps(result))
'''

REACH = r'''
import json, os, socket, sys
def through_proxy(target):
    try:
        conn = socket.create_connection(("127.0.0.1", 3128), timeout=5)
        conn.settimeout(5)
        conn.sendall(("CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n" % (target, target)).encode())
        head = conn.recv(4096).decode("latin-1")
        if " 200 " not in head.split("\r\n")[0]:
            return head.split("\r\n")[0]
        conn.sendall(b"hello")
        return conn.recv(4096).decode("latin-1")
    except OSError as exc:
        return "error: " + type(exc).__name__
def plain(target):
    try:
        conn = socket.create_connection(("127.0.0.1", 3128), timeout=5)
        conn.sendall(("GET http://%s/ HTTP/1.1\r\n\r\n" % target).encode())
        return conn.recv(4096).decode("latin-1").split("\r\n")[0]
    except OSError as exc:
        return "error: " + type(exc).__name__
def direct(host, port):
    try:
        socket.create_connection((host, port), timeout=3).close()
        return "connected"
    except OSError as exc:
        return "error: " + type(exc).__name__
allowed, refused, port_a, port_b = sys.argv[1:5]
print(json.dumps({
    "allowed": through_proxy(allowed),
    "refused": through_proxy(refused),
    "allowed_host_other_port": through_proxy(allowed.split(":")[0] + ":80"),
    "plain_http": plain(allowed),
    "direct_allowed_port": direct("127.0.0.1", int(port_a)),
    "direct_refused_port": direct("127.0.0.1", int(port_b)),
    "direct_outside": direct("192.0.2.1", 443),
    "interfaces": sorted(name for _, name in socket.if_nameindex()),
}))
'''

# Leaves a detached child writing a heartbeat, then hangs (or exits at once).
HEARTBEAT = r'''
import os, sys, time
if os.fork() == 0:
    os.setsid()
    if os.fork() != 0:
        os._exit(0)
    while True:
        with open("/out/heartbeat", "a") as handle:
            handle.write("x")
        time.sleep(0.02)
while not os.path.exists("/out/heartbeat"):
    time.sleep(0.01)
if sys.argv[1] == "hang":
    time.sleep(600)
'''

EAT_MEMORY = r'''
held = []
for _ in range(int(__import__("sys").argv[1])):
    held.append(bytearray(b"x" * (1024 * 1024)))
print("survived")
'''
