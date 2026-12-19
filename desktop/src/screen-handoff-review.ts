import { renderScreenChatBlock } from "./screen-chat-draft.ts";
import { prepareReviewedScreenStudioDraft } from "./screen-review.ts";

export type ScreenHandoffDestination = "chat" | "studio";
export type ScreenHandoffReview = { text: string; imageRevision: number; destination: ScreenHandoffDestination; payload: string };

/** Prepare the exact text fragment used by the existing local handoff. */
export function prepareScreenHandoffReview(text: string, imageRevision: number, destination: ScreenHandoffDestination): ScreenHandoffReview {
  if (typeof text !== "string" || !text.trim() || text.length > 20_000 ||
      !Number.isSafeInteger(imageRevision) || imageRevision < 0 || (destination !== "chat" && destination !== "studio")) {
    throw new Error("Choose a valid local handoff.");
  }
  const payload = destination === "chat" ? renderScreenChatBlock(text) : prepareReviewedScreenStudioDraft(text).content;
  return { text, imageRevision, destination, payload };
}

/** Check the exact reviewed image revision, text and rendered payload again. */
export function confirmScreenHandoffReview(review: ScreenHandoffReview, text: string, imageRevision: number, destination: ScreenHandoffDestination): boolean {
  if (review.text !== text || review.imageRevision !== imageRevision || review.destination !== destination) return false;
  try { return prepareScreenHandoffReview(text, imageRevision, destination).payload === review.payload; }
  catch { return false; }
}
