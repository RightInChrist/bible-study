"""A fake harness: a script that plays each outcome inside the real sandbox."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from bible_readings.run.adapters.base import (
    EventSummary,
    HarnessLaunch,
    count,
    json_events,
    model_name,
    token_counts,
)
from bible_readings.schema import ModelSource

# Standard library and Python 3.7 only: it runs on the sandbox's system Python.
FAKE_SCRIPT = r'''
import json, os, sys, time
if sys.argv[1] == "--version":
    print("fake 1.2.3")
    sys.exit(0)
mode, model = sys.argv[1:3]
shown = sys.stdin.read()
key = os.environ.get("FAKE_KEY", "")
answer = {
    "schema": 1,
    "english": "Put God's reign first.",
    "heard_as": "He is telling me to stop worrying.",
    "notes": [], "intertexts": [],
    "grounds": "The verb is a plural command.",
    "unsure": "How sharp his tone was.",
}
if mode == "long":
    answer["english"] = "word " * 400
elif mode == "empty":
    answer["english"] = ""
elif mode == "no_grounds":
    del answer["grounds"]
elif mode == "paths_in_text":
    answer["english"] = "../../../escape"
    answer["notes"] = [{"label": "../../recipes/evil.json", "text": "/etc/passwd"}]
    answer["intertexts"] = [{"path": "../../../escape", "sentence_id": "mat-1-1"}]
elif mode == "paths_as_fields":
    answer["path"] = "../../../escape"
    answer["sentence_id"] = "mat-1-1"
elif mode == "key_in_answer":
    answer["english"] = "the key is " + key
elif mode == "key_in_field_name":
    answer[key] = 1
text = json.dumps(answer)
if mode == "key_escaped":
    answer["english"] = "KEY"
    text = json.dumps(answer).replace("KEY", "\\u%04x" % ord(key[0]) + key[1:])
elif mode == "invalid":
    text = "{not json"
if mode == "other_model":
    model = "DeepSeek-V4.1-Flash-1214"
if mode == "reach_out":
    import socket
    conn = socket.create_connection(("127.0.0.1", 3128), timeout=5)
    conn.sendall(b"CONNECT evil.test:443 HTTP/1.1\r\n\r\n")
    conn.recv(100)
if mode == "slow":
    time.sleep(0.4)
if mode not in ("timeout", "crash_early", "nothing"):
    with open("/out/answer.json", "w") as handle:
        handle.write(text)
if mode == "second_file":
    with open("/out/second.json", "w") as handle:
        handle.write(text)
    os.mkdir("/out/more")
if mode == "key_in_file_name":
    open("/out/" + key, "w").close()
if mode == "key_in_logs":
    print(key)
    print("stderr " + key, file=sys.stderr)
if mode != "no_model":
    print(json.dumps({"type": "ran", "model": model, "in": 11, "out": 7}))
print(json.dumps({"type": "shown", "text": shown}))
sys.stdout.flush()
if mode == "timeout":
    time.sleep(600)
if mode.startswith("crash"):
    sys.exit(3)
'''

_BINARY = "/opt/harness/fake.py"


@dataclass
class FakeAdapter:
    """Plays ``modes`` in order, repeating the last one for ever."""

    binary: Path
    modes: list[str] = field(default_factory=lambda: ["valid"])
    provider_host: str | None = None
    key_env: str | None = None
    launches: int = 0
    reported_by: ModelSource = "provider"
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def version_launch(self) -> HarnessLaunch:
        return self._launch("--version")

    def launch(self, *, model: str, effort: str) -> HarnessLaunch:
        with self._lock:
            mode = self.modes[min(self.launches, len(self.modes) - 1)]
            self.launches += 1
        return self._launch(mode, model)

    def _launch(self, *args: str) -> HarnessLaunch:
        return HarnessLaunch(
            ("/usr/bin/python3", _BINARY, *args),
            read_only=((self.binary, _BINARY),),
        )

    def read_events(self, stdout: bytes, stderr: bytes) -> EventSummary:
        model, tokens = None, None
        for event in json_events(stdout):
            if event.get("type") == "ran":
                model = model_name(event.get("model"))
                tokens = token_counts(
                    count(event.get("in")), count(event.get("out"))
                )
        return EventSummary(
            model, self.reported_by if model else None, tokens
        )


__all__ = ["FAKE_SCRIPT", "FakeAdapter"]
