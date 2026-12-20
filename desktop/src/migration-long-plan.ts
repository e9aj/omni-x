import { noteDigest } from "./migration-batch";
import { previewLongMessageDraft, type LongMessageDraft, type MigrationMessageFragment } from "./migration-long-message";

const FORMAT = "omnix-migration-long-plan";
const HASH = /^[a-f0-9]{64}$/;
export const LONG_PLAN_LIMIT = 2048;
type LongPlan = { source_sha256: string; position: number; index: number; offset: number; start: number; end: number; note_sha256: string };

function validate(raw: unknown): LongPlan {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid passage plan.");
  const p = raw as LongPlan;
  if (Object.keys(p).sort().join(",") !== "end,index,note_sha256,offset,position,source_sha256,start" ||
      typeof p.source_sha256 !== "string" || !HASH.test(p.source_sha256) || typeof p.note_sha256 !== "string" || !HASH.test(p.note_sha256) ||
      !Number.isSafeInteger(p.position) || p.position < 0 || p.position >= 10000 ||
      !Number.isSafeInteger(p.index) || p.index < 0 || p.index >= 100000 ||
      !Number.isSafeInteger(p.offset) || p.offset < 0 || p.offset > 25000000 || p.offset % 8000 ||
      !Number.isSafeInteger(p.start) || !Number.isSafeInteger(p.end) || p.start < 0 || p.end <= p.start ||
      p.end > 16000 || p.end - p.start > 8000) throw new Error("Invalid passage plan.");
  return { source_sha256: p.source_sha256, position: p.position, index: p.index, offset: p.offset,
    start: p.start, end: p.end, note_sha256: p.note_sha256 };
}

export async function encodeLongPlan(draft: LongMessageDraft): Promise<string> {
  const rebuilt = previewLongMessageDraft(draft.fragment, draft.start, draft.end);
  if (rebuilt.note !== draft.note || rebuilt.title !== draft.title) throw new Error("Draft changed.");
  const p = validate({ source_sha256: draft.fragment.source_sha256, position: Number(draft.fragment.conversation_id.match(/@(\d+)$/)?.[1]),
    index: draft.fragment.index, offset: draft.fragment.offset, start: draft.start, end: draft.end, note_sha256: await noteDigest(draft.note) });
  return JSON.stringify({ format: FORMAT, version: 1, plan: p, sha256: await noteDigest(`${FORMAT}:1\n${JSON.stringify(p)}`) }, null, 2);
}

export async function decodeLongPlan(bytes: Uint8Array): Promise<LongPlan> {
  if (!bytes.length || bytes.length > LONG_PLAN_LIMIT) throw new Error("Invalid passage plan size.");
  const raw: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid passage plan.");
  const e = raw as Record<string, unknown>;
  if (Object.keys(e).sort().join(",") !== "format,plan,sha256,version" || e.format !== FORMAT || e.version !== 1 || typeof e.sha256 !== "string") throw new Error("Unsupported passage plan.");
  const p = validate(e.plan);
  if (await noteDigest(`${FORMAT}:1\n${JSON.stringify(p)}`) !== e.sha256) throw new Error("Passage plan integrity failed.");
  return p;
}

export async function restoreLongPlan(p: LongPlan, id: string, sha: string, index: number,
  read: (offset: number) => Promise<MigrationMessageFragment>, current: () => boolean): Promise<LongMessageDraft> {
  p = validate(p);
  if (!current() || Number(id.match(/@(\d+)$/)?.[1]) !== p.position || sha !== p.source_sha256 || index !== p.index) throw new Error("Source changed.");
  const fragment = await read(p.offset);
  if (!current() || fragment.conversation_id !== id || fragment.source_sha256 !== sha || fragment.index !== index || fragment.offset !== p.offset) throw new Error("Source changed.");
  const draft = previewLongMessageDraft(fragment, p.start, p.end);
  if (await noteDigest(draft.note) !== p.note_sha256 || !current()) throw new Error("Reviewed text changed.");
  return draft;
}
