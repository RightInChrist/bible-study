"""Claude Code pointed at the Go plan's DeepSeek, not at a Claude account.

The endpoint, flags and event shapes are ported from the mini factory's
``src/launch.mjs`` and ``tools/bench-lib/usage.mjs`` (minifac-benchmarks).
"""
from __future__ import annotations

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

_BINARY = "/opt/harness/claude"
# Claude Code checks every file tool, Write included, against Edit rules; it
# ignores a Write rule that has a path. "//" starts an absolute path.
_ONE_FILE = "Edit(//out/answer.json)"
_BASE_URL = "https://opencode.ai/inference/go/anthropic"


@dataclass(frozen=True)
class ClaudeCodeAdapter:
    binary: Path
    provider_host: str | None = "opencode.ai"
    key_env: str | None = "ANTHROPIC_AUTH_TOKEN"

    def version_launch(self) -> HarnessLaunch:
        return HarnessLaunch(
            (_BINARY, "--version"), read_only=((self.binary, _BINARY),)
        )

    def launch(self, *, model: str, effort: str) -> HarnessLaunch:
        return HarnessLaunch(
            command=(
                _BINARY, "-p", "--output-format", "stream-json", "--verbose",
                "--tools", "Write", "--allowedTools", _ONE_FILE,
                # Anything else would be asked about, and -p has nobody to ask.
                "--permission-mode", "manual", "--strict-mcp-config",
                "--disable-slash-commands", "--no-session-persistence",
                "--model", model, "--effort", effort,
            ),
            env={
                "ANTHROPIC_BASE_URL": _BASE_URL,
                # Its background calls would otherwise ask for a Claude model.
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            },
            read_only=((self.binary, _BINARY),),
        )

    def read_events(self, stdout: bytes, stderr: bytes) -> EventSummary:
        """The model field of the provider's last message, and final usage."""
        model: str | None = None
        usage: dict[str, object] = {}
        for event in json_events(stdout):
            if event.get("type") == "assistant":
                # Claude Code's own notices carry the model "<synthetic>",
                # which model_name() refuses.
                name = model_name(child(event, "message").get("model"))
                model = name or model
            elif event.get("type") == "result":
                usage = child(event, "usage")
        return EventSummary(
            model,
            "provider" if model else None,
            token_counts(
                add(
                    count(usage.get("input_tokens")),
                    count(usage.get("cache_read_input_tokens")),
                    count(usage.get("cache_creation_input_tokens")),
                ),
                count(usage.get("output_tokens")),
            ),
        )
