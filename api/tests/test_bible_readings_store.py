from __future__ import annotations

import re
from pathlib import Path

import pytest

from api.tests.readings_support import add_reading, make_entry, make_recipe, write_prompt
from bible_readings.ids import recipe_id
from bible_readings.store import ReadingStore, ReadingStoreError


def test_store_add_get_and_list_round_trip(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    prompt_sha = write_prompt(root)
    recipe = make_recipe(prompt_sha256=prompt_sha)
    entry = make_entry(
        root,
        recipe=recipe,
        sentence_id="mat-5-4",
        chapter=5,
        english="Blessed are the poor in spirit.",
        notes=[{"label": "Audience", "text": "Disciples"}],
        intertexts=[{"reference": "Isaiah 61:1", "note": "good news to the poor"}],
    )
    store = ReadingStore(root)

    reading_id = store.add(entry)

    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{8}", reading_id)
    assert (
        root / "data" / "5" / "mat-5-4" / reading_id / "reading.json"
    ).is_file()

    got = store.get(reading_id)
    assert got is not None
    assert got.id == reading_id
    assert got.chapter == 5
    assert got.sentence_id == "mat-5-4"
    assert got.recipe_id == recipe_id(recipe)
    assert got.reading.english == "Blessed are the poor in spirit."
    assert got.reading.notes[0].label == "Audience"
    assert got.source == {"sentence_id": "mat-5-4"}
    assert got.run.match_key.sentence_id == "mat-5-4"
    assert got.recipe == recipe

    other_id, other_recipe, _ = add_reading(
        root,
        reading_id="20261217T102031Z-0000beef",
        sentence_id="mat-6-9",
        chapter=6,
        model="another-model",
    )

    assert {r.id for r in store.list()} == {reading_id, other_id}
    assert [r.id for r in store.list(sentence_id="mat-5-4")] == [reading_id]
    assert [r.id for r in store.list(recipe=recipe_id(other_recipe))] == [
        other_id
    ]
    assert store.get("20260101T000000Z-deadbeef") is None


def test_store_add_refuses_to_overwrite_existing_reading(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    prompt_sha = write_prompt(root)
    recipe = make_recipe(prompt_sha256=prompt_sha)
    store = ReadingStore(root)
    reading_id = "20261217T102030Z-0000abcd"
    first = make_entry(
        root,
        recipe=recipe,
        reading_id=reading_id,
        english="The first English.",
    )
    assert store.add(first) == reading_id
    reading_path = root / "data" / "5" / "mat-5-4" / reading_id / "reading.json"
    before = reading_path.read_bytes()

    second = make_entry(
        root,
        recipe=recipe,
        reading_id=reading_id,
        english="A different English.",
    )
    with pytest.raises(ReadingStoreError):
        store.add(second)

    assert reading_path.read_bytes() == before
    assert ReadingStore(root).get(reading_id).reading.english == "The first English."


def test_store_add_refuses_sentence_id_from_another_chapter(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    prompt_sha = write_prompt(root)
    recipe = make_recipe(prompt_sha256=prompt_sha)
    entry = make_entry(root, recipe=recipe, sentence_id="mat-6-4", chapter=5)

    with pytest.raises(ReadingStoreError, match="does not agree with chapter"):
        ReadingStore(root).add(entry)
    assert not (root / "data").exists()
