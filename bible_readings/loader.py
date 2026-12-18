"""Load reading files into a database (plan §4 "The loader")."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from api.db.import_lock import acquire_import_lock
from bible_readings.db import (
    ExistingReading,
    MatchState,
    ReadingRow,
    ReadingsDb,
    ReadingsDbError,
    RecipeRow,
    SentenceRow,
)
from bible_readings.match import MatchSentence, match_reading
from bible_readings.schema import Reading, Recipe, Run, canonical_json_bytes
from bible_readings.sqlite_db import SqliteReadingsDb, sqlite_path_from_url
from bible_readings.validate import Problem, validate


@dataclass(frozen=True)
class SkippedReading:
    reading_id: str
    message: str


@dataclass(frozen=True)
class LoadSummary:
    added: int
    already_present: int
    retried_matched: int
    unmatched: int
    skipped: int
    missing_from_files: tuple[str, ...]
    skipped_readings: tuple[SkippedReading, ...]
    general_problems: tuple[str, ...]


@dataclass(frozen=True)
class _PreparedReading:
    id: str
    reading: Reading
    recipe: Recipe
    run: Run
    reading_raw: str
    recipe_raw: str


def _iter_reading_dirs(root: Path) -> list[Path]:
    data_dir = root / "data"
    if data_dir.is_symlink() or not data_dir.is_dir():
        return []
    directories: list[Path] = []
    for chapter_dir in sorted(data_dir.iterdir()):
        if chapter_dir.is_symlink() or not chapter_dir.is_dir():
            continue
        for sentence_dir in sorted(chapter_dir.iterdir()):
            if sentence_dir.is_symlink() or not sentence_dir.is_dir():
                continue
            for reading_dir in sorted(sentence_dir.iterdir()):
                if reading_dir.is_symlink() or not reading_dir.is_dir():
                    continue
                directories.append(reading_dir)
    return directories


def _classify_problems(
    root: Path,
    problems: list[Problem],
) -> tuple[
    dict[str, list[str]],
    dict[str, list[str]],
    dict[str, list[str]],
    list[str],
]:
    reading_problems: dict[str, list[str]] = {}
    recipe_problems: dict[str, list[str]] = {}
    prompt_problems: dict[str, list[str]] = {}
    general_problems: list[str] = []
    root_resolved = root.resolve()
    for problem in problems:
        try:
            rel = problem.path.resolve().relative_to(root_resolved)
        except (OSError, ValueError):
            general_problems.append(str(problem))
            continue
        parts = rel.parts
        if parts and parts[0] == "data" and len(parts) >= 4:
            reading_problems.setdefault(parts[3], []).append(str(problem))
        elif (
            len(parts) == 2
            and parts[0] == "recipes"
            and parts[1].endswith(".json")
        ):
            recipe_problems.setdefault(
                Path(parts[1]).stem, []
            ).append(str(problem))
        elif (
            len(parts) == 2
            and parts[0] == "prompts"
            and parts[1].endswith(".md")
        ):
            prompt_problems.setdefault(
                Path(parts[1]).stem, []
            ).append(str(problem))
        else:
            general_problems.append(str(problem))
    return reading_problems, recipe_problems, prompt_problems, general_problems


def _prepare_readings(
    root: Path,
    reading_dirs: list[Path],
    reading_problems: dict[str, list[str]],
    recipe_problems: dict[str, list[str]],
    prompt_problems: dict[str, list[str]],
) -> tuple[list[_PreparedReading], list[SkippedReading]]:
    prepared: list[_PreparedReading] = []
    skipped: list[SkippedReading] = []
    for directory in reading_dirs:
        reading_id = directory.name
        problems = reading_problems.get(reading_id)
        if problems:
            skipped.append(
                SkippedReading(reading_id, "; ".join(problems))
            )
            continue
        try:
            reading_raw = (directory / "reading.json").read_text(
                encoding="utf-8"
            )
            run_raw = (directory / "run.json").read_text(encoding="utf-8")
            reading = Reading.model_validate_json(reading_raw)
            run = Run.model_validate_json(run_raw)
            recipe_path = root / "recipes" / f"{run.recipe_id}.json"
            recipe_raw = recipe_path.read_text(encoding="utf-8")
            recipe = Recipe.model_validate_json(recipe_raw)
        except Exception as exc:  # noqa: BLE001 - skip a bad reading, name it
            skipped.append(SkippedReading(reading_id, str(exc)))
            continue

        recipe_issues = recipe_problems.get(run.recipe_id)
        if recipe_issues:
            skipped.append(
                SkippedReading(reading_id, "; ".join(recipe_issues))
            )
            continue
        prompt_issues = prompt_problems.get(recipe.prompt_id)
        if prompt_issues:
            skipped.append(
                SkippedReading(reading_id, "; ".join(prompt_issues))
            )
            continue
        prepared.append(
            _PreparedReading(
                id=reading_id,
                reading=reading,
                recipe=recipe,
                run=run,
                reading_raw=reading_raw,
                recipe_raw=recipe_raw,
            )
        )
    return prepared, skipped


def _recipe_row(prepared: _PreparedReading) -> RecipeRow:
    recipe = prepared.recipe
    return RecipeRow(
        id=prepared.run.recipe_id,
        name=recipe.name,
        harness=recipe.harness,
        model=recipe.model,
        effort=recipe.effort,
        prompt_id=recipe.prompt_id,
        prompt_sha256=recipe.prompt_sha256,
        source_set_id=recipe.source_set_id,
        listener=recipe.listener,
        body_json=prepared.recipe_raw,
    )


def _match_sentences(rows: list[SentenceRow]) -> list[MatchSentence]:
    return [
        MatchSentence(
            sentence_id=row.sentence_id,
            text_sblgnt=row.text_sblgnt,
            start_chapter=row.start_chapter,
            start_verse=row.start_verse,
            end_chapter=row.end_chapter,
            end_verse=row.end_verse,
        )
        for row in rows
    ]


def load_readings(root: Path | str, db: ReadingsDb) -> LoadSummary:
    root_path = Path(root)
    missing = db.missing_tables()
    if missing:
        raise ReadingsDbError(
            "database lacks the readings tables: " + ", ".join(missing)
        )

    problems = validate(root_path)
    (
        reading_problems,
        recipe_problems,
        prompt_problems,
        general_problems,
    ) = _classify_problems(root_path, problems)
    reading_dirs = _iter_reading_dirs(root_path)
    present_ids = {directory.name for directory in reading_dirs}
    prepared, skipped_list = _prepare_readings(
        root_path,
        reading_dirs,
        reading_problems,
        recipe_problems,
        prompt_problems,
    )

    added = 0
    already_present = 0
    retried_matched = 0
    unmatched = 0
    missing_from_files: tuple[str, ...] = ()

    with db.transaction():
        current_fixture_version = db.fixture_version()
        sentences = _match_sentences(db.sentences())
        existing: dict[str, ExistingReading] = dict(db.existing_readings())

        for item in prepared:
            db.upsert_recipe(_recipe_row(item))
            if item.id in existing:
                current = existing[item.id]
                if current.match_state == "unmatched":
                    sentence_id, outcome = match_reading(
                        item.run.match_key,
                        sentences,
                        current_fixture_version,
                    )
                    if outcome == "matched" and sentence_id is not None:
                        db.update_reading_match(
                            item.id, sentence_id, "matched"
                        )
                        retried_matched += 1
                    else:
                        unmatched += 1
                else:
                    already_present += 1
                continue

            sentence_id, outcome = match_reading(
                item.run.match_key,
                sentences,
                current_fixture_version,
            )
            state: MatchState
            if outcome == "matched" and sentence_id is not None:
                state = "matched"
            else:
                sentence_id = None
                state = "unmatched"
                unmatched += 1
            db.add_reading(
                ReadingRow(
                    id=item.id,
                    sentence_id=sentence_id,
                    recipe_id=item.run.recipe_id,
                    english=item.reading.english,
                    body_json=item.reading_raw,
                    model_ran=item.run.model_reported,
                    generated_at=item.run.generated_at,
                    source_sha256=item.run.source_sha256,
                    match_key_json=canonical_json_bytes(
                        item.run.match_key
                    ).decode("utf-8"),
                    match_state=state,
                    legacy_candidate_id=item.reading.legacy_candidate_id,
                )
            )
            added += 1

        missing_from_files = tuple(
            sorted(set(existing) - present_ids)
        )

    return LoadSummary(
        added=added,
        already_present=already_present,
        retried_matched=retried_matched,
        unmatched=unmatched,
        skipped=len(skipped_list),
        missing_from_files=missing_from_files,
        skipped_readings=tuple(skipped_list),
        general_problems=tuple(general_problems),
    )


def load_from_url(root: Path | str, url: str) -> LoadSummary:
    path = sqlite_path_from_url(url)
    with acquire_import_lock(path):
        db = SqliteReadingsDb(path)
        try:
            return load_readings(root, db)
        finally:
            db.close()


__all__ = [
    "LoadSummary",
    "SkippedReading",
    "load_from_url",
    "load_readings",
]
