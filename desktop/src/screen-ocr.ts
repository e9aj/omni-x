export type ScreenOcrResult = { text: string; characters: number; truncated: boolean };

export function requireScreenOcrResult(value: unknown): ScreenOcrResult {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Local OCR returned an invalid response.");
  const result = value as Record<string, unknown>;
  if (typeof result.text !== "string" || result.text.length > 20_000 ||
      !Number.isSafeInteger(result.characters) || (result.characters as number) < 0 ||
      typeof result.truncated !== "boolean") {
    throw new Error("Local OCR returned an invalid response.");
  }
  return { text: result.text, characters: result.characters as number, truncated: result.truncated };
}
