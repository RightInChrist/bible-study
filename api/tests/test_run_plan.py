"""Plan files: what they expand to, and what they can't say."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from bible_readings.run.plan import PlanError, RunKey, load_plan

RECIPE = "disciple-opencode-0123abcd"
OTHER = "villager-opencode-4567cdef"


def write(tmp_path: Path, *groups: dict[str, object]) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"runs": list(groups)}))
    return path


def group(**changes: object) -> dict[str, object]:
    return {"sentences": ["mat-6-33"], "recipes": [RECIPE], **changes}


def test_expands_sentences_by_recipes_by_repeats(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        group(sentences=["mat-6-33", "mat-5-3"], recipes=[RECIPE, OTHER]),
        group(sentences=["mat-7-1"], repeats=3),
    )
    keys = load_plan(path)
    assert len(keys) == 2 * 2 + 3
    assert keys[0] == RunKey("mat-6-33", RECIPE, 1)
    assert keys[-1] == RunKey("mat-7-1", RECIPE, 3)


def test_the_trials_plan_is_72_runs(tmp_path: Path) -> None:
    recipes = [f"r{number}-0123abcd" for number in range(8)]
    path = write(
        tmp_path,
        {"sentences": ["mat-5-1", "mat-5-2", "mat-5-3"], "recipes": recipes},
        {"sentences": ["mat-5-4", "mat-5-5"], "recipes": recipes, "repeats": 3},
    )
    assert len(load_plan(path)) == 72


@pytest.mark.parametrize("bad", [
    group(sentences=["../../etc"]), group(sentences=["mat-6-33\n"]),
    group(sentences=["mat-6-33/.."]), group(sentences=[]),
    group(recipes=["../x-0123abcd"]), group(recipes=["x"]), group(recipes=[]),
    group(repeats=0), group(repeats=-1), group(repeats=1.5), group(repeats=True),
    group(repeats=10**9), group(command=["sh"]),
])
def test_a_malformed_group_is_refused(
    tmp_path: Path, bad: dict[str, object]
) -> None:
    with pytest.raises(PlanError):
        load_plan(write(tmp_path, bad))


def test_the_same_pair_twice_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PlanError, match="twice"):
        load_plan(write(tmp_path, group(), group(repeats=2)))


def test_a_plan_too_big_to_expand_is_refused_before_expanding(
    tmp_path: Path,
) -> None:
    sentences = [f"mat-1-{number}" for number in range(1, 1000)]
    with pytest.raises(PlanError, match="more than"):
        load_plan(write(tmp_path, group(sentences=sentences, repeats=50)))


@pytest.mark.parametrize("text", ["", "[]", "{", '{"runs": []}', "[" * 99999])
def test_a_file_that_is_no_plan_is_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "plan.json"
    path.write_text(text)
    with pytest.raises(PlanError):
        load_plan(path)
    with pytest.raises(PlanError):
        load_plan(tmp_path / "missing.json")
