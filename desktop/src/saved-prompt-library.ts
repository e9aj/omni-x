export type SavedPrompt = { id: string; name: string; text: string };
type PromptStorage = Pick<Storage, "getItem" | "setItem">;
export const SAVED_PROMPTS_KEY = "omnix-saved-prompts";
const MAX_SERIALISED_CHARS = 160_000;

/** Read only when the owner opens the library. Never repair or rewrite on load. */
export function readSavedPromptLibrary(storage: PromptStorage): { items: SavedPrompt[]; source: string | null } {
  const source = storage.getItem(SAVED_PROMPTS_KEY);
  if (source === null) return { items: [], source };
  if (source.length > MAX_SERIALISED_CHARS) throw new Error("Saved prompts exceed the local storage limit.");
  const value: unknown = JSON.parse(source);
  if (!Array.isArray(value) || value.length > 40 || !value.every((item) => item && typeof item === "object" &&
      typeof item.id === "string" && /^[a-f0-9-]{36}$/i.test(item.id) && typeof item.name === "string" &&
      item.name.trim().length > 0 && item.name.length <= 80 && typeof item.text === "string" &&
      item.text.trim().length > 0 && item.text.length <= 4000) || new Set(value.map((item) => item.id)).size !== value.length) {
    throw new Error("Saved prompts could not be verified. The stored list was left unchanged.");
  }
  return { items: value, source };
}

/** Persist an explicit edit only if the originally loaded list still matches. */
export function writeSavedPromptLibrary(storage: PromptStorage, source: string | null, items: SavedPrompt[]): string {
  const encoded = JSON.stringify(items);
  if (encoded.length > MAX_SERIALISED_CHARS || items.length > 40) throw new Error("Saved prompts exceed the local storage limit.");
  if (storage.getItem(SAVED_PROMPTS_KEY) !== source) throw new Error("Saved prompts changed. Reload the library before editing.");
  storage.setItem(SAVED_PROMPTS_KEY, encoded);
  if (storage.getItem(SAVED_PROMPTS_KEY) !== encoded) throw new Error("Saved prompt persistence is unconfirmed. Reload the library.");
  return encoded;
}
