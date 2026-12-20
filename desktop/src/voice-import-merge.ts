import { compareVoiceTranscripts, mergeVoiceTranscript, type TranscriptMerge } from "./voice-transcript-merge";

/** Recompute the selected file changes before replacing any local text. */
export function confirmVoiceImportedMerge(review: TranscriptMerge, selected: number[], current: string, imported: string, preview: string): string {
  if (!selected.length || current !== review.original || imported !== review.proposed) throw new Error("The transcript changed. Compare again.");
  const fresh = compareVoiceTranscripts(current, imported);
  const text = mergeVoiceTranscript(fresh, selected, current, imported);
  if (text !== preview || text === current) throw new Error("The merged preview changed. Compare again.");
  return text;
}
