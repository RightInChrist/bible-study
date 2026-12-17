import type { ReimportResponse } from "../../api/types";

interface Props {
  result: ReimportResponse;
  compact?: boolean;
}

export function ReimportResultPanel({ result, compact = false }: Props) {
  const backupPath =
    typeof result.backup_path === "string" && result.backup_path.length > 0
      ? result.backup_path
      : null;
  const before = result.red_letter_effective_before ?? 0;
  const after = result.red_letter_effective_after ?? 0;
  const remapped = result.remapped ?? 0;
  const deleted = result.deleted ?? 0;

  return (
    <div
      className={`reimport-result${compact ? " reimport-result--compact" : ""}`}
      data-testid="reimport-result"
    >
      <strong>Re-import complete</strong>
      <ul className="reimport-result__counts">
        <li>Files imported: {result.files_imported}</li>
        <li>Sentences: {result.sentences_built}</li>
        <li>Words: {result.words_built}</li>
        <li>Byzantine verses: {result.byzantine_verses}</li>
        <li>English verses: {result.english_verses}</li>
        <li>Interlinear words: {result.bib_interlinear_words}</li>
        <li>Red-letter source ranges: {result.red_letter_source_ranges}</li>
        <li>Style prompts: {result.style_prompts}</li>
        <li>Remapped sentences: {remapped}</li>
        <li>Deleted sentences: {deleted}</li>
        <li data-testid="reimport-red-letter-count">
          Red-letter count before → after: {before} → {after}
        </li>
      </ul>
      <div data-testid="reimport-backup-path">
        Backup: {backupPath !== null ? <code>{backupPath}</code> : "none"}
      </div>
    </div>
  );
}
