"""SQLite implementation of :class:`bible_readings.db.ReadingsDb`."""
from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from api.db.connection import open_connection
from bible_readings.db import (
    ExistingReading,
    MatchState,
    ReadingRow,
    ReadingsDbError,
    RecipeRow,
    SentenceRow,
    UnsupportedUrlError,
)


_SQLITE_URL_PREFIX = "sqlite:///"
_REQUIRED_TABLES: tuple[str, ...] = (
    "sentences",
    "fixture_version",
    "recipes",
    "readings",
    "hidden_recipes",
)


def sqlite_path_from_url(url: str) -> Path:
    if not url.startswith(_SQLITE_URL_PREFIX):
        scheme = url.split("://", 1)[0] if "://" in url else url
        raise UnsupportedUrlError(
            f"database URL scheme {scheme!r} is not supported yet: {url}"
        )
    raw_path = url[len(_SQLITE_URL_PREFIX):]
    if not raw_path:
        raise UnsupportedUrlError(
            f"sqlite database URL has no path and is not supported yet: {url}"
        )
    return Path(raw_path)


class SqliteReadingsDb:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        if not self.path.is_file():
            raise ReadingsDbError(f"database not found: {self.path}")
        self._conn = open_connection(self.path)

    def missing_tables(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        present = {str(row["name"]) for row in rows}
        return [table for table in _REQUIRED_TABLES if table not in present]

    def fixture_version(self) -> str | None:
        row = self._conn.execute(
            "SELECT manifest_hash FROM fixture_version WHERE id = 1"
        ).fetchone()
        if row is None:
            return None
        return str(row["manifest_hash"])

    def sentences(self) -> list[SentenceRow]:
        rows = self._conn.execute(
            """
            SELECT sentence_id, text_sblgnt, start_chapter, start_verse,
                   end_chapter, end_verse
            FROM sentences
            ORDER BY sentence_id
            """
        ).fetchall()
        return [
            SentenceRow(
                sentence_id=str(row["sentence_id"]),
                text_sblgnt=str(row["text_sblgnt"]),
                start_chapter=int(row["start_chapter"]),
                start_verse=int(row["start_verse"]),
                end_chapter=int(row["end_chapter"]),
                end_verse=int(row["end_verse"]),
            )
            for row in rows
        ]

    def existing_readings(self) -> Mapping[str, ExistingReading]:
        rows = self._conn.execute(
            "SELECT id, sentence_id, match_state FROM readings"
        ).fetchall()
        result: dict[str, ExistingReading] = {}
        for row in rows:
            reading_id = str(row["id"])
            sentence_id = (
                None if row["sentence_id"] is None else str(row["sentence_id"])
            )
            result[reading_id] = ExistingReading(
                id=reading_id,
                sentence_id=sentence_id,
                match_state=cast(MatchState, str(row["match_state"])),
            )
        return result

    def upsert_recipe(self, recipe: RecipeRow) -> None:
        self._conn.execute(
            """
            INSERT INTO recipes (
                id, name, harness, model, effort, prompt_id,
                prompt_sha256, source_set_id, listener, body_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (id) DO NOTHING
            """,
            (
                recipe.id,
                recipe.name,
                recipe.harness,
                recipe.model,
                recipe.effort,
                recipe.prompt_id,
                recipe.prompt_sha256,
                recipe.source_set_id,
                recipe.listener,
                recipe.body_json,
            ),
        )

    def add_reading(self, reading: ReadingRow) -> None:
        self._conn.execute(
            """
            INSERT INTO readings (
                id, sentence_id, recipe_id, english, body_json, model_ran,
                generated_at, source_sha256, match_key_json, match_state,
                legacy_candidate_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                reading.id,
                reading.sentence_id,
                reading.recipe_id,
                reading.english,
                reading.body_json,
                reading.model_ran,
                reading.generated_at,
                reading.source_sha256,
                reading.match_key_json,
                reading.match_state,
                reading.legacy_candidate_id,
            ),
        )

    def update_reading_match(
        self,
        reading_id: str,
        sentence_id: str,
        match_state: MatchState,
    ) -> None:
        self._conn.execute(
            "UPDATE readings SET sentence_id = ?, match_state = ? WHERE id = ?",
            (sentence_id, match_state, reading_id),
        )

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self._conn.execute("BEGIN")
        try:
            yield
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        else:
            self._conn.execute("COMMIT")

    def close(self) -> None:
        self._conn.close()


__all__ = ["SqliteReadingsDb", "sqlite_path_from_url"]
