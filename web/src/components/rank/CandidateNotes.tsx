/**
 * The folded "Notes" under a Claude candidate's English: the hypothesis,
 * cultural notes, intertexts and so on. Renders nothing for plain text.
 *
 * It sits inside draggable cards, so a press that starts here must not
 * drag the card. The card reads `suppressDragRef` in its dragstart.
 */
import type { MutableRefObject } from "react";

import type { AvailableCandidate } from "../../api/types";
import { parseStructured } from "../../candidates/parseStructured";
import { hasStructuredSections, StructuredCandidate } from "../StructuredCandidate";
import { hasReadingNotes, ReadingNotes } from "./ReadingNotes";

interface Props {
  card: AvailableCandidate;
  suppressDragRef: MutableRefObject<boolean>;
}

export function CandidateNotes({ card, suppressDragRef }: Props) {
  let body: React.ReactNode = null;
  if (card.kind === "claude") {
    const structured = parseStructured(card.candidate.candidate_text);
    if (!structured || !hasStructuredSections(structured)) return null;
    body = <StructuredCandidate candidate={structured} showEnglish={false} />;
  } else if (card.kind === "reading") {
    if (!hasReadingNotes(card.body)) return null;
    body = <ReadingNotes body={card.body} />;
  } else {
    return null;
  }
  return (
    <details
      className="rank-card__notes"
      data-testid="rank-card__notes"
      onMouseDown={() => {
        suppressDragRef.current = true;
        window.addEventListener(
          "mouseup",
          () => {
            suppressDragRef.current = false;
          },
          { once: true },
        );
      }}
    >
      <summary
        className="rank-card__notes-summary"
        data-testid="rank-card__notes-summary"
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") e.stopPropagation();
        }}
      >
        Notes
      </summary>
      {body}
    </details>
  );
}
