"""Helpers for building small readings roots and git repos in tests."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Mapping

from bible_readings.ids import recipe_id
from bible_readings.schema import (
    MatchKey,
    Reading,
    Recipe,
    Run,
    VerseRange,
    canonical_json_bytes,
)
from bible_readings.store import ReadingEntry, ReadingStore


PROMPT_BYTES = b"---\nname: test\nversion: test-v1\n---\n\nTranslate the sentence.\n"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_prompt(
    root: Path,
    *,
    prompt_id: str = "test-v1",
    content: bytes = PROMPT_BYTES,
) -> str:
    prompts_dir = root / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    (prompts_dir / f"{prompt_id}.md").write_bytes(content)
    return sha256_hex(content)


def make_recipe(
    *,
    prompt_sha256: str,
    name: str = "test",
    harness: str = "opencode",
    model: str = "deepseek-v4.1-flash",
    effort: str = "high",
    prompt_id: str = "test-v1",
    source_set_id: str = "SBLGNT_ONLY",
    listener: str | None = None,
) -> Recipe:
    return Recipe(
        name=name,
        harness=harness,
        model=model,
        effort=effort,
        prompt_id=prompt_id,
        prompt_sha256=prompt_sha256,
        source_set_id=source_set_id,
        listener=listener,
    )


def make_entry(
    root: Path,
    *,
    recipe: Recipe,
    reading_id: str | None = None,
    sentence_id: str = "mat-5-4",
    chapter: int = 5,
    start_chapter: int | None = None,
    start_verse: int = 4,
    end_chapter: int | None = None,
    end_verse: int = 4,
    text_sblgnt: str = "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.",
    fixture_version: str = "fixture-v1",
    english: str = "Blessed are the poor in spirit.",
    heard_as: str | None = None,
    notes: list[dict[str, str]] | None = None,
    intertexts: list[dict[str, object]] | None = None,
    grounds: str | None = None,
    unsure: str | None = None,
    legacy_candidate_id: int | None = None,
    source: Mapping[str, object] | bytes | None = None,
    harness: str | None = None,
    model_requested: str | None = None,
    effort: str | None = None,
    generated_at: str = "2026-12-17T10:20:30Z",
    latency_ms: int | None = 1234,
) -> ReadingEntry:
    recipe_digest = recipe_id(recipe)
    raw_source: bytes
    if source is None:
        raw_source = canonical_json_bytes({"sentence_id": sentence_id})
    elif isinstance(source, bytes):
        raw_source = source
    else:
        raw_source = canonical_json_bytes(source)
    reading = Reading(
        schema=1,
        english=english,
        heard_as=heard_as,
        notes=notes or [],
        intertexts=intertexts or [],
        grounds=grounds,
        unsure=unsure,
        legacy_candidate_id=legacy_candidate_id,
    )
    run = Run(
        recipe_id=recipe_digest,
        harness=harness or recipe.harness,
        model_requested=model_requested or recipe.model,
        model_reported=model_requested or recipe.model,
        effort=recipe.effort if effort is None else effort,
        generated_at=generated_at,
        latency_ms=latency_ms,
        prompt_sha256=recipe.prompt_sha256,
        source_sha256=sha256_hex(raw_source),
        match_key=MatchKey(
            sentence_id=sentence_id,
            verse_range=VerseRange(
                start_chapter=chapter if start_chapter is None else start_chapter,
                start_verse=start_verse,
                end_chapter=chapter if end_chapter is None else end_chapter,
                end_verse=end_verse,
            ),
            text_sblgnt=text_sblgnt,
            fixture_version=fixture_version,
        ),
    )
    return ReadingEntry(
        reading=reading,
        source=raw_source,
        run=run,
        recipe=recipe,
        id=reading_id,
    )


_RECIPE_KEYS = {"name", "harness", "model", "effort", "prompt_id", "source_set_id"}


def add_reading(
    root: Path,
    *,
    listener: str | None = None,
    reading_id: str | None = None,
    **kwargs: object,
) -> tuple[str, Recipe, ReadingEntry]:
    recipe_kwargs = {k: v for k, v in kwargs.items() if k in _RECIPE_KEYS}
    entry_kwargs = {k: v for k, v in kwargs.items() if k not in _RECIPE_KEYS}
    prompt_sha = write_prompt(root)
    recipe = make_recipe(
        prompt_sha256=prompt_sha,
        listener=listener,
        **recipe_kwargs,  # type: ignore[arg-type]
    )
    if listener is not None:
        entry_kwargs.setdefault("heard_as", "He meant the poor are God's clients.")
        entry_kwargs.setdefault("grounds", "πτωχοί is concrete poverty.")
        entry_kwargs.setdefault("unsure", "Whether spirit means Holy Spirit.")
    entry = make_entry(root, recipe=recipe, reading_id=reading_id, **entry_kwargs)
    store_id = ReadingStore(root).add(entry)
    return store_id, recipe, entry


def make_valid_root(
    root: Path,
    *,
    listener: str | None = None,
    reading_id: str | None = "20261217T102030Z-0000abcd",
    sentence_id: str = "mat-5-4",
    chapter: int = 5,
) -> tuple[str, Recipe, ReadingEntry]:
    return add_reading(
        root,
        listener=listener,
        reading_id=reading_id,
        sentence_id=sentence_id,
        chapter=chapter,
    )


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({result.returncode}):\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result


def init_git_repo(root: Path) -> str:
    git(root, "init", "-q")
    git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "user.name", "Test Builder")
    git(root, "add", ".")
    git(root, "commit", "-m", "base")
    return git(root, "rev-parse", "HEAD").stdout.strip()


def snapshot_tree(root: Path) -> dict[str, tuple[bytes, int]]:
    """Map relative path -> (bytes, mtime_ns) for every file under root."""
    out: dict[str, tuple[bytes, int]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[path.relative_to(root).as_posix()] = (
                path.read_bytes(),
                path.stat().st_mtime_ns,
            )
    return out


def read_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))
