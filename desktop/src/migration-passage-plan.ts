import { noteDigest } from "./migration-batch";
import { previewMultiWindowDraft, type MultiWindowDraft } from "./migration-multi-window";
import { checkedMessageWindow, previewWindowDraft, type MessagePassage, type MigrationMessageWindow } from "./migration-message-window";

const FORMAT = "omnix-migration-passage-plan";
const HASH = /^[a-f0-9]{64}$/;
export const MIGRATION_PASSAGE_PLAN_LIMIT = 4096;
type PlanPage = { offset: number; passages: MessagePassage[] };
export type MigrationPassagePlan = { source_sha256: string; position: number; note_sha256: string; pages: PlanPage[] };

function positionOf(id: string): number {
  const match = typeof id === "string" && id.length <= 220 && /^.+@(0|[1-9]\d{0,3})$/.exec(id);
  if (!match) throw new Error("Invalid conversation position.");
  return Number(match[1]);
}
function validate(raw: unknown): MigrationPassagePlan {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid passage plan.");
  const plan = raw as MigrationPassagePlan;
  if (Object.keys(plan).sort().join(",") !== "note_sha256,pages,position,source_sha256" ||
      typeof plan.source_sha256 !== "string" || !HASH.test(plan.source_sha256) ||
      typeof plan.note_sha256 !== "string" || !HASH.test(plan.note_sha256) ||
      !Number.isSafeInteger(plan.position) || plan.position < 0 || plan.position >= 10_000 ||
      !Array.isArray(plan.pages) || plan.pages.length < 1 || plan.pages.length > 3) throw new Error("Invalid passage plan.");
  let previousOffset = -1, total = 0;
  const pages = plan.pages.map(page => {
    if (!page || Object.keys(page).sort().join(",") !== "offset,passages" ||
        !Number.isSafeInteger(page.offset) || page.offset <= previousOffset || page.offset < 0 ||
        page.offset > 100_000 || page.offset % 4 || !Array.isArray(page.passages) ||
        page.passages.length < 1 || page.passages.length > 4) throw new Error("Invalid passage plan page.");
    previousOffset = page.offset;
    let previousIndex = -1;
    const passages = page.passages.map(part => {
      if (!part || Object.keys(part).sort().join(",") !== "end,index,start" ||
          !Number.isSafeInteger(part.index) || part.index <= previousIndex || part.index >= 4 ||
          !Number.isSafeInteger(part.start) || !Number.isSafeInteger(part.end) ||
          part.start < 0 || part.end <= part.start || part.end > 40_000) throw new Error("Invalid passage plan range.");
      previousIndex = part.index; total += part.end - part.start;
      return { index: part.index, start: part.start, end: part.end };
    });
    return { offset: page.offset, passages };
  });
  if (total > 8_000) throw new Error("Passage plan exceeds the selection limit.");
  return { source_sha256: plan.source_sha256, position: plan.position, note_sha256: plan.note_sha256, pages };
}

function rebuildPassageDraft(pages: Parameters<typeof previewMultiWindowDraft>[0]): MultiWindowDraft {
  if (pages.length === 1) {
    const page = previewWindowDraft(pages[0].window, pages[0].passages);
    return { note: page.note, title: page.title, pages: [page] };
  }
  return previewMultiWindowDraft(pages);
}

/** Export only numeric ranges and fingerprints, never text, paths or conversation IDs. */
export async function encodeMigrationPassagePlan(draft: MultiWindowDraft): Promise<string> {
  const rebuilt = rebuildPassageDraft(draft.pages.map(page => ({ window: page.window, passages: page.passages })));
  if (rebuilt.note !== draft.note || rebuilt.title !== draft.title) throw new Error("The reviewed draft changed.");
  const first = rebuilt.pages[0].window;
  const plan = validate({ source_sha256: first.source_sha256, position: positionOf(first.conversation_id),
    note_sha256: await noteDigest(rebuilt.note), pages: rebuilt.pages.map(page => ({ offset: page.window.offset, passages: page.passages })) });
  const sha256 = await noteDigest(`${FORMAT}:1\n${JSON.stringify(plan)}`);
  const text = JSON.stringify({ format: FORMAT, version: 1, plan, sha256 }, null, 2);
  if (new TextEncoder().encode(text).length > MIGRATION_PASSAGE_PLAN_LIMIT) throw new Error("Passage plan exceeds the file limit.");
  return text;
}

export async function decodeMigrationPassagePlan(bytes: Uint8Array): Promise<MigrationPassagePlan> {
  if (!bytes.length || bytes.length > MIGRATION_PASSAGE_PLAN_LIMIT) throw new Error("Passage plan exceeds the file limit or is empty.");
  let value: unknown;
  try { value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)); }
  catch { throw new Error("Passage plan must be valid UTF-8 JSON."); }
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid passage plan file.");
  const envelope = value as Record<string, unknown>;
  if (Object.keys(envelope).sort().join(",") !== "format,plan,sha256,version" || envelope.format !== FORMAT ||
      envelope.version !== 1 || typeof envelope.sha256 !== "string" || !HASH.test(envelope.sha256)) throw new Error("Unsupported passage plan file.");
  const plan = validate(envelope.plan);
  if (await noteDigest(`${FORMAT}:1\n${JSON.stringify(plan)}`) !== envelope.sha256) throw new Error("Passage plan integrity did not match.");
  return plan;
}

/** Reconstruct only from the exact reselected export, then require a new text review. */
export async function restoreMigrationPassagePlan(input: MigrationPassagePlan, id: string, sha: string,
  readPage: (offset: number) => Promise<MigrationMessageWindow>, isCurrent: () => boolean): Promise<MultiWindowDraft> {
  const plan = validate(input);
  const current = () => { if (!isCurrent()) throw new Error("The source or selection changed."); };
  if (positionOf(id) !== plan.position || sha !== plan.source_sha256) throw new Error("Inspect the exact original export and conversation first.");
  const selections = [];
  for (const page of plan.pages) {
    current();
    const window = checkedMessageWindow(await readPage(page.offset), id, sha, page.offset);
    current();
    selections.push({ window, passages: page.passages });
  }
  const draft = rebuildPassageDraft(selections);
  if (await noteDigest(draft.note) !== plan.note_sha256) throw new Error("The reconstructed text differs from the reviewed draft.");
  current();
  return draft;
}
