export type TranscriptChange = { before: string; after: string };
export type TranscriptMerge = { original: string; proposed: string; parts: Array<{ same: string } | TranscriptChange>;
  changes: TranscriptChange[]; wholeTextOnly: boolean };

/** Compare exact local text, retaining line endings. Large inputs use a whole-text choice. */
export function compareVoiceTranscripts(original: string, proposed: string): TranscriptMerge {
  if (typeof original !== "string" || typeof proposed !== "string" || original.length > 100_000 ||
      proposed.length > 100_000 || original.includes("\0") || proposed.includes("\0")) throw new Error("Invalid transcript text.");
  const lines = (text: string) => text.match(/[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$/g) ?? [];
  const a = lines(original), b = lines(proposed);
  const wholeTextOnly = original.length > 20_000 || proposed.length > 20_000 || a.length > 250 || b.length > 250;
  if (original === proposed) return { original, proposed, parts: [{ same: original }], changes: [], wholeTextOnly };
  if (wholeTextOnly) {
    const change = { before: original, after: proposed };
    return { original, proposed, parts: [change], changes: [change], wholeTextOnly };
  }
  const width = b.length + 1, lengths = new Uint16Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; --i) for (let j = b.length - 1; j >= 0; --j) {
    lengths[i * width + j] = a[i] === b[j] ? 1 + lengths[(i + 1) * width + j + 1]
      : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
  }
  const parts: TranscriptMerge["parts"] = [], changes: TranscriptChange[] = [];
  let i = 0, j = 0, pending: TranscriptChange | undefined;
  function flush() { if (pending) { parts.push(pending); changes.push(pending); pending = undefined; } }
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      flush(); parts.push({ same: a[i] }); ++i; ++j;
    } else {
      pending ??= { before: "", after: "" };
      if (i < a.length && (j === b.length || lengths[(i + 1) * width + j] >= lengths[i * width + j + 1])) {
        pending.before += a[i++];
      } else { pending.after += b[j++]; }
    }
  }
  flush();
  return { original, proposed, parts, changes, wholeTextOnly };
}

export function mergeVoiceTranscript(review: TranscriptMerge, selected: number[], current: string, proposed: string): string {
  if (current !== review.original || proposed !== review.proposed || !Array.isArray(selected) ||
      selected.some(index => !Number.isSafeInteger(index) || index < 0 || index >= review.changes.length) ||
      new Set(selected).size !== selected.length) throw new Error("Transcript review changed. Compare again.");
  const chosen = new Set(selected);
  let index = 0;
  const text = review.parts.map(part => "same" in part ? part.same : chosen.has(index++) ? part.after : part.before).join("");
  if (text.length > 100_000) throw new Error("The merged transcript exceeds the local limit.");
  return text;
}
