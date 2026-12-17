import type { CosmeticChange, RemapTextChange } from "../../api/types";
import { greekChangeDisplays, greekChangeKindText } from "./orphanText";

interface Props {
  cosmeticChanges: CosmeticChange[];
  remapTextChanges?: RemapTextChange[];
}

export function GreekChangesSection({
  cosmeticChanges,
  remapTextChanges = [],
}: Props) {
  const changes = greekChangeDisplays(cosmeticChanges, remapTextChanges);
  if (changes.length === 0) return null;

  return (
    <section
      id="greek-changes"
      data-testid="greek-changes"
      className="orphan-greek-changes"
    >
      <h2>Greek changes ({changes.length})</h2>
      <p>
        No action is needed. These Greek changes were recorded on sentences
        whose work stayed attached.
      </p>
      <ul className="orphan-list">
        {changes.map((change) => (
          <li key={change.key} data-testid={`greek-change-${change.key}`}>
            <div>
              <code>{change.sentenceId}</code>
              {change.sentenceIdOld !== change.sentenceId ? (
                <> (was <code>{change.sentenceIdOld}</code>)</>
              ) : null}{" "}
              — {greekChangeKindText(change.kind)}
            </div>
            <div lang="grc">
              {change.oldText} → {change.newText}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
