/**
 * Turn reimport API errors into plain words. Every failure says that
 * nothing was changed, and carries the backup path when the server has one.
 */
import { ApiError } from "../../api/client";
import type { OrphanSummary } from "../../api/types";

export const REIMPORT_NO_ANSWER_MESSAGE =
  "No answer came back, so the re-import may or may not have finished. Reload the page and check the status pill before trying again.";

export interface OrphanErrorDisplay {
  message: string;
  backupPath: string | null;
  freshSummary: OrphanSummary | null;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return null;
  }
  return value as Record<string, unknown>;
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}

function extractBackupPath(details: Record<string, unknown> | null): string | null {
  const value = details?.backup_path;
  return typeof value === "string" && value.length > 0 ? value : null;
}

function hasOrphanSummary(value: unknown): value is OrphanSummary {
  const record = asRecord(value);
  if (record === null) return false;
  return (
    Array.isArray(record.orphan_sentences) &&
    Array.isArray(record.orphan_ranges) &&
    typeof record.fingerprint === "string"
  );
}

function describeConflict(raw: unknown): string | null {
  const conflict = asRecord(raw);
  if (conflict === null) return null;
  const target = conflict.target_sentence_id;
  const sources = stringList(conflict.sources);
  const table = typeof conflict.table === "string" ? conflict.table : "work";
  if (typeof target !== "string" || sources.length === 0) {
    return null;
  }
  const what =
    table === "rankings"
      ? "rankings"
      : table === "tie_break_decisions"
        ? "tie-break decisions"
        : table.replace(/_/g, " ");
  const resolvedAt =
    typeof conflict.resolved_at === "string"
      ? ` (resolved ${conflict.resolved_at})`
      : "";
  return `${what} on ${sources.join(" and ")} would all land on ${target}${resolvedAt}`;
}

function describeRemapConflict(details: Record<string, unknown> | null): string {
  const detailsRecord = details ?? {};
  const rawConflicts = Array.isArray(detailsRecord.conflicts)
    ? detailsRecord.conflicts
    : Array.isArray(detailsRecord.pairs)
      ? detailsRecord.pairs
      : [];
  const described = rawConflicts
    .map(describeConflict)
    .filter((item): item is string => item !== null);
  const pairs =
    described.length > 0
      ? described.join("; ")
      : "the server reported colliding targets";
  return `Nothing was changed. These moves would put work on the same sentence: ${pairs}. Delete one side and try again.`;
}

function describeRunsActive(details: Record<string, unknown> | null): string {
  const runIds = stringList(details?.run_ids);
  const which =
    runIds.length > 0 ? ` (run ${runIds.join(", ")})` : "";
  return `Nothing was changed. A generation run is still pending or running${which}. Wait for it to finish or cancel it, then try again.`;
}

export function describeReimportError(err: unknown): OrphanErrorDisplay {
  if (!(err instanceof ApiError) || err.body === null) {
    return {
      message: REIMPORT_NO_ANSWER_MESSAGE,
      backupPath: null,
      freshSummary: null,
    };
  }

  const details = asRecord(err.body.details);
  const backupPath = extractBackupPath(details);
  const code = err.body.code;

  if (code === "orphans_changed") {
    const summary = details?.orphan_summary;
    const freshSummary = hasOrphanSummary(summary) ? summary : null;
    return {
      message:
        "Nothing was changed. The orphan list changed since you loaded it. The page now shows the fresh list, and choices that still apply were kept.",
      backupPath,
      freshSummary,
    };
  }
  if (code === "remap_conflict") {
    return {
      message: describeRemapConflict(details),
      backupPath,
      freshSummary: null,
    };
  }
  if (code === "runs_active") {
    return {
      message: describeRunsActive(details),
      backupPath,
      freshSummary: null,
    };
  }
  if (code === "import_in_progress") {
    return {
      message:
        "Nothing was changed. Another import is already running. Wait for it to finish, then try again.",
      backupPath,
      freshSummary: null,
    };
  }
  if (code === "backup_failed") {
    return {
      message:
        "Nothing was changed. The backup before the re-import failed, so the re-import was stopped.",
      backupPath,
      freshSummary: null,
    };
  }
  return {
    message: `Nothing was changed. ${err.body.message}`,
    backupPath,
    freshSummary: null,
  };
}
