"""Plan files: which sentences, by which recipes, how many times.

    {"runs": [{"sentences": ["mat-6-33"], "recipes": ["<recipe id>"], "repeats": 1}]}

A plan only names things. Its ids are matched against fixed patterns, so it
can't name a path, a command, a host or a key.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bible_readings.run.errors import SetupError

_MAX_PLAN_BYTES = 1024 * 1024
_MAX_RUNS = 10_000

SentenceId = Annotated[str, Field(pattern=r"^mat-[0-9]{1,2}-[0-9]{1,3}$")]
RecipeId = Annotated[
    str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}-[0-9a-f]{8}$")
]


class PlanError(SetupError):
    """The plan file can't be used."""


class PlanGroup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sentences: list[SentenceId] = Field(min_length=1)
    recipes: list[RecipeId] = Field(min_length=1)
    repeats: int = Field(default=1, ge=1, le=100)


class PlanFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    runs: list[PlanGroup] = Field(min_length=1)


@dataclass(frozen=True, order=True)
class RunKey:
    sentence_id: str
    recipe_id: str
    repeat: int

    def __str__(self) -> str:
        return f"{self.sentence_id} x {self.recipe_id} x {self.repeat}"


def load_plan(path: Path) -> list[RunKey]:
    """Every run the plan asks for, in the plan's order."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_PLAN_BYTES + 1)
    except OSError as exc:
        raise PlanError(f"cannot read the plan {path}: {exc.strerror}") from exc
    if len(raw) > _MAX_PLAN_BYTES:
        raise PlanError(f"the plan {path} is over 1 MB")
    try:
        plan = PlanFile.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise PlanError(f"invalid plan {path}: {where}: {first['msg']}") from exc
    total = sum(
        len(group.sentences) * len(group.recipes) * group.repeats
        for group in plan.runs
    )
    if total > _MAX_RUNS:
        raise PlanError(f"the plan has {total} runs, more than {_MAX_RUNS}")
    keys = [
        RunKey(sentence_id, recipe_id, repeat)
        for group in plan.runs
        for repeat in range(1, group.repeats + 1)
        for sentence_id in group.sentences
        for recipe_id in group.recipes
    ]
    if len(set(keys)) != len(keys):
        raise PlanError("the plan names the same sentence and recipe twice")
    return keys
