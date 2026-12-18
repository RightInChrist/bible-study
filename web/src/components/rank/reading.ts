import type {
  CandidateRef,
  CandidateResponseRef,
  ReadingBody,
  ReadingCandidateCard,
  ReadingCandidateResponseRef,
  ReadingRecipeInfo,
} from "../../api/types";

function nonEmptyString(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

function recipeFromRef(
  ref: ReadingCandidateResponseRef,
): ReadingRecipeInfo | null {
  const recipe = ref.recipe ?? null;
  const id = nonEmptyString(ref.recipe_id) ?? nonEmptyString(recipe?.id);
  const name = nonEmptyString(ref.recipe_name) ?? nonEmptyString(recipe?.name);
  const harness = nonEmptyString(ref.harness) ?? nonEmptyString(recipe?.harness);
  const model = nonEmptyString(ref.model) ?? nonEmptyString(recipe?.model);
  const effortValue =
    typeof ref.effort === "string"
      ? ref.effort
      : typeof recipe?.effort === "string"
        ? recipe.effort
        : null;
  if (
    id === null ||
    name === null ||
    harness === null ||
    model === null ||
    effortValue === null
  ) {
    return null;
  }
  return {
    id,
    name,
    harness,
    model,
    effort: effortValue,
    listener: ref.listener ?? recipe?.listener ?? null,
  };
}

export function readingCardFromRef(
  ref: ReadingCandidateResponseRef,
): ReadingCandidateCard | null {
  const recipe = recipeFromRef(ref);
  const english = ref.english;
  const generatedAt = nonEmptyString(ref.generated_at);
  const modelRan = nonEmptyString(ref.model_ran);
  if (
    recipe === null ||
    typeof english !== "string" ||
    generatedAt === null ||
    modelRan === null
  ) {
    return null;
  }
  return {
    kind: "reading",
    id: nonEmptyString(ref.id) ?? ref.reading_id,
    reading_id: ref.reading_id,
    sentence_id: nonEmptyString(ref.sentence_id) ?? "",
    recipe,
    recipe_id: recipe.id,
    recipe_name: recipe.name,
    harness: recipe.harness,
    model: recipe.model,
    effort: recipe.effort,
    listener: recipe.listener ?? null,
    english,
    body: ref.body ?? {},
    generated_at: generatedAt,
    model_ran: modelRan,
  };
}

export function imaginedListenerText(
  listener: string | null | undefined,
): string | null {
  return listener ? `Imagined listener: ${listener}` : null;
}

export function modelEffortText(
  harness: string,
  model: string,
  effort: string,
): string {
  return `${harness} · ${model}+${effort}`;
}

export function readingProvenanceText(card: ReadingCandidateCard): string {
  const parts: string[] = [
    "reading",
    card.recipe_name,
  ];
  const listenerLabel = imaginedListenerText(card.listener);
  if (listenerLabel) {
    parts.push(listenerLabel);
  }
  parts.push(modelEffortText(card.harness, card.model, card.effort));
  parts.push(`model ran ${card.model_ran}`);
  parts.push(card.generated_at);
  return parts.join(" · ");
}

export function readingHasFlag(body: ReadingBody | null | undefined): boolean {
  if (!body) return false;
  const value: unknown = body.maybe_more_than_the_sentence;
  return value === true || (typeof value === "string" && value.length > 0);
}

export function readingFlagText(): string {
  return "⚠ maybe more than the sentence";
}

export function candidateResponseRefLabel(ref: CandidateResponseRef): string {
  if (ref.kind === "translation") {
    return `${ref.name} · ${ref.verse_range}`;
  }
  if (ref.kind === "claude") {
    return `claude · candidate ${ref.candidate_id}`;
  }
  const recipeName =
    nonEmptyString(ref.recipe_name) ??
    nonEmptyString(ref.recipe?.name) ??
    nonEmptyString(ref.recipe_id) ??
    ref.reading_id;
  return `reading · ${recipeName}`;
}

export function toRequestCandidateRef(ref: CandidateResponseRef): CandidateRef {
  if (ref.kind === "translation") {
    return {
      kind: "translation",
      name: ref.name,
      verse_range: ref.verse_range,
    };
  }
  if (ref.kind === "claude") {
    return { kind: "claude", candidate_id: ref.candidate_id };
  }
  return { kind: "reading", reading_id: ref.reading_id };
}
