import { screenComparisonMatches, selectScreenTextChanges, screenTextSelectionMatches, type ScreenTextComparison, type ScreenTextSelection } from "./screen-text-comparison";
import { requirePrivatePatternFreeScreenText } from "./screen-text-checkpoint";

/** Build a bounded report from the exact recovered and current text only. */
export function prepareCheckpointChanges(comparison: ScreenTextComparison, baseline: string, current: string, indices: number[]): ScreenTextSelection {
  if (!screenComparisonMatches(comparison, baseline, current)) throw new Error("The text changed. Compare the snapshots again.");
  const selection = selectScreenTextChanges(comparison, indices);
  requirePrivatePatternFreeScreenText(selection.report);
  return selection;
}

export function confirmCheckpointChanges(selection: ScreenTextSelection, comparison: ScreenTextComparison,
  baseline: string, current: string, indices: number[]): boolean {
  if (!screenTextSelectionMatches(selection, comparison, baseline, current, indices)) return false;
  try { requirePrivatePatternFreeScreenText(selection.report); return true; } catch { return false; }
}
