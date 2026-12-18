"""What one run is shown, and the match key it isn't told about.

Both come from one read-only transaction on the app's database, and the
bundle from the app's own ``resolve_source_bundle``.
"""
from __future__ import annotations

import json
import sqlite3
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
from urllib.parse import quote

from api.claude.schemas import SentenceMeta, SourceBundle, StylePrompt
from api.claude.sources import hash_bundle, resolve_source_bundle
from api.errors import DomainError
from api.settings import get_settings
from bible_readings.run.answer import ANSWER_NAME
from bible_readings.run.errors import SetupError
from bible_readings.run.recipes import LoadedRecipe
from bible_readings.run.sandbox import OUT
from bible_readings.schema import MatchKey, VerseRange

_DIRECTIVE = (
    f"Write the single JSON object the Output format section describes to the "
    f"file {OUT}/{ANSWER_NAME}. Write that file once and put nothing else in it: "
    "no markdown fences, no preamble, no commentary."
)


@dataclass(frozen=True)
class RunInput:
    text: str
    source: bytes
    source_sha256: str
    match_key: MatchKey


@contextmanager
def open_source_db(path: Path) -> Iterator[sqlite3.Connection]:
    if not path.is_file():
        raise SetupError(f"database not found: {path}")
    uri = f"file:{quote(str(path.resolve()), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN")
        yield conn
    except sqlite3.Error as exc:
        raise SetupError(f"cannot read {path}: {exc}") from exc
    finally:
        conn.close()


def _pretty(payload: dict[str, object]) -> str:
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False
    )


def _render(prompt: StylePrompt, meta: SentenceMeta, bundle: SourceBundle) -> str:
    # The app's layout (api/claude/worktree.py), ending in a file to write
    # instead of an answer to print.
    return "\n".join([
        prompt.body.rstrip(), "",
        "## Sentence meta", "", "```json", _pretty(meta.model_dump()), "```", "",
        "## Source bundle", "", "```json",
        _pretty(bundle.model_dump(exclude_none=True)), "```", "",
        "## Final directive", "", _DIRECTIVE, "",
    ])


def resolve_input(
    conn: sqlite3.Connection, sentence_id: str, loaded: LoadedRecipe
) -> RunInput:
    settings = get_settings()
    row = conn.execute(
        "SELECT * FROM sentences WHERE sentence_id = ?", (sentence_id,)
    ).fetchone()
    if row is None:
        raise SetupError(f"sentence {sentence_id} is not in the database")
    try:
        bundle = resolve_source_bundle(
            conn,
            sentence_id=sentence_id,
            source_set_id=loaded.recipe.source_set_id,
            prompt_version=loaded.recipe.prompt_id,
            wants_context_window=loaded.prompt.wants_context_window,
            context_window_before=settings.context_window_before,
            context_window_after=settings.context_window_after,
        )
    except DomainError as exc:
        raise SetupError(f"{sentence_id}: {exc.message}") from exc
    source_sha256, source = hash_bundle(bundle)
    meta = SentenceMeta(
        sentence_id=sentence_id,
        chapter=int(row["chapter"]),
        start_verse=int(row["start_verse"]),
        end_verse=int(row["end_verse"]),
        verse_range=bundle.verse_range,
    )
    return RunInput(
        text=_render(loaded.prompt, meta, bundle),
        source=source,
        source_sha256=source_sha256,
        match_key=MatchKey(
            sentence_id=sentence_id,
            verse_range=VerseRange(
                start_chapter=int(row["start_chapter"]),
                start_verse=int(row["start_verse"]),
                end_chapter=int(row["end_chapter"]),
                end_verse=int(row["end_verse"]),
            ),
            text_sblgnt=unicodedata.normalize("NFC", str(row["text_sblgnt"])),
            fixture_version=bundle.fixture_version,
        ),
    )
