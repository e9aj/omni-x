export type ScreenOcrResult = { text: string; characters: number; truncated: boolean };

/** A no-text OCR result must never erase an owner-edited review or its saved-note link. */
export function applyScreenOcrReview(currentText: string, savedPath: string, result: ScreenOcrResult): {
  text: string; savedPath: string; outcome: "empty" | "unchanged" | "replaced";
} {
  if (!result.text.trim()) return { text: currentText, savedPath, outcome: "empty" };
  if (result.text === currentText) return { text: currentText, savedPath, outcome: "unchanged" };
  return { text: result.text, savedPath: "", outcome: "replaced" };
}

export function requireScreenOcrResult(value: unknown): ScreenOcrResult {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Local OCR returned an invalid response.");
  const result = value as Record<string, unknown>;
  const characters = typeof result.text === "string" ? Array.from(result.text).length : -1;
  // The backend slices Python code points; the editor and downstream reviews
  // bound UTF-16 units. Validate the backend result before shortening it.
  if (typeof result.text !== "string" || characters > 20_000 ||
      Object.keys(result).sort().join(",") !== "characters,text,truncated" ||
      !Number.isSafeInteger(result.characters) || (result.characters as number) < characters ||
      typeof result.truncated !== "boolean" ||
      (result.truncated ? (result.characters as number) <= 20_000 || characters !== 20_000 : result.characters !== characters)) {
    throw new Error("Local OCR returned an invalid response.");
  }
  let text = "";
  for (const character of result.text) {
    if (text.length + character.length > 20_000) break;
    text += character;
  }
  return { text, characters: result.characters as number, truncated: result.truncated || text.length < result.text.length };
}
