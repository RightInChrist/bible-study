"""The four listener prompts and their eight recipes, and copying them."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from bible_readings.run.cli import main
from bible_readings.run.plan import PlanGroup
from bible_readings.run.recipes import load_recipe
from bible_readings.run.seeding import SEED_DIR
from bible_readings.schema import Reading
from bible_readings.validate import validate

RECIPES = sorted(path.stem for path in (SEED_DIR / "recipes").iterdir())


def tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*") if path.is_file()
    }


def test_seeds_an_empty_root_that_passes_check(tmp_path: Path) -> None:
    assert main(["seed", "--to", str(tmp_path)]) == 0
    assert validate(tmp_path) == []
    files = tree(tmp_path)
    assert len([name for name in files if name.startswith("recipes/")]) == 8
    assert len([name for name in files if name.startswith("prompts/")]) == 4
    assert files == tree(SEED_DIR)


def test_seeding_again_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["seed", "--to", str(tmp_path)])
    (tmp_path / "recipes" / f"{RECIPES[0]}.json").unlink()
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*.*")}
    capsys.readouterr()
    assert main(["seed", "--to", str(tmp_path)]) == 0
    assert "added 1 file" in capsys.readouterr().out
    assert tree(tmp_path) == tree(SEED_DIR)
    assert all(path.stat().st_mtime_ns == was for path, was in before.items())


def test_a_differing_file_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed = tmp_path / "recipes" / f"{RECIPES[-1]}.json"
    changed.parent.mkdir()
    changed.write_text("{}")
    assert main(["seed", "--to", str(tmp_path)]) == 2
    assert changed.name in capsys.readouterr().err
    assert tree(tmp_path) == {f"recipes/{changed.name}": b"{}"}


def test_a_missing_root_is_refused(tmp_path: Path) -> None:
    assert main(["seed", "--to", str(tmp_path / "nowhere")]) == 2


def test_every_listener_is_paired_with_both_harnesses() -> None:
    loaded = [load_recipe(SEED_DIR, rid).recipe for rid in RECIPES]
    pairs = {(recipe.listener, recipe.harness) for recipe in loaded}
    assert len(pairs) == 8
    assert {harness for _, harness in pairs} == {"opencode", "claude-code"}
    assert {recipe.model for recipe in loaded} == {"deepseek-v4.1-flash"}
    assert len({(r.effort, r.source_set_id) for r in loaded}) == 1
    PlanGroup(sentences=["mat-6-33"], recipes=RECIPES)


@pytest.mark.parametrize("rid", RECIPES)
def test_each_prompt_asks_for_the_reading_schema(rid: str) -> None:
    loaded = load_recipe(SEED_DIR, rid)
    body = loaded.prompt.body
    assert loaded.prompt.wants_context_window
    example = json.loads(body.split("```json\n")[1].split("\n```")[0])
    reading = Reading.model_validate(example)
    assert reading.heard_as and reading.grounds and reading.unsure
    assert "adjacent_context" in body
    lowered = body.lower()
    for word in ("code", "coding", "tool", "repository", "file"):
        assert word not in lowered.split(), word
