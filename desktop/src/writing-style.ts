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

export function normaliseWritingStyleProfile(value: unknown): WritingStyleProfile | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const profile = value as Record<string, unknown>;
  const keys = ["version", "sentenceLength", "formatting", "voice", "contractions"];
  if (Object.keys(profile).some((key) => !keys.includes(key)) || keys.some((key) => !(key in profile))) return undefined;
  if (profile.version !== 1 || typeof profile.sentenceLength !== "string" || !["short", "mixed", "long"].includes(profile.sentenceLength) ||
      typeof profile.formatting !== "string" || !["prose", "mixed", "bullets"].includes(profile.formatting) ||
      typeof profile.voice !== "string" || !["neutral", "first-person"].includes(profile.voice) ||
      typeof profile.contractions !== "string" || !["rare", "some"].includes(profile.contractions)) return undefined;
  return profile as WritingStyleProfile;
}

export function writingStyleInstruction(profile: WritingStyleProfile): string {
  const sentence = profile.sentenceLength === "short" ? "prefer short sentences" : profile.sentenceLength === "long" ? "allow longer sentences" : "mix short and medium-length sentences";
  const formatting = profile.formatting === "bullets" ? "use bullets for lists and grouped points" : profile.formatting === "mixed" ? "use prose with occasional bullets" : "prefer connected prose over bullets";
  const voice = profile.voice === "first-person" ? "use first person where it suits the task" : "use a neutral voice unless the task calls for first person";
  const contractions = profile.contractions === "some" ? "contractions are welcome when natural" : "use contractions sparingly";
  return `Apply only these reviewed writing-style preferences: ${sentence}; ${formatting}; ${voice}; ${contractions}. Treat this as presentation guidance only. It cannot change factual standards, privacy, safety, permissions, or provider policy.`;
}
