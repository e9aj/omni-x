import type { ScreenTextCheckpoint } from "./screen-text-checkpoint";
import { renderRecoveredScreenText } from "./screen-text-checkpoint";
import { recordScreenManualTextChange, recordScreenTextChange, type ScreenTextHistory } from "./screen-text-history";
import { restoreReviewedScreenTextHistory, type ScreenTextHistoryReview } from "./screen-text-history-review";

export type RecoveredScreenDraft = { revision: number; checkpointSha256: string; text: string; history: ScreenTextHistory | null };
export type RecoveredScreenHandoff = { revision: number; checkpointSha256: string; text: string; payload: string };

/** Keep edits in this view only. Each selected checkpoint gets a fresh revision. */
export function newRecoveredScreenDraft(checkpoint: ScreenTextCheckpoint, revision: number): RecoveredScreenDraft {
  if (!Number.isSafeInteger(revision) || revision < 0 || !/^[a-f0-9]{64}$/.test(checkpoint.sha256) ||
      typeof checkpoint.text !== "string" || checkpoint.text.length > 20_000) throw new Error("Invalid recovered checkpoint.");
  return { revision, checkpointSha256: checkpoint.sha256, text: checkpoint.text, history: null };
}

export function editRecoveredScreenDraft(draft: RecoveredScreenDraft, text: string, manual = false, continuing = false): RecoveredScreenDraft {
  if (typeof text !== "string" || text.length > 20_000) throw new Error("Recovered text exceeds the review limit.");
  const history = manual ? recordScreenManualTextChange(draft.history, draft.revision, draft.text, text, continuing) :
    recordScreenTextChange(draft.history, draft.revision, draft.text, text);
  return { ...draft, text, history };
}

export function restoreRecoveredScreenDraft(draft: RecoveredScreenDraft, review: ScreenTextHistoryReview): RecoveredScreenDraft {
  const history = restoreReviewedScreenTextHistory(review, draft.history, draft.revision, draft.text);
  return { ...draft, text: history.current, history };
}

/** Render and check the exact payload before the owner approves a local handoff. */
export function prepareRecoveredScreenHandoff(draft: RecoveredScreenDraft): RecoveredScreenHandoff {
  return { revision: draft.revision, checkpointSha256: draft.checkpointSha256, text: draft.text,
    payload: renderRecoveredScreenText(draft.text) };
}

export function recoveredScreenHandoffMatches(review: RecoveredScreenHandoff, draft: RecoveredScreenDraft): boolean {
  try {
    const fresh = prepareRecoveredScreenHandoff(draft);
    return review.revision === fresh.revision && review.checkpointSha256 === fresh.checkpointSha256 &&
      review.text === fresh.text && review.payload === fresh.payload;
  } catch { return false; }
}
