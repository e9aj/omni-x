import { compareScreenText, selectScreenTextChanges, type ScreenTextSelection } from "./screen-text-comparison.ts";
import { scanScreenSensitiveText } from "./screen-sensitive-scan.ts";
import { SCREEN_SENSITIVE_CATEGORIES, type ScreenSensitiveCategory } from "./screen-redaction.ts";

export type ScreenComparisonHandoff = {
  baseline: string; current: string; indices: number[] | null; report: string;
  counts: Record<ScreenSensitiveCategory, number>;
};

/** Rebuild the report from the exact snapshots; never trust a supplied report. */
export function prepareScreenComparisonHandoff(baseline: string, current: string, indices: number[] | null): ScreenComparisonHandoff {
  const comparison = compareScreenText(baseline, current);
  if (!comparison.changes.length) throw new Error("There are no changed lines to review.");
  const selection: ScreenTextSelection | null = indices === null ? null : selectScreenTextChanges(comparison, indices);
  const changes = selection ? selection.indices.map((index) => comparison.changes[index]) : comparison.changes;
  const counts = { email: 0, credential: 0, token: 0 };
  for (const change of changes) {
    const found = scanScreenSensitiveText(change.text);
    for (const category of SCREEN_SENSITIVE_CATEGORIES) counts[category] += found[category];
  }
  return { baseline, current, indices: selection?.indices ?? null, report: selection?.report ?? comparison.report, counts };
}

/** A changed snapshot, selection, report or scan result invalidates the review. */
export function confirmScreenComparisonHandoff(review: ScreenComparisonHandoff, baseline: string, current: string,
  indices: number[] | null): boolean {
  if (review.baseline !== baseline || review.current !== current) return false;
  try {
    const fresh = prepareScreenComparisonHandoff(baseline, current, indices);
    return fresh.report === review.report && JSON.stringify(fresh.indices) === JSON.stringify(review.indices) &&
      SCREEN_SENSITIVE_CATEGORIES.every((category) => fresh.counts[category] === review.counts[category]);
  } catch { return false; }
}

export function screenComparisonHasPrivatePatterns(review: ScreenComparisonHandoff): boolean {
  return SCREEN_SENSITIVE_CATEGORIES.some((category) => review.counts[category] > 0);
}
