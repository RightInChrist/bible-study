"""Export legacy ``claude_candidates`` rows into reading directories."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from urllib.parse import quote

from bible_readings.ids import legacy_reading_id, recipe_id
from bible_readings.schema import (
    MatchKey,
    Reading,
    ReadingNote,
    Recipe,
    Run,
    SourceSetId,
    VerseRange,
    json_file_bytes,
)
from bible_readings.store import (
    READING_FILES,
    ReadingEntry,
    ReadingStore,
    ReadingStoreError,
    ensure_immutable_file,
    reading_directory_files,
    source_bytes_from,
)


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

_NOTE_FIELDS: tuple[tuple[str, str], ...] = (
    ("Underlying-language hypothesis", "underlying_hypothesis"),
    ("Cultural notes", "cultural_notes"),
    ("Audience", "audience"),
    ("Pragmatic act", "pragmatic_act"),
    ("Confidence", "confidence"),
)


class ExportError(Exception):
    """Raised when legacy export cannot proceed or an existing file differs."""


@dataclass(frozen=True)
class ExportResult:
    exported: int
    skipped: int


def _open_readonly(db_path: Path) -> sqlite3.Connection:
    resolved = db_path.resolve()
    if not resolved.is_file():
        raise ExportError(f"database not found: {db_path}")
    uri = f"file:{quote(str(resolved), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _reading_from_candidate_text(
    candidate_text: str, candidate_id: int
) -> Reading:
    stripped = candidate_text.strip()
    parsed: object = None
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except (json.JSONDecodeError, ValueError):
            parsed = None
    if (
        isinstance(parsed, dict)
        and isinstance(parsed.get("english"), str)
    ):
        notes: list[ReadingNote] = []
        for label, key in _NOTE_FIELDS:
            value = parsed.get(key)
            if value is None:
                continue
            text = value if isinstance(value, str) else json.dumps(
                value, ensure_ascii=False
            )
            if text.strip():
                notes.append(ReadingNote(label=label, text=text))
        intertexts_raw = parsed.get("intertexts")
        intertexts = intertexts_raw if isinstance(intertexts_raw, list) else []
        return Reading(
            schema=1,
            english=parsed["english"],
            notes=notes,
            intertexts=intertexts,
            legacy_candidate_id=candidate_id,
        )
    return Reading(
        schema=1,
        english=candidate_text,
        legacy_candidate_id=candidate_id,
    )


def _prompt_source_bytes(prompt_version: str) -> bytes:
    if not _SAFE_ID_RE.fullmatch(prompt_version):
        raise ExportError(f"unsafe prompt version: {prompt_version!r}")
    path = _PROJECT_ROOT / "fixtures" / "prompts" / f"{prompt_version}.md"
    if not path.is_file():
        raise ExportError(f"prompt fixture not found: {path}")
    return path.read_bytes()


def _ensure_prompt(
    root: Path,
    prompt_version: str,
    prompt_hashes: dict[str, str],
) -> str:
    if prompt_version in prompt_hashes:
        return prompt_hashes[prompt_version]
    raw = _prompt_source_bytes(prompt_version)
    try:
        ensure_immutable_file(
            root / "prompts" / f"{prompt_version}.md", raw
        )
    except ReadingStoreError as exc:
        raise ExportError(str(exc)) from exc
    digest = hashlib.sha256(raw).hexdigest()
    prompt_hashes[prompt_version] = digest
    return digest


def _ensure_recipe(root: Path, recipe: Recipe) -> str:
    rid = recipe_id(recipe)
    try:
        ensure_immutable_file(
            root / "recipes" / f"{rid}.json",
            json_file_bytes(recipe, exclude_none=False),
        )
    except ReadingStoreError as exc:
        raise ExportError(str(exc)) from exc
    return rid


def _existing_reading_matches(
    directory: Path,
    reading_id: str,
    expected: dict[str, bytes],
) -> bool:
    if not directory.exists() and not directory.is_symlink():
        return False
    if directory.is_symlink() or not directory.is_dir():
        raise ExportError(f"existing reading path is not a directory: {directory}")
    names = {entry.name for entry in directory.iterdir()}
    if names != set(READING_FILES):
        raise ExportError(
            f"existing reading {reading_id} has different files: {sorted(names)}"
        )
    for name, data in expected.items():
        path = directory / name
        if (
            path.is_symlink()
            or not path.is_file()
            or path.read_bytes() != data
        ):
            raise ExportError(
                f"existing reading {reading_id} differs at {name}"
            )
    return True


def export_legacy(db_path: Path, root: Path | str) -> ExportResult:
    root_path = Path(root)
    conn = _open_readonly(Path(db_path))
    try:
        fixture_row = conn.execute(
            "SELECT manifest_hash FROM fixture_version WHERE id = 1"
        ).fetchone()
        if fixture_row is None:
            raise ExportError(
                "fixture_version row missing; import fixtures before export"
            )
        fixture_version = str(fixture_row["manifest_hash"])
        rows = conn.execute(
            """
            SELECT cc.candidate_id, cc.sentence_id, cc.style_prompt_version,
                   cc.source_set_id, cc.model, cc.generated_at,
                   cc.candidate_text, cc.source_snapshot_hash, cc.latency_ms,
                   ss.payload_json,
                   s.chapter, s.start_chapter, s.start_verse,
                   s.end_chapter, s.end_verse, s.text_sblgnt
            FROM claude_candidates cc
            LEFT JOIN source_snapshots ss
              ON ss.snapshot_hash = cc.source_snapshot_hash
            LEFT JOIN sentences s
              ON s.sentence_id = cc.sentence_id
            ORDER BY cc.candidate_id
            """
        ).fetchall()
    finally:
        conn.close()

    root_path.mkdir(parents=True, exist_ok=True)
    store = ReadingStore(root_path)
    prompt_hashes: dict[str, str] = {}
    recipes: dict[tuple[str, str, str], Recipe] = {}
    ensured_recipes: set[str] = set()
    exported = 0
    skipped = 0

    for row in rows:
        candidate_id = int(row["candidate_id"])
        sentence_id = str(row["sentence_id"])
        if row["payload_json"] is None:
            raise ExportError(
                f"candidate {candidate_id} has no source snapshot payload"
            )
        if row["chapter"] is None:
            raise ExportError(
                f"candidate {candidate_id} names a missing sentence {sentence_id!r}"
            )
        prompt_version = str(row["style_prompt_version"])
        source_set_id = str(row["source_set_id"])
        model_full = str(row["model"])
        model_requested, _plus, effort = model_full.partition("+")
        if not model_requested:
            raise ExportError(
                f"candidate {candidate_id} has an empty model: {model_full!r}"
            )
        generated_at = str(row["generated_at"])
        payload_json = str(row["payload_json"])
        source_bytes = payload_json.encode("utf-8")
        try:
            source_bytes = source_bytes_from(source_bytes)
        except ReadingStoreError as exc:
            raise ExportError(
                f"candidate {candidate_id} source snapshot: {exc}"
            ) from exc

        prompt_sha256 = _ensure_prompt(
            root_path, prompt_version, prompt_hashes
        )
        recipe_key = (prompt_version, source_set_id, model_full)
        recipe = recipes.get(recipe_key)
        if recipe is None:
            recipe = Recipe(
                name=prompt_version,
                harness="claude-code",
                model=model_requested,
                effort=effort,
                prompt_id=prompt_version,
                prompt_sha256=prompt_sha256,
                source_set_id=cast(SourceSetId, source_set_id),
                listener=None,
            )
            recipes[recipe_key] = recipe
        rid = recipe_id(recipe)
        if rid not in ensured_recipes:
            _ensure_recipe(root_path, recipe)
            ensured_recipes.add(rid)

        try:
            reading = _reading_from_candidate_text(
                str(row["candidate_text"]), candidate_id
            )
        except Exception as exc:  # noqa: BLE001 - wrap schema errors
            raise ExportError(f"candidate {candidate_id}: {exc}") from exc

        match_key = MatchKey(
            sentence_id=sentence_id,
            verse_range=VerseRange(
                start_chapter=int(row["start_chapter"]),
                start_verse=int(row["start_verse"]),
                end_chapter=int(row["end_chapter"]),
                end_verse=int(row["end_verse"]),
            ),
            text_sblgnt=unicodedata.normalize(
                "NFC", str(row["text_sblgnt"])
            ),
            fixture_version=fixture_version,
        )
        latency_raw = row["latency_ms"]
        run = Run(
            recipe_id=rid,
            harness="claude-code",
            harness_version=None,
            model_requested=model_requested,
            model_reported=model_requested,
            effort=effort,
            started_at=None,
            ended_at=None,
            generated_at=generated_at,
            latency_ms=int(latency_raw) if latency_raw is not None else None,
            tokens=None,
            prompt_sha256=prompt_sha256,
            source_sha256=hashlib.sha256(source_bytes).hexdigest(),
            match_key=match_key,
        )
        reading_id = legacy_reading_id(generated_at, candidate_id)
        chapter = match_key.verse_range.start_chapter
        directory = (
            root_path / "data" / str(chapter) / sentence_id / reading_id
        )
        expected = reading_directory_files(reading, source_bytes, run)
        if _existing_reading_matches(directory, reading_id, expected):
            skipped += 1
            continue
        try:
            store.add(
                ReadingEntry(
                    reading=reading,
                    source=source_bytes,
                    run=run,
                    recipe=recipe,
                    id=reading_id,
                )
            )
        except ReadingStoreError as exc:
            raise ExportError(str(exc)) from exc
        exported += 1

    return ExportResult(exported=exported, skipped=skipped)
