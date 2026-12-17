/**
 * Holding list for available candidates that are not in the ranked
 * draft (Designer Flow 5 — Unranked). Cards here do not contribute to
 * the GSV until the user adds them to the ranked list.
 */
import type { AvailableCandidate } from "../../api/types";
import { cardText, ClaudeProvenance } from "./CandidateCard";
import { candidateRefForCard, candidateRefKey } from "./CandidateList";

interface Props {
  cards: AvailableCandidate[];
  onAdd(card: AvailableCandidate): void;
  onDragStart(card: AvailableCandidate): void;
  onDragEnd(): void;
}

export function UnrankedList({
  cards,
  onAdd,
  onDragStart,
  onDragEnd,
}: Props) {
  return (
    <section
      className="rank-unranked"
      data-testid="unranked-list"
      aria-label="Unranked candidates"
    >
      <h2 className="rank-unranked__title">Unranked ({cards.length})</h2>
      <p className="rank-unranked__hint">
        Cards here don't count toward your version.
      </p>
      {cards.map((card) => {
        const refKey = candidateRefKey(candidateRefForCard(card));
        return (
          <div
            key={refKey}
            className="rank-unranked-card"
            data-testid="unranked-card"
            draggable
            onDragStart={(e) => {
              if (e.dataTransfer) {
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", refKey);
              }
              onDragStart(card);
            }}
            onDragEnd={onDragEnd}
          >
            <div className="rank-unranked-card__body">
              <div className="rank-card__text">{cardText(card)}</div>
              {card.kind === "claude" ? (
                <ClaudeProvenance candidate={card.candidate} />
              ) : (
                <div className="rank-card__provenance">
                  {card.name} · {card.verse_range}
                </div>
              )}
            </div>
            <button
              type="button"
              className="rank-card__action"
              data-testid="unranked-card__add"
              onClick={() => onAdd(card)}
            >
              add to ranking
            </button>
          </div>
        );
      })}
    </section>
  );
}
