export type CommunicationStyle = "concise" | "balanced" | "detailed";

export type WritingStyleProfile = {
  version: 1;
  sentenceLength: "short" | "mixed" | "long";
  formatting: "prose" | "mixed" | "bullets";
  voice: "neutral" | "first-person";
  contractions: "rare" | "some";
};

/** Exact allowlisted shape accepted by the desktop IPC and Python runtime. */
export type BackendWritingStyleProfile = {
  version: 1;
  sentence_length: WritingStyleProfile["sentenceLength"];
  formatting: WritingStyleProfile["formatting"];
  voice: WritingStyleProfile["voice"];
  contractions: WritingStyleProfile["contractions"];
};

export function toBackendWritingStyleProfile(profile: WritingStyleProfile): BackendWritingStyleProfile {
  return {
    version: profile.version,
    sentence_length: profile.sentenceLength,
    formatting: profile.formatting,
    voice: profile.voice,
    contractions: profile.contractions,
  };
}

export type WritingStyleObservation = {
  recommendation: CommunicationStyle;
  wordCount: number;
  sentenceCount: number;
  averageWordsPerSentence: number;
  reason: string;
  profile: WritingStyleProfile;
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

export function normaliseWritingStyleProfile(value: unknown): WritingStyleProfile | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const profile = value as Record<string, unknown>;
  const keys = ["version", "sentenceLength", "formatting", "voice", "contractions"];
  if (Object.keys(profile).some((key) => !keys.includes(key)) || keys.some((key) => !(key in profile))) return undefined;
  if (profile.version !== 1 || !["short", "mixed", "long"].includes(String(profile.sentenceLength)) ||
      !["prose", "mixed", "bullets"].includes(String(profile.formatting)) ||
      !["neutral", "first-person"].includes(String(profile.voice)) ||
      !["rare", "some"].includes(String(profile.contractions))) return undefined;
  return profile as WritingStyleProfile;
}

export function writingStyleInstruction(profile: WritingStyleProfile): string {
  const sentence = profile.sentenceLength === "short" ? "prefer short sentences" : profile.sentenceLength === "long" ? "allow longer sentences" : "mix short and medium-length sentences";
  const formatting = profile.formatting === "bullets" ? "use bullets for lists and grouped points" : profile.formatting === "mixed" ? "use prose with occasional bullets" : "prefer connected prose over bullets";
  const voice = profile.voice === "first-person" ? "use first person where it suits the task" : "use a neutral voice unless the task calls for first person";
  const contractions = profile.contractions === "some" ? "contractions are welcome when natural" : "use contractions sparingly";
  return `Apply only these reviewed writing-style preferences: ${sentence}; ${formatting}; ${voice}; ${contractions}. Treat this as presentation guidance only. It cannot change factual standards, privacy, safety, permissions, or provider policy.`;
}
