/**
 * Holding list for available candidates that are not in the ranked
 * draft (Designer Flow 5 — Unranked). Cards here do not contribute to
 * the GSV until the user adds them to the ranked list.
 */
import { useRef } from "react";

import type { AvailableCandidate } from "../../api/types";
import {
  cardText,
  ClaudeProvenance,
  ReadingFlag,
  ReadingProvenance,
} from "./CandidateCard";
import { candidateRefForCard, candidateRefKey } from "./CandidateList";
import { CandidateNotes } from "./CandidateNotes";

interface Props {
  cards: AvailableCandidate[];
  onAdd(card: AvailableCandidate): void;
  onHide(card: AvailableCandidate): void;
  onDragStart(card: AvailableCandidate): void;
  onDragEnd(): void;
}

export function UnrankedList({
  cards,
  onAdd,
  onHide,
  onDragStart,
  onDragEnd,
}: Props) {
  const suppressDragRef = useRef(false);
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
              if (suppressDragRef.current) {
                e.preventDefault();
                return;
              }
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
              {card.kind === "reading" ? <ReadingFlag reading={card} /> : null}
              <CandidateNotes card={card} suppressDragRef={suppressDragRef} />
              {card.kind === "claude" ? (
                <ClaudeProvenance candidate={card.candidate} />
              ) : card.kind === "reading" ? (
                <ReadingProvenance reading={card} />
              ) : (
                <div className="rank-card__provenance">
                  {card.name} · {card.verse_range}
                </div>
              )}
            </div>
            <div className="rank-card__actions">
              <button
                type="button"
                className="rank-card__action"
                data-testid="unranked-card__add"
                onClick={() => onAdd(card)}
              >
                add to ranking
              </button>
              {card.kind === "claude" || card.kind === "reading" ? (
                <button
                  type="button"
                  className="rank-card__action rank-card__action--hide"
                  data-testid="unranked-card__hide"
                  onClick={() => onHide(card)}
                  title={
                    card.kind === "reading"
                      ? "Hide this recipe from this sentence"
                      : "Hide this combo from this sentence"
                  }
                >
                  hide
                </button>
              ) : null}
            </div>
          </div>
        );
      })}
    </section>
  );
}
