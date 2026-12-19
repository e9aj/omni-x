import { parseStudioChecklistMarkdown, previewStudioChecklist, type ChecklistItem } from "./studio-checklist";
import { readStudioBrainNote } from "./studio-brain-note";

export type StudioChecklistBrainPreview = { path: string; text: string; title: string; items: ChecklistItem[] };

export async function previewStudioChecklistBrain(path: string, read: (path: string) => Promise<unknown>,
  isCurrent: () => boolean = () => true): Promise<StudioChecklistBrainPreview> {
  const text = await readStudioBrainNote(path, read, 100_000, isCurrent);
  return { path, text, ...parseStudioChecklistMarkdown(text) };
}

/** Reopen only the exact reviewed snapshot; this never writes the source note. */
export async function reopenReviewedStudioChecklist(preview: StudioChecklistBrainPreview, path: string,
  read: (path: string) => Promise<unknown>, isCurrent: () => boolean = () => true): Promise<{ title: string; items: ChecklistItem[] }> {
  if (path !== preview.path || previewStudioChecklist(preview.title, preview.items).text !== preview.text) {
    throw new Error("The reviewed checklist changed. Check the note again.");
  }
  const fresh = await previewStudioChecklistBrain(path, read, isCurrent);
  if (fresh.text !== preview.text) throw new Error("The Brain note changed. Check it again before reopening.");
  return { title: fresh.title, items: fresh.items };
}
