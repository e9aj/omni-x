import { checkedMessageWindow, previewWindowDraft, recheckWindowDraft, type MessagePassage, type MigrationMessageWindow, type WindowDraft } from "./migration-message-window";

export type MultiWindowDraft = { note: string; title: string; pages: WindowDraft[] };

/** Combine up to three independently checked pages from the same exact export. */
export function previewMultiWindowDraft(selections: { window: MigrationMessageWindow; passages: MessagePassage[] }[]): MultiWindowDraft {
  if (!Array.isArray(selections) || selections.length < 2 || selections.length > 3) {
    throw new Error("Select passages from two or three pages.");
  }
  const ordered = [...selections].sort((a, b) => a.window.offset - b.window.offset);
  const first = ordered[0].window;
  if (new Set(ordered.map((item) => item.window.offset)).size !== ordered.length ||
      ordered.some(({ window }) => window.conversation_id !== first.conversation_id ||
        window.source_sha256 !== first.source_sha256 || window.total !== first.total)) {
    throw new Error("All pages must belong to the same exact conversation export.");
  }
  const pages = ordered.map(({ window, passages }) => previewWindowDraft(
    checkedMessageWindow(window, first.conversation_id, first.source_sha256, window.offset), passages));
  const length = pages.reduce((sum, page) => sum + page.passages.reduce((count, part) => count + part.end - part.start, 0), 0);
  if (length > 8_000) throw new Error("Select at most 8,000 characters across all pages.");
  const sections = pages.map((page) => {
    const start = page.note.indexOf("\n\n## Message ");
    if (start < 0) throw new Error("Invalid message selection.");
    return page.note.slice(start + 2).trimEnd();
  });
  const title = pages[0].title;
  const header = pages[0].note.slice(0, pages[0].note.indexOf("\n\n## Message "));
  return { title, note: header + "\n\n" + sections.join("\n\n") + "\n", pages };
}

/** Re-read every selected page before the unsaved Studio handoff. */
export async function recheckMultiWindowDraft(draft: MultiWindowDraft,
  readPage: (offset: number) => Promise<MigrationMessageWindow>, isCurrent: () => boolean): Promise<MultiWindowDraft> {
  const current = () => { if (!isCurrent()) throw new Error("The selection changed. Review it again."); };
  const selections: { window: MigrationMessageWindow; passages: MessagePassage[] }[] = [];
  for (const page of draft.pages) {
    current();
    const fresh = await readPage(page.window.offset);
    current();
    const checked = recheckWindowDraft(page, fresh);
    selections.push({ window: checked.window, passages: checked.passages });
  }
  current();
  const rebuilt = previewMultiWindowDraft(selections);
  if (rebuilt.note !== draft.note || rebuilt.title !== draft.title) throw new Error("The export changed. Review it again.");
  return rebuilt;
}
