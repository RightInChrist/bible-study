/**
 * Orphan resolution page (plan §4D-ii/iii, D4).
 *
 * One row per orphaned sentence and range, no default choices, plain-word
 * reasons, exact delete descriptions, and an informational Greek-changes
 * section. The page also shows the reimport result after success.
 */
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";

import type {
  OrphanSummary,
  ReimportResponse,
} from "../api/types";
import { useReimport } from "../api/hooks";
import { AuthOnly } from "../components/AuthOnly";
import { GreekChangesSection } from "../components/orphan/GreekChangesSection";
import {
  acceptAllSuggested,
  allOrphansChosen,
  buildReimportRequest,
  rangeChoicesToRechoose,
  retainRangeChoices,
  retainSentenceChoices,
  sentenceChoicesToRechoose,
  type RangeChoice,
  type RangeChoiceMap,
  type SentenceChoice,
  type SentenceChoiceMap,
} from "../components/orphan/orphanChoices";
import {
  describeReimportError,
  type OrphanErrorDisplay,
} from "../components/orphan/orphanErrors";
import { RangeOrphanRow } from "../components/orphan/RangeOrphanRow";
import { ReimportResultPanel } from "../components/orphan/ReimportResultPanel";
import { hasGreekChanges } from "../components/orphan/reimportResult";
import { SentenceOrphanRow } from "../components/orphan/SentenceOrphanRow";
import { orphanIntroText } from "../components/orphan/orphanText";

interface OrphanResolutionLocationState {
  orphanSummary?: OrphanSummary;
  reimportResult?: ReimportResponse;
  focusSection?: string;
}

