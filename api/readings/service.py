"""Read service for the Compare tab's readings endpoint."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from api.errors import SentenceNotFoundError
from api.readings.schemas import (
    ReadingRecipeOption,
    SentenceReading,
    SentenceReadingRecipe,
    SentenceReadingsResponse,
)


_BODY_FIELDS: frozenset[str] = frozenset(
    {
        "schema",
        "schema_version",
        "english",
        "heard_as",
        "notes",
        "intertexts",
        "grounds",
        "unsure",
        "legacy_candidate_id",
    }
)


def _verse_range_label(
    start_chapter: int, start_verse: int, end_chapter: int, end_verse: int
) -> str:
    if start_chapter == end_chapter and start_verse == end_verse:
        return f"{start_chapter}:{start_verse}"
    if start_chapter == end_chapter:
        return f"{start_chapter}:{start_verse}-{end_verse}"
    return f"{start_chapter}:{start_verse}-{end_chapter}:{end_verse}"


def _fetch_sentence(conn: sqlite3.Connection, sentence_id: str) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT sentence_id, text_sblgnt,
               start_chapter, start_verse, end_chapter, end_verse
        FROM sentences WHERE sentence_id = ?
        """,
        (sentence_id,),
    ).fetchone()
    if row is None:
        fv_row = conn.execute(
            "SELECT manifest_hash FROM fixture_version WHERE id = 1"
        ).fetchone()
        fv = fv_row["manifest_hash"] if fv_row is not None else None
        raise SentenceNotFoundError(sentence_id, fv)
    return row


def _parse_body(body_json: str) -> dict[str, Any]:
    try:
        parsed = json.loads(body_json)
    except (json.JSONDecodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _flags(body: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in sorted(body):
        if key in _BODY_FIELDS:
            continue
        value = body[key]
        if value is True or (isinstance(value, str) and value != ""):
            out.append(key)
    return out


def _reading(row: sqlite3.Row) -> SentenceReading:
    body = _parse_body(str(row["body_json"]))
    listener = row["listener"]
    prompt_id = row["prompt_id"]
    return SentenceReading(
        id=str(row["id"]),
        english=str(row["english"]),
        heard_as=_opt_str(body.get("heard_as")),
        grounds=_opt_str(body.get("grounds")),
        unsure=_opt_str(body.get("unsure")),
        flags=_flags(body),
        generated_at=str(row["generated_at"]),
        model_ran=str(row["model_ran"]),
        recipe=SentenceReadingRecipe(
            id=str(row["recipe_id"]),
            name=str(row["recipe_name"]),
            harness=str(row["harness"]),
            model=str(row["model"]),
            effort=str(row["effort"]),
            listener=str(listener) if listener is not None else None,
            prompt_id=str(prompt_id) if prompt_id is not None else None,
        ),
        legacy_candidate_id=(
            int(row["legacy_candidate_id"])
            if row["legacy_candidate_id"] is not None
            else None
        ),
        legacy_candidate_present=bool(row["legacy_candidate_present"]),
        hidden=bool(row["hidden"]),
        match_state=(
            "placed" if str(row["match_state"]) == "placed" else "matched"
        ),
    )


def get_sentence_readings(
    conn: sqlite3.Connection,
    sentence_id: str,
    recipe_ids: list[str] | None = None,
    models: list[str] | None = None,
    listeners: list[str] | None = None,
) -> SentenceReadingsResponse:
    sentence = _fetch_sentence(conn, sentence_id)
    rows = conn.execute(
        """
        SELECT r.id, r.recipe_id, r.english, r.body_json,
               r.generated_at, r.model_ran, r.legacy_candidate_id,
               r.match_state,
               rc.name AS recipe_name, rc.harness, rc.model, rc.effort,
               rc.listener, rc.prompt_id,
               EXISTS (
                 SELECT 1 FROM claude_candidates cc
                 WHERE cc.candidate_id = r.legacy_candidate_id
               ) AS legacy_candidate_present,
               CASE WHEN hr.recipe_id IS NOT NULL THEN 1 ELSE 0 END AS hidden
        FROM readings r
        JOIN recipes rc ON rc.id = r.recipe_id
        LEFT JOIN hidden_recipes hr
          ON hr.sentence_id = r.sentence_id
         AND hr.recipe_id = r.recipe_id
        WHERE r.sentence_id = ?
          AND r.match_state IN ('matched', 'placed')
        ORDER BY rc.name ASC, rc.listener ASC, rc.model ASC,
                 r.generated_at ASC, r.id ASC
        """,
        (sentence_id,),
    ).fetchall()
    readings = [_reading(row) for row in rows]

    recipes = sorted(
        {
            (r.recipe.name, r.recipe.id) for r in readings
        }
    )
    model_options = sorted({r.recipe.model for r in readings})
    listener_options = sorted(
        {r.recipe.listener or "" for r in readings}
    )

    recipe_filter = set(recipe_ids or [])
    model_filter = set(models or [])
    listener_filter = set(listeners or [])
    visible = [
        r
        for r in readings
        if (not recipe_filter or r.recipe.id in recipe_filter)
        and (not model_filter or r.recipe.model in model_filter)
        and (not listener_filter or (r.recipe.listener or "") in listener_filter)
    ]

    return SentenceReadingsResponse(
        sentence_id=sentence_id,
        verse_label=_verse_range_label(
            int(sentence["start_chapter"]),
            int(sentence["start_verse"]),
            int(sentence["end_chapter"]),
            int(sentence["end_verse"]),
        ),
        text_sblgnt=str(sentence["text_sblgnt"]),
        readings=visible,
        recipes=[
            ReadingRecipeOption(id=recipe_id, name=name)
            for name, recipe_id in recipes
        ],
        models=model_options,
        listeners=listener_options,
    )
