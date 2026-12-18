"""The model's answer, treated as data only.

Whoever controls the model's output controls these bytes and nothing else.
They are read from one fixed name without following links, capped, parsed as
strict JSON into the reading schema, and never used as a path or a command.
"""
from __future__ import annotations

import json
import math
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api.admin.alignment import normalize_text
from bible_readings.schema import (
    MAX_FILE_BYTES,
    Reading,
    ReadingNote,
    Recipe,
    json_file_bytes,
    missing_listener_fields,
)

ANSWER_NAME = "answer.json"
_MAX_EXTRA_NAMES = 20
_MAX_DETAIL = 300


def printable(text: str, limit: int = _MAX_DETAIL) -> str:
    """Untrusted text made safe for a terminal and a report."""
    return ascii(text)[1:-1][:limit]


class AnswerError(Exception):
    """The answer can't become a reading. ``code`` goes in the report."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = printable(detail)
        super().__init__(f"{code}: {self.detail}")


class _Answer(BaseModel):
    """What a model may set: ``reading.json`` less the fields we own."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = Field(alias="schema")
    english: str
    heard_as: str | None = None
    notes: list[ReadingNote] = Field(default_factory=list)
    intertexts: list[dict[str, object]] = Field(default_factory=list)
    grounds: str | None = None
    unsure: str | None = None


@dataclass(frozen=True)
class CollectedAnswer:
    raw: bytes | None
    problem: AnswerError | None
    extra_files: tuple[str, ...]

    def require(self) -> bytes:
        if self.problem is not None:
            raise self.problem
        assert self.raw is not None
        return self.raw


def _read_answer(path: Path) -> bytes:
    try:
        # O_NOFOLLOW: a link could name any file this user can read.
        # O_NONBLOCK: opening a FIFO would otherwise wait for ever.
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise AnswerError("no_answer", "no answer file was written") from None
    except OSError as exc:
        raise AnswerError(
            "invalid_answer", f"the answer can't be opened: {exc.strerror}"
        ) from None
    info = os.fstat(handle)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(handle)
        raise AnswerError("invalid_answer", "the answer is not a plain file")
    with os.fdopen(handle, "rb") as stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise AnswerError("invalid_answer", "the answer is over 64 KB")
    return raw


def collect_answer(out_dir: Path) -> CollectedAnswer:
    """Read the one answer file; name anything else that was left there."""
    names = sorted(
        entry.name for entry in os.scandir(out_dir) if entry.name != ANSWER_NAME
    )
    extra = [printable(name, 100) for name in names[:_MAX_EXTRA_NAMES]]
    if len(names) > _MAX_EXTRA_NAMES:
        extra.append(f"and {len(names) - _MAX_EXTRA_NAMES} more")
    try:
        return CollectedAnswer(
            _read_answer(out_dir / ANSWER_NAME), None, tuple(extra)
        )
    except AnswerError as exc:
        return CollectedAnswer(None, exc, tuple(extra))


def _no_constant(name: str) -> object:
    raise ValueError(f"{name} is not JSON")


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is too large")
    return value


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("a key appears twice")
    return result


def parse_answer(raw: bytes, recipe: Recipe) -> Reading:
    """Turn the answer's bytes into a reading, or say why they can't be one."""
    try:
        parsed = json.loads(
            raw.decode("utf-8"),
            parse_constant=_no_constant,
            parse_float=_finite,
            object_pairs_hook=_no_duplicates,
        )
        answer = _Answer.model_validate(parsed)
        if not answer.english.strip():
            raise AnswerError("empty_english", "english is empty")
        reading = Reading.model_validate(answer.model_dump(by_alias=True))
        # Also refuses what JSON can hold but our files can't: lone
        # surrogates, and nesting that indents past the cap.
        size = len(json_file_bytes(reading, exclude_none=True))
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise AnswerError(
            "invalid_answer", f"{first['msg']}: {where}"
        ) from None
    except (ValueError, RecursionError) as exc:
        raise AnswerError("invalid_answer", f"not valid JSON: {exc}") from None
    if size > MAX_FILE_BYTES:
        raise AnswerError("invalid_answer", "the reading is over 64 KB")
    missing = missing_listener_fields(reading, recipe)
    if missing:
        raise AnswerError(
            "invalid_answer", "a listener reading needs " + ", ".join(missing)
        )
    return reading


def more_than_the_sentence(english: str, greek: str) -> bool:
    """Plan §6: longer than 2.5 times the Greek's word count plus 8."""
    english_words = len(normalize_text(english).split())
    greek_words = len(normalize_text(greek).split())
    return english_words > 2.5 * greek_words + 8
