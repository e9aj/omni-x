import { prepareRecoveredScreenHandoff, recoveredScreenHandoffMatches, type RecoveredScreenDraft, type RecoveredScreenHandoff } from "./screen-recovered-draft";
import { isExplicitMissingScreenNote } from "./screen-note-recovery";

export type RecoveredBrainReview = { path: string; handoff: RecoveredScreenHandoff };

/** Restrict this handoff to new, portable Markdown paths within the Brain. */
export function recoveredBrainPath(path: string): string {
  const parts = typeof path === "string" ? path.split("/") : [];
  if (!parts.length || path.length > 400 || !path.endsWith(".md") || path !== path.trim() ||
      parts.some((part, index) => {
        const stem = index === parts.length - 1 ? part.slice(0, -3) : part;
        return !/^[A-Za-z0-9_-]{1,120}$/.test(stem) || /^(con|prn|aux|nul|conin\$|conout\$|com[1-9]|lpt[1-9])$/i.test(stem);
      }) || ["attachments", "history"].includes(parts[0].toLowerCase())) throw new Error("Choose a safe relative Markdown path.");
  return path;
}
export function prepareRecoveredBrainReview(draft: RecoveredScreenDraft, path: string): RecoveredBrainReview {
  return { path: recoveredBrainPath(path), handoff: prepareRecoveredScreenHandoff(draft) };
}
export function recoveredBrainReviewMatches(review: RecoveredBrainReview, draft: RecoveredScreenDraft, path: string): boolean {
  try { return review.path === recoveredBrainPath(path) && recoveredScreenHandoffMatches(review.handoff, draft); }
  catch { return false; }
}

/** A failed or ambiguous read must never authorise a create. */
export async function requireMissingRecoveredScreenNote(path: string, read: (path: string) => Promise<unknown>,
  isCurrent: () => boolean): Promise<void> {
  recoveredBrainPath(path);
  if (!isCurrent()) throw new Error("The recovered review changed. No note was created.");
  let missing = false;
  try { await read(path); }
  catch (error) { missing = isExplicitMissingScreenNote(error); }
  if (!missing || !isCurrent()) throw new Error("The destination exists, could not be checked, or the review changed. No note was created.");
}
