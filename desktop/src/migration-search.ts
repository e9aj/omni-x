export type MigrationTitleMatch = {
  id: string;
  title: string;
  message_count: number;
  import_truncated: boolean;
  page_offset: number;
};

export type MigrationTitleSearch = {
  source_sha256: string;
  matches: MigrationTitleMatch[];
  title_matches: number;
  offset: number;
  limit: 50;
  next_offset: number | null;
  truncated: boolean;
};

const exactKeys = (value: Record<string, unknown>, keys: string[]) =>
  Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));

export function parseMigrationTitleSearch(value: unknown, expectedHash: string, expectedOffset: number): MigrationTitleSearch {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Conversation title search response was invalid.");
  const result = value as Record<string, unknown>;
  if (!exactKeys(result, ["source_sha256", "matches", "title_matches", "offset", "limit", "next_offset", "truncated"]) ||
      result.source_sha256 !== expectedHash || !Array.isArray(result.matches) || result.matches.length > 50 ||
      !Number.isInteger(result.title_matches) || (result.title_matches as number) < 0 || (result.title_matches as number) > 10_000 ||
      result.offset !== expectedOffset || !Number.isInteger(expectedOffset) || expectedOffset < 0 || expectedOffset > 10_000 || expectedOffset % 50 !== 0 ||
      result.limit !== 50 || result.matches.length > Math.min(50, Math.max(0, (result.title_matches as number) - expectedOffset)) ||
      result.next_offset !== (expectedOffset + 50 < (result.title_matches as number) ? expectedOffset + 50 : null) ||
      result.truncated !== (result.next_offset !== null)) {
    throw new Error("Conversation title search response was invalid.");
  }
  const seen = new Set<string>();
  for (const raw of result.matches) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Conversation title search result was invalid.");
    const match = raw as Record<string, unknown>;
    const position = typeof match.id === "string" ? Number(match.id.match(/@([0-9]+)$/)?.[1]) : NaN;
    if (!exactKeys(match, ["id", "title", "message_count", "import_truncated", "page_offset"]) ||
        !Number.isSafeInteger(position) || position < 0 || position >= 10_000 || seen.has(match.id as string) ||
        typeof match.title !== "string" || !match.title || Array.from(match.title).length > 200 ||
        !Number.isInteger(match.message_count) || (match.message_count as number) < 1 || (match.message_count as number) > 100 ||
        typeof match.import_truncated !== "boolean" || match.page_offset !== Math.floor(position / 200) * 200) {
      throw new Error("Conversation title search result was invalid.");
    }
    seen.add(match.id as string);
  }
  return result as MigrationTitleSearch;
}
