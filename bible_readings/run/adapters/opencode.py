"""OpenCode on the Go plan's DeepSeek.

The command, configuration and event shapes are ported from the mini
factory's ``src/launch.mjs`` and ``src/transcript.mjs`` (minifac-benchmarks),
and ``etc/opencode-go-models.json`` is its ``models/opencode-go.json``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from bible_readings.run.adapters.base import (
    EventSummary,
    HarnessLaunch,
    add,
    child,
    count,
    json_events,
    model_name,
    token_counts,
)

_PROVIDER = "opencode-go"
_BINARY = "/opt/harness/opencode"
_MODELS = "/opt/readings/models.json"
_MODELS_FILE = Path(__file__).resolve().parents[1] / "etc" / "opencode-go-models.json"
# Values in this log are JSON-quoted when they hold a space, quote or newline,
# so text a model wrote can't form a line that matches.
_MODEL_LINE_RE = re.compile(
    rb'^timestamp=\S+ level=\S+ run=\S+ message="llm runtime selected" '
    rb"(?:\S+ )*?llm\.model=(\S+)",
    re.MULTILINE,
)


@dataclass(frozen=True)
class OpenCodeAdapter:
    binary: Path
    provider_host: str | None = "opencode.ai"
    key_env: str | None = "OPENCODE_API_KEY"

    def version_launch(self) -> HarnessLaunch:
        return HarnessLaunch(
            (_BINARY, "--version"), read_only=((self.binary, _BINARY),)
        )

    def launch(self, *, model: str, effort: str) -> HarnessLaunch:
        full_model = f"{_PROVIDER}/{model}"
        config = {
            "autoupdate": False,
            "share": "disabled",
            "snapshot": False,
            "small_model": full_model,
            "enabled_providers": [_PROVIDER],
            # The last match wins. `edit` is what its write tool asks for; a
            # path outside the output directory needs a second permission,
            # which stays denied.
            "permission": {"*": "deny", "edit": "allow"},
        }
        return HarnessLaunch(
            command=(
                _BINARY, "run", "--format", "json", "--print-logs",
                "--log-level", "INFO", "--model", full_model,
                "--variant", effort, "--title", "reading",
            ),
            env={
                "OPENCODE_CONFIG_CONTENT": json.dumps(config),
                "OPENCODE_MODELS_PATH": _MODELS,
                "OPENCODE_DISABLE_MODELS_FETCH": "1",
                "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
            },
            read_only=((self.binary, _BINARY), (_MODELS_FILE, _MODELS)),
        )

    def read_events(self, stdout: bytes, stderr: bytes) -> EventSummary:
        """Model from its log, tokens from its events.

        OpenCode's events name no model. Its log names the one it called, which
        is the model it was configured with, not the provider's own report.
        """
        match = _MODEL_LINE_RE.search(stderr)
        model = match.group(1).decode("utf-8", "replace") if match else None
        input_tokens: int | None = None
        output_tokens: int | None = None
        for event in json_events(stdout):
            if event.get("type") != "step_finish":
                continue
            tokens = child(child(event, "part"), "tokens")
            cache = child(tokens, "cache")
            input_tokens = add(
                input_tokens, count(tokens.get("input")),
                count(cache.get("read")), count(cache.get("write")),
            )
            output_tokens = add(
                output_tokens, count(tokens.get("output")),
                count(tokens.get("reasoning")),
            )
        name = model_name(model)
        return EventSummary(
            name,
            "harness_config" if name else None,
            token_counts(input_tokens, output_tokens),
        )
