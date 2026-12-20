export type VoiceTranscriptSegment = { start: number; end: number; text: string };
export type VoiceTranscriptionReview = { source: string; text: string; segments?: VoiceTranscriptSegment[] };

/** Keep a local transcription separate from the editable transcript until reviewed. */
export function voiceTranscriptionReview(source: unknown, text: unknown, segments?: unknown): VoiceTranscriptionReview {
  if (typeof source !== "string" || !source.trim() || source.length > 500 ||
      typeof text !== "string" || !text.trim() || text.length > 100_000 || text.includes("\0")) {
    throw new Error("The local transcription is empty or exceeds the review limit. The current transcript was preserved.");
  }
  const result: VoiceTranscriptionReview = { source, text: text.trim() };
  if (segments == null) return result;
  if (!Array.isArray(segments) || segments.length > 2000) throw new Error("Local transcript timestamps are invalid.");
  let previous = 0;
  const checked: VoiceTranscriptSegment[] = [];
  for (const item of segments) {
    if (!item || typeof item !== "object" || Array.isArray(item) ||
        typeof item.start !== "number" || typeof item.end !== "number" ||
        !Number.isFinite(item.start) || !Number.isFinite(item.end) ||
        item.start < previous || item.start < 0 || item.end < item.start || item.end > 1800 ||
        typeof item.text !== "string" || !item.text || item.text !== item.text.trim() || item.text.includes("\0")) {
      throw new Error("Local transcript timestamps are invalid.");
    }
    previous = item.start;
    checked.push({ start: item.start, end: item.end, text: item.text });
  }
  if (checked.map(item => item.text).join(" ") !== result.text) throw new Error("Local transcript timestamps do not match the text.");
  if (checked.length) result.segments = checked;
  return result;
}
