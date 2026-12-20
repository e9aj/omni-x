import type { MigrationExcerptSource } from "./migration-excerpt";

const digest = /^[a-f0-9]{64}$/;
function validId(value: unknown): value is string {
  return typeof value === "string" && value.length <= 220 && !/[\u0000-\u001f\u007f]/u.test(value) && /^.+@(0|[1-9]\d{0,3})$/.test(value);
}
export function validMigrationExportPath(path: string) {
  const relative = path.replaceAll("\\", "/");
  return path.length > 0 && path.length <= 400 && !/[\u0000-\u001f\u007f:]/u.test(path) &&
    !relative.startsWith("/") && relative.split("/").every(part => !!part && part !== "." && part !== "..") && /\.(json|zip)$/i.test(path);
}
export type SourcePage = { source: string; offset: number; next: number | null; items: { id: string; title: string }[] };

/** Accept only bounded, explicitly selectable rows from a local export page. */
export function checkedMigrationSourcePage(raw: unknown, offset: number, expected?: string): SourcePage {
  const fail = (): never => { throw new Error("The local export page could not be verified."); };
  if (!raw || typeof raw !== "object" || Array.isArray(raw) || !Number.isSafeInteger(offset) || offset < 0 || offset >= 10_000 || offset % 200) return fail();
  const p = raw as { source_sha256?: unknown; offset?: unknown; next_offset?: unknown; conversations?: unknown };
  if (typeof p.source_sha256 !== "string" || !digest.test(p.source_sha256) || (expected !== undefined && p.source_sha256 !== expected) ||
      p.offset !== offset || (p.next_offset !== null && (p.next_offset !== offset + 200 || offset + 200 >= 10_000)) ||
      !Array.isArray(p.conversations) || p.conversations.length > 200) return fail();
  const items = p.conversations.map((rawItem: unknown) => {
    if (!rawItem || typeof rawItem !== "object" || Array.isArray(rawItem)) return fail();
    const item = rawItem as { id?: unknown; title?: unknown };
    if (!validId(item.id) || typeof item.title !== "string" || !item.title || item.title.length > 200 ||
        /[\u0000-\u001f\u007f]/u.test(item.title)) return fail();
    const position = Number(item.id.split("@").at(-1));
    if (position < offset || position >= offset + 200) return fail();
    return { id: item.id, title: item.title };
  });
  if (new Set(items.map(item => item.id.split("@").at(-1))).size !== items.length) return fail();
  return { source: p.source_sha256, offset, next: p.next_offset as number | null, items };
}

function checkedInspection(raw: unknown, id: string, source: string): MigrationExcerptSource {
  if (!validId(id) || !digest.test(source) || !raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid conversation inspection.");
  const item = raw as MigrationExcerptSource;
  if (item.conversation_id !== id || item.source_sha256 !== source || typeof item.content !== "string" || !item.content || item.content.length > 500_000) {
    throw new Error("The selected conversation could not be verified.");
  }
  return { conversation_id: id, source_sha256: source, content: item.content };
}

/** Compare only two explicitly chosen, freshly inspected bounded notes. No write occurs. */
export async function compareMigrationSources(first: { path: string; source: MigrationExcerptSource },
  second: { path: string; id: string; source: string }, inspect: (path: string, id: string, sha: string) => Promise<unknown>,
  isCurrent: () => boolean): Promise<{ first: string; second: string }> {
  const current = () => { if (!isCurrent()) throw new Error("The comparison changed. Start again."); };
  if (!validMigrationExportPath(first.path) || !validMigrationExportPath(second.path) || !validId(first.source.conversation_id) ||
      !validId(second.id) || !digest.test(first.source.source_sha256) || !digest.test(second.source)) throw new Error("Choose valid local exports and conversations.");
  current();
  const a = checkedInspection(await inspect(first.path, first.source.conversation_id, first.source.source_sha256), first.source.conversation_id, first.source.source_sha256);
  current();
  if (a.content !== first.source.content) throw new Error("The first conversation changed. Inspect it again.");
  const b = checkedInspection(await inspect(second.path, second.id, second.source), second.id, second.source);
  current();
  return { first: a.content, second: b.content };
}