function OrphanResolutionInner() {
  const location = useLocation();
  const reimport = useReimport();
  const locationState = (location.state ?? {}) as OrphanResolutionLocationState;

  const [summary, setSummary] = useState<OrphanSummary | null>(
    locationState.orphanSummary ?? null,
  );
  const [result, setResult] = useState<ReimportResponse | null>(
    locationState.reimportResult ?? null,
  );
  const [sentenceChoices, setSentenceChoices] = useState<SentenceChoiceMap>({});
  const [rangeChoices, setRangeChoices] = useState<RangeChoiceMap>({});
  const [rechooseSentenceIds, setRechooseSentenceIds] = useState<Set<string>>(
    new Set(),
  );
  const [rechooseRangeKeys, setRechooseRangeKeys] = useState<Set<string>>(
    new Set(),
  );
  const [errorInfo, setErrorInfo] = useState<OrphanErrorDisplay | null>(null);

  useEffect(() => {
    if (result === null) return;
    if (locationState.focusSection !== "greek-changes" && !hasGreekChanges(result)) {
      return;
    }
    const section = document.getElementById("greek-changes");
    if (section !== null && typeof section.scrollIntoView === "function") {
      section.scrollIntoView({ behavior: "smooth" });
    }
  }, [result, locationState.focusSection]);

  if (summary === null && result === null) {
    return (
      <div className="orphan-page" data-testid="orphan-page-empty">
        <h1>Work affected by the new Greek text</h1>
        <div className="empty-block">
          Nothing is waiting for a choice. If a re-import would affect saved work, it shows up here.
        </div>
      </div>
    );
  }

  const onApply = (): void => {
    if (summary === null) return;
    const oldSummary = summary;
    setErrorInfo(null);
    const request = buildReimportRequest(summary, sentenceChoices, rangeChoices);
    reimport.mutate(request, {
      onSuccess: (data: ReimportResponse) => {
        setResult(data);
        setSummary(null);
        setSentenceChoices({});
        setRangeChoices({});
        setRechooseSentenceIds(new Set());
        setRechooseRangeKeys(new Set());
      },
      onError: (err: Error) => {
        const info = describeReimportError(err);
        if (info.freshSummary !== null) {
          const fresh = info.freshSummary;
          const droppedSentenceIds = sentenceChoicesToRechoose(
            sentenceChoices,
            oldSummary,
            fresh,
          );
          const droppedRangeKeys = rangeChoicesToRechoose(
            rangeChoices,
            oldSummary,
            fresh,
          );
          setSummary(fresh);
          setSentenceChoices(
            retainSentenceChoices(sentenceChoices, oldSummary, fresh),
          );
          setRangeChoices(
            retainRangeChoices(rangeChoices, oldSummary, fresh),
          );
          setRechooseSentenceIds(new Set(droppedSentenceIds));
          setRechooseRangeKeys(new Set(droppedRangeKeys));
          const droppedCount =
            droppedSentenceIds.length + droppedRangeKeys.length;
          const countMessage = `${droppedCount} ${
            droppedCount === 1 ? "row needs" : "rows need"
          } choosing again.`;
          setErrorInfo({ ...info, message: `${info.message} ${countMessage}` });
          return;
        }
        setErrorInfo(info);
      },
    });
  };

  const allChosen =
    summary === null
      ? false
      : allOrphansChosen(summary, sentenceChoices, rangeChoices);

  const canAcceptSuggested =
    summary !== null &&
    summary.orphan_sentences.some(
      (orphan) =>
        orphan.suggested_target !== null &&
        sentenceChoices[orphan.sentence_id_old] === undefined,
    );

  return (
    <div className="orphan-page" data-testid="orphan-page">
      <h1>Work affected by the new Greek text</h1>

      {errorInfo !== null ? (
        <div className="error-block" role="alert" data-testid="orphan-error">
          <span>{errorInfo.message}</span>
          {errorInfo.backupPath !== null ? (
            <div data-testid="orphan-backup-path">
              Backup: <code>{errorInfo.backupPath}</code>
            </div>
          ) : null}
        </div>
      ) : null}

      {result !== null ? (
        <>
          <ReimportResultPanel result={result} />
          <GreekChangesSection
            cosmeticChanges={result.cosmetic_changes ?? []}
            remapTextChanges={result.remap_text_changes ?? []}
          />
        </>
      ) : null}

      {summary !== null ? (
        <>
          <p data-testid="orphan-intro">{orphanIntroText(summary)}</p>

          <div className="orphan-page__toolbar">
            <button
              type="button"
              disabled={!canAcceptSuggested}
              onClick={() =>
                setSentenceChoices((previous) =>
                  acceptAllSuggested(summary, previous),
                )
              }
              data-testid="orphan-accept-suggested"
            >
              Accept all suggested moves
            </button>
          </div>

          {summary.orphan_sentences.length > 0 ? (
            <section data-testid="orphan-sentences">
              <h2>Sentences ({summary.orphan_sentences.length})</h2>
              <ul className="orphan-list">
                {summary.orphan_sentences.map((orphan) => (
                  <SentenceOrphanRow
                    key={orphan.sentence_id_old}
                    orphan={orphan}
                    choice={sentenceChoices[orphan.sentence_id_old]}
                    needsRechoose={rechooseSentenceIds.has(
                      orphan.sentence_id_old,
                    )}
                    onChange={(choice: SentenceChoice) => {
                      setSentenceChoices((previous) => ({
                        ...previous,
                        [orphan.sentence_id_old]: choice,
                      }));
                      setRechooseSentenceIds((previous) => {
                        const next = new Set(previous);
                        next.delete(orphan.sentence_id_old);
                        return next;
                      });
                    }}
                  />
                ))}
              </ul>
            </section>
          ) : null}

          {summary.orphan_ranges.length > 0 ? (
            <section data-testid="orphan-ranges">
              <h2>Ranges ({summary.orphan_ranges.length})</h2>
              <ul className="orphan-list">
                {summary.orphan_ranges.map((orphan) => (
                  <RangeOrphanRow
                    key={orphan.range_key}
                    orphan={orphan}
                    choice={rangeChoices[orphan.range_key]}
                    needsRechoose={rechooseRangeKeys.has(orphan.range_key)}
                    onChange={(choice: RangeChoice) => {
                      setRangeChoices((previous) => ({
                        ...previous,
                        [orphan.range_key]: choice,
                      }));
                      setRechooseRangeKeys((previous) => {
                        const next = new Set(previous);
                        next.delete(orphan.range_key);
                        return next;
                      });
                    }}
                  />
                ))}
              </ul>
            </section>
          ) : null}

          <GreekChangesSection
            cosmeticChanges={summary.cosmetic_changes}
          />

          <div className="orphan-page__actions">
            <button
              type="button"
              onClick={onApply}
              disabled={reimport.isPending || !allChosen}
              data-testid="orphan-apply"
            >
              {reimport.isPending ? "Applying…" : "Apply and re-import"}
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}

export function OrphanResolutionPage() {
  return (
    <AuthOnly>
      <OrphanResolutionInner />
    </AuthOnly>
  );
}
