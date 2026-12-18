import type { CandidateResponseRef } from "../../api/types";
import { candidateResponseRefLabel } from "./reading";

export interface TieBreakOption {
  key: string;
  ref: CandidateResponseRef;
  label: string;
  text: string;
}

export interface TieBreakResultView {
  winner: CandidateResponseRef;
  tiedAgainst: CandidateResponseRef[];
  resolvedAt: string;
}

interface Props {
  options: TieBreakOption[];
  result: TieBreakResultView | null;
  busy: boolean;
  canChoose: boolean;
  onChoose(ref: CandidateResponseRef): void;
}

export function TieBreakControl({
  options,
  result,
  busy,
  canChoose,
  onChoose,
}: Props) {
  if (options.length < 2 && result === null) return null;
  const winnerText =
    result && result.winner.kind === "reading" ? result.winner.english : null;
  return (
    <section
      className="rank-tiebreak"
      data-testid="tie-break-control"
      aria-label="Rank 1 tie"
    >
      {result ? (
        <div
          className="rank-tiebreak__result"
          data-testid="tie-break-result"
          role="status"
        >
          Tie broken — winner: {candidateResponseRefLabel(result.winner)}
          {winnerText ? <div>{winnerText}</div> : null}
        </div>
      ) : null}
      {options.length >= 2 ? (
        <>
          <h2 className="rank-tiebreak__title">Tie at rank 1</h2>
          {!canChoose ? (
            <p className="rank-tiebreak__hint" data-testid="tie-break-hint">
              Save the ranking first, then pick the winner.
            </p>
          ) : null}
          <ul className="rank-tiebreak__options">
            {options.map((option) => (
              <li
                key={option.key}
                className="rank-tiebreak__option"
                data-testid="tie-break-option"
                data-candidate-kind={option.ref.kind}
              >
                <div className="rank-tiebreak__option-text">{option.text}</div>
                <div className="rank-tiebreak__option-label">{option.label}</div>
                <button
                  type="button"
                  className="rank-card__action"
                  data-testid="tie-break-winner"
                  disabled={busy || !canChoose}
                  aria-label={`Choose ${option.label} as tie-break winner`}
                  onClick={() => onChoose(option.ref)}
                >
                  choose as winner
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
