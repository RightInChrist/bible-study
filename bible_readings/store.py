"""File-backed store for readings under ``<root>/data`` and ``<root>/recipes``."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from bible_readings.ids import is_valid_reading_id, new_reading_id, recipe_id
from bible_readings.schema import (
    Reading,
    Recipe,
    Run,
    SourceDocument,
    canonical_json_bytes,
    json_file_bytes,
    missing_listener_fields,
)


READING_FILES = ("reading.json", "source.json", "run.json")
SENTENCE_ID_RE = re.compile(r"^mat-(\d+)-(\d+)$")


class ReadingStoreError(Exception):
    """Raised when a reading cannot be added or loaded."""


@dataclass(frozen=True)
class ReadingEntry:
    reading: Reading
    source: Mapping[str, object] | bytes | str
    run: Run
    recipe: Recipe
    id: str | None = None


@dataclass(frozen=True)
class StoredReading:
    id: str
    chapter: int
    sentence_id: str
    recipe_id: str
    reading: Reading
    source: dict[str, object]
    source_bytes: bytes
    run: Run
    recipe: Recipe
    directory: Path


def source_bytes_from(source: Mapping[str, object] | bytes | str) -> bytes:
    """Return UTF-8 JSON object bytes for a source document."""
    try:
        if isinstance(source, bytes):
            raw = source
        elif isinstance(source, str):
            raw = source.encode("utf-8")
        elif isinstance(source, Mapping):
            raw = canonical_json_bytes(source)
        else:
            raise ReadingStoreError("source must be a JSON object, bytes or str")
        parsed = json.loads(raw.decode("utf-8"))
        SourceDocument.model_validate(parsed)
        return raw
    except ReadingStoreError:
        raise
    except Exception as exc:  # noqa: BLE001 - wrap validation/JSON errors
        raise ReadingStoreError(
            f"source is not a valid UTF-8 JSON object: {exc}"
        ) from exc


def reading_directory_files(
    reading: Reading, source_bytes: bytes, run: Run
) -> dict[str, bytes]:
    """Return the exact bytes stored for each of a reading's three files."""
    return {
        "reading.json": json_file_bytes(reading, exclude_none=True),
        "source.json": source_bytes,
        "run.json": json_file_bytes(run, exclude_none=True),
    }


def ensure_immutable_file(path: Path, data: bytes) -> bool:
    """Write ``path`` if absent; return False if identical; raise if different."""
    if path.is_symlink() or path.exists():
        if path.is_symlink() or not path.is_file():
            raise ReadingStoreError(f"{path} is not a regular file")
        if path.read_bytes() != data:
            raise ReadingStoreError(
                f"existing file {path} differs from expected content"
            )
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        if path.is_symlink() or not path.is_file():
            raise ReadingStoreError(f"{path} is not a regular file")
        if path.read_bytes() != data:
            raise ReadingStoreError(
                f"existing file {path} differs from expected content"
            )
        return False
    return True


def _safe_component(value: str, label: str) -> str:
    if not value or "/" in value or "\\" in value or value in (".", ".."):
        raise ReadingStoreError(f"invalid {label}: {value!r}")
    return value


