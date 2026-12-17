import { useState } from "react";

import type { OrphanSentence } from "../../api/types";
import type { SentenceChoice } from "./orphanChoices";
import { describeDelete, sentenceReasonText } from "./orphanText";
import { WorkDependents } from "./WorkDependents";

interface Props {
  orphan: OrphanSentence;
  choice: SentenceChoice | undefined;
  needsRechoose?: boolean;
  onChange: (choice: SentenceChoice) => void;
}

export function SentenceOrphanRow({
  orphan,
  choice,
  needsRechoose = false,
  onChange,
}: Props) {
  const id = orphan.sentence_id_old;
  const [typedTarget, setTypedTarget] = useState("");

  const selectedAlternative =
    choice?.action === "remap" && orphan.alternatives.includes(choice.to)
      ? choice.to
      : "";

  const typedField = (
    <div className="orphan-row__typed">
      <label className="orphan-row__field">
        Or type a sentence id:{" "}
        <input
          type="text"
          value={typedTarget}
          onChange={(event) => setTypedTarget(event.target.value)}
          data-testid={`target-input-${id}`}
        />
      </label>{" "}
      <button
        type="button"
        disabled={typedTarget.trim().length === 0}
        onClick={() => onChange({ action: "remap", to: typedTarget.trim() })}
        data-testid={`use-typed-${id}`}
      >
        Move to this id
      </button>
    </div>
  );

  return (
    <li className="orphan-row" data-testid={`sentence-orphan-${id}`}>
      <div className="orphan-row__meta">
        <code>{id}</code>
        <span className="orphan-row__reason">
          {sentenceReasonText(orphan.reason)}
        </span>
      </div>

      {needsRechoose ? (
        <div
          className="orphan-row__rechoose"
          data-testid={`rechoose-${id}`}
        >
          This row changed since you chose, so choose again.
        </div>
      ) : null}

      <div className="orphan-row__ids">
        {orphan.aligned_old.join(", ")} →{" "}
        {orphan.aligned_new.length > 0
          ? orphan.aligned_new.join(", ")
          : "no aligned sentence"}
      </div>

      <div className="orphan-row__greek">
        <div>
          <div className="orphan-row__label">Old Greek</div>
          <div lang="grc" data-testid={`old-greek-${id}`}>
            {orphan.old_text}
          </div>
        </div>
        <div>
          <div className="orphan-row__label">New Greek</div>
          {orphan.new_texts.length > 0 ? (
            orphan.new_texts.map((text, index) => (
              <div
                key={`${id}-new-${index}`}
                lang="grc"
                data-testid={`new-greek-${id}-${index}`}
              >
                {text}
              </div>
            ))
          ) : (
            <em>There is no aligned new Greek sentence.</em>
          )}
        </div>
      </div>

      <WorkDependents dependents={orphan.dependents} />

      <div className="orphan-row__choice-status" data-testid={`choice-status-${id}`}>
        {choice === undefined
          ? "No choice yet."
          : choice.action === "delete"
            ? "Chosen: delete this sentence's work."
            : `Chosen: move to ${choice.to}.`}
      </div>

      {orphan.suggested_target !== null ? (
        <div className="orphan-row__suggested">
          <span>
            Suggested: <code>{orphan.suggested_target}</code>
          </span>{" "}
          <button
            type="button"
            onClick={() =>
              onChange({
                action: "remap",
                to: orphan.suggested_target as string,
              })
            }
            data-testid={`use-suggested-${id}`}
          >
            Move to {orphan.suggested_target}
          </button>
        </div>
      ) : (
        <div className="orphan-row__suggested">No suggested target.</div>
      )}

      {orphan.alternatives.length > 0 ? (
        <label className="orphan-row__field">
          Or choose an alternative:{" "}
          <select
            value={selectedAlternative}
            onChange={(event) => {
              if (event.target.value === "") return;
              onChange({ action: "remap", to: event.target.value });
            }}
            data-testid={`alternatives-${id}`}
          >
            <option value="">choose…</option>
            {orphan.alternatives.map((alternative) => (
              <option key={alternative} value={alternative}>
                {alternative}
              </option>
            ))}
          </select>
        </label>
      ) : null}

      {orphan.suggested_target !== null ? (
        <details className="orphan-row__more">
          <summary>Choose another sentence</summary>
          {typedField}
        </details>
      ) : (
        typedField
      )}

      <div className="orphan-row__actions">
        <button
          type="button"
          className="orphan-row__delete-button"
          aria-pressed={choice?.action === "delete"}
          onClick={() => onChange({ action: "delete" })}
          data-testid={`delete-${id}`}
        >
          Delete this sentence's work
        </button>
      </div>

      {choice?.action === "delete" ? (
        <div className="orphan-row__delete-detail" data-testid={`delete-detail-${id}`}>
          {describeDelete(orphan)}
        </div>
      ) : null}
    </li>
  );
}
