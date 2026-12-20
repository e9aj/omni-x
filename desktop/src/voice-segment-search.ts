import type { VoiceTranscriptSegment } from "./voice-transcription-review";

/** Keep original segment indices so filtering never changes the selection identity. */
export function findVoiceSegments(segments: VoiceTranscriptSegment[], query: string): { segment: VoiceTranscriptSegment; index: number }[] {
  if (!Array.isArray(segments) || segments.length > 2000 || typeof query !== "string" || query.length > 200) throw new Error("Invalid segment search.");
  const needle = query.trim().toLowerCase();
  return segments.flatMap((segment, index) => !needle || segment.text.toLowerCase().includes(needle) ? [{ segment, index }] : []);
}
