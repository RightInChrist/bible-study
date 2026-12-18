"""What the runner needs to know about a harness."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Mapping, Protocol

from bible_readings.schema import ModelSource, TokenCounts

_MODEL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
_MAX_COUNT = 10**12


@dataclass(frozen=True)
class HarnessLaunch:
    command: tuple[str, ...]
    env: Mapping[str, str] = field(default_factory=dict)
    read_only: tuple[tuple[Path, str], ...] = ()


@dataclass(frozen=True)
class EventSummary:
    """What the harness's own log says. Never taken from the answer."""

    model_reported: str | None
    # Whether the provider named that model or only the harness's settings did.
    # None when no model was named.
    model_reported_by: ModelSource | None
    tokens: TokenCounts | None


class HarnessAdapter(Protocol):
    @property
    def binary(self) -> Path: ...

    @property
    def provider_host(self) -> str | None:
        """The one host a run may reach, or None for no network at all."""

    @property
    def key_env(self) -> str | None:
        """The variable the harness reads the key from, or None for no key."""

    def version_launch(self) -> HarnessLaunch: ...

    def launch(self, *, model: str, effort: str) -> HarnessLaunch: ...

    def read_events(self, stdout: bytes, stderr: bytes) -> EventSummary: ...


def json_events(stdout: bytes) -> Iterator[dict[str, object]]:
    """Every line that is a JSON object; anything else is skipped."""
    for line in stdout.split(b"\n"):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(event, dict):
            yield event


def child(value: object, key: str) -> dict[str, object]:
    inner = value.get(key) if isinstance(value, dict) else None
    return inner if isinstance(inner, dict) else {}


def count(value: object) -> int | None:
    if type(value) is int and 0 <= value <= _MAX_COUNT:
        return value
    return None


def add(*values: int | None) -> int | None:
    known = [value for value in values if value is not None]
    return sum(known) if known else None


def token_counts(
    input_tokens: int | None, output_tokens: int | None
) -> TokenCounts | None:
    total = add(input_tokens, output_tokens)
    if total is None:
        return None
    return TokenCounts(
        input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=total
    )


def model_name(value: object) -> str | None:
    if isinstance(value, str) and _MODEL_NAME_RE.fullmatch(value):
        return value
    return None
