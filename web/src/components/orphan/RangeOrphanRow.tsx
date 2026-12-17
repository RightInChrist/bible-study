import type { OrphanRange } from "../../api/types";
import type { RangeChoice } from "./orphanChoices";
import { boundsText, rangeReasonText } from "./orphanText";

interface Props {
  orphan: OrphanRange;
  choice: RangeChoice | undefined;
  needsRechoose?: boolean;
  onChange: (choice: RangeChoice) => void;
}

export function RangeOrphanRow({
  orphan,
  choice,
  needsRechoose = false,
  onChange,
}: Props) {
  const key = orphan.range_key;
  const bounds = boundsText(orphan);
  const head =
    orphan.head_overlay_id === null
      ? "No overlay chain exists for this range."
      : `Overlay #${orphan.head_overlay_id} is ${orphan.head_rejected ? "rejected" : "active"}.`;

  return (
    <li className="orphan-row" data-testid={`range-orphan-${key}`}>
      <div className="orphan-row__meta">
        <code>{key}</code>
        <span className="orphan-row__reason">
          {rangeReasonText(orphan.reason)}
        </span>
      </div>

      {needsRechoose ? (
        <div
          className="orphan-row__rechoose"
          data-testid={`rechoose-${key}`}
        >
          This row changed since you chose, so choose again.
        </div>
      ) : null}

      <div className="orphan-row__bounds">
        <div>
          <span className="orphan-row__label">Old bounds:</span>{" "}
          {bounds.oldBounds}
        </div>
        <div>
          <span className="orphan-row__label">New bounds:</span>{" "}
          {bounds.newBounds ?? "none (the range was removed)"}
        </div>
        <div>{head}</div>
      </div>

      <div className="orphan-row__choice-status" data-testid={`choice-status-${key}`}>
        {choice === undefined
          ? "No choice yet."
          : choice.action === "reattach"
            ? `Chosen: reattach to ${choice.to_range_key || "(type a range key)"}.`
            : `Chosen: ${rangeChoiceText(choice.action)}.`}
      </div>

      {orphan.reason === "source_range_removed" ? (
        <div className="orphan-row__actions">
          <button
            type="button"
            aria-pressed={choice?.action === "reject"}
            onClick={() => onChange({ action: "reject" })}
            data-testid={`range-reject-${key}`}
          >
            Reject this range
          </button>{" "}
          <button
            type="button"
            aria-pressed={choice?.action === "reattach"}
            onClick={() =>
              onChange({
                action: "reattach",
                to_range_key:
                  choice?.action === "reattach" ? choice.to_range_key : "",
              })
            }
            data-testid={`range-reattach-${key}`}
          >
            Reattach overlays to another range
          </button>
          {choice?.action === "reattach" ? (
            <div className="orphan-row__typed">
              <label className="orphan-row__field">
                Target range key:{" "}
                <input
                  type="text"
                  value={choice.to_range_key}
                  onChange={(event) =>
                    onChange({
                      action: "reattach",
                      to_range_key: event.target.value,
                    })
                  }
                  data-testid={`range-reattach-input-${key}`}
                />
              </label>
            </div>
          ) : null}
          <p className="orphan-row__hint">
            Reject keeps the range and hides its red-letter work; no overlay
            row is deleted.
          </p>
        </div>
      ) : (
        <div className="orphan-row__actions">
          <button
            type="button"
            aria-pressed={choice?.action === "follow_source"}
            onClick={() => onChange({ action: "follow_source" })}
            data-testid={`range-follow-${key}`}
          >
            Follow the new source bounds
          </button>{" "}
          <button
            type="button"
            aria-pressed={choice?.action === "keep_overlay"}
            onClick={() => onChange({ action: "keep_overlay" })}
            data-testid={`range-keep-${key}`}
          >
            Keep the current overlay bounds
          </button>
          <p className="orphan-row__hint">
            Following the source uses the new bounds; keeping the overlay leaves
            the existing bounds winning.
          </p>
        </div>
      )}
    </li>
  );
}

function rangeChoiceText(action: RangeChoice["action"]): string {
  switch (action) {
    case "reject":
      return "reject this range";
    case "follow_source":
      return "follow the new source bounds";
    case "keep_overlay":
      return "keep the current overlay bounds";
    case "reattach":
      return "reattach";
  }
}
