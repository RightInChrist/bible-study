import type { ReimportResponse } from "../../api/types";

export function hasGreekChanges(result: ReimportResponse): boolean {
  const cosmetic = Array.isArray(result.cosmetic_changes)
    ? result.cosmetic_changes
    : [];
  const remap = Array.isArray(result.remap_text_changes)
    ? result.remap_text_changes
    : [];
  return cosmetic.length > 0 || remap.length > 0;
}
