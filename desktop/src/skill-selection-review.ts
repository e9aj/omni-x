export const SKILL_SELECTION_BLOCKERS = [
  "disabled", "review_required", "unverified_dependencies", "external_references", "no_name_match",
] as const;
export type SkillSelectionBlocker = typeof SKILL_SELECTION_BLOCKERS[number];
export type SkillSelectionReview = {
  name: string; package_sha256: string; name_matches: boolean; blockers: SkillSelectionBlocker[];
  permission_count: number; credential_count: number; runtime_checks_pending: true;
  other_enabled_matches?: string[]; other_enabled_match_count?: number;
};

export function requireSkillSelectionReview(value: unknown, name: string): SkillSelectionReview {
  if (!value || typeof value !== "object") throw new Error("Invalid local selection review.");
  const r = value as Record<string, unknown>;
  if (r.name !== name || typeof r.package_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(r.package_sha256) ||
      typeof r.name_matches !== "boolean" || !Array.isArray(r.blockers) ||
      r.blockers.some(b => !SKILL_SELECTION_BLOCKERS.includes(b as SkillSelectionBlocker)) ||
      new Set(r.blockers).size !== r.blockers.length ||
      r.blockers.includes("no_name_match") === r.name_matches || r.runtime_checks_pending !== true ||
      !Number.isSafeInteger(r.permission_count) || (r.permission_count as number) < 0 ||
      !Number.isSafeInteger(r.credential_count) || (r.credential_count as number) < 0 ||
      (r.other_enabled_matches !== undefined && (!Array.isArray(r.other_enabled_matches) || r.other_enabled_matches.length > 20 ||
        r.other_enabled_matches.some(n => typeof n !== "string" || n === name || !/^[a-z0-9]+(?:[-_][a-z0-9]+)*$/.test(n) || n.length > 64) ||
        new Set(r.other_enabled_matches).size !== r.other_enabled_matches.length || !Number.isSafeInteger(r.other_enabled_match_count) ||
        (r.other_enabled_match_count as number) < r.other_enabled_matches.length))) {
    throw new Error("Invalid local selection review.");
  }
  return r as SkillSelectionReview;
}
