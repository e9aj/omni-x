import { migrationRecoveryDifferences } from "./migration-recovery-differences";
import { prepareMigrationReconciliation } from "./migration-difference-selection";
import { captureStudioDraft, reviewStudioDraftRestore, type StudioDraftCheckpoint, type StudioDraftRestoreReview, type StudioDraftSnapshot } from "./studio-draft-checkpoints";

/** Restore selected body ranges while retaining the current title and source. */
export function restoreStudioDraftRanges(history: StudioDraftCheckpoint[], review: StudioDraftRestoreReview,
  current: StudioDraftSnapshot, selected: number[]) {
  const fresh = reviewStudioDraftRestore(history, review.id, current);
  if (JSON.stringify(fresh) !== JSON.stringify(review)) throw new Error("The draft changed. Review it again.");
  const content = prepareMigrationReconciliation(fresh.previous.content, fresh.current.content, selected);
  const next = { ...fresh.current, content };
  return { history: captureStudioDraft(history, current), draft: next };
}

export function studioCheckpointBodyChanges(review: StudioDraftRestoreReview) {
  return migrationRecoveryDifferences(review.previous.content, review.current.content);
}
