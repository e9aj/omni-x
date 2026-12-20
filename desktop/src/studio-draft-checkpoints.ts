export type StudioDraftSnapshot = {
  title: string; content: string; origin: "local" | "assistant" | "brain" | "screen"; sourcePath: string;
};
export type StudioDraftCheckpoint = { id: number; draft: StudioDraftSnapshot };
export type StudioDraftRestoreReview = { id: number; current: StudioDraftSnapshot; previous: StudioDraftSnapshot };
export const STUDIO_DRAFT_CHECKPOINT_LIMIT = 6;

function checked(draft: StudioDraftSnapshot): StudioDraftSnapshot {
  if (!draft || typeof draft.title !== "string" || draft.title.length > 100 || /[\u0000-\u001f\u007f]/u.test(draft.title) ||
      typeof draft.content !== "string" || draft.content.length > 100_000 || draft.content.includes("\0") ||
      !["local", "assistant", "brain", "screen"].includes(draft.origin) || typeof draft.sourcePath !== "string" || draft.sourcePath.length > 400) {
    throw new Error("The Studio draft exceeds the checkpoint limits.");
  }
  return { title: draft.title, content: draft.content, origin: draft.origin, sourcePath: draft.sourcePath };
}
function same(a: StudioDraftSnapshot, b: StudioDraftSnapshot): boolean {
  return a.title === b.title && a.content === b.content && a.origin === b.origin && a.sourcePath === b.sourcePath;
}
function sameSource(a: StudioDraftSnapshot, b: StudioDraftSnapshot): boolean {
  return a.origin === b.origin && a.sourcePath === b.sourcePath;
}

/** Retain explicit checkpoints only. Never silently evict an earlier draft. */
export function captureStudioDraft(history: StudioDraftCheckpoint[], draft: StudioDraftSnapshot): StudioDraftCheckpoint[] {
  const value = checked(draft);
  if (history.some(item => same(item.draft, value))) return history;
  if (history.length >= STUDIO_DRAFT_CHECKPOINT_LIMIT) throw new Error("Checkpoint limit reached. Remove one before continuing.");
  const id = Math.max(0, ...history.map(item => item.id)) + 1;
  if (!Number.isSafeInteger(id)) throw new Error("Checkpoint identifier unavailable.");
  return [...history, { id, draft: value }];
}

export function reviewStudioDraftRestore(history: StudioDraftCheckpoint[], id: number, draft: StudioDraftSnapshot): StudioDraftRestoreReview {
  const current = checked(draft), checkpoint = history.find(item => item.id === id);
  if (!checkpoint || !sameSource(current, checkpoint.draft)) throw new Error("Choose a checkpoint from the current draft source.");
  return { id, current, previous: checked(checkpoint.draft) };
}

/** Preserve the current draft before restoring. The caller changes editor fields only. */
export function applyStudioDraftRestore(history: StudioDraftCheckpoint[], review: StudioDraftRestoreReview, current: StudioDraftSnapshot) {
  const fresh = reviewStudioDraftRestore(history, review.id, current);
  if (!same(fresh.current, review.current) || !same(fresh.previous, review.previous)) throw new Error("The draft changed. Review the checkpoint again.");
  const nextHistory = captureStudioDraft(history, current);
  return { history: nextHistory, draft: fresh.previous };
}
