export type VoiceTranscriptionReview = { source: string; text: string };

/** Keep a local transcription separate from the editable transcript until reviewed. */
export function voiceTranscriptionReview(source: unknown, text: unknown): VoiceTranscriptionReview {
  if (typeof source !== "string" || !source.trim() || source.length > 500 ||
      typeof text !== "string" || !text.trim() || text.length > 100_000 || text.includes("\0")) {
    throw new Error("The local transcription is empty or exceeds the review limit. The current transcript was preserved.");
  }
  return { source, text: text.trim() };
}
