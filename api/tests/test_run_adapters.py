"""How each harness is started, and what its event log says ran."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from bible_readings.run.adapters import real_adapters
from bible_readings.run.adapters.base import EventSummary, HarnessAdapter
from bible_readings.run.adapters.claude_code import ClaudeCodeAdapter
from bible_readings.run.adapters.opencode import OpenCodeAdapter
from bible_readings.run.errors import SetupError
from bible_readings.schema import TokenCounts

BINARY = Path("/bin/true")
MODEL = "deepseek-v4.1-flash"


def lines(*events: object) -> bytes:
    return "\n".join(json.dumps(event) for event in events).encode()


def test_opencode_may_only_write_and_talks_to_the_go_endpoint() -> None:
    adapter = OpenCodeAdapter(BINARY)
    launch = adapter.launch(model=MODEL, effort="high")
    assert adapter.provider_host == "opencode.ai"
    assert adapter.key_env == "OPENCODE_API_KEY"
    command = " ".join(launch.command)
    assert f"--model opencode-go/{MODEL}" in command
    assert "--variant high" in command
    assert "--format json" in command
    assert "--auto" not in launch.command
    config = json.loads(launch.env["OPENCODE_CONFIG_CONTENT"])
    assert config["permission"] == {"*": "deny", "edit": "allow"}
    assert list(config["permission"])[0] == "*"
    assert config["share"] == "disabled"
    assert config["enabled_providers"] == ["opencode-go"]
    models = [s for s, t in launch.read_only if t == launch.env["OPENCODE_MODELS_PATH"]]
    assert MODEL in json.loads(models[0].read_text())["opencode-go"]["models"]


def test_claude_code_may_only_write_and_talks_to_the_go_endpoint() -> None:
    adapter = ClaudeCodeAdapter(BINARY)
    launch = adapter.launch(model=MODEL, effort="high")
    assert adapter.provider_host == "opencode.ai"
    assert adapter.key_env == "ANTHROPIC_AUTH_TOKEN"
    command = list(launch.command)
    assert command[command.index("--tools") + 1] == "Write"
    # The one file, and nothing else is accepted without asking.
    assert command[command.index("--allowedTools") + 1] == (
        "Edit(//out/answer.json)"
    )
    assert command[command.index("--permission-mode") + 1] == "manual"
    assert "--dangerously-skip-permissions" not in command
    assert command[command.index("--model") + 1] == MODEL
    assert command[command.index("--effort") + 1] == "high"
    assert launch.env["ANTHROPIC_BASE_URL"] == (
        "https://opencode.ai/inference/go/anthropic"
    )


def test_opencode_model_and_tokens_come_from_its_log() -> None:
    stdout = lines(
        {"type": "step_start", "part": {}},
        {"type": "step_finish", "part": {"reason": "tool-calls", "tokens": {
            "input": 100, "output": 10, "reasoning": 5,
            "cache": {"read": 20, "write": 1}}}},
        {"type": "text", "part": {"text": "llm.model=gpt-9"}},
        {"type": "step_finish", "part": {"reason": "stop", "tokens": {
            "input": 1, "output": 2, "reasoning": 0,
            "cache": {"read": 0, "write": 0}}}},
    )
    stderr = (
        b'timestamp=2026-12-17T10:00:00.000Z level=INFO run=ab12cd34 '
        b'message="stream text" note="run=x message=\\"llm runtime selected\\" '
        b'llm.model=forged"\n'
        b'timestamp=2026-12-17T10:00:01.000Z level=INFO run=ab12cd34 '
        b'message="llm runtime selected" llm.runtime=ai-sdk '
        b'llm.provider=opencode-go llm.model=DeepSeek-V4.1-Flash\n'
    )
    assert OpenCodeAdapter(BINARY).read_events(stdout, stderr) == EventSummary(
        model_reported="DeepSeek-V4.1-Flash",
        # OpenCode logs the model it was told to call, not the one that came.
        model_reported_by="harness_config",
        tokens=TokenCounts(input_tokens=122, output_tokens=17, total_tokens=139),
    )


def test_claude_code_model_and_tokens_come_from_its_events() -> None:
    stdout = lines(
        {"type": "system", "subtype": "init", "model": MODEL},
        {"type": "assistant", "message": {
            "model": "deepseek-v4.1-flash-1214",
            "content": [{"type": "text", "text": '{"model": "gpt-9"}'}]}},
        {"type": "assistant", "message": {"model": "<synthetic>", "content": []}},
        {"type": "result", "result": "gpt-9", "usage": {
            "input_tokens": 100, "cache_read_input_tokens": 20,
            "cache_creation_input_tokens": 3, "output_tokens": 7}},
    )
    assert ClaudeCodeAdapter(BINARY).read_events(stdout, b"") == EventSummary(
        model_reported="deepseek-v4.1-flash-1214",
        model_reported_by="provider",
        tokens=TokenCounts(input_tokens=123, output_tokens=7, total_tokens=130),
    )


@pytest.mark.parametrize(
    "adapter", [OpenCodeAdapter(BINARY), ClaudeCodeAdapter(BINARY)]
)
@pytest.mark.parametrize("stdout", [
    b"", b"not json\n\xff\xfe", b"[1]\nnull\n" + b"[" * 100000,
    lines({"type": "step_finish", "part": "x"}, {"type": "result", "usage": 3},
          {"type": "assistant", "message": {"model": 7}}),
    lines({"type": "step_finish", "part": {"tokens": {"input": True, "output": -4}}},
          {"type": "result", "usage": {"input_tokens": "9"}},
          {"type": "assistant", "message": {"model": "bad\u001b[31m"}}),
])
def test_a_damaged_log_gives_nothing_rather_than_an_error(
    adapter: HarnessAdapter, stdout: bytes
) -> None:
    assert adapter.read_events(stdout, stdout) == EventSummary(None, None, None)


def test_a_program_is_never_taken_from_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    planted = tmp_path / "opencode"
    planted.write_text("#!/bin/sh\n")
    planted.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    with pytest.raises(SetupError, match="READINGS_OPENCODE_BIN"):
        real_adapters({})["opencode"]()
    chosen = real_adapters({"READINGS_OPENCODE_BIN": str(planted)})["opencode"]()
    assert chosen.binary == planted


def test_only_the_two_real_harnesses_are_offered() -> None:
    assert set(real_adapters({})) == {"opencode", "claude-code"}
