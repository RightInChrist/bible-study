/**
 * Per-sentence Compare tab: every reading on the sentence in a grid of
 * listener columns and model rows, with filters, a base-reading word
 * difference and links to the Rank page.
 */
import { Fragment, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { useSentenceReadings } from "../api/hooks";
import type {
  SentenceReading,
  SentenceReadingsResponse,
} from "../api/types";
import { AuthOnly } from "../components/AuthOnly";
import { ChapterNav } from "../components/ChapterNav";
import { diffWords } from "../lib/wordDiff";

interface ParsedId {
  chapter: number | null;
  raw: string;
}

function parseSentenceId(id: string | undefined): ParsedId {
  if (!id) return { chapter: null, raw: "" };
  const match = /^mat-(\d+)-(\d+)$/.exec(id);
  if (!match) return { chapter: null, raw: id };
  const chapter = Number.parseInt(match[1] ?? "0", 10);
  if (!Number.isInteger(chapter) || chapter < 1 || chapter > 28) {
    return { chapter: null, raw: id };
  }
  return { chapter, raw: id };
}

export function ComparePage() {
  return (
    <AuthOnly>
      <ComparePageRoute />
    </AuthOnly>
  );
}

function ComparePageRoute() {
  const { id } = useParams<{ id: string }>();
  const parsed = parseSentenceId(id);
  const query = useSentenceReadings(parsed.raw || null);

  if (parsed.chapter === null) {
    return (
      <div className="error-block" role="alert">
        <span className="error-block__code">invalid_sentence_id</span>
        <strong>Sentence ID {parsed.raw || "(empty)"} is malformed.</strong>
        <p>
          Expected the canonical form <code>mat-{"{chapter}-{ordinal}"}</code>.
        </p>
      </div>
    );
  }

  if (query.isError && query.error instanceof ApiError && query.error.status === 404) {
    return (
      <div className="error-block" role="alert">
        <span className="error-block__code">
          {query.error.body?.code ?? "sentence_not_found"}
        </span>
        <strong>
          Sentence <code>{parsed.raw}</code> is not in the current fixture set.
        </strong>
        <p>{query.error.body?.message ?? "It may have been removed."}</p>
      </div>
    );
  }

  if (query.isError) {
    const body = query.error instanceof ApiError ? query.error.body : null;
    return (
      <div className="error-block" role="alert">
        <span className="error-block__code">{body?.code ?? "network_error"}</span>
        <strong>Couldn't load readings.</strong>
        <p>{body?.message ?? "The local API may be offline."}</p>
      </div>
    );
  }

  if (query.isLoading || !query.data) {
    return (
      <div className="compare-page" data-testid="compare-page">
        <ChapterNav chapter={parsed.chapter} />
        <div className="empty-block" data-testid="compare-loading">
          Loading compare view…
        </div>
      </div>
    );
  }

  const data = query.data;
  if (data.readings.length === 0) {
    return (
      <div className="compare-page" data-testid="compare-page">
        <ChapterNav chapter={parsed.chapter} />
        <GreekHeader data={data} />
        <div className="empty-block" data-testid="compare-empty">
          No readings for this sentence yet.
        </div>
      </div>
    );
  }

  return (
    <div className="compare-page" data-testid="compare-page">
      <ChapterNav chapter={parsed.chapter} />
      <GreekHeader data={data} />
      <CompareView key={data.sentence_id} sentenceId={data.sentence_id} data={data} />
    </div>
  );
}

function GreekHeader({ data }: { data: SentenceReadingsResponse }) {
  return (
    <div className="compare-reference" data-testid="compare-greek">
      <div className="compare-reference__meta">
        <strong className="compare-reference__verse">{data.verse_label}</strong>{" "}
        <span className="compare-reference__id">{data.sentence_id}</span>
      </div>
      <div className="compare-reference__greek sentence-row__greek">
        {data.text_sblgnt}
      </div>
    </div>
  );
}

function toggleValue(values: string[], value: string): string[] {
  return values.includes(value)
    ? values.filter((v) => v !== value)
    : [...values, value];
}

interface CompareViewProps {
  sentenceId: string;
  data: SentenceReadingsResponse;
}

function CompareView({ sentenceId, data }: CompareViewProps) {
  const [selectedRecipes, setSelectedRecipes] = useState<string[]>(() =>
    data.recipes.map((r) => r.id),
  );
  const [selectedModels, setSelectedModels] = useState<string[]>(
    () => data.models,
  );
  const [selectedListeners, setSelectedListeners] = useState<string[]>(
    () => data.listeners,
  );
  const [baseId, setBaseId] = useState<string | null>(null);

  const visible = useMemo(
    () =>
      data.readings.filter(
        (r) =>
          selectedRecipes.includes(r.recipe.id) &&
          selectedModels.includes(r.recipe.model) &&
          selectedListeners.includes(r.recipe.listener ?? ""),
      ),
    [data.readings, selectedRecipes, selectedModels, selectedListeners],
  );

  const listeners = useMemo(() => {
    const present = data.listeners.filter((listener) =>
      visible.some((r) => (r.recipe.listener ?? "") === listener),
    );
    for (const r of visible) {
      const listener = r.recipe.listener ?? "";
      if (!present.includes(listener)) present.push(listener);
    }
    return present;
  }, [data.listeners, visible]);

  const models = useMemo(() => {
    const present = data.models.filter((model) =>
      visible.some((r) => r.recipe.model === model),
    );
    for (const r of visible) {
      if (!present.includes(r.recipe.model)) present.push(r.recipe.model);
    }
    return present;
  }, [data.models, visible]);

  const baseReading = baseId
    ? data.readings.find((r) => r.id === baseId) ?? null
    : null;

  return (
    <div className="compare-page__body">
      <div className="compare-filters" data-testid="compare-filters">
        <fieldset>
          <legend>Recipe</legend>
          {data.recipes.map((recipe) => (
            <label key={recipe.id}>
              <input
                type="checkbox"
                checked={selectedRecipes.includes(recipe.id)}
                onChange={() =>
                  setSelectedRecipes((prev) => toggleValue(prev, recipe.id))
                }
              />
              {recipe.name}
            </label>
          ))}
        </fieldset>
        <fieldset>
          <legend>Model</legend>
          {data.models.map((model) => (
            <label key={model}>
              <input
                type="checkbox"
                checked={selectedModels.includes(model)}
                onChange={() =>
                  setSelectedModels((prev) => toggleValue(prev, model))
                }
              />
              {model}
            </label>
          ))}
        </fieldset>
        <fieldset>
          <legend>Listener</legend>
          {data.listeners.map((listener) => (
            <label key={listener === "" ? "__no_listener" : listener}>
              <input
                type="checkbox"
                checked={selectedListeners.includes(listener)}
                onChange={() =>
                  setSelectedListeners((prev) => toggleValue(prev, listener))
                }
              />
              {listener === "" ? "no listener" : listener}
            </label>
          ))}
        </fieldset>
      </div>

      {visible.length === 0 ? (
        <div className="empty-block" data-testid="compare-filter-empty">
          No readings match these filters.
        </div>
      ) : (
        <table className="compare-grid" data-testid="compare-grid">
          <thead>
            <tr>
              <th scope="col">model \ listener</th>
              {listeners.map((listener) => (
                <th key={listener === "" ? "__no_listener" : listener} scope="col">
                  {listener === "" ? "no listener" : listener}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model}>
                <th scope="row">{model}</th>
                {listeners.map((listener) => {
                  const cellReadings = visible.filter(
                    (r) =>
                      r.recipe.model === model &&
                      (r.recipe.listener ?? "") === listener,
                  );
                  return (
                    <td
                      key={listener === "" ? "__no_listener" : listener}
                      data-testid={`compare-cell:${model}:${listener}`}
                    >
                      {cellReadings.map((reading) => (
                        <ReadingCard
                          key={reading.id}
                          sentenceId={sentenceId}
                          reading={reading}
                          diffBase={
                            baseReading && baseReading.id !== reading.id
                              ? baseReading.english
                              : null
                          }
                          isBase={baseReading?.id === reading.id}
                          onToggleBase={() =>
                            setBaseId((prev) =>
                              prev === reading.id ? null : reading.id,
                            )
                          }
                        />
                      ))}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

interface ReadingCardProps {
  sentenceId: string;
  reading: SentenceReading;
  diffBase: string | null;
  isBase: boolean;
  onToggleBase: () => void;
}

function ReadingCard({
  sentenceId,
  reading,
  diffBase,
  isBase,
  onToggleBase,
}: ReadingCardProps) {
  const hasFoldout =
    (reading.grounds !== null && reading.grounds !== undefined) ||
    (reading.unsure !== null && reading.unsure !== undefined);
  const canRank = !reading.hidden && reading.legacy_candidate_id == null;
  return (
    <div
      className="compare-reading"
      data-testid={`compare-reading-${reading.id}`}
    >
      <div className="compare-reading__english">
        <ReadingEnglish text={reading.english} base={diffBase} />
      </div>
      {reading.heard_as ? (
        <div className="compare-reading__heard-as" data-testid="compare-heard-as">
          {reading.heard_as}
        </div>
      ) : null}
      {reading.flags.length > 0 ? (
        <div className="compare-reading__flags" data-testid="compare-flags">
          {reading.flags.map((flag) => (
            <span key={flag} className="compare-reading__flag">
              {flag === "maybe_more_than_the_sentence"
                ? "⚠ maybe more than the sentence"
                : flag}
            </span>
          ))}
        </div>
      ) : null}
      {hasFoldout ? (
        <details className="compare-reading__details" data-testid="compare-details">
          <summary>Grounds &amp; unsure</summary>
          {reading.grounds ? (
            <div className="candidate-list__section">
              <div className="candidate-list__section-label">Grounds</div>
              <div className="candidate-list__section-body">{reading.grounds}</div>
            </div>
          ) : null}
          {reading.unsure ? (
            <div className="candidate-list__section">
              <div className="candidate-list__section-label">Unsure</div>
              <div className="candidate-list__section-body">{reading.unsure}</div>
            </div>
          ) : null}
        </details>
      ) : null}
      <div className="compare-reading__meta">
        <span className="compare-reading__recipe">{reading.recipe.name}</span>
        {" · "}
        <time dateTime={reading.generated_at}>{reading.generated_at}</time>
        {reading.recipe.prompt_id ? (
          <>
            {" · "}
            <span className="compare-reading__prompt">{reading.recipe.prompt_id}</span>
          </>
        ) : null}
        {reading.model_ran !== reading.recipe.model ? (
          <>
            {" · "}
            <span className="compare-reading__model-ran">
              model ran {reading.model_ran}
            </span>
          </>
        ) : null}
      </div>
      {reading.hidden ? (
        <span className="compare-reading__mark" data-testid="compare-hidden-mark">
          hidden on Rank
        </span>
      ) : null}
      {reading.legacy_candidate_id != null ? (
        <span className="compare-reading__mark" data-testid="compare-legacy-mark">
          also a candidate
        </span>
      ) : null}
      <div className="compare-reading__actions">
        <button
          type="button"
          className="compare-reading__base-btn"
          aria-pressed={isBase}
          onClick={onToggleBase}
          data-testid={`use-as-base-${reading.id}`}
        >
          use as base
        </button>
        {canRank ? (
          <Link
            to={`/sentence/${sentenceId}/rank`}
            className="compare-reading__rank-link"
            data-testid="compare-rank-link"
          >
            rank this
          </Link>
        ) : null}
      </div>
    </div>
  );
}

function ReadingEnglish({ text, base }: { text: string; base: string | null }) {
  if (base === null) {
    return <span data-testid="compare-english">{text}</span>;
  }
  const words = diffWords(text, base);
  return (
    <span data-testid="compare-english">
      {words.map((word, index) => (
        <Fragment key={index}>
          {word.differs ? <mark>{word.text}</mark> : word.text}
          {index < words.length - 1 ? " " : ""}
        </Fragment>
      ))}
    </span>
  );
}
