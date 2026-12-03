export type CommunicationStyle = "concise" | "balanced" | "detailed";

export type WritingStyleObservation = {
  recommendation: CommunicationStyle;
  wordCount: number;
  sentenceCount: number;
  averageWordsPerSentence: number;
  reason: string;
};

/** Inspect an explicitly supplied sample locally; the sample itself is never returned. */
export function analyseWritingSample(sample: string): WritingStyleObservation {
  if (typeof sample !== "string" || sample.length < 80 || sample.length > 10_000) {
    throw new Error("Use an authorised writing sample between 80 and 10,000 characters.");
  }
  const sentences = sample
    .replace(/\s+/g, " ")
    .split(/[.!?]+(?:[”’"')\]]+)?\s+/u)
    .map((sentence) => sentence.trim())
    .filter(Boolean);
  const wordCount = (sample.match(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu) ?? []).length;
  if (wordCount < 20 || sentences.length < 2) {
    throw new Error("The sample needs at least 20 words across two sentences.");
  }
  const averageWordsPerSentence = Math.round((wordCount / sentences.length) * 10) / 10;
  const recommendation: CommunicationStyle = averageWordsPerSentence < 12
    ? "concise"
    : averageWordsPerSentence > 22
      ? "detailed"
      : "balanced";
  const reason = recommendation === "concise"
    ? `The sample averages ${averageWordsPerSentence} words per sentence.`
    : recommendation === "detailed"
      ? `The sample averages ${averageWordsPerSentence} words per sentence.`
      : `The sample averages ${averageWordsPerSentence} words per sentence, within the balanced range.`;
  return { recommendation, wordCount, sentenceCount: sentences.length, averageWordsPerSentence, reason };
}
