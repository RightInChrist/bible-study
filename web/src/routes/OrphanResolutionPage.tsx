/**
 * Orphan resolution page. Minimal part-2 surface for the new reimport
 * contract; part 3 rewrites this page for the full orphan UI.
 */
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import type {
  OrphanRange,
  OrphanSentence,
  OrphanSummary,
  RangeDisposition,
  SentenceDisposition,
} from "../api/types";
import { ApiError } from "../api/client";
import { useReimport } from "../api/hooks";
import { AuthOnly } from "../components/AuthOnly";

interface OrphanResolutionLocationState {
  orphanSummary?: OrphanSummary;
}

type SentenceChoice = "delete" | "remap";
type RangeChoice = "reject" | "follow_source" | "keep_overlay";

function OrphanResolutionInner() {
  const location = useLocation();
  const navigate = useNavigate();
  const reimport = useReimport();
  const state = (location.state ?? {}) as OrphanResolutionLocationState;
  const summary = state.orphanSummary ?? null;

  const [sentenceChoices, setSentenceChoices] = useState<
    Record<string, SentenceChoice>
  >({});
  const [rangeChoices, setRangeChoices] = useState<Record<string, RangeChoice>>(
    {},
  );
  const [errorBlock, setErrorBlock] = useState<string | null>(null);

  if (summary === null) {
    return (
      <div className="orphan-page" data-testid="orphan-page-empty">
        <h1>Orphan resolution</h1>
        <div className="empty-block">
          No pending orphans. Trigger a re-import from the status pill to refresh.
        </div>
      </div>
    );
  }

  const onApply = (): void => {
    setErrorBlock(null);
    const sentence_dispositions: Record<string, SentenceDisposition> = {};
    for (const orphan of summary.orphan_sentences) {
      const choice = sentenceChoices[orphan.sentence_id_old];
      if (choice === "delete") {
        sentence_dispositions[orphan.sentence_id_old] = { action: "delete" };
      } else if (choice === "remap" && orphan.suggested_target) {
        sentence_dispositions[orphan.sentence_id_old] = {
          action: "remap",
          to: orphan.suggested_target,
        };
      }
    }
    const range_dispositions: Record<string, RangeDisposition> = {};
    for (const orphan of summary.orphan_ranges) {
      const choice = rangeChoices[orphan.range_key];
      if (choice) {
        range_dispositions[orphan.range_key] = { action: choice };
      }
    }
    reimport.mutate(
      {
        force: true,
        orphan_fingerprint: summary.fingerprint,
        sentence_dispositions,
        range_dispositions,
      },
      {
        onSuccess: () => {
          navigate("/chapter/1");
        },
        onError: (err: Error) => {
          if (err instanceof ApiError && err.body) {
            setErrorBlock(`${err.body.code}: ${err.body.message}`);
            return;
          }
          setErrorBlock(err.message);
        },
      },
    );
  };

  const allChosen =
    summary.orphan_sentences.every(
      (orphan) => sentenceChoices[orphan.sentence_id_old] !== undefined,
    ) &&
    summary.orphan_ranges.every(
      (orphan) => rangeChoices[orphan.range_key] !== undefined,
    );

  return (
    <div className="orphan-page" data-testid="orphan-page">
      <h1>Orphan resolution</h1>
      <p>
        {summary.total} orphan(s) reference sentences that the new fixture set
        would remove or change. Pick a disposition for each, then click
        <strong> Apply</strong>.
      </p>

      {summary.orphan_sentences.length > 0 ? (
        <section data-testid="orphan-sentences">
          <h2>Sentences ({summary.orphan_sentences.length})</h2>
          <ul className="orphan-list">
            {summary.orphan_sentences.map((orphan) => (
              <SentenceRow
                key={orphan.sentence_id_old}
                orphan={orphan}
                choice={sentenceChoices[orphan.sentence_id_old]}
                onChange={(choice) =>
                  setSentenceChoices((prev) => ({
                    ...prev,
                    [orphan.sentence_id_old]: choice,
                  }))
                }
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
              <RangeRow
                key={orphan.range_key}
                orphan={orphan}
                choice={rangeChoices[orphan.range_key]}
                onChange={(choice) =>
                  setRangeChoices((prev) => ({
                    ...prev,
                    [orphan.range_key]: choice,
                  }))
                }
              />
            ))}
          </ul>
        </section>
      ) : null}

      {summary.cosmetic_changes.length > 0 ? (
        <section data-testid="orphan-cosmetic">
          <h2>Cosmetic changes ({summary.cosmetic_changes.length})</h2>
          <ul className="orphan-list">
            {summary.cosmetic_changes.map((change) => (
              <li key={`${change.sentence_id_old}-${change.sentence_id}`}>
                <code>{change.sentence_id}</code>: {change.old_text} →{" "}
                {change.new_text}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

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

      {errorBlock !== null ? (
        <div className="error-block" role="alert" data-testid="orphan-error">
          {errorBlock}
        </div>
      ) : null}
    </div>
  );
}

interface SentenceRowProps {
  orphan: OrphanSentence;
  choice: SentenceChoice | undefined;
  onChange: (choice: SentenceChoice) => void;
}

function SentenceRow({ orphan, choice, onChange }: SentenceRowProps) {
  return (
    <li className="orphan-row">
      <div className="orphan-row__meta">
        <code>{orphan.sentence_id_old}</code> · {orphan.reason}
      </div>
      <div className="orphan-row__excerpt">{orphan.old_text}</div>
      <select
        value={choice ?? ""}
        onChange={(e) => onChange(e.target.value as SentenceChoice)}
        data-testid={`disposition-${orphan.sentence_id_old}`}
      >
        <option value="" disabled>
          choose…
        </option>
        <option value="delete">delete</option>
        {orphan.suggested_target ? (
          <option value="remap">remap → {orphan.suggested_target}</option>
        ) : null}
      </select>
    </li>
  );
}

interface RangeRowProps {
  orphan: OrphanRange;
  choice: RangeChoice | undefined;
  onChange: (choice: RangeChoice) => void;
}

function RangeRow({ orphan, choice, onChange }: RangeRowProps) {
  return (
    <li className="orphan-row">
      <div className="orphan-row__meta">
        <code>{orphan.range_key}</code> · {orphan.reason}
      </div>
      <select
        value={choice ?? ""}
        onChange={(e) => onChange(e.target.value as RangeChoice)}
        data-testid={`disposition-${orphan.range_key}`}
      >
        <option value="" disabled>
          choose…
        </option>
        {orphan.reason === "source_range_removed" ? (
          <option value="reject">reject</option>
        ) : (
          <>
            <option value="follow_source">follow_source</option>
            <option value="keep_overlay">keep_overlay</option>
          </>
        )}
      </select>
    </li>
  );
}

export function OrphanResolutionPage() {
  return (
    <AuthOnly>
      <OrphanResolutionInner />
    </AuthOnly>
  );
}
