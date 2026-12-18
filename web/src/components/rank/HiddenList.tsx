import type { HiddenCombo, HiddenRecipe } from "../../api/types";

interface Props {
  hiddenCombos: HiddenCombo[];
  hiddenRecipes: HiddenRecipe[];
  busy: boolean;
  onUnhideCombo(combo: HiddenCombo): void;
  onUnhideRecipe(recipe: HiddenRecipe): void;
}

export function comboIdFor(combo: HiddenCombo): string {
  return `${combo.style_prompt_version}|${combo.source_set_id}|${combo.model}`;
}

export function HiddenList({
  hiddenCombos,
  hiddenRecipes,
  busy,
  onUnhideCombo,
  onUnhideRecipe,
}: Props) {
  if (hiddenCombos.length === 0 && hiddenRecipes.length === 0) return null;
  return (
    <section
      className="rank-hidden-list"
      data-testid="hidden-list"
      aria-label="Hidden candidates"
    >
      <h2 className="rank-hidden-list__title">Hidden</h2>
      {hiddenCombos.map((combo) => (
        <div
          key={`combo:${comboIdFor(combo)}`}
          className="rank-hidden-list__item"
          data-testid="hidden-combo"
        >
          <span>
            combo · {combo.style_prompt_version} · {combo.source_set_id} ·{" "}
            {combo.model}
          </span>
          <button
            type="button"
            className="rank-card__action"
            data-testid="hidden-combo__unhide"
            disabled={busy}
            onClick={() => onUnhideCombo(combo)}
          >
            unhide
          </button>
        </div>
      ))}
      {hiddenRecipes.map((recipe) => (
        <div
          key={`recipe:${recipe.recipe_id}`}
          className="rank-hidden-list__item"
          data-testid="hidden-recipe"
        >
          <span>recipe · {recipe.recipe_id}</span>
          <button
            type="button"
            className="rank-card__action"
            data-testid="hidden-recipe__unhide"
            disabled={busy}
            onClick={() => onUnhideRecipe(recipe)}
          >
            unhide
          </button>
        </div>
      ))}
    </section>
  );
}
