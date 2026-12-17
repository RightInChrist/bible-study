import type { SentenceDependents } from "../../api/types";
import { dependentPartList } from "./orphanText";

interface Props {
  dependents: SentenceDependents;
}

export function WorkDependents({ dependents }: Props) {
  const parts = dependentPartList(dependents);
  return (
    <div className="orphan-row__dependents">
      <p>
        {parts.length > 0
          ? `Work depends on this sentence: ${parts.join(", ")}.`
          : "No dependent work found."}
      </p>
      {dependents.candidates.length > 0 ? (
        <details>
          <summary>
            Show {dependents.candidates.length} dependent Claude{" "}
            {dependents.candidates.length === 1
              ? "translation"
              : "translations"}
          </summary>
          <ul className="orphan-row__candidates">
            {dependents.candidates.map((candidate) => (
              <li key={candidate.candidate_id}>
                <code>#{candidate.candidate_id}</code> · {candidate.model} ·{" "}
                {candidate.style_prompt_version} · {candidate.source_set_id} ·{" "}
                {candidate.generated_at}
                <div className="orphan-row__excerpt">
                  {candidate.excerpt}
                </div>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
