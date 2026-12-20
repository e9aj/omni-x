import { createScreenTextCheckpoint } from "./screen-text-checkpoint";
import type { RecoveredScreenDraft } from "./screen-recovered-draft";

export type RecoveredCheckpointExport = { revision: number; sourceSha256: string; text: string; json: string };

/** Only the edited text is exported. Source identity and edit history stay in memory. */
export async function prepareRecoveredCheckpointExport(draft: RecoveredScreenDraft): Promise<RecoveredCheckpointExport> {
  if (!Number.isSafeInteger(draft.revision) || draft.revision < 0 || !/^[a-f0-9]{64}$/.test(draft.checkpointSha256)) {
    throw new Error("The recovered draft is invalid.");
  }
  const checkpoint = await createScreenTextCheckpoint(draft.text);
  return { revision: draft.revision, sourceSha256: draft.checkpointSha256, text: draft.text, json: JSON.stringify(checkpoint, null, 2) };
}

export function recoveredCheckpointExportMatches(review: RecoveredCheckpointExport, draft: RecoveredScreenDraft): boolean {
  return review.revision === draft.revision && review.sourceSha256 === draft.checkpointSha256 && review.text === draft.text;
}

/** Rebuild the exact file before download, including its integrity fingerprint. */
export async function confirmRecoveredCheckpointExport(review: RecoveredCheckpointExport, draft: RecoveredScreenDraft): Promise<string> {
  if (!recoveredCheckpointExportMatches(review, draft)) throw new Error("The recovered text changed. Preview again.");
  const fresh = await prepareRecoveredCheckpointExport(draft);
  if (fresh.json !== review.json) throw new Error("The checkpoint preview changed. Preview again.");
  return fresh.json;
}
