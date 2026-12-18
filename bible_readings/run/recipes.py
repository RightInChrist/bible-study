"""Load a recipe and its prompt from a readings root that passed `check`."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from api.claude.prompts import load_prompt
from api.claude.schemas import StylePrompt
from api.claude.sources import validate_compatibility
from api.errors import DomainError
from bible_readings.run.errors import SetupError
from bible_readings.schema import Recipe, json_file_bytes


@dataclass(frozen=True)
class LoadedRecipe:
    id: str
    recipe: Recipe
    prompt: StylePrompt


def load_recipe(root: Path, recipe_id: str) -> LoadedRecipe:
    path = root / "recipes" / f"{recipe_id}.json"
    if not path.is_file():
        raise SetupError(f"recipe {recipe_id} is not in {root / 'recipes'}")
    raw = path.read_bytes()
    recipe = Recipe.model_validate_json(raw)
    # ReadingStore.add writes the recipe again and refuses other bytes. Find
    # that out now, not after a model call.
    if raw != json_file_bytes(recipe):
        raise SetupError(f"{path} is not formatted as the store writes it")
    try:
        prompt = load_prompt(root / "prompts" / f"{recipe.prompt_id}.md")
        validate_compatibility(prompt, recipe.source_set_id)
    except ValueError as exc:
        raise SetupError(f"prompt {recipe.prompt_id}: {exc}") from exc
    except DomainError as exc:
        raise SetupError(f"recipe {recipe_id}: {exc.message}") from exc
    if prompt.version != recipe.prompt_id:
        raise SetupError(
            f"prompt {recipe.prompt_id} calls itself {prompt.version!r}"
        )
    if prompt.output_format != "json":
        raise SetupError(f"prompt {recipe.prompt_id} doesn't ask for JSON")
    return LoadedRecipe(recipe_id, recipe, prompt)
