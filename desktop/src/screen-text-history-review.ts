import { moveScreenTextHistory, type ScreenTextHistory } from "./screen-text-history";

export type ScreenTextHistoryReview = {
  revision: number; current: string; target: string; direction: "undo" | "redo"; steps: number;
};

/** Resolve a historical revision without changing the current review. */
export function previewScreenTextHistory(history: ScreenTextHistory | null, revision: number, current: string,
  direction: "undo" | "redo", steps: number): ScreenTextHistoryReview {
  if (!history || (direction !== "undo" && direction !== "redo") || !Number.isSafeInteger(steps) ||
      steps < 1 || steps > 10 || history.past.length > 10 || history.future.length > 10) {
    throw new Error("Choose an available temporary text revision.");
  }
  let next = history;
  for (let i = 0; i < steps; i++) {
    const moved = moveScreenTextHistory(next, revision, i === 0 ? current : next.current, direction);
    if (!moved) throw new Error("The temporary text history changed. Select a revision again.");
    next = moved;
  }
  return { revision, current, target: next.current, direction, steps };
}

/** Recheck the exact preview and retain the normal undo/redo branches. */
export function restoreReviewedScreenTextHistory(review: ScreenTextHistoryReview, history: ScreenTextHistory | null,
  revision: number, current: string): ScreenTextHistory {
  const checked = previewScreenTextHistory(history, revision, current, review.direction, review.steps);
  if (checked.revision !== review.revision || checked.current !== review.current || checked.target !== review.target) {
    throw new Error("The temporary text history changed. Preview it again.");
  }
  let next = history!;
  for (let i = 0; i < checked.steps; i++) next = moveScreenTextHistory(next, revision, next.current, checked.direction)!;
  return next;
}

/** A cleared or changed history must never expose a previous preview. */
export function currentScreenTextHistoryReview(review: ScreenTextHistoryReview | null, history: ScreenTextHistory | null,
  revision: number, current: string): ScreenTextHistoryReview | null {
  if (!review || !history) return null;
  try {
    const fresh = previewScreenTextHistory(history, revision, current, review.direction, review.steps);
    return fresh.revision === review.revision && fresh.current === review.current && fresh.target === review.target ? review : null;
  } catch { return null; }
}