class ReadingStore:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _recipe_path(self, rid: str) -> Path:
        return self.root / "recipes" / f"{rid}.json"

    def add(self, reading: ReadingEntry) -> str:
        rid = recipe_id(reading.recipe)
        if reading.run.recipe_id != rid:
            raise ReadingStoreError(
                f"run recipe_id {reading.run.recipe_id!r} does not match "
                f"recipe content {rid!r}"
            )
        if reading.run.prompt_sha256 != reading.recipe.prompt_sha256:
            raise ReadingStoreError(
                "run prompt_sha256 does not match recipe prompt_sha256"
            )
        missing = missing_listener_fields(reading.reading, reading.recipe)
        if missing:
            raise ReadingStoreError(
                "listener recipe requires reading fields: " + ", ".join(missing)
            )

        raw_source = source_bytes_from(reading.source)
        source_hash = hashlib.sha256(raw_source).hexdigest()
        if reading.run.source_sha256 != source_hash:
            raise ReadingStoreError(
                "run source_sha256 does not match source.json bytes"
            )

        reading_id = reading.id if reading.id is not None else new_reading_id()
        if not is_valid_reading_id(reading_id):
            raise ReadingStoreError(f"invalid reading id: {reading_id!r}")
        sentence_id = _safe_component(
            reading.run.match_key.sentence_id, "sentence id"
        )
        chapter = reading.run.match_key.verse_range.start_chapter
        sentence_match = SENTENCE_ID_RE.fullmatch(sentence_id)
        if sentence_match is None or int(sentence_match.group(1)) != chapter:
            raise ReadingStoreError(
                f"sentence id {sentence_id!r} does not agree with chapter "
                f"{chapter}"
            )
        directory = (
            self.root / "data" / str(chapter) / sentence_id / reading_id
        )
        if directory.exists() or directory.is_symlink():
            raise ReadingStoreError(f"reading already exists: {reading_id}")

        recipe_bytes = json_file_bytes(reading.recipe, exclude_none=False)
        ensure_immutable_file(self._recipe_path(rid), recipe_bytes)

        directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            directory.mkdir(exist_ok=False)
        except FileExistsError as exc:
            raise ReadingStoreError(
                f"reading already exists: {reading_id}"
            ) from exc

        files = reading_directory_files(reading.reading, raw_source, reading.run)
        try:
            for name in READING_FILES:
                ensure_immutable_file(directory / name, files[name])
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return reading_id

    def _load_record(self, directory: Path) -> StoredReading:
        reading = Reading.model_validate_json(
            (directory / "reading.json").read_bytes()
        )
        run = Run.model_validate_json((directory / "run.json").read_bytes())
        raw_source = (directory / "source.json").read_bytes()
        source = SourceDocument.model_validate(
            json.loads(raw_source.decode("utf-8"))
        ).root
        recipe_path = self._recipe_path(run.recipe_id)
        if not recipe_path.is_file():
            raise ReadingStoreError(
                f"reading {directory.name} names missing recipe {run.recipe_id}"
            )
        recipe = Recipe.model_validate_json(recipe_path.read_bytes())
        return StoredReading(
            id=directory.name,
            chapter=int(directory.parent.parent.name),
            sentence_id=directory.parent.name,
            recipe_id=run.recipe_id,
            reading=reading,
            source=source,
            source_bytes=raw_source,
            run=run,
            recipe=recipe,
            directory=directory,
        )

    def get(self, reading_id: str) -> StoredReading | None:
        if not is_valid_reading_id(reading_id):
            return None
        matches = list(
            (self.root / "data").glob(f"*/*/{reading_id}")
        )
        if not matches:
            return None
        if len(matches) > 1:
            raise ReadingStoreError(
                f"reading id {reading_id} found in more than one place"
            )
        return self._load_record(matches[0])

    def list(
        self,
        sentence_id: str | None = None,
        recipe: str | None = None,
    ) -> list[StoredReading]:
        data_dir = self.root / "data"
        if not data_dir.is_dir():
            return []
        records: list[StoredReading] = []
        for chapter_dir in sorted(data_dir.iterdir()):
            if not chapter_dir.is_dir():
                continue
            for sentence_dir in sorted(chapter_dir.iterdir()):
                if not sentence_dir.is_dir():
                    continue
                if sentence_id is not None and sentence_dir.name != sentence_id:
                    continue
                for reading_dir in sorted(sentence_dir.iterdir()):
                    if not reading_dir.is_dir():
                        continue
                    try:
                        record = self._load_record(reading_dir)
                    except ReadingStoreError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - name the directory
                        raise ReadingStoreError(
                            f"cannot load reading {reading_dir}: {exc}"
                        ) from exc
                    if recipe is not None and (
                        record.recipe_id != recipe
                        and record.recipe.name != recipe
                    ):
                        continue
                    records.append(record)
        return records
