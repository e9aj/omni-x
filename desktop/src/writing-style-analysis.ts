import type { CommunicationStyle, WritingStyleObservation } from "./writing-style";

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
  const lines = sample.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const listLines = lines.filter((line) => /^(?:[-*•]|\d+[.)])\s+/.test(line));
  const contractionCount = (sample.match(/\b(?:can't|cannot|couldn't|didn't|doesn't|don't|hadn't|hasn't|haven't|isn't|it's|shouldn't|that's|there's|they're|wasn't|we're|weren't|won't|wouldn't|you're|you've|i'm|i've|we've|we'll|i'll)\b/giu) ?? []).length;
  const firstPersonCount = (sample.match(/\b(?:I|me|my|mine|we|us|our|ours)\b/giu) ?? []).length;
  return {
    recommendation,
    wordCount,
    sentenceCount: sentences.length,
    averageWordsPerSentence,
    reason,
    profile: {
      version: 1,
      sentenceLength: averageWordsPerSentence < 12 ? "short" : averageWordsPerSentence > 22 ? "long" : "mixed",
      formatting: lines.length > 0 && listLines.length / lines.length >= 0.2 ? "bullets" : listLines.length ? "mixed" : "prose",
      voice: firstPersonCount / wordCount >= 0.01 ? "first-person" : "neutral",
      contractions: contractionCount / wordCount >= 0.005 ? "some" : "rare",
    },
  };
}
