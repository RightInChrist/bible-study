/**
 * Display of stored Claude candidates for one sentence (Slice 3a-redo).
 *
 * Read-only — full ranking UI ships later. Each candidate shows the
 * five identity fields (Designer Flow 4 step 6: "shown verbatim in any
 * UI that displays the candidate") plus the candidate text.
 *
 * Structured-JSON candidates (e.g. ``first-century-jewish-v1``) are
 * rendered as a structured view with the cultural-grounding fields
 * surfaced as their own labelled sections. Plain-text candidates
 * (literal/dynamic/plainspoken) keep the simple rendering. We
 * discriminate via ``JSON.parse``-and-shape-check.
 *
 * Rendered alongside the parallel reader cell, NOT inside `<AuthOnly>`:
 * candidates are part of the read surface (the static site shows them
 * too) — only authoring affordances (Generate button, range editor,
 * rank UI) are stripped at static build time.
 */
import { useSentenceCandidates } from "../api/hooks";
import type { CandidateResponse } from "../api/types";
import { parseStructured } from "../candidates/parseStructured";
import { SourcesSeen } from "./SourcesSeen";
import { StructuredCandidate } from "./StructuredCandidate";

interface Props {
  sentenceId: string;
}

export function CandidateList({ sentenceId }: Props) {
  const { data, isLoading, isError } = useSentenceCandidates(sentenceId);
  if (isLoading) {
    return null;
  }
  if (isError) {
    return null;
  }
  const candidates = data?.candidates ?? [];
  if (candidates.length === 0) {
    return null;
  }
  return (
    <div className="candidate-list" data-testid="candidate-list">
      <div className="candidate-list__header">
        Claude candidates ({candidates.length})
      </div>
      {candidates.map((candidate) => (
        <CandidateRow key={candidate.candidate_id} candidate={candidate} />
      ))}
    </div>
  );
}

function CandidateRow({ candidate }: { candidate: CandidateResponse }) {
  const provenance = `claude · ${candidate.style_prompt_version} · ${candidate.source_set_id} · ${candidate.model} · ${candidate.generated_at}`;
  const structured = parseStructured(candidate.candidate_text);
  return (
    <div className="candidate-list__row" data-testid="candidate-row">
      {structured ? (
        <StructuredCandidate candidate={structured} />
      ) : (
        <div className="candidate-list__text">{candidate.candidate_text}</div>
      )}
      <div className="candidate-list__provenance" title={provenance}>
        <span>
          claude · {candidate.style_prompt_version} · {candidate.source_set_id}
        </span>{" "}
        <SourcesSeen
          sources={candidate.sources_seen}
          testId="candidate-sources-seen"
        />
        <span>
          {" "}· {candidate.model} · {candidate.generated_at}
        </span>
      </div>
    </div>
  );
}
