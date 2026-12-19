export type ScreenOcrResult = { text: string; characters: number; truncated: boolean };

export function requireScreenOcrResult(value: unknown): ScreenOcrResult {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Local OCR returned an invalid response.");
  const result = value as Record<string, unknown>;
  const characters = typeof result.text === "string" ? Array.from(result.text).length : -1;
  // The backend returns the first 20,000 Python characters and the original
  // count. Keep the UI's stricter UTF-16 editor limit until its downstream
  // review and handoff limits can safely accommodate longer text.
  if (typeof result.text !== "string" || result.text.length > 20_000 ||
      Object.keys(result).sort().join(",") !== "characters,text,truncated" ||
      !Number.isSafeInteger(result.characters) || (result.characters as number) < characters ||
      typeof result.truncated !== "boolean" ||
      (result.truncated ? (result.characters as number) <= 20_000 || characters !== 20_000 : result.characters !== characters)) {
    throw new Error("Local OCR returned an invalid response.");
  }
  return { text: result.text, characters: result.characters as number, truncated: result.truncated };
}
