"""Reading and recipe identifier construction and parsing."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime

from bible_readings.schema import Recipe, canonical_json_bytes


READING_ID_RE = re.compile(r"^(\d{8}T\d{6}Z)-([0-9a-f]{8})$")
_HEX8_RE = re.compile(r"^[0-9a-f]{8}$")


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def format_stamp(dt: datetime) -> str:
    return _utc(dt).strftime("%Y%m%dT%H%M%SZ")


def parse_iso_timestamp(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return _utc(parsed)


def new_reading_id(
    *,
    now: datetime | None = None,
    random_hex: str | None = None,
) -> str:
    moment = datetime.now(UTC) if now is None else _utc(now)
    suffix = secrets.token_hex(4) if random_hex is None else random_hex
    if not _HEX8_RE.fullmatch(suffix):
        raise ValueError("random_hex must be 8 lowercase hexadecimal digits")
    return f"{format_stamp(moment)}-{suffix}"


def is_valid_reading_id(value: str) -> bool:
    return READING_ID_RE.fullmatch(value) is not None


def legacy_reading_id(generated_at: str, candidate_id: int) -> str:
    stamp = format_stamp(parse_iso_timestamp(generated_at))
    digest = hashlib.sha256(
        f"legacy:{candidate_id}".encode("utf-8")
    ).hexdigest()[:8]
    return f"{stamp}-{digest}"


def recipe_id(recipe: Recipe) -> str:
    digest = hashlib.sha256(canonical_json_bytes(recipe)).hexdigest()[:8]
    return f"{recipe.name}-{digest}"
