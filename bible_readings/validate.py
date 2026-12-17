"""Validation of a readings root (schema, hashes, paths, sizes, extras)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from bible_readings.ids import is_valid_reading_id, recipe_id
from bible_readings.schema import (
    MAX_FILE_BYTES,
    Reading,
    Recipe,
    Run,
    SourceDocument,
    missing_listener_fields,
)
from bible_readings.store import READING_FILES, SENTENCE_ID_RE


_ROOT_ENTRIES = {"data", "recipes", "prompts", ".github", ".git"}


@dataclass(frozen=True)
class Problem:
    path: Path
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


def _validation_summary(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return str(exc)
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = first.get("msg", "invalid")
    return f"{location}: {message}" if location else str(message)


def _read_bytes_checked(path: Path, problems: list[Problem]) -> bytes | None:
    if path.is_symlink():
        problems.append(Problem(path, "symlink not allowed"))
        return None
    if not path.is_file():
        problems.append(Problem(path, "unexpected file: expected a regular file"))
        return None
    try:
        size = path.stat().st_size
    except OSError as exc:
        problems.append(Problem(path, f"cannot read file: {exc}"))
        return None
    if size > MAX_FILE_BYTES:
        problems.append(
            Problem(
                path,
                f"file exceeds 64 KB ({size} bytes > {MAX_FILE_BYTES})",
            )
        )
        return None
    raw = path.read_bytes()
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        problems.append(Problem(path, f"invalid UTF-8 at byte {exc.start}"))
        return None
    return raw


def _parse_json_bytes(
    raw: bytes, path: Path, problems: list[Problem]
) -> object | None:
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        problems.append(
            Problem(
                path,
                f"malformed JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            )
        )
        return None


def _validated_dir(
    path: Path, label: str, problems: list[Problem]
) -> bool:
    if path.is_symlink():
        problems.append(Problem(path, "symlink not allowed"))
        return False
    if not path.exists():
        return False
    if not path.is_dir():
        problems.append(Problem(path, f"unexpected file: {label} must be a directory"))
        return False
    return True


def _scan_prompts(
    root: Path, problems: list[Problem]
) -> dict[str, bytes]:
    prompt_bytes: dict[str, bytes] = {}
    prompts_dir = root / "prompts"
    if not _validated_dir(prompts_dir, "prompts", problems):
        return prompt_bytes
    for entry in sorted(prompts_dir.iterdir()):
        if entry.is_symlink():
            problems.append(Problem(entry, "symlink not allowed"))
            continue
        if not entry.is_file():
            problems.append(Problem(entry, "unexpected file in prompts/"))
            continue
        if not entry.name.endswith(".md"):
            problems.append(Problem(entry, "unexpected file in prompts/"))
            continue
        raw = _read_bytes_checked(entry, problems)
        if raw is not None:
            prompt_bytes[entry.name] = raw
    return prompt_bytes


def _check_recipe_prompt(
    root: Path,
    recipe: Recipe,
    prompt_bytes: dict[str, bytes],
    problems: list[Problem],
) -> None:
    prompt_path = root / "prompts" / f"{recipe.prompt_id}.md"
    if prompt_path.is_symlink():
        problems.append(Problem(prompt_path, "symlink not allowed"))
        return
    if not prompt_path.exists():
        problems.append(
            Problem(prompt_path, f"prompt {recipe.prompt_id!r} not found")
        )
        return
    if not prompt_path.is_file():
        problems.append(
            Problem(prompt_path, "unexpected file: prompt must be a regular file")
        )
        return
    raw = prompt_bytes.get(prompt_path.name)
    if raw is None:
        return
    actual = hashlib.sha256(raw).hexdigest()
    if actual != recipe.prompt_sha256:
        problems.append(
            Problem(
                prompt_path,
                f"prompt hash mismatch: recipe says {recipe.prompt_sha256}, "
                f"sha256 is {actual}",
            )
        )


def _scan_recipes(
    root: Path, prompt_bytes: dict[str, bytes], problems: list[Problem]
) -> dict[str, Recipe]:
    recipes: dict[str, Recipe] = {}
    recipes_dir = root / "recipes"
    if not _validated_dir(recipes_dir, "recipes", problems):
        return recipes
    for entry in sorted(recipes_dir.iterdir()):
        if entry.is_symlink():
            problems.append(Problem(entry, "symlink not allowed"))
            continue
        if not entry.is_file():
            problems.append(Problem(entry, "unexpected file in recipes/"))
            continue
        if not entry.name.endswith(".json"):
            problems.append(Problem(entry, "unexpected file in recipes/"))
            continue
        raw = _read_bytes_checked(entry, problems)
        if raw is None:
            continue
        parsed = _parse_json_bytes(raw, entry, problems)
        if parsed is None:
            continue
        try:
            recipe = Recipe.model_validate(parsed)
        except ValidationError as exc:
            problems.append(
                Problem(entry, f"invalid recipe schema: {_validation_summary(exc)}")
            )
            continue
        expected = recipe_id(recipe)
        if entry.stem != expected:
            problems.append(
                Problem(
                    entry,
                    f"recipe id {entry.stem!r} does not match content hash "
                    f"{expected!r}",
                )
            )
        _check_recipe_prompt(root, recipe, prompt_bytes, problems)
        recipes[entry.stem] = recipe
    return recipes


def _validate_reading_directory(
    chapter: int,
    sentence_id: str,
    reading_dir: Path,
    recipes: dict[str, Recipe],
    problems: list[Problem],
) -> None:
    if not is_valid_reading_id(reading_dir.name):
        problems.append(
            Problem(
                reading_dir,
                f"reading id {reading_dir.name!r} is not a valid reading id "
                "and does not agree with its path",
            )
        )

    names = {entry.name for entry in reading_dir.iterdir()}
    for required in READING_FILES:
        if required not in names:
            problems.append(
                Problem(reading_dir, f"missing {required}")
            )
    for entry in sorted(reading_dir.iterdir()):
        if entry.is_symlink():
            problems.append(Problem(entry, "symlink not allowed"))
            continue
        if entry.name not in READING_FILES:
            problems.append(
                Problem(entry, "unexpected file in reading directory")
            )
            continue
        if not entry.is_file():
            problems.append(
                Problem(entry, "unexpected file: expected a regular file")
            )

    reading: Reading | None = None
    run: Run | None = None
    source_raw: bytes | None = None

    reading_path = reading_dir / "reading.json"
    if (
        reading_path.is_file()
        and not reading_path.is_symlink()
    ):
        raw = _read_bytes_checked(reading_path, problems)
        if raw is not None:
            parsed = _parse_json_bytes(raw, reading_path, problems)
            if parsed is not None:
                try:
                    reading = Reading.model_validate(parsed)
                except ValidationError as exc:
                    problems.append(
                        Problem(
                            reading_path,
                            f"invalid reading schema: {_validation_summary(exc)}",
                        )
                    )

    source_path = reading_dir / "source.json"
    if source_path.is_file() and not source_path.is_symlink():
        source_raw = _read_bytes_checked(source_path, problems)
        if source_raw is not None:
            parsed_source = _parse_json_bytes(source_raw, source_path, problems)
            if parsed_source is not None:
                try:
                    SourceDocument.model_validate(parsed_source)
                except ValidationError as exc:
                    problems.append(
                        Problem(
                            source_path,
                            f"source.json must be a JSON object: "
                            f"{_validation_summary(exc)}",
                        )
                    )

    run_path = reading_dir / "run.json"
    if run_path.is_file() and not run_path.is_symlink():
        raw = _read_bytes_checked(run_path, problems)
        if raw is not None:
            parsed = _parse_json_bytes(raw, run_path, problems)
            if parsed is not None:
                try:
                    run = Run.model_validate(parsed)
                except ValidationError as exc:
                    problems.append(
                        Problem(
                            run_path,
                            f"invalid run schema: {_validation_summary(exc)}",
                        )
                    )

    if run is None:
        return

    if run.match_key.sentence_id != sentence_id:
        problems.append(
            Problem(
                run_path,
                f"match key sentence_id {run.match_key.sentence_id!r} does not "
                f"agree with path {sentence_id!r}",
            )
        )
    if run.match_key.verse_range.start_chapter != chapter:
        problems.append(
            Problem(
                run_path,
                f"match key start_chapter "
                f"{run.match_key.verse_range.start_chapter} does not agree with "
                f"chapter path {chapter}",
            )
        )
    sentence_match = SENTENCE_ID_RE.fullmatch(run.match_key.sentence_id)
    if (
        sentence_match is None
        or int(sentence_match.group(1)) != chapter
    ):
        problems.append(
            Problem(
                run_path,
                f"sentence id {run.match_key.sentence_id!r} does not agree "
                f"with chapter path {chapter}",
            )
        )

    if source_raw is not None:
        actual_source = hashlib.sha256(source_raw).hexdigest()
        if actual_source != run.source_sha256:
            problems.append(
                Problem(
                    source_path,
                    f"source hash mismatch: run.json says "
                    f"{run.source_sha256}, sha256 of source.json is "
                    f"{actual_source}",
                )
            )

    recipe = recipes.get(run.recipe_id)
    if recipe is None:
        problems.append(
            Problem(
                run_path,
                f"recipe {run.recipe_id!r} not found in recipes/",
            )
        )
        return
    if run.prompt_sha256 != recipe.prompt_sha256:
        problems.append(
            Problem(
                run_path,
                f"run prompt_sha256 {run.prompt_sha256} does not match recipe "
                f"prompt_sha256 {recipe.prompt_sha256}",
            )
        )
    if reading is not None:
        for field in missing_listener_fields(reading, recipe):
            problems.append(
                Problem(
                    reading_path,
                    f"listener recipe requires {field} in reading.json",
                )
            )


def _scan_data(
    root: Path, recipes: dict[str, Recipe], problems: list[Problem]
) -> None:
    data_dir = root / "data"
    if not _validated_dir(data_dir, "data", problems):
        return
    # A reading id names one directory across the whole tree; a second copy
    # under another sentence or chapter makes ReadingStore.get ambiguous.
    seen_ids: dict[str, list[Path]] = {}
    for chapter_entry in sorted(data_dir.iterdir()):
        if chapter_entry.is_symlink():
            problems.append(Problem(chapter_entry, "symlink not allowed"))
            continue
        if not chapter_entry.is_dir():
            problems.append(Problem(chapter_entry, "unexpected file under data/"))
            continue
        if (
            not chapter_entry.name.isdigit()
            or chapter_entry.name != str(int(chapter_entry.name))
        ):
            problems.append(
                Problem(
                    chapter_entry,
                    "unexpected directory under data/: chapter must be a "
                    "number with no leading zero",
                )
            )
            continue
        chapter = int(chapter_entry.name)
        for sentence_entry in sorted(chapter_entry.iterdir()):
            if sentence_entry.is_symlink():
                problems.append(Problem(sentence_entry, "symlink not allowed"))
                continue
            if not sentence_entry.is_dir():
                problems.append(
                    Problem(sentence_entry, "unexpected file under data/")
                )
                continue
            for reading_entry in sorted(sentence_entry.iterdir()):
                if reading_entry.is_symlink():
                    problems.append(
                        Problem(reading_entry, "symlink not allowed")
                    )
                    continue
                if not reading_entry.is_dir():
                    problems.append(
                        Problem(reading_entry, "unexpected file under data/")
                    )
                    continue
                seen_ids.setdefault(reading_entry.name, []).append(reading_entry)
                _validate_reading_directory(
                    chapter,
                    sentence_entry.name,
                    reading_entry,
                    recipes,
                    problems,
                )
    for reading_id, paths in sorted(seen_ids.items()):
        if len(paths) > 1:
            for path in paths:
                problems.append(
                    Problem(
                        path,
                        f"duplicate reading id {reading_id!r}: found in "
                        f"{len(paths)} places",
                    )
                )


def validate(root: Path | str) -> list[Problem]:
    root_path = Path(root)
    problems: list[Problem] = []
    if not root_path.exists() or not root_path.is_dir():
        return [Problem(root_path, "root directory does not exist")]

    for entry in sorted(root_path.iterdir()):
        # The readings repo also holds its own README and workflow. Neither is
        # read as data; check --base still refuses a PR that changes them.
        if entry.name in (".git", ".github"):
            continue
        if (
            entry.name == "README.md"
            and entry.is_file()
            and not entry.is_symlink()
        ):
            continue
        if entry.name not in _ROOT_ENTRIES:
            problems.append(
                Problem(entry, "unexpected entry outside data/, recipes/, prompts/")
            )
            continue
        if entry.is_symlink():
            problems.append(Problem(entry, "symlink not allowed"))

    prompt_bytes = _scan_prompts(root_path, problems)
    recipes = _scan_recipes(root_path, prompt_bytes, problems)
    _scan_data(root_path, recipes, problems)
    return problems
