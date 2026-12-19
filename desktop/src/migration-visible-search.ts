export type VisibleConversationSearch = {
  source_sha256: string; total: number; offset: number; next_offset: number | null;
  matches: Array<{ id: string; message_count: number; import_truncated: boolean; page_offset: number }>;
};

export function validVisibleConversationQuery(query: string): boolean {
  const length = Array.from(query.trim()).length;
  return length >= 3 && query.length <= 80 && length <= 80 && !/[\u0000-\u001f\u007f]/u.test(query);
}

export function parseVisibleConversationSearch(value: unknown, source: string, offset: number): VisibleConversationSearch {
  const invalid = (): never => { throw new Error("The local search response could not be verified."); };
  const keys = (object: Record<string, unknown>, expected: string[]) =>
    Object.keys(object).sort().join(",") === [...expected].sort().join(",");
  if (!value || typeof value !== "object" || Array.isArray(value) || !/^[a-f0-9]{64}$/.test(source) ||
      !Number.isSafeInteger(offset) || offset < 0 || offset > 10_000 || offset % 50 !== 0) return invalid();
  const result = value as Record<string, unknown>;
  if (!keys(result, ["source_sha256", "total", "offset", "next_offset", "matches"]) ||
      result.source_sha256 !== source || result.offset !== offset || !Number.isSafeInteger(result.total) ||
      (result.total as number) < 0 || (result.total as number) > 10_000 || !Array.isArray(result.matches) ||
      result.matches.length !== Math.min(50, Math.max(0, (result.total as number) - offset)) ||
      result.next_offset !== (offset + 50 < (result.total as number) ? offset + 50 : null)) return invalid();
  const seen = new Set<number>();
  for (const raw of result.matches) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
    const item = raw as Record<string, unknown>;
    const position = typeof item.id === "string" ? Number(item.id.match(/@(0|[1-9]\d*)$/)?.[1]) : NaN;
    if (!keys(item, ["id", "message_count", "import_truncated", "page_offset"]) ||
        typeof item.id !== "string" || item.id.length > 220 || /[\u0000-\u001f\u007f]/u.test(item.id) ||
        !Number.isSafeInteger(position) || position < 0 || position >= 10_000 || seen.has(position) ||
        !Number.isInteger(item.message_count) || (item.message_count as number) < 1 || (item.message_count as number) > 100 ||
        typeof item.import_truncated !== "boolean" || item.page_offset !== Math.floor(position / 200) * 200) return invalid();
    seen.add(position);
  }
  return result as VisibleConversationSearch;
}
