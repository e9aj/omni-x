type PinnedStorage = Pick<Storage, "getItem" | "setItem">;
export type PinnedConversations = { ids: string[]; source: string | null };
const KEY = "omnix-pinned-conversations";

function validIds(value: unknown): value is string[] {
  return Array.isArray(value) && value.length <= 200 &&
    value.every((id) => typeof id === "string" && id.length > 0 && id.length <= 128) &&
    new Set(value).size === value.length;
}

/** A failed read must leave the original value untouched and editing blocked. */
export function readPinnedConversations(storage: () => PinnedStorage): PinnedConversations | null {
  try {
    const source = storage().getItem(KEY);
    if (source === null) return { ids: [], source };
    if (source.length > 32_768) return null;
    const ids: unknown = JSON.parse(source);
    return validIds(ids) ? { ids, source } : null;
  } catch { return null; }
}

/** Write only following an explicit edit and only against the value reviewed. */
export function savePinnedConversations(storage: () => PinnedStorage, previous: PinnedConversations,
  ids: string[]): PinnedConversations | null {
  try {
    if (!validIds(ids)) return null;
    const target = storage();
    if (target.getItem(KEY) !== previous.source) return null;
    const source = JSON.stringify(ids);
    if (source.length > 32_768) return null;
    if (source !== previous.source) target.setItem(KEY, source);
    if (target.getItem(KEY) !== source) return null;
    return { ids: [...ids], source };
  } catch { return null; }
}
