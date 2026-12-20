import { validVisibleConversationQuery } from "./migration-visible-search";

export { validVisibleConversationQuery };
export type MessagePageSearch = {
  source_sha256: string; conversation_id: string; offset: number; total: number;
  pages: number[]; next_offset: number | null;
};

export function parseMessagePageSearch(value: unknown, id: string, sha: string, offset: number): MessagePageSearch {
  const fail = (): never => { throw new Error("The local message search could not be verified."); };
  if (!value || typeof value !== "object" || Array.isArray(value) || !/^.+@(0|[1-9]\d{0,3})$/.test(id) ||
      !/^[a-f0-9]{64}$/.test(sha) || !Number.isSafeInteger(offset) || offset < 0 || offset > 25_000 || offset % 50) return fail();
  const result = value as MessagePageSearch;
  if (Object.keys(result).sort().join(",") !== "conversation_id,next_offset,offset,pages,source_sha256,total" ||
      result.source_sha256 !== sha || result.conversation_id !== id || result.offset !== offset ||
      !Number.isSafeInteger(result.total) || result.total < 0 || result.total > 25_001 ||
      !Array.isArray(result.pages) || result.pages.length !== Math.min(50, Math.max(0, result.total - offset)) ||
      result.next_offset !== (offset + 50 < result.total ? offset + 50 : null)) return fail();
  let previous = -1;
  for (const page of result.pages) {
    if (!Number.isSafeInteger(page) || page < 0 || page > 100_000 || page % 4 || page <= previous) return fail();
    previous = page;
  }
  return result;
}
